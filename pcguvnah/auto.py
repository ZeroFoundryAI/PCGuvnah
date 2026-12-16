"""Session controller. No Windows service, startup entry, raw process log or admin rights."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
import time

import psutil

from .advisor import codex, numeric
from .policy import capacity
from .priority import CATEGORIES, Demand, focus, inventory
from .activity import Game, Evidence, GAME
from .signals import home, read
from .telemetry import snapshot


INTERVAL = 2
COOLDOWN = 15 * 60
LIMIT = 6
MODES = ("balanced", "focus")


def store(name, data):
    root = home()
    root.mkdir(parents=True, exist_ok=True)
    temp = root / f"{name}.{os.getpid()}.tmp"
    temp.write_text(json.dumps(data), encoding="utf-8")
    for _ in range(4):
        try:
            temp.replace(root / name)
            return
        except PermissionError:
            time.sleep(0.04)
    temp.replace(root / name)


def preference():
    val = read("regulation.json", {})
    return val.get("mode", "off") if isinstance(val, dict) else "off"


def profile(kind, s, workers):
    if kind not in {*CATEGORIES, "interactive", "graphics"}:
        raise ValueError("Unknown activity")
    gpu = s["gpu"]
    metrics = dict(
        activity=kind,
        cpu_pct=numeric(s["cpu"]),
        available_mib=numeric(s["free"]),
        busy_workers=numeric(workers),
        gpu_pct=numeric(gpu["busy"]) if gpu else None,
        free_vram_mib=numeric(gpu["free"]) if gpu else None,
        gpu_celsius=numeric(gpu["temp"]) if gpu else None,
    )
    return codex(
        "Choose a Windows scheduling profile from this numeric snapshot and broad activity class. "
        "balanced leaves more throughput for queued tasks. focus reserves half the CPU slots "
        "for interactive work during sustained contention. Prefer focus for latency-sensitive work "
        "or credible contention, balanced otherwise. Give a short reason and next measurement. "
        "Use no tools or files. Do not propose commands. " + json.dumps(metrics),
        MODES,
    )


def budget(times, now):
    recent = [t for t in times if type(t) in (int, float) and t > now - 86400]
    allowed = len(recent) < LIMIT and (not recent or now - max(recent) >= COOLDOWN)
    return recent, allowed


class Advisor:
    def __init__(self):
        self.requests = read("codex-budget.json", [])
        if not isinstance(self.requests, list):
            self.requests = []
        self.results = Queue()
        self.busy = False
        self.key = None
        self.stable = 0
        self.reviewed = None
        self.mode = "balanced"
        self.status = "local"
        self.generation = 0
        self.cache = {}

    def step(self, enabled, kind, s, workers, pressure):
        key = (kind, pressure) if enabled and kind not in ("idle", "unknown") else None
        if key != self.key:
            self.key = key
            self.stable = 0
            self.generation += 1
            if not enabled:
                self.cache.clear()
            self.mode = self.cache.get(kind, "balanced") if enabled else "balanced"
            self.reviewed = None
        self.stable += 1
        try:
            token, result = self.results.get_nowait()
            self.busy = False
            if token == self.generation:
                self.reviewed = key
                self.mode = result if result in MODES else "balanced"
                if result in MODES:
                    self.cache[kind] = result
                self.status = "applied" if result in MODES else "unavailable"
        except Empty:
            pass
        self.requests, allowed = budget(self.requests, time.time())
        if key is None:
            self.status = "local"
        elif self.busy:
            self.status = "reviewing"
        elif self.reviewed != key:
            self.status = "settling" if allowed else "cooldown"
            if allowed and self.stable >= 4:
                self.requests.append(time.time())
                store("codex-budget.json", self.requests)
                self.busy = True
                self.status = "reviewing"

                def ask(token):
                    try:
                        result = profile(kind, s, workers)
                    except Exception:
                        result = None
                    self.results.put((token, result))

                Thread(target=ask, args=(self.generation,), daemon=True).start()
        return self.mode


class Regulator:
    def __init__(self, slots):
        self.slots = slots
        self.streak = 0
        self.quiet = 0
        self.protect = False
        self.gpu_hot = False
        self.gpu_busy = False
        self.ram_low = False
        self.selected = set()
        self.contenders = set()

    def step(self, kind, state, load, mode, game=False):
        active = kind not in ("idle", "unknown")
        gpu = state["gpu"]
        self.gpu_hot = bool(gpu and gpu["temp"] >= (76 if self.gpu_hot else 82))
        self.gpu_busy = bool(
            active
            and gpu
            and (gpu["busy"] >= (65 if self.gpu_busy else 85) or gpu["free"] < 768)
        )
        floor = 4096 if game else 2048
        self.ram_low = active and state["free"] < floor + (512 if self.ram_low else 0)
        focus_mode = mode == "focus" or kind in {
            "creative",
            "games",
            "meeting",
            "graphics",
        }
        high = state["cpu"] >= (40 if game else 50 if focus_mode else 65)
        contested = bool(load and load[0][0] >= 18 and state["cpu"] >= 40)
        self.streak = self.streak + 1 if active and (high or contested) else 0
        self.quiet = (
            self.quiet + 1
            if state["cpu"] < (40 if focus_mode else 50) and not contested
            else 0
        )
        if not active or self.quiet >= 3:
            self.protect = False
        elif self.streak >= 2:
            self.protect = True
        # Require sustained activity before lowering smaller workers in games.
        contenders = {key for pct, key in load if game and pct >= 1.5}
        eligible = (
            [
                key
                for pct, key in load
                if pct >= 3
                or (
                    game
                    and (
                        (key in self.selected and pct >= 0.75)
                        or key in self.contenders & contenders
                    )
                )
            ]
            if self.protect
            else []
        )
        self.contenders = contenders
        targets = sorted(eligible, key=lambda key: key not in self.selected)[:8]
        self.selected = set(targets)
        reserve = (
            min(self.slots - 1, max(1, self.slots // 2) if focus_mode else 1)
            if self.protect
            else 0
        )
        return dict(
            reserve=self.slots - max(1, self.slots // 3) if game else reserve,
            protect_gpu=game or self.gpu_hot or self.gpu_busy,
            protect_ram=self.ram_low,
            protect_cpu=self.protect,
        ), targets


def spawn(module, *, pipe=False):
    return subprocess.Popen(
        [sys.executable, "-m", module],
        cwd=Path(__file__).resolve().parent.parent,
        stdin=subprocess.PIPE if pipe else subprocess.DEVNULL,
        stdout=subprocess.PIPE if pipe else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
    )


class Guard:
    def __init__(self):
        self.child = None

    def update(self, targets):
        if self.child and self.child.poll() is not None:
            self.close()
        if not self.child:
            if not targets:
                return []
            self.child = spawn("pcguvnah.priority", pipe=True)
        try:
            self.child.stdin.write(json.dumps(targets) + "\n")
            self.child.stdin.flush()
            n = json.loads(self.child.stdout.readline())
            if not n and not targets:
                self.close()
            return n
        except (ValueError, OSError):
            self.close()
            raise RuntimeError("Priority helper unavailable") from None

    def close(self):
        child = self.child
        self.child = None
        if child:
            try:
                child.stdin.close()
            except OSError:
                pass
            child.wait(timeout=5)
            child.stdout.close()


def observe():
    import msvcrt

    root = home()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "watch.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return
        guard = Guard()
        try:
            advice = Advisor()
            engine = Regulator(capacity())
            demand = Demand()
            game = Game()
            proof = Evidence()
            previous = None
            tracking = None
            attempted = None
            gpu = None
            next_gpu = 0
            psutil.cpu_percent(None)
            while (mode := preference()) in ("local", "codex"):
                started = time.monotonic()
                parents = {}
                names = inventory(parents)
                front, kind = focus(names)
                clients = [p for p, n in names.items() if n == GAME]
                phase = game.detect(names.values(), started)
                gaming = phase != "off"
                if gaming:
                    kind = "games"
                load = demand.sample(front, names, parents, gaming)
                check = started >= next_gpu
                s = snapshot(check)
                if check:
                    gpu = s["gpu"]
                    next_gpu = started + (18 if kind == "idle" else 6)
                s["gpu"] = gpu
                if kind == "interactive" and gpu and gpu["busy"] >= 80:
                    kind = "graphics"
                pressure = (
                    s["cpu"] >= 65
                    or s["free"] < 2048
                    or bool(gpu and (gpu["busy"] >= 85 or gpu["temp"] >= 82))
                )
                choice = advice.step(
                    mode == "codex" and not gaming, kind, s, len(load), pressure
                )
                if gaming:
                    choice = "focus"
                    advice.status = "paused for game"
                limits, targets = engine.step(kind, s, load, choice, gaming)
                keys = guard.update(targets)
                adjusted = len(keys)
                ended = proof.game_on and not gaming
                extra = proof.record(time.time(), kind, phase, s, keys, names, limits)
                extra["in_game"] = names.get(front) == GAME or (not front and gaming)
                extra["slots"] = engine.slots
                if not gaming:
                    attempted = None
                if proof.game and gaming:
                    frames = read("frames.json", {})
                    if (
                        isinstance(frames, dict)
                        and frames.get("start") == proof.game["start"]
                    ):
                        proof.game["frames"] = frames
                extra["busy_workers"] = len(load)
                if ended:
                    store("last-game.json", proof.game)
                current = dict(
                    activity=kind,
                    mode=mode,
                    profile=choice,
                    adjusted=adjusted,
                    ai=advice.status,
                    requests=len(advice.requests),
                    **limits,
                )
                if current != previous:
                    changes = read("transitions.json", [])
                    if not isinstance(changes, list):
                        changes = []
                    # Only policy transitions, never an application history.
                    event = dict(profile=choice, adjusted=adjusted, **limits)
                    if not changes or changes[-1] != event:
                        store("transitions.json", [*changes[-31:], event])
                    previous = current
                store(
                    "live.json",
                    dict(running=True, time=time.time(), **current, **extra),
                )
                if (
                    len(clients) == 1
                    and attempted != clients[0]
                    and (tracking is None or tracking.poll() is not None)
                ):
                    attempted = clients[0]
                    try:
                        tracking = spawn("pcguvnah.frames")
                    except OSError:
                        pass
                time.sleep(max(0.05, INTERVAL - (time.monotonic() - started)))
        finally:
            guard.close()
            store("live.json", {"running": False})


def configure(mode):
    if os.name != "nt":
        raise RuntimeError("Automatic regulation requires Windows")
    if mode not in ("off", "local", "codex"):
        raise ValueError("Unknown mode")
    store("regulation.json", dict(mode=mode))
    if mode != "off":
        spawn("pcguvnah.auto")


def resume():
    # File locking is authoritative even if a previous controller left a fresh heartbeat.
    if os.name == "nt" and preference() in ("local", "codex"):
        spawn("pcguvnah.auto")


if __name__ == "__main__":
    while preference() in ("local", "codex"):
        try:
            observe()
            break
        except (OSError, RuntimeError, psutil.Error, subprocess.SubprocessError):
            time.sleep(INTERVAL)

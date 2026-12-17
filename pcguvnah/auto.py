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
from .priority import CATEGORIES, Demand, focus, activity_names, GAME_BACKGROUND
from .activity import Evidence
from .games import Game
from .target import GAME_CHANNEL
from .signals import home, read
from .target import Selector, primary, Rates, PROMOTABLE, KNOWN
from .telemetry import snapshot


INTERVAL = 0.75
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
        heat_limit=bool(gpu and gpu.get("thermal")),
        disk_pressure=bool(s.get("disk_pressure")),
        pinned=bool(s.get("pinned")),
    )
    return codex(
        "Review unresolved resource pressure after local scheduling. Choose a Windows scheduling profile from this numeric snapshot and broad activity class. "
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


def unresolved(s, io):
    gpu = s.get("gpu")
    if gpu and gpu.get("thermal"):
        return "GPU heat"
    if s["free"] < 2048:
        return "Low RAM"
    if io.get("disk_pressure"):
        return "Disk delay"
    if gpu and (gpu["busy"] >= 95 or gpu["free"] < 768):
        return "GPU load"
    if s["cpu"] >= 85:
        return "CPU load"
    return ""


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

    def step(self, enabled, kind, s, workers, pressure, context=None):
        key = (
            (kind, pressure, context)
            if enabled and kind not in ("idle", "unknown")
            else None
        )
        if key != self.key:
            self.key = key
            self.stable = 0
            self.generation += 1
            self.mode = "balanced"
            self.reviewed = None
        self.stable += 1
        try:
            token, result = self.results.get_nowait()
            self.busy = False
            if token == self.generation:
                self.reviewed = key
                self.mode = result if result in MODES else "balanced"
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


class GameBackground:
    """Keep a short lease across bursts. A window change clears every lease."""

    def __init__(self):
        self.until = {}
        self.low_ram = False

    def memory_pressure(self, foreground_game, free_mib):
        self.low_ram = bool(
            foreground_game and free_mib < (2560 if self.low_ram else 2048)
        )
        return self.low_ram

    def pick(self, now, foreground_game, load, names, targets):
        if not foreground_game:
            self.until.clear()
            return targets
        for pct, key in load:
            if names.get(key[0]) in GAME_BACKGROUND and pct >= 0.5:
                self.until[key] = now + 6
        self.until = {
            key: end
            for key, end in self.until.items()
            if end > now and names.get(key[0]) in GAME_BACKGROUND
        }
        active = [key for _, key in load if key in self.until or key in targets]
        recent = sorted(self.until, key=self.until.get, reverse=True)
        chosen = list(dict.fromkeys([*active, *targets, *recent]))[:8]
        self.until = {k: self.until[k] for k in chosen if k in self.until}
        return chosen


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
        self.raised = False
        self.denied = False
        self.memory = 0
        self.eco = 0
        self.last_used = 0

    def update(
        self,
        targets,
        primary=0,
        boost=None,
        pinned=False,
        foreground_game=False,
        low_ram=False,
    ):
        self.raised = False
        self.denied = False
        self.memory = 0
        self.eco = 0
        if self.child and self.child.poll() is not None:
            self.close()
        if targets or boost:
            self.last_used = time.monotonic()
        if not self.child:
            if not targets and not boost:
                return []
            self.child = spawn("pcguvnah.priority", pipe=True)
        try:
            request = dict(
                lower=targets,
                primary=primary,
                boost=boost,
                pinned=pinned,
                foreground_game=foreground_game,
                low_ram=low_ram,
            )
            self.child.stdin.write(json.dumps(request) + "\n")
            self.child.stdin.flush()
            response = json.loads(self.child.stdout.readline())
            self.raised = response["raised"]
            self.denied = response.get("denied", False)
            self.memory = response.get("memory", 0)
            self.eco = response.get("eco", 0)
            n = response["lower"]
            if (
                not n
                and not targets
                and not boost
                and time.monotonic() - self.last_used > 8
            ):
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
    from .priority import user, mark, unmark

    root = home()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "watch.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return
        guard = Guard()
        selector = Selector()
        manual_game = Selector(GAME_CHANNEL)
        protection = mark(os.getpid())
        rates = Rates()
        try:
            advice = Advisor()
            engine = Regulator(capacity())
            demand = Demand()
            background = GameBackground()
            game = Game()
            proof = Evidence()
            previous = None
            tracking = None
            attempted = None
            failures = 0
            retry_at = 0
            reader_started = 0
            gpu = None
            next_gpu = 0
            previous_target = None
            previous_boost = False
            escalation = None
            problem_at = 0
            psutil.cpu_percent(None)
            while (mode := preference()) in ("local", "codex"):
                started = time.monotonic()
                hwnd = user.GetForegroundWindow()
                names = activity_names()
                front, kind = focus(names)
                selected = selector.selected()
                manual = manual_game.selected()
                previous_game = game.key
                game_key = game.detect(front, names, selected, manual, started)
                if (
                    game_key
                    and previous_game
                    and previous_game != game_key
                    and proof.game
                ):
                    store("last-game.json", dict(proof.game, end=int(time.time())))
                    proof.game_on = False
                    proof.previous = "off"
                phase = "playing" if game_key else "off"
                pid, kind, gaming = primary(front, kind, names, selected, game_key)
                active = kind not in ("idle", "unknown")
                identity = (pid, bool(selected), gaming)
                switched = identity != previous_target
                if switched:
                    engine.contenders.clear()
                    engine.selected.clear()
                    engine.protect = False
                    engine.streak = engine.quiet = 0
                previous_target = identity
                foreground_game = bool(
                    gaming and front == pid and game_key and game_key[0] == front
                )
                load = demand.sample(
                    front, names, gaming or bool(selected), foreground_game
                )
                if selected:
                    load = [(pct, k) for pct, k in load if k != selected]
                check = started >= next_gpu
                s = snapshot(check)
                if check:
                    gpu = s["gpu"]
                    next_gpu = started + (12 if not active else 2 if gaming else 4)
                s["gpu"] = gpu
                if kind == "interactive" and gpu and gpu["busy"] >= 80:
                    kind = "graphics"
                io = rates.sample(started)
                pressure = unresolved(s, io)
                problem = (identity, pressure) if active and pressure else None
                if problem != escalation:
                    escalation = problem
                    problem_at = started
                # Scheduling never waits for Codex. Escalate sustained exceptions only.
                enabled = bool(
                    mode == "codex"
                    and problem
                    and started - problem_at >= 6
                    and not (gaming or selected)
                )
                choice = advice.step(
                    enabled,
                    kind,
                    dict(s, **io, pinned=bool(selected)),
                    len(load),
                    pressure,
                    identity,
                )
                if mode == "codex" and (gaming or selected):
                    advice.status = "focus locked"
                elif mode == "codex" and problem and not enabled:
                    advice.status = "watching"
                if gaming or selected:
                    choice = "focus"
                limits, targets = engine.step(kind, s, load, choice, gaming)
                targets = background.pick(
                    started, foreground_game, load, names, targets
                )
                if active and (selected or s["cpu"] >= 40):
                    limits["reserve"] = max(
                        limits["reserve"],
                        min(
                            engine.slots - 1,
                            max(1, engine.slots // 2) if selected else 1,
                        ),
                    )
                limits["protect_disk"] = bool(active and io.get("disk_pressure"))
                if enabled and advice.status == "applied" and advice.mode == "focus":
                    limits["reserve"] = max(limits["reserve"], engine.slots // 2)
                if selected and gpu and gpu["busy"] >= 65:
                    limits["protect_gpu"] = True
                name = names.get(pid, "")
                boost = None
                if (
                    active
                    and name in PROMOTABLE
                    and (selected or limits["protect_cpu"] or s["cpu"] >= 65)
                ):
                    try:
                        boost = selected or (pid, psutil.Process(pid).create_time())
                    except (psutil.Error, OSError):
                        pass
                if foreground_game:
                    boost = game_key
                keys = guard.update(
                    targets,
                    pid,
                    boost,
                    bool(selected) and not foreground_game,
                    foreground_game,
                    background.memory_pressure(foreground_game, s["free"]),
                )
                if switched or previous_boost != guard.raised:
                    if previous_boost and not guard.raised:
                        proof.event(time.time(), "Primary priority boost ended")
                    if guard.raised:
                        proof.event(time.time(), "Primary CPU priority raised")
                    if switched and selected:
                        proof.event(time.time(), "Task selected")
                previous_boost = guard.raised
                adjusted = len(keys)
                ended = proof.game_on and phase == "off"
                extra = proof.record(
                    time.time(),
                    kind,
                    phase,
                    s,
                    keys,
                    names,
                    limits,
                    foreground=bool(game_key and front == game_key[0]),
                )
                if foreground_game and proof.game:
                    proof.game["priority"] = (
                        "raised"
                        if guard.raised
                        else "access denied"
                        if guard.denied
                        else "unchanged"
                    )
                    proof.game["peak_lowered"] = max(
                        proof.game.get("peak_lowered", 0), adjusted
                    )
                    proof.game["peak_memory_hints"] = max(
                        proof.game.get("peak_memory_hints", 0), guard.memory
                    )
                    proof.game["peak_eco"] = max(
                        proof.game.get("peak_eco", 0), guard.eco
                    )
                extra["in_game"] = bool(game_key and front == game_key[0])
                extra.update(
                    slots=engine.slots,
                    can_select=True,
                    game_selector=True,
                    manual_game=bool(manual),
                    pinned=bool(selected),
                    raised=guard.raised,
                    game_focus=gaming,
                    memory_lowered=guard.memory,
                    eco_lowered=guard.eco,
                    game_priority=proof.game["priority"]
                    if foreground_game and proof.game
                    else "inactive",
                    target="game"
                    if gaming
                    else name.removesuffix(".exe")
                    if name in KNOWN
                    else "",
                    pressure=pressure,
                    io=io,
                )
                if phase == "off":
                    attempted = None
                if proof.game and phase != "off":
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
                if tracking is not None and tracking.poll() is not None:
                    tracking = None
                    if game_key and attempted == game_key:
                        row = read("frames.json", {})
                        recovered = (
                            isinstance(row, dict)
                            and row.get("start") == proof.game["start"]
                            and type(row.get("at")) in (int, float)
                            and row["at"] >= reader_started
                        )
                        failures = 0 if recovered else failures + 1
                        retry_at = started + (2 if recovered else 10 * failures)
                if game_key and tracking is None:
                    if attempted != game_key:
                        attempted = game_key
                        failures = retry_at = 0
                if (
                    game_key
                    and tracking is None
                    and failures < 3
                    and started >= retry_at
                ):
                    reader_started = time.time()
                    try:
                        tracking = spawn("pcguvnah.frames", pipe=True)
                        tracking.stdin.write(
                            json.dumps([*game_key, proof.game["start"]]) + "\n"
                        )
                        tracking.stdin.close()
                        tracking.stdout.close()
                    except OSError:
                        failures += 1
                        retry_at = started + 10 * failures
                selector.wait(started, hwnd, INTERVAL if active else 2)
        finally:
            unmark(protection)
            selector.view.close()
            manual_game.view.close()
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

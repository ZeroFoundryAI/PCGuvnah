"""Bounded session evidence. No executable names outside fixed public lists."""

from collections import Counter, deque
import time

from .priority import WORKERS


GAME = "example-game.exe"
STARTERS = {
    "example-game-launcher.exe",
    "example-game-bootstrapper.exe",
    "example-game-helper.exe",
}


class Game:
    """Bridge the launcher handoff, tolerate short process gaps and detect exit."""

    def __init__(self):
        self.until = 0
        self.state = "off"
        self.launch = False

    def detect(self, names, now):
        if GAME in names:
            self.state = "playing"
            self.until = now + 10
        elif (
            STARTERS.intersection(names) and not self.launch and self.state != "playing"
        ):
            self.state = "launching"
            self.until = now + 60
        elif now >= self.until:
            self.state = "off"
        self.launch = bool(STARTERS.intersection(names))
        return self.state


def names_for(keys, by_pid):
    return dict(
        Counter(by_pid[pid] for pid, born in keys if by_pid.get(pid) in WORKERS)
    )


class Evidence:
    def __init__(self):
        self.start = time.time()
        self.last = set()
        self.changes = 0
        self.steps = 0
        self.events = deque(maxlen=8)
        self.cpu = deque(maxlen=30)
        self.game = None
        self.game_on = False
        self.waiting = []
        self.thermal = None
        self.last_names = {}
        self.previous = "off"
        self.prev_limits = None

    def event(self, now, description):
        self.events.appendleft(dict(at=int(now), text=description))

    def record(self, now, activity, phase, state, keys, by_pid, limits):
        active = set(map(tuple, keys))
        arrivals = active - self.last
        departed = self.last - active
        self.changes += len(arrivals)
        self.steps += 1
        limited = (state["gpu"] or {}).get("thermal")
        if limited != self.thermal:
            if limited:
                self.event(now, "GPU slowing down due to heat")
            elif self.thermal and limited is False:
                self.event(now, "GPU heat limit cleared")
            self.thermal = limited
        self.cpu.append(round(state["cpu"]))
        on = phase != "off"
        if on and not self.game_on:
            self.game = dict(
                start=int(now),
                samples=0,
                changes=0,
                peak_cpu=0,
                thermal_samples=0,
                peak_gpu=None,
                min_vram=None,
                max_temp=None,
            )
        if on:
            g = self.game
            g["samples"] += 1
            g["thermal_samples"] += int(limited is True)
            g["changes"] += len(arrivals)
            g["peak_cpu"] = max(g["peak_cpu"], round(state["cpu"]))
            gpu = state["gpu"]
            if gpu:
                g["peak_gpu"] = max(g["peak_gpu"] or 0, gpu["busy"])
                g["min_vram"] = min(
                    g["min_vram"] if g["min_vram"] is not None else gpu["total"],
                    gpu["free"],
                )
                g["max_temp"] = max(g["max_temp"] or 0, gpu["temp"])
        if self.game_on and not on:
            self.game["end"] = int(now)
        if self.previous != phase:
            self.event(
                now,
                {
                    "launching": "Game launch detected",
                    "playing": "Game client detected",
                    "off": "Game profile released",
                }[phase],
            )
        self.game_on = on
        self.previous = phase
        for group, names, action in [
            (departed, self.last_names, "Released"),
            (arrivals, by_pid, "Lowered priority"),
        ]:
            if group:
                suffix = ", ".join(
                    f"{n} ×{v}" for n, v in names_for(group, names).items()
                )
                self.event(now, f"{action} · {suffix or len(group)}")
        if arrivals:
            self.waiting.append((now, state["cpu"], activity))
        for start, before, kind in list(self.waiting):
            if now - start >= 10:
                if kind == activity:
                    self.event(
                        now, f"CPU {before:.0f}% → {state['cpu']:.0f}% after 10s"
                    )
                self.waiting.remove((start, before, kind))
        flags = (
            limits["reserve"],
            limits["protect_gpu"],
            limits["protect_ram"],
            limits.get("protect_disk", False),
        )
        if flags != self.prev_limits and (any(flags) or self.prev_limits is not None):
            parts = []
            if flags[0]:
                parts.append(f"{flags[0]} queue slots reserved")
            if flags[1]:
                parts.append("GPU gate")
            if flags[2]:
                parts.append("RAM gate")
            if flags[3]:
                parts.append("Disk delay")
            self.event(now, " · ".join(parts) or "Queue restrictions released")
        self.prev_limits = flags
        self.last = active
        self.last_names = {pid: by_pid.get(pid) for pid, born in active}
        return dict(
            started=int(self.start),
            samples=self.steps,
            changes=self.changes,
            workers=names_for(active, by_pid),
            events=list(self.events),
            cpu_history=list(self.cpu),
            game=phase,
            game_report=self.game,
            load=state,
        )

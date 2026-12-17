"""Optional read-only Intel PresentMon 2.5 service client for the active game."""

import ctypes as c
import time
from collections import deque
from math import ceil
from statistics import median
from contextlib import contextmanager
import os
from pathlib import Path

import json
import sys
import psutil
from .signals import live, read
from .target import identify


class Element(c.Structure):
    _fields_ = [
        ("metric", c.c_uint32),
        ("stat", c.c_uint32),
        ("device", c.c_uint32),
        ("index", c.c_uint32),
        ("offset", c.c_uint64),
        ("size", c.c_uint64),
    ]


def check(code):
    if code:
        raise OSError(f"PresentMon status {code}")


@contextmanager
def tracking(pid):
    """Intel PresentMon API 3.3 frame query. No injection or overlay."""
    path = (
        Path(os.environ["ProgramFiles"])
        / "Intel/PresentMonSharedService/PresentMonAPI2.dll"
    )
    dll = c.CDLL(str(path))
    version = (c.c_uint16 * 64)()
    check(dll.pmGetApiVersion(c.byref(version)))
    if tuple(version[:2]) != (3, 3):
        raise OSError("Unsupported PresentMon API")
    session = c.c_void_p()
    query = c.c_void_p()
    check(dll.pmOpenSession(c.byref(session)))
    try:
        check(dll.pmStartTrackingProcess(session, pid))
        try:
            # API 3.3 swap chain address and displayed frame time in ms
            elements = (Element * 2)(Element(1, 0), Element(17, 0))
            size = c.c_uint32()
            check(
                dll.pmRegisterFrameQuery(
                    session, c.byref(query), elements, c.c_uint64(2), c.byref(size)
                )
            )
            try:
                if size.value != 16 or [(e.offset, e.size) for e in elements] != [
                    (0, 8),
                    (8, 8),
                ]:
                    raise OSError("Unexpected PresentMon layout")

                class Frame(c.Structure):
                    _fields_ = [("chain", c.c_uint64), ("ms", c.c_double)]

                blob = (Frame * 1024)()

                def sample():
                    count = c.c_uint32(len(blob))
                    check(dll.pmConsumeFrames(query, pid, blob, c.byref(count)))
                    if not 0 < count.value < len(blob):
                        return []
                    data = [
                        (f.chain, f.ms) for f in blob[: count.value] if 0 < f.ms < 60000
                    ]
                    if len({chain for chain, _ in data}) != 1:
                        return []
                    return [ms for _, ms in data]

                yield sample
            finally:
                dll.pmFreeFrameQuery(query)
        finally:
            dll.pmStopTrackingProcess(session, pid)
    finally:
        dll.pmCloseSession(session)


class FrameStats:
    """Keep session totals plus the last 30 valid samples of frame times in memory."""

    def __init__(self):
        self.ms = 0
        self.frames = 0
        self.over = 0
        self.samples = 0
        self.hitches = 0
        self.worst = 0
        self.window = deque(maxlen=30)
        self.spikes = deque(maxlen=self.window.maxlen)

    @classmethod
    def resume(cls, start, row):
        """Continue this session after a disconnected reader. Never count a gap."""
        stats = cls()
        if not isinstance(row, dict) or row.get("start") != start:
            return stats
        if any(
            type(row.get(k)) is not int or row[k] < 0
            for k in ("windows", "over", "frames", "hitches")
        ):
            return stats
        if any(
            type(row.get(k)) not in (int, float) or not 0 <= row[k] < 1e10
            for k in ("seconds", "worst")
        ):
            return stats
        stats.ms = 1000 * row["seconds"]
        stats.samples = row["windows"]
        stats.frames = row["frames"]
        stats.hitches = row["hitches"]
        stats.worst = row["worst"]
        stats.over = row["over"]
        return stats

    def add(self, ms):
        if not ms:
            return None
        duration = sum(ms)
        self.ms += duration
        self.frames += len(ms)
        self.samples += 1
        self.over += int(1000 * len(ms) > 120 * duration)
        self.hitches += sum(m > 1000 / 30 for m in ms)
        self.worst = max(self.worst, max(ms))
        self.window.append(ms)
        # A steady 30 FPS menu straddles 33.3 ms. Compare each frame with
        # its own batch so changing cadence alone doesn't flag the whole menu.
        threshold = 2 * median(ms)
        self.spikes.append(sum(m > threshold for m in ms))
        recent = sorted(m for segment in self.window for m in segment)
        return dict(
            frames=self.frames,
            seconds=round(self.ms / 1000, 1),
            fps=round(1000 * self.frames / self.ms, 1),
            windows=self.samples,
            over=self.over,
            recent=round(1000 * len(recent) / sum(recent), 1),
            recent_spikes=sum(self.spikes),
            p99=round(recent[ceil(len(recent) * 0.99) - 1], 1),
            worst=round(self.worst, 1),
            hitches=self.hitches,
        )


def watch():
    from .auto import store
    from .priority import user, wintypes

    state = live()
    pid, born, start = json.loads(sys.stdin.readline())
    if (
        state.get("game") != "playing"
        or (state.get("game_report") or {}).get("start") != start
    ):
        return
    if identify(pid) != (pid, born):
        return
    client = psutil.Process(pid)
    if client.create_time() != born:
        return
    stats = FrameStats.resume(start, read("frames.json", {}))
    focused_ticks = 0
    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    with tracking(pid) as sample:
        while True:
            time.sleep(1)
            state = live()
            if (
                not client.is_running()
                or state.get("game") != "playing"
                or state["game_report"]["start"] != start
            ):
                break
            current = wintypes.DWORD()
            user.GetWindowThreadProcessId(user.GetForegroundWindow(), c.byref(current))
            focused = current.value == pid
            ms = sample()
            # Discard the first two batches after regaining focus. Some
            # queued durations may still include the background frame cap.
            focused_ticks = focused_ticks + 1 if focused else 0
            if focused_ticks >= 3 and ms:
                data = stats.add(ms)
                store("frames.json", dict(start=start, at=time.time(), **data))


if __name__ == "__main__":
    try:
        watch()
    except (OSError, AttributeError, KeyError, ValueError, TypeError, psutil.Error):
        # No supported service or process. Regulation stays independent.
        pass

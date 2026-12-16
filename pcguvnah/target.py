"""Session-only primary task selection. Never store process identifiers on disk."""

import ctypes
from ctypes import wintypes
import mmap
import os
import struct
from time import monotonic, sleep

import psutil

from .priority import CATEGORIES, WORKERS, activity_names, session, protected
from .signals import live

# process identifier and exact psutil birth time. A second copy rejects torn reads.
SLOT = struct.Struct("<Id")
CHANNEL = "Local\\PCGuvnah-foreground-v1"
KNOWN = WORKERS.union(*CATEGORIES.values())
PROMOTABLE = KNOWN - CATEGORIES["games"] - CATEGORIES["meeting"]


def category(name):
    return next(
        (kind for kind, group in CATEGORIES.items() if name in group), "interactive"
    )


def windows():
    """Enumerate visible owners only, never their captions or window content."""
    from .priority import user

    result = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if user.IsWindowVisible(hwnd):
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            result.add(pid.value)
        return True

    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.EnumWindows(visit, 0)
    return result


def identify(pid):
    p = psutil.Process(pid)
    if (
        session(pid) != session(os.getpid())
        or p.username() != psutil.Process().username()
    ):
        raise ValueError("Select your own app or worker")
    return pid, p.create_time()


def candidates():
    owners = windows()
    rows = []
    for pid, name in activity_names().items():
        if (
            pid == os.getpid()
            or (pid not in owners and name not in WORKERS)
            or protected(pid)
        ):
            continue
        try:
            rows.append((pid not in owners, name, identify(pid)))
        except (OSError, psutil.Error, ValueError):
            pass
    return sorted(rows)


def channel():
    return mmap.mmap(-1, 2 * SLOT.size, tagname=CHANNEL)


def choose(pid, born=None):
    """Request an exact running task, or zero for follow. Reset when Auto exits."""
    if os.name != "nt" or not live().get("can_select"):
        raise RuntimeError("Enable Auto first")
    try:
        key = identify(pid) if pid else (0, 0.0)
        if pid and (
            protected(pid)
            or born is not None
            and key[1] != born
            or psutil.Process(pid).name().lower() not in WORKERS
            and pid not in windows()
        ):
            raise ValueError("Choose a running window or known background worker")
    except (psutil.Error, OSError, OverflowError) as e:
        raise ValueError("Task unavailable") from e
    with channel() as view:
        view[:] = SLOT.pack(*key) * 2


class Selector:
    def __init__(self):
        self.view = channel()
        self.view[:] = bytes(2 * SLOT.size)
        self.last = self.view[:]

    def selected(self):
        data = self.view[:]
        if data[: SLOT.size] == data[SLOT.size :]:
            self.last = data
        key = SLOT.unpack(self.last[: SLOT.size])
        if not key[0]:
            return None
        try:
            if identify(key[0]) == key:
                return key
        except (psutil.Error, ValueError, OSError, OverflowError):
            pass
        if self.view[:] == self.last:
            self.view[:] = bytes(2 * SLOT.size)
        return None

    def wait(self, started, hwnd, interval):
        """Wake early on focus or selection changes, without another process scan."""
        from .priority import user

        while (left := interval - (monotonic() - started)) > 0:
            sleep(min(0.1, left))
            if self.view[:] != self.last or user.GetForegroundWindow() != hwnd:
                return


def primary(front, kind, names, selected, phase):
    """A running client only owns the game profile when selected or in front."""
    from .activity import GAME

    pid = selected[0] if selected else front
    name = names.get(pid, "")
    if selected:
        kind = category(name)
    playing = name == GAME or (
        phase == "launching" and not selected and kind == "games"
    )
    if playing:
        kind = "games"
    return pid, kind, playing


class Rates:
    """Aggregate read/write pressure and network throughput, no endpoint tracking."""

    def __init__(self):
        self.prev = None
        self.at = 0
        self.data = {}
        self.streak = 0

    def sample(self, now):
        if now - self.at < 2:
            return self.data
        try:
            disk = psutil.disk_io_counters()
            net = psutil.net_io_counters()
            raw = (
                disk.read_bytes + disk.write_bytes,
                disk.read_count + disk.write_count,
                disk.read_time + disk.write_time,
                net.bytes_sent + net.bytes_recv,
            )
        except (OSError, AttributeError, RuntimeError):
            self.prev = None
            self.at = now
            self.data = {}
            self.streak = 0
            return self.data
        if self.prev:
            dt = max(0.1, now - self.at)
            size, ops, duration, traffic = [
                max(0, a - b) for a, b in zip(raw, self.prev)
            ]
            latency = duration / max(1, ops)
            self.streak = self.streak + 1 if ops / dt >= 20 and latency >= 25 else 0
            self.data = dict(
                disk_mib=round(size / dt / 2**20, 1),
                net_mib=round(traffic / dt / 2**20, 1),
                disk_ms=round(latency, 1),
                disk_pressure=self.streak >= 2,
            )
        self.at = now
        self.prev = raw
        return self.data

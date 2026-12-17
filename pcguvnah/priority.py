"""Windows foreground sensing and short-lived background priority changes."""

import ctypes
from ctypes import wintypes
import json
import os
import sys
from time import monotonic

import psutil
from .memory_priority import EcoHints, MemoryHints

# Only these worker types are eligible for a reduction outside gameplay.
WORKERS = frozenset(
    {
        "ffmpeg.exe",
        "handbrakecli.exe",
        "blender.exe",
        "ollama.exe",
        "llama-server.exe",
        "node.exe",
        "python.exe",
        "rustc.exe",
        "clang.exe",
        "clang-cl.exe",
        "cl.exe",
        "msbuild.exe",
        "7z.exe",
        "x264.exe",
        "x265.exe",
        "nvcc.exe",
    }
)
CATEGORIES = {
    "creative": {
        "blender.exe",
        "afterfx.exe",
        "photoshop.exe",
        "premiere pro.exe",
        "resolve.exe",
        "audacity.exe",
        "obs64.exe",
        "capcut.exe",
    },
    "development": {
        "code.exe",
        "cursor.exe",
        "devenv.exe",
        "windowsterminal.exe",
        "pycharm64.exe",
        "powershell.exe",
        "pwsh.exe",
    },
    "assistant": {"chatgpt.exe", "codex.exe", "claude.exe", "ollama.exe"},
    "browser": {"chrome.exe", "firefox.exe", "brave.exe", "msedge.exe"},
    "meeting": {"zoom.exe", "ms-teams.exe", "teams.exe", "discord.exe"},
    "games": set(),
}


# Only while the game window owns the foreground. Exclude voice,
# recording, overlays, system services, launchers and anti-cheat processes.
GAME_BACKGROUND = frozenset(
    CATEGORIES["browser"]
    | {"claude.exe", "chatgpt.exe", "codex.exe", "code.exe", "cursor.exe"}
)


class LastInput(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class Entry(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("use", wintypes.DWORD),
        ("pid", wintypes.DWORD),
        ("heap", ctypes.c_size_t),
        ("module", wintypes.DWORD),
        ("threads", wintypes.DWORD),
        ("parent", wintypes.DWORD),
        ("base", wintypes.LONG),
        ("flags", wintypes.DWORD),
        ("exe", wintypes.WCHAR * 260),
    ]


if os.name == "nt":
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.GetTickCount.restype = wintypes.DWORD
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.OpenEventW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [
        ctypes.POINTER(ctypes.c_ulonglong)
    ] * 4
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel.Process32NextW.argtypes = kernel.Process32FirstW.argtypes


def inventory(parents=None):
    """One Windows snapshot instead of opening every process for a name."""
    handle = kernel.CreateToolhelp32Snapshot(2, 0)
    if handle == wintypes.HANDLE(-1).value:
        return {}
    entry = Entry()
    entry.size = ctypes.sizeof(Entry)
    result = {}
    try:
        more = kernel.Process32FirstW(handle, ctypes.byref(entry))
        while more:
            result[entry.pid] = entry.exe.lower()
            if parents is not None:
                parents[entry.pid] = entry.parent
            more = kernel.Process32NextW(handle, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(handle)
    return result


def activity_names():
    """Use cached Windows image names. The priority helper checks fresh identities."""
    names = {}
    for proc in psutil.process_iter():
        try:
            names[proc.pid] = proc.name().lower()
        except (psutil.Error, OSError):
            continue
    return names


def mark(pid):
    """A handle kept by the launcher exempts reviewed foreground and comparison jobs."""
    if os.name == "nt":
        return kernel.CreateEventW(None, True, False, f"PCGuvnah-protected-{pid}")


def unmark(handle):
    if handle:
        kernel.CloseHandle(handle)


def protected(pid):
    handle = kernel.OpenEventW(0x100000, False, f"PCGuvnah-protected-{pid}")
    unmark(handle)
    return bool(handle)


def session(pid):
    value = wintypes.DWORD()
    if not kernel.ProcessIdToSessionId(pid, ctypes.byref(value)):
        raise OSError("Session unavailable")
    return value.value


def focus(names=None):
    """No keystrokes, titles, URLs, document paths or input events."""
    pid = wintypes.DWORD()
    handle = user.GetForegroundWindow()
    last = LastInput(ctypes.sizeof(LastInput), 0)
    if not handle or not user.GetLastInputInfo(ctypes.byref(last)):
        return 0, "unknown"
    user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    try:
        name = (names or {}).get(pid.value) or psutil.Process(pid.value).name().lower()
    except (psutil.Error, OSError):
        return 0, "unknown"
    if name in {"lockapp.exe", "logonui.exe", "screensaver.scr"}:
        return 0, "idle"
    kind = next((k for k, names in CATEGORIES.items() if name in names), "interactive")
    inactive = (kernel.GetTickCount() - last.dwTime) & 0xFFFFFFFF
    if inactive >= 120000 and kind not in {"creative", "games", "meeting"}:
        kind = "idle"
    return pid.value, kind


def worker_times(pid):
    """One limited query for identity and CPU usage, only for potential workers."""
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        raise OSError("Worker unavailable")
    try:
        start, exit_time, system, user_time = (ctypes.c_ulonglong() for _ in range(4))
        if not kernel.GetProcessTimes(
            handle,
            ctypes.byref(start),
            ctypes.byref(exit_time),
            ctypes.byref(system),
            ctypes.byref(user_time),
        ):
            raise OSError("Worker unavailable")
        return start.value, (system.value + user_time.value) / 10_000_000
    finally:
        kernel.CloseHandle(handle)


class Demand:
    def __init__(self):
        self.previous = {}
        self.parents = {}
        self.last = monotonic()
        self.own = psutil.Process()
        self.owner = self.own.username()
        self.session = session(self.own.pid)
        self.exempt = {self.own.pid, *(p.pid for p in self.own.parents())}

    def sample(self, front, names, game=False, foreground_game=False):
        now = monotonic()
        scale = 100 / max(0.01, now - self.last) / (psutil.cpu_count() or 1)
        current = {}
        parents = None
        load = []
        for pid, name in names.items():
            desktop = foreground_game and name in GAME_BACKGROUND
            if pid == front or pid in self.exempt or not (name in WORKERS or desktop):
                continue
            try:
                if session(pid) != self.session:
                    continue
                born, total = worker_times(pid)
                key = pid, born
                current[key] = total
                pct = (total - self.previous.get(key, total)) * scale
                if pct < (0.5 if desktop else 0.75 if game else 3):
                    continue
                # Only candidates need token and exemption lookups. Check again
                # against a live handle before passing an identity to the helper.
                # On Windows each Process.ppid() rebuilds the whole process
                # table. Parent IDs are fixed at creation. Cache by birth time,
                # then recheck live ancestry in the helper before any change.
                if key not in self.parents:
                    if parents is None:
                        parents = {}
                        inventory(parents)
                    if pid not in parents:
                        continue
                    self.parents[key] = parents[pid]
                parent = self.parents[key]
                p = psutil.Process(pid)
                if (
                    parent == front
                    or protected(pid)
                    or protected(parent)
                    or p.username() != self.owner
                    or p.name().lower() != name
                    or worker_times(pid)[0] != born
                ):
                    continue
                load.append((pct, (pid, p.create_time())))
            except (psutil.Error, OSError):
                continue
        self.last, self.previous = now, current
        self.parents = {k: v for k, v in self.parents.items() if k in current}
        return sorted(load, reverse=True)


class PriorityLease:
    """In-memory identity includes creation time. Restore only our own changes."""

    def __init__(self):
        self.changed = {}
        self.raised = None
        self.blocked_game = None
        self.denied = False
        self.memory = MemoryHints()
        self.eco = EcoHints()
        self.game_window = None
        self.game_pid = 0
        self.owner = psutil.Process().username()
        self.session = session(os.getpid())

    def restore(self, key):
        proc = self.changed[key]
        try:
            if proc.is_running() and proc.nice() == psutil.BELOW_NORMAL_PRIORITY_CLASS:
                proc.nice(psutil.NORMAL_PRIORITY_CLASS)
        except psutil.NoSuchProcess:
            pass
        except (psutil.Error, OSError):
            return False
        del self.changed[key]
        return True

    def release_primary(self):
        if self.raised is not None:
            p = self.raised
            try:
                if p.is_running() and p.nice() == psutil.ABOVE_NORMAL_PRIORITY_CLASS:
                    p.nice(psutil.NORMAL_PRIORITY_CLASS)
            except psutil.NoSuchProcess:
                pass
            except (OSError, psutil.Error):
                return False
            self.raised = None
        return True

    def favor(self, key, pinned):
        from .target import PROMOTABLE
        from .games import eligible

        if not key or self.blocked_game != tuple(key):
            self.blocked_game = None
            self.denied = False
        elif self.blocked_game:
            return False

        if self.raised is not None:
            old = self.raised
            try:
                if (
                    key
                    and old.pid == key[0]
                    and old.create_time() == key[1]
                    and old.is_running()
                    and old.nice() == psutil.ABOVE_NORMAL_PRIORITY_CLASS
                    and (pinned or focus()[0] == old.pid)
                ):
                    return True
            except (psutil.Error, OSError):
                pass
            if not self.release_primary():
                return False
        if not key:
            return False
        pid, born = key
        game = False
        try:
            proc = psutil.Process(pid)
            name = proc.name().lower()
            game = bool(
                self.game_window
                and self.game_pid == pid
                and not pinned
                and eligible(name)
                and user.GetForegroundWindow() == self.game_window
            )
            if (
                pid == os.getpid()
                or protected(pid)
                or proc.create_time() != born
                or (name not in PROMOTABLE and not game)
                or proc.username() != self.owner
                or session(pid) != self.session
                or proc.nice() != psutil.NORMAL_PRIORITY_CLASS
                or not proc.is_running()
                or (not pinned and focus()[0] != pid)
            ):
                return False
            proc.nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)
            self.raised = proc
            return proc.nice() == psutil.ABOVE_NORMAL_PRIORITY_CLASS
        except (psutil.Error, OSError) as exc:
            if game:
                # Respect a denied request. Do not retry until the focus changes.
                self.blocked_game = tuple(key)
                self.denied = (
                    isinstance(exc, (psutil.AccessDenied, PermissionError))
                    or getattr(exc, "winerror", None) == 5
                )
            return False

    def release_all(self):
        self.eco.sync({})
        self.memory.sync({})
        for key in list(self.changed):
            self.restore(key)
        return (
            self.release_primary()
            and not self.changed
            and not self.memory.owned
            and not self.eco.owned
        )

    def check_window(self):
        if self.game_window and user.GetForegroundWindow() != self.game_window:
            if self.release_all():
                self.game_window = None
                self.blocked_game = None
                self.denied = False

    def sync(self, targets, primary=0, foreground_game=False, low_ram=False):
        from .games import eligible

        parents = {}
        names = inventory(parents) if targets else {}
        hwnd = user.GetForegroundWindow() if foreground_game else None
        front, kind = focus(names) if targets or foreground_game else (0, "unknown")
        self.game_pid = 0
        if foreground_game:
            if (
                not hwnd
                or primary != front
                or user.GetForegroundWindow() != hwnd
                or (targets and not eligible(names.get(front)))
            ):
                self.game_window = None
                targets = []
            else:
                self.game_window = hwnd
                self.game_pid = front
        else:
            self.game_window = None
        allowed = WORKERS | GAME_BACKGROUND if foreground_game else WORKERS
        selected = {tuple(item) for item in targets[:8]}
        for key in list(self.changed):
            if key not in selected:
                self.restore(key)
        wanted = set()
        if front and (kind not in {"idle", "unknown"} or self.game_window) and targets:
            lineage = set()
            ancestor = front
            while ancestor and ancestor not in lineage:
                lineage.add(ancestor)
                ancestor = parents.get(ancestor, 0)
            if primary:
                # Protect the selected task's parents and children as well as the live window.
                ancestor = primary
                while ancestor and ancestor not in lineage:
                    lineage.add(ancestor)
                    ancestor = parents.get(ancestor, 0)
            for pid, born in targets[:8]:
                try:
                    p = psutil.Process(pid)
                    if (
                        pid == front
                        or protected(pid)
                        or protected(parents.get(pid, 0))
                        or parents.get(pid, 0) == front
                        or (primary and parents.get(pid, 0) == primary)
                        or p.create_time() != born
                        or p.name().lower() not in allowed
                        or p.username() != self.owner
                        or session(pid) != self.session
                        or p.pid == os.getpid()
                    ):
                        continue
                    if pid in lineage or pid not in parents or front not in parents:
                        continue
                    key = (pid, born)
                    if key in self.changed:
                        if p.nice() == psutil.BELOW_NORMAL_PRIORITY_CLASS:
                            wanted.add(key)
                        continue
                    if (
                        len(self.changed) >= 8
                        or p.nice() != psutil.NORMAL_PRIORITY_CLASS
                    ):
                        continue
                    if focus(names)[0] != front:
                        break
                    p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                    self.changed[key] = p
                    wanted.add(key)
                except (psutil.Error, OSError):
                    continue
        for key in list(self.changed):
            if key not in wanted:
                self.restore(key)
        hints = {}
        if (
            foreground_game
            and low_ram
            and self.game_window
            and user.GetForegroundWindow() == self.game_window
        ):
            hints = {key: self.changed[key] for key in wanted if key in self.changed}
        self.memory.sync(hints)
        # Restrict EcoQoS to busy desktop apps we actually lowered on both
        # axes. No workers, voice apps, or processes with an explicit policy.
        self.eco.sync(
            {
                key: proc
                for key, proc in hints.items()
                if names.get(key[0]) in GAME_BACKGROUND
                and key in self.memory.owned
                and self.memory.read(self.memory.owned[key][0]) == self.memory.reduced
                and user.GetForegroundWindow() == self.game_window
            }
        )
        return len(self.changed)


def serve():
    """Run separately so closed controller pipes trigger immediate restoration."""
    import msvcrt
    from time import sleep

    lease = PriorityLease()
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(sys.stdin.fileno()))
    size = wintypes.DWORD()
    deadline = monotonic() + 15
    try:
        while monotonic() < deadline:
            lease.check_window()
            if not kernel.PeekNamedPipe(
                handle, None, 0, None, ctypes.byref(size), None
            ):
                break
            if not size.value:
                sleep(0.025)
                continue
            line = sys.stdin.readline()
            if not line:
                break
            request = json.loads(line)
            if isinstance(request, list):
                lease.sync(request)
                result = list(lease.changed)
            else:
                if not request["boost"] or (
                    lease.raised and request["boost"][0] != lease.raised.pid
                ):
                    lease.release_primary()
                lease.sync(
                    request["lower"],
                    request["primary"],
                    request.get("foreground_game", False),
                    request.get("low_ram", False),
                )
                raised = lease.favor(request["boost"], request["pinned"])
                lease.check_window()
                raised = raised and lease.raised is not None
                result = dict(
                    lower=list(lease.changed),
                    raised=raised,
                    denied=lease.denied,
                    memory=lease.memory.confirmed(),
                    eco=lease.eco.confirmed(),
                )
            print(json.dumps(result), flush=True)
            deadline = monotonic() + 15
    finally:
        for _ in range(3):
            if lease.release_all():
                break
            sleep(0.25)


if __name__ == "__main__":
    serve()

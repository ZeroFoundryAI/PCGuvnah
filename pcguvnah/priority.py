"""Windows foreground sensing and short-lived background priority changes."""

import ctypes
from ctypes import wintypes
import json
import os
import sys
from time import monotonic

import psutil

# Never target browsers, editors, audio, conferencing, system or security programs.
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
    "games": {"steam.exe", "epicgameslauncher.exe", "gamebar.exe"},
}


class LastInput(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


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


def focus():
    """No keystrokes, titles, URLs, document paths or input events."""
    pid = wintypes.DWORD()
    handle = user.GetForegroundWindow()
    last = LastInput(ctypes.sizeof(LastInput), 0)
    if not handle or not user.GetLastInputInfo(ctypes.byref(last)):
        return 0, "unknown"
    user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    try:
        name = psutil.Process(pid.value).name().lower()
    except (psutil.Error, OSError):
        return 0, "unknown"
    if name in {"lockapp.exe", "logonui.exe", "screensaver.scr"}:
        return 0, "idle"
    kind = next((k for k, names in CATEGORIES.items() if name in names), "interactive")
    inactive = (kernel.GetTickCount() - last.dwTime) & 0xFFFFFFFF
    if inactive >= 120000 and kind not in {"creative", "games", "meeting"}:
        kind = "idle"
    return pid.value, kind


class Demand:
    def __init__(self):
        self.previous = {}
        self.last = monotonic()
        self.own = psutil.Process()
        self.owner = self.own.username()
        self.session = session(self.own.pid)
        self.exempt = {self.own.pid, *(p.pid for p in self.own.parents())}

    def sample(self, front):
        now = monotonic()
        scale = 100 / max(0.01, now - self.last) / (psutil.cpu_count() or 1)
        current = {}
        load = []
        for p in psutil.process_iter():
            try:
                if (
                    p.pid == front
                    or p.pid in self.exempt
                    or p.name().lower() not in WORKERS
                ):
                    continue
                with p.oneshot():
                    if (
                        p.ppid() == front
                        or protected(p.pid)
                        or protected(p.ppid())
                        or p.username() != self.owner
                        or session(p.pid) != self.session
                    ):
                        continue
                    key = (p.pid, p.create_time())
                    cpu = p.cpu_times()
                    current[key] = cpu.user + cpu.system
                    pct = (current[key] - self.previous.get(key, current[key])) * scale
                    if pct >= 3:
                        load.append((pct, key))
            except (psutil.Error, OSError):
                continue
        self.last, self.previous = now, current
        return sorted(load, reverse=True)


class PriorityLease:
    """In-memory identity includes creation time. Restore only our own changes."""

    def __init__(self):
        self.changed = {}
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

    def sync(self, targets):
        front, kind = focus()
        selected = {tuple(item) for item in targets[:8]}
        for key in list(self.changed):
            if key not in selected:
                self.restore(key)
        wanted = set()
        if front and kind not in {"idle", "unknown"}:
            for pid, born in targets[:8]:
                try:
                    p = psutil.Process(pid)
                    if (
                        pid == front
                        or protected(pid)
                        or protected(p.ppid())
                        or p.ppid() == front
                        or p.create_time() != born
                        or p.name().lower() not in WORKERS
                        or p.username() != self.owner
                        or session(pid) != self.session
                        or p.pid == os.getpid()
                    ):
                        continue
                    if any(
                        parent.pid == pid for parent in psutil.Process(front).parents()
                    ):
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
                    if focus()[0] != front:
                        break
                    p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                    self.changed[key] = p
                    wanted.add(key)
                except (psutil.Error, OSError):
                    continue
        for key in list(self.changed):
            if key not in wanted:
                self.restore(key)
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
            if not kernel.PeekNamedPipe(
                handle, None, 0, None, ctypes.byref(size), None
            ):
                break
            if not size.value:
                sleep(0.08)
                continue
            line = sys.stdin.readline()
            if not line:
                break
            print(lease.sync(json.loads(line)), flush=True)
            deadline = monotonic() + 15
    finally:
        for _ in range(3):
            for key in list(lease.changed):
                lease.restore(key)
            if not lease.changed:
                break
            sleep(0.25)


if __name__ == "__main__":
    serve()

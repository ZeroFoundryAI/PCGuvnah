"""Temporary Windows memory hints for existing, verified CPU leases only."""

import ctypes
from ctypes import wintypes
import os

import psutil

NORMAL = 5
BELOW_NORMAL = 4
PROCESS_MEMORY_PRIORITY = 0

if os.name == "nt":
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.OpenProcess.restype = wintypes.HANDLE
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    for fn in (api.GetProcessInformation, api.SetProcessInformation):
        fn.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        fn.restype = wintypes.BOOL


def read_priority(handle):
    value = wintypes.DWORD()
    if api.GetProcessInformation(
        handle, PROCESS_MEMORY_PRIORITY, ctypes.byref(value), ctypes.sizeof(value)
    ):
        return value.value
    return None


def write_priority(handle, level):
    value = wintypes.DWORD(level)
    return bool(
        api.SetProcessInformation(
            handle, PROCESS_MEMORY_PRIORITY, ctypes.byref(value), ctypes.sizeof(value)
        )
    )


class MemoryHints:
    """Keep the original handle for restoration, even if the PID is recycled."""

    def __init__(self):
        self.owned = {}
        self.skipped = set()

    def sync(self, active):
        self.skipped.intersection_update(active)
        for key, (handle, proc) in list(self.owned.items()):
            if key in active:
                continue
            try:
                if proc.is_running():
                    actual = read_priority(handle)
                    if actual is None:
                        continue
                    if actual == BELOW_NORMAL and not write_priority(handle, NORMAL):
                        continue
            except psutil.NoSuchProcess:
                pass
            except (OSError, psutil.Error):
                continue
            api.CloseHandle(handle)
            del self.owned[key]
        for key, proc in active.items():
            if key in self.skipped or key in self.owned or len(self.owned) >= 8:
                continue
            self.skipped.add(key)
            # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SET_INFORMATION
            handle = api.OpenProcess(0x1200, False, proc.pid)
            if not handle:
                continue
            try:
                if not proc.is_running() or proc.create_time() != key[1]:
                    continue
                if read_priority(handle) != NORMAL:
                    continue
                if write_priority(handle, BELOW_NORMAL):
                    self.owned[key] = (handle, proc)
                    self.skipped.discard(key)
            except (OSError, psutil.Error):
                pass
            finally:
                if key not in self.owned:
                    api.CloseHandle(handle)

    def confirmed(self):
        return sum(read_priority(h) == BELOW_NORMAL for h, _ in self.owned.values())

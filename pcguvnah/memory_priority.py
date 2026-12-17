"""Temporary Windows memory and energy hints for verified CPU leases only."""

import ctypes
from ctypes import wintypes
import os

import psutil

NORMAL = 5
BELOW_NORMAL = 4
PROCESS_MEMORY_PRIORITY = 0
PROCESS_POWER_THROTTLING = 4


class PowerState(ctypes.Structure):
    _fields_ = [
        ("version", wintypes.DWORD),
        ("control", wintypes.DWORD),
        ("state", wintypes.DWORD),
    ]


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


class _Hints:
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
                    actual = self.read(handle)
                    if actual is None:
                        continue
                    if actual == self.reduced and not self.write(handle, self.default):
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
                if self.read(handle) != self.default:
                    continue
                if self.write(handle, self.reduced):
                    self.owned[key] = (handle, proc)
                    self.skipped.discard(key)
            except (OSError, psutil.Error):
                pass
            finally:
                if key not in self.owned:
                    api.CloseHandle(handle)

    def confirmed(self):
        return sum(self.read(h) == self.reduced for h, _ in self.owned.values())


class MemoryHints(_Hints):
    default = NORMAL
    reduced = BELOW_NORMAL

    @staticmethod
    def read(handle):
        return read_priority(handle)

    @staticmethod
    def write(handle, level):
        return write_priority(handle, level)


class EcoHints(_Hints):
    # Respect any existing explicit power policy, including timer overrides.
    default = (0, 0)
    reduced = (1, 1)  # PROCESS_POWER_THROTTLING_EXECUTION_SPEED

    @staticmethod
    def read(handle):
        value = PowerState(1, 0, 0)
        if api.GetProcessInformation(
            handle, PROCESS_POWER_THROTTLING, ctypes.byref(value), ctypes.sizeof(value)
        ):
            return value.control, value.state
        return None

    @staticmethod
    def write(handle, masks):
        value = PowerState(1, *masks)
        return bool(
            api.SetProcessInformation(
                handle,
                PROCESS_POWER_THROTTLING,
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
        )

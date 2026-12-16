"""Read the installed NVIDIA driver directly. No background polling thread."""

import atexit
import ctypes as ct
import os
from pathlib import Path
from threading import Lock
import time


class Memory(ct.Structure):
    _fields_ = [(key, ct.c_ulonglong) for key in ("total", "free", "used")]


class Use(ct.Structure):
    _fields_ = [("gpu", ct.c_uint), ("memory", ct.c_uint)]


def checked(status):
    if status != 0:
        raise OSError("NVML query unavailable")


class Sensor:
    def __init__(self):
        self.dll = ct.WinDLL(
            str(Path(os.environ["SystemRoot"]) / "System32" / "nvml.dll")
        )
        self.device = ct.c_void_p()
        checked(self.dll.nvmlInit_v2())
        try:
            checked(self.dll.nvmlDeviceGetHandleByIndex_v2(0, ct.byref(self.device)))
        except Exception:
            self.dll.nvmlShutdown()
            raise

    def read(self):
        memory = Memory()
        use = Use()
        temp = ct.c_uint()
        checked(self.dll.nvmlDeviceGetMemoryInfo(self.device, ct.byref(memory)))
        checked(self.dll.nvmlDeviceGetUtilizationRates(self.device, ct.byref(use)))
        checked(self.dll.nvmlDeviceGetTemperature(self.device, 0, ct.byref(temp)))
        if not (
            0 <= memory.free <= memory.total
            and memory.total
            and use.gpu <= 100
            and 0 < temp.value < 150
        ):
            raise ValueError("Invalid GPU sample")
        sample = dict(
            busy=use.gpu,
            free=memory.free // 2**20,
            total=memory.total // 2**20,
            temp=temp.value,
        )
        reasons = ct.c_ulonglong()
        query = getattr(self.dll, "nvmlDeviceGetCurrentClocksThrottleReasons", None)
        if query and not query(self.device, ct.byref(reasons)):
            # NVML software and hardware thermal slowdown. Unknown is not false.
            sample["thermal"] = bool(reasons.value & 0x60)
        return sample


_lock = Lock()
_sensor = None
_retry = 0


def close():
    global _sensor
    if _sensor is not None:
        _sensor.dll.nvmlShutdown()
        _sensor = None


atexit.register(close)


def gpu():
    global _sensor, _retry
    if os.name != "nt" or time.monotonic() < _retry:
        return None
    with _lock:
        try:
            if _sensor is None:
                _sensor = Sensor()
            return _sensor.read()
        except (AttributeError, OSError, KeyError, ValueError):
            close()
            _retry = time.monotonic() + 60
            return None

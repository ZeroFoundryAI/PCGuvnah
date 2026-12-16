"""Deterministic admission rules shared by the local queue and the agent interface."""

from dataclasses import dataclass
import os
import psutil


def capacity():
    available = psutil.cpu_count(logical=False) or os.cpu_count() or 1
    try:
        return min(available, len(psutil.Process().cpu_affinity())) or 1
    except (AttributeError, psutil.Error):
        return available


@dataclass(frozen=True)
class Need:
    threads: int = 1
    ram: int = 256
    vram: int = 0
    foreground: bool = False
    exclusive_gpu: bool = False

    def __post_init__(self):
        for v, low, high in (
            (self.threads, 1, 1024),
            (self.ram, 1, 2**30),
            (self.vram, 0, 2**30),
        ):
            if type(v) is not int or not low <= v <= high:
                raise ValueError("Invalid CPU or memory request")
        if type(self.foreground) is not bool:
            raise ValueError("Invalid priority")
        if type(self.exclusive_gpu) is not bool or (
            self.exclusive_gpu and not self.vram
        ):
            raise ValueError("Exclusive GPU jobs need a VRAM estimate")


class Policy:
    """RAM/VRAM values in MiB. Carry thermal state between observations."""

    def __init__(self, slots=None, mode="interactive"):
        if mode not in {"interactive", "batch"}:
            raise ValueError("Unknown mode")
        self.slots = slots or capacity()
        self.reserve = 2048 if mode == "interactive" else 1024
        self.busy = 90 if mode == "interactive" else 97
        self.hot = False

    def observe(self, state):
        gpu = state["gpu"]
        if gpu:
            self.hot = gpu["temp"] >= (76 if self.hot else 82)

    def hold(self, state, need, active=()):
        if sum(x.threads for x in active) + need.threads > self.slots:
            return "CPU slots reserved"
        if state["cpu"] >= self.busy:
            return "CPU busy"
        if state["free"] < self.reserve + need.ram + sum(x.ram for x in active):
            return "RAM reserve"
        if need.vram:
            if any(x.vram and (need.exclusive_gpu or x.exclusive_gpu) for x in active):
                return "Exclusive GPU job"
            gpu = state["gpu"]
            if not gpu:
                return "GPU sensor offline"
            if self.hot or gpu["temp"] >= 82:
                return "GPU cooling"
            if gpu["busy"] >= self.busy:
                return "GPU busy"
            if gpu["free"] < 512 + need.vram + sum(x.vram for x in active):
                return "VRAM reserve"
        return ""

"""All collection is on this host. Process names stay in dashboard memory."""

import os
import subprocess
from pathlib import Path
from time import monotonic

import psutil
from .sensors import gpu


def nvidia():
    direct = gpu()
    if direct is not None:
        return direct
    root = os.environ.get("SystemRoot")
    if not root:
        return None
    path = Path(root) / "System32/nvidia-smi.exe"
    try:
        line = subprocess.check_output(
            [
                str(path),
                "--query-gpu=utilization.gpu,memory.free,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            timeout=3,
            text=True,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).splitlines()[0]
        busy, free, total, temp = map(int, line.split(","))
        if not (0 <= free <= total and total and 0 <= busy <= 100 and 0 < temp < 150):
            return None
        return dict(busy=busy, free=free, total=total, temp=temp)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def snapshot(with_gpu=True, interval=None):
    cpu = psutil.cpu_percent(interval=interval)
    mem = psutil.virtual_memory()
    return dict(
        cpu=cpu,
        free=mem.available // 2**20,
        total=mem.total // 2**20,
        gpu=nvidia() if with_gpu else None,
    )


def volumes():
    result = {}
    for p in psutil.disk_partitions():
        if "fixed" in p.opts:
            try:
                usage = psutil.disk_usage(p.mountpoint)
                result[p.device] = (int(usage.free / 2**30), int(usage.total / 2**30))
            except OSError:
                continue
    return result


class Monitor:
    """Sample per-process CPU deltas on a single thread, without reading arguments."""

    def __init__(self):
        self.last = {}
        self.io = None
        self.when = monotonic()

    def read(self):
        s = snapshot(interval=0.2)
        now = monotonic()
        dt = max(0.001, now - self.when)
        current, rows = {}, []
        for proc in psutil.process_iter():
            try:
                with proc.oneshot():
                    if proc.pid == 0:
                        continue
                    key = proc.pid, proc.create_time()
                    times = proc.cpu_times()
                    current[key] = seconds = times.user + times.system
                    pct = (
                        100
                        * (seconds - self.last.get(key, seconds))
                        / dt
                        / (psutil.cpu_count() or 1)
                    )
                    rows.append(
                        (
                            round(max(0, pct), 1),
                            proc.memory_info().rss // 2**20,
                            proc.name(),
                        )
                    )
            except (psutil.Error, OSError):
                continue
        io = psutil.disk_io_counters()
        rate = None
        if self.io and io:
            rate = tuple(
                round(max(0, getattr(io, k) - getattr(self.io, k)) / dt / 2**20, 1)
                for k in ("read_bytes", "write_bytes")
            )
        self.io, self.when, self.last = io, now, current
        s.update(processes=sorted(rows, reverse=True), volumes=volumes(), rate=rate)
        return s

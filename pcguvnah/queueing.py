"""Dispatch trusted, explicitly submitted work. No machine-wide mutations."""

import hashlib
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

from .policy import Need, Policy
from .telemetry import snapshot
from .signals import extra_hold, live
from .priority import mark, unmark


@dataclass(frozen=True)
class Job:
    argv: tuple[str, ...]
    need: Need
    category: str = "other"

    def __post_init__(self):
        if self.category not in ("inference", "render", "index", "compile", "other"):
            raise ValueError("Invalid category")
        if not self.argv or not all(
            type(a) is str and "\0" not in a for a in self.argv
        ):
            raise ValueError("Expected a nonempty list of arguments")
        if not self.argv[0] or Path(self.argv[0]).suffix.lower() in {".bat", ".cmd"}:
            raise ValueError("Use a direct executable")


def launch(job, governed, capture):
    env = os.environ.copy()
    flags = 0
    if governed:
        for name in (
            "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS",
            "OMP_NUM_THREADS",
            "BLIS_NUM_THREADS",
        ):
            env[name] = str(job.need.threads)
        if not job.need.foreground:
            flags = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    if capture:
        flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
    elif governed:
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    output = None
    if capture:
        output = subprocess.DEVNULL if job.category == "render" else subprocess.PIPE
    return subprocess.Popen(
        job.argv,
        env=env,
        shell=False,
        creationflags=flags,
        stdin=subprocess.DEVNULL,
        stdout=output,
    )


def memory_mib(process):
    if process is None:
        return 0, 0
    try:
        m = process.memory_info()
        return getattr(m, "private", m.rss) / 2**20, m.rss / 2**20
    except (psutil.Error, OSError):
        return 0, 0


def worker_memory(proc, job):
    private, rss = memory_mib(proc)
    # Windows virtual environments can put a small launcher above the worker.
    if (
        proc
        and os.name == "nt"
        and sys.prefix != sys.base_prefix
        and job.argv[0] == sys.executable
    ):
        try:
            for child in proc.children():
                p, r = memory_mib(child)
                private += p
                rss += r
        except (psutil.Error, OSError):
            pass
    return private, rss


def run(
    jobs,
    *,
    policy=None,
    benchmark=False,
    unmanaged=False,
    event=lambda *args: None,
    cancelled=lambda: False,
    timeout=45,
):
    """Child processes remain independent. A stop drains active jobs and drops queued ones."""
    if unmanaged and not benchmark:
        raise ValueError("Unmanaged launch is reserved for the comparison workload")
    policy = policy or Policy()
    pending = list(enumerate(jobs))
    if not unmanaged:
        pending.sort(key=lambda pair: not pair[1].need.foreground)
        if any(j.need.threads > policy.slots for j in jobs):
            raise ValueError("Requested threads exceed the CPU budget")
    active, completed, outputs, peaks = {}, {}, {}, {}
    markers = {}
    peak = working_set = 0
    start = last_progress = time.perf_counter()
    next_sample = start
    state = None
    stopped = ""
    previous = ""
    while pending or active:
        try:
            total = resident = 0
            for i, (job, child, proc) in list(active.items()):
                mem, rss = worker_memory(proc, job)
                total += mem
                resident += rss
                peaks[i] = max(peaks.get(i, 0), mem)
                if child.poll() is None:
                    continue
                completed[i] = time.perf_counter() - start
                del active[i]
                unmark(markers.pop(i, None))
                if benchmark and child.stdout is not None:
                    with child.stdout:
                        outputs[i] = child.stdout.read().strip()
                    if len(outputs[i]) != 64:
                        stopped = "No result"
                if child.returncode:
                    stopped = f"Child exit {child.returncode}"
                event("exit", i, child.returncode)
                last_progress = time.perf_counter()
                next_sample = last_progress
            peak = max(peak, total)
            working_set = max(working_set, resident)
            now = time.perf_counter()
            if cancelled():
                stopped = "Stopped"
            if pending and not active and now - last_progress > timeout:
                stopped = "Admission timed out"
            if stopped:
                pending.clear()
            if pending and now >= next_sample:
                state = snapshot(any(j.need.vram for _, j in pending))
                policy.observe(state)
                signal = {} if benchmark else live()
                next_sample = time.perf_counter() + 0.5
                for i, job in pending.copy():
                    reason = (
                        ""
                        if unmanaged
                        else policy.hold(
                            state, job.need, [j.need for j, _, _ in active.values()]
                        )
                    )
                    if signal:
                        regulation = extra_hold(
                            policy.slots,
                            job.need,
                            [j.need for j, _, _ in active.values()],
                            signal,
                        )
                        if regulation and (
                            signal.get("pinned")
                            or signal.get(
                                "game_focus",
                                signal.get("game") in ("launching", "playing"),
                            )
                        ):
                            # A game can last longer than the usual admission timeout.
                            last_progress = now
                        reason = reason or regulation
                    if reason:
                        if reason != previous:
                            event("hold", i, reason)
                            previous = reason
                        continue
                    if cancelled():
                        stopped = "Stopped"
                        break
                    child = launch(job, not unmanaged, benchmark)
                    if benchmark or job.need.foreground:
                        markers[i] = mark(child.pid)
                    pending.remove((i, job))
                    try:
                        proc = psutil.Process(child.pid)
                    except psutil.NoSuchProcess:
                        proc = None
                    active[i] = (job, child, proc)
                    event("start", i, "")
                    previous = ""
                    last_progress = time.perf_counter()
            if active or pending:
                time.sleep(0.04 if benchmark else 0.12)
        except KeyboardInterrupt:
            stopped = "Interrupted"
            pending.clear()
        except OSError:
            stopped = "Launch or measurement failed"
            pending.clear()
    elapsed = time.perf_counter() - start
    if stopped:
        raise RuntimeError(stopped)
    return dict(
        seconds=elapsed,
        first=completed.get(0, 0),
        peak=peak,
        rss=working_set,
        peaks=peaks,
        digest=hashlib.sha256(
            b"".join(outputs[i] for i in sorted(outputs))
        ).hexdigest(),
    )

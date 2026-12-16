"""Trusted CLI plan handling. Store numeric feedback and action codes only."""

import json
import math
import os
import sys
import time
from dataclasses import replace
from pathlib import Path

from .policy import Need, Policy
from .queueing import Job, run
from .telemetry import snapshot
from .signals import extra_hold, live


def local_dir():
    return (
        Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "state"))
        / "PCGuvnah"
    )


def history(root):
    path = root / "history.json"
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Invalid history")
    return {
        key: series[-8:]
        for key, series in value.items()
        if key in {"index", "render", "inference", "compile"}
        and isinstance(series, list)
        and all(type(n) is int and 0 < n <= 2**30 for n in series)
    }


def forecast(job, records):
    # Never silently lower a user's RAM estimate. Only use completed runs.
    samples = records.get(job.category, [])
    if len(samples) < 3:
        return job
    estimate = math.ceil(max(samples) * 1.2)
    return replace(job, need=replace(job.need, ram=max(estimate, job.need.ram)))


def load(path, records):
    spec = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(spec, list) or not 1 <= len(spec) <= 128:
        raise ValueError("Expected 1–128 jobs")
    jobs = []
    for item in spec:
        if not isinstance(item, dict) or set(item) - {
            "argv",
            "category",
            "threads",
            "ram",
            "vram",
            "foreground",
            "exclusive_gpu",
        }:
            raise ValueError("Invalid fields")
        args = item.pop("argv", None)
        if not isinstance(args, list) or not args:
            raise ValueError("Expected argv array")
        if args[0] == "@python":
            args[0] = sys.executable
        category = item.pop("category", "other")
        jobs.append(forecast(Job(tuple(args), Need(**item), category), records))
    return jobs


def execute(path, apply=False, mode="interactive", learn=False, root=None):
    root = root or local_dir()
    records = history(root) if learn else {}
    jobs = load(path, records)
    policy = Policy(mode=mode)
    snapshot(False)
    time.sleep(0.2)
    now = snapshot(any(j.need.vram for j in jobs))
    policy.observe(now)
    for i, j in enumerate(jobs):
        print(
            i,
            j.category,
            j.need,
            policy.hold(now, j.need)
            or extra_hold(policy.slots, j.need, [], live())
            or "fits individually",
        )
    if not apply:
        print("Preview only. Review every argument before using --apply.")
        return
    return run_reviewed(jobs, mode, root, records if learn else None)


def run_reviewed(jobs, mode, root, records=None, notify=print, cancelled=lambda: False):
    policy = Policy(mode=mode)
    snapshot(False, interval=0.2)
    root.mkdir(parents=True, exist_ok=True)
    logfile = root / "actions.jsonl"
    if logfile.exists() and logfile.stat().st_size > 2**20:
        logfile.replace(root / "previous.jsonl")
    with logfile.open("a", encoding="utf-8") as log:

        def record(code, index, detail):
            line = json.dumps([code, index, detail])
            notify(line)
            log.write(line + "\n")
            log.flush()

        record("begin", len(jobs), mode)
        try:
            result = run(jobs, policy=policy, event=record, cancelled=cancelled)
        except Exception:
            record("stopped", 0, "no more launches")
            raise
        record("done", len(jobs), round(result["seconds"], 3))
    if records is not None:
        for i, j in enumerate(jobs):
            value = math.ceil(result["peaks"].get(i, 0))
            if j.category != "other" and value > 0:
                records[j.category] = (records.get(j.category, []) + [value])[-8:]
        temp = root / f"history-{os.getpid()}.tmp"
        temp.write_text(json.dumps(records), encoding="utf-8")
        temp.replace(root / "history.json")
    return result

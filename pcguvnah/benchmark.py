"""Paired Windows benchmark. Report foreground, whole batch and memory together."""

import json
import statistics
import sys
from pathlib import Path

from .queueing import Job, Need, Policy, run
from .telemetry import snapshot


def compare(pairs=8, report=print, cancelled=lambda: False):
    if type(pairs) is not int or not 1 <= pairs <= 20:
        raise ValueError("Use 1 to 20 pairs")
    policy = Policy()
    threads = max(1, min(2, policy.slots))
    script = str(Path(__file__).with_name("search.py"))
    jobs = [
        Job((sys.executable, script, str(i)), Need(threads, 256, 0, i == 0), "index")
        for i in range(6)
    ]
    rows = []
    expected = None
    report(f"6 jobs • {policy.slots} CPU slots • {threads} threads per scheduled job")
    # Warm up both variants once before timed pairs.
    for i in range(pairs + 1):
        pair = {}
        for key in ("default", "managed") if i % 2 else ("managed", "default"):
            if cancelled():
                raise RuntimeError("Stopped")
            if snapshot(False)["free"] < 3584:
                raise RuntimeError("Need at least 3.5 GiB available for the comparison")
            result = run(
                jobs,
                policy=policy,
                benchmark=True,
                unmanaged=key == "default",
                cancelled=cancelled,
            )
            if expected is None:
                expected = result["digest"]
            if result["digest"] != expected:
                raise RuntimeError("Result mismatch. Do not use this run.")
            pair[key] = {
                k: round(result[k], 4) for k in ("seconds", "first", "peak", "rss")
            }
            report(
                f"{i or 'warmup'}  {key:8}  {result['seconds']:.2f}s batch   {result['first']:.2f}s foreground   {result['peak']:.0f} MiB"
            )
        if i:
            rows.append(pair)
    summary = {}
    for k in ("seconds", "first", "peak", "rss"):
        before, after = [
            statistics.median(r[v][k] for r in rows) for v in ("default", "managed")
        ]
        if not before or not after:
            raise RuntimeError("Incomplete measurements")
        summary[k] = [
            before,
            after,
            round(100 * (after / before - 1), 1),
            sum(r["managed"][k] < r["default"][k] for r in rows),
        ]
        report(f"{k}   {before:.2f} → {after:.2f}   ({summary[k][2]:+.1f}%)")
    return dict(
        slots=policy.slots,
        threads=threads,
        verified=True,
        result_sha256=expected,
        pairs=rows,
        summary=summary,
    )


if __name__ == "__main__":
    print(
        json.dumps(compare(report=lambda msg: print(msg, file=sys.stderr, flush=True)))
    )

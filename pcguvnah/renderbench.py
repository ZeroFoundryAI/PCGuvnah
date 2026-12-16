"""Optional paired experiment with two factory-scene Cycles renders."""

import json
from pathlib import Path
import statistics
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import sleep
import numpy as np
from PIL import Image

from .policy import Need, Policy
from .queueing import Job, run
from .telemetry import snapshot, nvidia


def track(stop, readings):
    while not stop.is_set():
        gpu = nvidia()
        if gpu:
            readings.append(gpu)
        stop.wait(0.2)


def trial(exe, managed, policy):
    state = snapshot()
    gpu = state["gpu"]
    if (
        not gpu
        or gpu["free"] < 3072
        or state["free"] < 4096
        or gpu["temp"] >= 80
        or gpu["busy"] >= 80
    ):
        raise RuntimeError(
            "Need idle CUDA GPU, 3 GiB free VRAM and 4 GiB available RAM"
        )
    with TemporaryDirectory() as space:
        targets = [Path(space) / f"job{i}.png" for i in range(2)]
        script = Path(__file__).with_name("cycles_scene.py")
        jobs = [
            Job(
                (
                    str(exe),
                    "-b",
                    "--factory-startup",
                    "--disable-autoexec",
                    "--python-exit-code",
                    "1",
                    "--python",
                    str(script),
                    "--",
                    str(path),
                    str(i),
                ),
                Need(1, 1024, 1280, i == 0, True),
                "render",
            )
            for i, path in enumerate(targets)
        ]
        stop, readings = Event(), []
        monitor = Thread(target=track, args=(stop, readings), daemon=True)
        monitor.start()
        try:
            result = run(jobs, policy=policy, benchmark=True, unmanaged=not managed)
        finally:
            stop.set()
            monitor.join()
        if not readings or max(g["busy"] for g in readings) < 15:
            raise RuntimeError(
                f"GPU activity unconfirmed: {[g['busy'] for g in readings]}"
            )
        scores = {k: round(result[k], 4) for k in ("seconds", "first", "rss")}
        scores["vram"] = gpu["free"] - min(g["free"] for g in readings)
        if scores["vram"] <= 0:
            raise RuntimeError("Inconclusive GPU memory reading")
        images = []
        for target in targets:
            with Image.open(target) as im:
                values = np.array(im, dtype=np.int16)
                if values.shape != (512, 768, 4) or np.ptp(values[:, :, 0]) == 0:
                    raise ValueError("Missing render data")
                images.append(values)
        return scores, images


def check_pixels(images, expected):
    delta = np.abs(np.array(images) - np.array(expected))
    changed = int(np.count_nonzero(delta))
    maximum = int(delta.max())
    if maximum > 1 or changed > delta.size * 0.0001 or np.array_equal(*images):
        raise RuntimeError(
            f"Pixel verification failed: {changed} channels, max delta {maximum}"
        )
    return changed, maximum


def compare(exe, pairs=4):
    if not exe.is_file() or exe.name.lower() != "blender.exe":
        raise ValueError("Provide the full path to a trusted blender.exe")
    if not 1 <= pairs <= 10:
        raise ValueError("Use 1 to 10 pairs")
    policy = Policy()
    rows = []
    expected = None
    changes = []
    for i in range(pairs + 1):
        pair = {}
        for key in ("default", "managed") if i % 2 else ("managed", "default"):
            sleep(2)
            scores, images = trial(exe, key == "managed", policy)
            if expected is None:
                expected = images
            changes.append(check_pixels(images, expected))
            print(i, key, scores, file=sys.stderr, flush=True)
            pair[key] = scores
        if i:
            rows.append(pair)
    summary = {}
    for metric in ("seconds", "first", "rss", "vram"):
        a, b = [
            statistics.median(p[k][metric] for p in rows)
            for k in ("default", "managed")
        ]
        summary[metric] = [
            a,
            b,
            round(100 * (b / a - 1), 1),
            sum(p["managed"][metric] < p["default"][metric] for p in rows),
        ]
    return dict(verified=True, pixel_checks=changes, pairs=rows, summary=summary)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("blender", type=Path)
    parser.add_argument("--pairs", type=int, default=4)
    args = parser.parse_args()
    print(json.dumps(compare(args.blender, args.pairs)))

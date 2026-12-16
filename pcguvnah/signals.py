"""Read-only bridge from a live regulator to independent queues."""

import json
import os
from pathlib import Path
import time


def home():
    return (
        Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "state"))
        / "PCGuvnah"
    )


def read(name, default=None):
    try:
        return json.loads((home() / name).read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return default


def live():
    s = read("live.json", {})
    if not isinstance(s, dict) or type(s.get("time")) not in (int, float):
        return {}
    if not 0 <= time.time() - s["time"] < 15:
        return {}
    return s if s.get("running") is True else {}


def extra_hold(slots, need, active, signal):
    if need.foreground or not signal:
        return ""
    if need.vram and signal.get("protect_gpu"):
        return "Foreground GPU pressure"
    if signal.get("protect_ram"):
        return "Foreground RAM pressure"
    if signal.get("protect_disk"):
        return "Foreground disk pressure"
    n = signal.get("reserve", 0)
    if (
        type(n) is int
        and 0 < n <= slots
        and sum(j.threads for j in active) + need.threads > max(1, slots - n)
    ):
        return "Foreground CPU reserve"
    return ""

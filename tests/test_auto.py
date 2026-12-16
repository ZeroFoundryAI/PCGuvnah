import json
import os
import unittest
from unittest.mock import patch
import time
from pcguvnah.auto import Regulator, Advisor, budget, profile
from pcguvnah.signals import extra_hold, live
from pcguvnah.policy import Need, Policy
from pcguvnah.agent import Reservations
from pcguvnah.priority import mark, unmark, protected


def snapshot(cpu=80):
    return {"cpu": cpu, "free": 5000, "gpu": {"busy": 20, "temp": 62, "free": 2800}}


class Regulation(unittest.TestCase):
    def setUp(self):
        self.controller = Regulator(6)
        self.load = [(7, (i, 1.0)) for i in range(9)]

    def step(self, cpu=80, kind="development", mode="balanced"):
        return self.controller.step(kind, snapshot(cpu), self.load, mode)

    def test_wait_for_sustained_pressure_and_clear(self):
        self.assertFalse(self.step()[1])
        limits, targets = self.step()
        self.assertEqual(limits["reserve"], 1)
        self.assertEqual(len(targets), 8)
        self.load.reverse()
        self.assertEqual(set(targets), set(self.step()[1]))
        for _ in range(2):
            self.assertTrue(self.step(20)[0]["protect_cpu"])
        self.assertFalse(self.step(20)[0]["protect_cpu"])

    def test_focus_profile_and_idle(self):
        self.step(55)
        self.assertFalse(self.step(55)[1])
        self.step(55, mode="focus")
        self.assertEqual(self.step(55, mode="focus")[0]["reserve"], 3)
        self.assertFalse(self.step(kind="idle")[1])
        self.assertFalse(self.step(kind="unknown")[1])

    def test_foreground_activity_matters(self):
        self.step(55, "meeting")
        self.assertEqual(self.step(55, "meeting")[0]["reserve"], 3)

    def test_pressure_recovery(self):
        for ram, temp, hold in [(1800, 82, True), (2200, 78, True), (3000, 75, False)]:
            state = snapshot()
            state["free"] = ram
            state["gpu"]["temp"] = temp
            limits, _ = self.controller.step("browser", state, [], "balanced")
            self.assertEqual(limits["protect_ram"], hold)
            self.assertEqual(limits["protect_gpu"], hold)

    def test_queues_respect_live_signals(self):
        signal = {"reserve": 3, "protect_gpu": True}
        self.assertIn("GPU", extra_hold(6, Need(vram=1), [], signal))
        self.assertIn("CPU", extra_hold(6, Need(2), [Need(2)], signal))
        self.assertFalse(extra_hold(6, Need(2, foreground=True), [Need(2)], signal))
        self.assertFalse(extra_hold(6, Need(2), [Need(1)], signal))
        book = Reservations(Policy(6), lambda gpu: snapshot(10), signal=lambda: signal)
        self.assertFalse(book.request(4, 256, 0, 1)["granted"])

    @patch("pcguvnah.signals.read")
    def test_stale_controller_cannot_hold_jobs(self, read):
        read.return_value = {"time": time.time() - 16, "running": True, "reserve": 6}
        self.assertFalse(live())

    @unittest.skipUnless(os.name == "nt", "Windows handles")
    def test_marked_foreground_exempt(self):
        handle = mark(os.getpid())
        try:
            self.assertTrue(protected(os.getpid()))
        finally:
            unmark(handle)
        self.assertFalse(protected(os.getpid()))


class ProfileTests(unittest.TestCase):
    def test_daily_cap_and_spacing(self):
        self.assertFalse(budget([100], 999)[1])
        self.assertTrue(budget([100], 1000)[1])
        self.assertFalse(budget([1, 2, 3, 4, 5, 6], 10000)[1])
        self.assertTrue(budget([1, 2, 3, 4, 5, 6], 90000)[1])

    @patch("pcguvnah.auto.codex", return_value="focus")
    def test_only_coarse_inputs(self, model):
        sample = snapshot()
        sample.update(processes=["private-marker"], volumes={"private-marker": 3})
        sample["gpu"]["serial"] = "private-marker"
        self.assertEqual(profile("browser", sample, 2), "focus")
        self.assertNotIn("private-marker", json.dumps(model.call_args.args))
        with self.assertRaises(ValueError):
            profile("private-marker", sample, 2)

    @patch("pcguvnah.auto.read", return_value=[])
    @patch("pcguvnah.auto.store")
    @patch("pcguvnah.auto.profile", return_value="focus")
    def test_automatic_and_rate_limited(self, model, store, read):
        advisor = Advisor()
        for _ in range(4):
            advisor.step(True, "browser", snapshot(), 2, True)
        result = advisor.results.get(timeout=2)
        advisor.results.put(result)
        self.assertEqual(advisor.step(True, "browser", snapshot(), 2, True), "focus")
        for _ in range(6):
            advisor.step(True, "development", snapshot(), 2, True)
        self.assertEqual(advisor.status, "cooldown")
        model.assert_called_once()
        store.assert_called_once()

    @patch("pcguvnah.auto.read", return_value=[])
    def test_drop_late_advice(self, _):
        a = Advisor()
        a.step(True, "browser", snapshot(), 2, True)
        a.results.put((a.generation, "focus"))
        self.assertEqual(a.step(False, "browser", snapshot(), 2, True), "balanced")
        self.assertEqual(a.status, "local")

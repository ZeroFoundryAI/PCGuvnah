import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import json

from pcguvnah.agent import Reservations
from pcguvnah.plans import execute, forecast, history, load
from pcguvnah.policy import Need, Policy
from pcguvnah.queueing import Job, run
from pcguvnah.folders import audit


def state():
    return dict(cpu=15, free=4096, gpu=dict(free=2048, temp=65, busy=25))


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.s = state()
        self.p = Policy(4)

    def test_boundaries(self):
        self.assertFalse(self.p.hold(self.s, Need(4, 2048, 1536)))
        self.assertIn("RAM reserve", self.p.hold(self.s, Need(4, 2049)))
        self.assertIn("VRAM", self.p.hold(self.s, Need(vram=1537)))
        self.s["gpu"]["busy"] = 90
        self.assertIn("GPU busy", self.p.hold(self.s, Need(vram=1)))
        self.s["cpu"] = 90
        self.assertIn("CPU busy", self.p.hold(self.s, Need()))
        self.assertFalse(Policy(4, "batch").hold(self.s, Need()))

    def test_thermal_latch(self):
        for temp, hold in [(82, True), (78, True), (75, False), (81, False)]:
            self.s["gpu"]["temp"] = temp
            self.p.observe(self.s)
            self.assertEqual(bool(self.p.hold(self.s, Need(vram=128))), hold)

    def test_sensor_offline(self):
        self.s["gpu"] = None
        self.assertTrue(self.p.hold(self.s, Need(vram=1)))
        self.assertFalse(self.p.hold(self.s, Need()))

    def test_exclusive_allows_cpu(self):
        render = Need(vram=128, exclusive_gpu=True)
        self.assertTrue(self.p.hold(self.s, render, [Need(vram=128)]))
        self.assertTrue(self.p.hold(self.s, Need(vram=128), [render]))
        self.assertFalse(self.p.hold(self.s, Need(), [render]))

    def test_reservations_add_up(self):
        active = [Need(3, 1024, 1024)]
        self.assertIn("CPU", self.p.hold(self.s, Need(2), active))
        self.assertIn("VRAM", self.p.hold(self.s, Need(vram=513), active))
        self.assertIn("RAM", self.p.hold(self.s, Need(ram=1025), active))

    def test_bad_values(self):
        for args in [
            {"threads": 0},
            {"ram": -1},
            {"vram": -1},
            {"threads": True},
            {"threads": 1.1},
            {"foreground": "yes"},
            {"exclusive_gpu": True},
        ]:
            with self.assertRaises(ValueError):
                Need(**args)

    def test_leases_release_expire(self):
        clock = [0]
        book = Reservations(
            self.p, lambda gpu: self.s, lambda: clock[0], signal=lambda: {}
        )
        first = book.request(4, 256, 0, 5)
        self.assertFalse(book.request(1, 256, 0, 5)["granted"])
        self.assertTrue(book.release(first["lease"]))
        self.assertFalse(book.release(first["lease"]))
        book.request(4, 256, 0, 5)
        clock[0] = 5
        self.assertTrue(book.request(4, 256, 0, 5)["granted"])
        with self.assertRaises(ValueError):
            book.request(1, 256, 0, 500)

    def test_learning_never_shrinks(self):
        job = Job(("test",), Need(), "compile")
        self.assertEqual(forecast(job, {"compile": [1000, 800]}).need.ram, 256)
        self.assertEqual(forecast(job, {"compile": [1000, 800, 500]}).need.ram, 1200)
        self.assertEqual(forecast(job, {"compile": [10, 10, 10]}).need.ram, 256)


class LocalTests(unittest.TestCase):
    def setUp(self):
        # Unit-test admission independently of the desktop's live game session.
        signal = patch("pcguvnah.queueing.live", return_value={})
        signal.start()
        self.addCleanup(signal.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_count_single_json_without_changes(self):
        for d in ("single", "multi", ".git", "empty"):
            p = self.root / d
            p.mkdir()
            if d != "empty":
                (p / "sample.json").write_text("preserve")
        (self.root / "multi" / "extra").touch()
        self.assertEqual(audit(self.root), (4, 1, 1, "complete"))
        self.assertEqual(audit(self.root, 1)[3], "partial")
        self.assertEqual((self.root / "single" / "sample.json").read_text(), "preserve")

    def test_invalid_manifest(self):
        for item in [
            {"argv": "echo"},
            {"argv": ["fake.cmd"]},
            {"argv": ["cmd"], "unknown": True},
        ]:
            path = self.root / "spec"
            path.write_text(json.dumps([item]))
            with self.assertRaises(ValueError):
                load(path, {})

    @patch("pcguvnah.queueing.snapshot", return_value=state())
    def test_child_only_priority_and_limits(self, _):
        import psutil

        before = os.environ.copy()
        code = "import os; assert os.environ['OPENBLAS_NUM_THREADS']=='1'"
        if os.name == "nt":
            code += ";import psutil;assert psutil.Process().nice()==psutil.BELOW_NORMAL_PRIORITY_CLASS"
        original = psutil.Process().nice()
        run([Job((sys.executable, "-c", code), Need())])
        self.assertEqual(before, os.environ.copy())
        self.assertEqual(original, psutil.Process().nice())

    @patch("pcguvnah.queueing.snapshot", return_value=state())
    def test_foreground_first(self, _):
        events = []
        jobs = [
            Job((sys.executable, "-c", "pass"), Need(foreground=x))
            for x in (False, True)
        ]
        run(jobs, policy=Policy(1), event=lambda *x: events.append(x))
        self.assertEqual([e[1] for e in events if e[0] == "start"], [1, 0])
        self.assertTrue(any(e[0] == "hold" for e in events))

    def test_cancellation_and_backpressure(self):
        with (
            patch("pcguvnah.queueing.launch") as start,
            patch("pcguvnah.queueing.snapshot", return_value=state()),
        ):
            jobs = [Job(("test",), Need(ram=4096))]
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                run(jobs, timeout=0.01)
            with self.assertRaisesRegex(RuntimeError, "Stopped"):
                run(jobs, cancelled=lambda: True)
            start.assert_not_called()

    @patch("pcguvnah.queueing.snapshot", return_value=state())
    def test_failure_stops_waiting_work(self, _):
        events = []
        jobs = [Job((sys.executable, "-c", "raise SystemExit(2)"), Need())] * 2
        with self.assertRaisesRegex(RuntimeError, "exit 2"):
            run(jobs, policy=Policy(1), event=lambda *e: events.append(e))
        self.assertEqual(sum(e[0] == "start" for e in events), 1)

    @patch("pcguvnah.queueing.snapshot", return_value=state())
    def test_preview_and_private_audit(self, _):
        path = self.root / "plan"
        path.write_text(
            json.dumps(
                [
                    dict(
                        argv=[
                            "@python",
                            "-c",
                            "import time;time.sleep(.3)",
                            "private-marker",
                        ],
                        category="index",
                    )
                ]
            )
        )
        target = self.root / "records"
        execute(path, root=target)
        self.assertFalse(target.exists())
        execute(path, True, learn=True, root=target)
        self.assertIn("index", history(target))
        for f in target.iterdir():
            contents = f.read_text()
            self.assertNotIn("private-marker", contents)
            self.assertNotIn(str(self.root), contents)

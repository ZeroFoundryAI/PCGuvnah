import json
import os
import unittest
from unittest.mock import patch, Mock

from pcguvnah.activity import Game, Evidence, GAME
from pcguvnah.auto import Regulator
from pcguvnah.frames import FrameStats
from pcguvnah.priority import WORKERS, Demand, worker_times
from pcguvnah.queueing import Job, run
from pcguvnah.policy import Need, Policy
from pcguvnah.widget import description, queue, work


def state(free=5200):
    return dict(
        cpu=45,
        total=8000,
        free=free,
        gpu=dict(busy=50, temp=70, total=4096, free=2000, thermal=True),
    )


class GameMode(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows process times")
    def test_worker_clock_and_identity(self):
        import psutil

        before = worker_times(os.getpid())
        t = psutil.Process().cpu_times()
        after = worker_times(os.getpid())
        self.assertEqual(before[0], after[0])
        self.assertLessEqual(before[1], t.user + t.system + 0.02)
        self.assertGreaterEqual(after[1] + 0.02, t.user + t.system)

    @patch("pcguvnah.priority.session", return_value=1)
    @patch("pcguvnah.priority.protected", return_value=False)
    @patch("pcguvnah.priority.psutil.Process")
    @patch("pcguvnah.priority.worker_times")
    def test_late_checks_and_reuse(self, clock, process, marked, session):
        worker = process.return_value
        worker.pid = 3
        worker.username.return_value = "owner"
        worker.name.return_value = "python.exe"
        worker.ppid.return_value = 2
        worker.create_time.return_value = 13
        demand = Demand()
        demand.exempt = set()
        names = {1: "python.exe", 2: GAME, 3: "python.exe"}
        clock.side_effect = [
            (12, 0),
            (12, 50),
            (12, 50),
            (12, 100),
            (14, 100),
            (14, 100),
        ]
        self.assertFalse(demand.sample(1, names))
        marked.assert_not_called()
        self.assertEqual(demand.sample(1, names)[0][1], (3, 13))
        self.assertFalse(demand.sample(1, names))
        self.assertFalse(demand.sample(1, names))

    def test_launcher_handoff_and_release(self):
        game = Game()
        launcher = {"example-game-launcher.exe"}
        self.assertEqual(game.detect({"epicgameslauncher.exe"}, 0), "off")
        self.assertEqual(game.detect(launcher, 2), "launching")
        self.assertEqual(game.detect(set(), 7), "launching")
        self.assertEqual(game.detect({GAME}, 10), "playing")
        self.assertEqual(game.detect(launcher, 15), "playing")
        self.assertEqual(game.detect(launcher, 20), "off")
        self.assertEqual(game.detect(launcher, 200), "off")
        self.assertNotIn(GAME, WORKERS)

    def test_failed_launch_expires(self):
        game = Game()
        start = {"example-game-bootstrapper.exe"}
        self.assertEqual(game.detect(start, 0), "launching")
        self.assertEqual(game.detect(start, 60), "off")
        self.assertEqual(game.detect(start, 64), "off")
        game.detect(set(), 65)
        self.assertEqual(game.detect(start, 70), "launching")

    def test_reserve_and_worker_hysteresis(self):
        controller = Regulator(6)

        def step(cpu, free):
            return controller.step("games", state(free), [(cpu, (1, 0))], "focus", True)

        limits, targets = step(2, 3999)
        self.assertEqual(limits["reserve"], 4)
        self.assertTrue(limits["protect_gpu"])
        self.assertTrue(limits["protect_ram"])
        self.assertFalse(targets)
        limits, targets = step(2, 4400)
        self.assertEqual(targets, [(1, 0)])
        self.assertTrue(limits["protect_ram"])
        self.assertEqual(step(1, 4700)[1], targets)
        self.assertFalse(step(0.5, 4700)[1])
        limits, targets = controller.step("idle", state(), [], "balanced")
        self.assertEqual(limits["reserve"], 0)
        self.assertFalse(limits["protect_gpu"])
        self.assertFalse(limits["protect_ram"])
        self.assertFalse(targets)

    def test_one_slot_and_no_contention(self):
        limits, targets = Regulator(1).step("games", state(), [], "focus", True)
        self.assertEqual(limits["reserve"], 0)
        self.assertEqual(targets, [])

    def test_counts_only_acknowledged_changes_and_no_private_names(self):
        evidence = Evidence()
        limits = dict(reserve=4, protect_gpu=True, protect_ram=False)

        def record(i, keys, mode="playing"):
            return evidence.record(
                i,
                "games",
                mode,
                state(),
                keys,
                {123456: "python.exe", 234567: "private-marker"},
                limits,
            )

        record(1, [])
        record(2, [[123456, 0]])
        s = record(3, [[123456, 0]])
        self.assertEqual(s["changes"], 1)
        self.assertEqual(s["workers"], {"python.exe": 1})
        self.assertEqual(s["game_report"]["changes"], 1)
        self.assertEqual(s["game_report"]["thermal_samples"], 3)
        self.assertNotIn("123456", json.dumps(s))
        self.assertNotIn("private-marker", json.dumps(s))
        self.assertEqual(record(4, [], "off")["game_report"]["end"], 4)
        self.assertEqual(record(5, [])["game_report"]["changes"], 0)

    def test_displayed_frame_durations_and_slow_tail(self):
        stats = FrameStats()
        self.assertIsNone(stats.add([]))
        stats.add([5] * 200)
        s = stats.add([10] * 95 + [50])
        self.assertEqual(s["fps"], 148)
        self.assertEqual(s["over"], 1)
        self.assertEqual(s["windows"], 2)
        self.assertEqual(s["hitches"], 1)
        self.assertEqual(s["worst"], 50)
        self.assertEqual(s["p99"], 10)
        for i in range(30):
            s = stats.add([20] * 50)
        self.assertEqual(s["p99"], 20)
        self.assertEqual(s["recent"], 50)
        self.assertEqual(s["worst"], 50)

    def test_queue_waits_through_game_and_can_stop(self):
        now = [0]

        def pause(_):
            now[0] += 1

        with (
            patch("pcguvnah.queueing.snapshot", return_value=state(950)),
            patch(
                "pcguvnah.queueing.live",
                return_value={"game": "playing", "protect_ram": True},
            ),
            patch("pcguvnah.queueing.time.perf_counter", side_effect=lambda: now[0]),
            patch("pcguvnah.queueing.time.sleep", side_effect=pause),
            patch("pcguvnah.queueing.launch") as launch,
        ):
            with self.assertRaisesRegex(RuntimeError, "Stopped"):
                run(
                    [Job(("example",), Need())],
                    policy=Policy(6),
                    cancelled=lambda: now[0] > 5,
                    timeout=2,
                )
            launch.assert_not_called()

    def test_dashboard_reuses_foreground_game_signal(self):
        from pcguvnah.dashboard import Dashboard

        screen = Mock()
        with patch(
            "pcguvnah.dashboard.live", return_value=dict(in_game=True, load=state())
        ):
            Dashboard.sample(screen)
        screen.run.assert_not_called()
        sample = screen.display.call_args.args[0]
        self.assertEqual(sample["cpu"], 45)
        self.assertEqual(sample["processes"], [])
        with patch("pcguvnah.dashboard.live", return_value={}):
            Dashboard.sample(screen)
        screen.run.assert_called_once()

    def test_widget_distinguishes_reservations(self):
        s = dict(game="playing", adjusted=0, changes=1, slots=6, reserve=4)
        self.assertEqual(description(s), "GAME")
        self.assertIn("No workers reduced", work(s))
        self.assertIn("4/6", queue(s))
        self.assertIn("inactive", queue({}))

    @unittest.skipUnless(os.name == "nt", "Windows widget")
    def test_widget_draws_offline_and_live(self):
        import tkinter as tk
        from pcguvnah.widget import Widget

        root = tk.Tk()
        try:
            root.withdraw()
            w = Widget(root)
            w.draw({})
            w.more = True
            w.draw(
                dict(
                    game="playing",
                    adjusted=1,
                    changes=1,
                    slots=6,
                    reserve=4,
                    load=state(),
                    workers={"python.exe": 1},
                    events=[],
                    game_report={"frames": FrameStats().add([10] * 100)},
                )
            )
            root.update_idletasks()
            self.assertIn(
                "GAME",
                [
                    w.canvas.itemcget(i, "text")
                    for i in w.canvas.find_all()
                    if w.canvas.type(i) == "text"
                ],
            )
            self.assertEqual(root.state(), "withdrawn")
        finally:
            root.destroy()

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pcguvnah.activity import GAME
from pcguvnah.agent import Reservations
from pcguvnah.auto import Advisor, unresolved
from pcguvnah.frames import FrameStats
from pcguvnah.policy import Policy
from pcguvnah.target import PROMOTABLE, Rates, Selector, SLOT, primary
from pcguvnah.widget import description, queue, work


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.names = {1: GAME, 2: "code.exe", 3: "python.exe"}

    def test_away_from_game(self):
        self.assertEqual(
            primary(2, "development", self.names, None, "playing"),
            (2, "development", False),
        )
        self.assertEqual(
            primary(1, "games", self.names, None, "playing"), (1, "games", True)
        )
        self.assertNotIn(GAME, PROMOTABLE)
        self.assertNotIn("discord.exe", PROMOTABLE)
        self.assertNotIn("unknown.exe", PROMOTABLE)

    def test_explicit_task_wins(self):
        self.assertEqual(
            primary(2, "development", self.names, (1, 2.0), "playing"),
            (1, "games", True),
        )
        self.assertEqual(
            primary(1, "games", self.names, (3, 2.0), "playing"),
            (3, "interactive", False),
        )

    @patch("pcguvnah.target.channel", return_value=bytearray(2 * SLOT.size))
    @patch("pcguvnah.target.identify")
    def test_selection_survives_partial_write_and_expires_on_reuse(
        self, identify, channel
    ):
        s = Selector()
        self.assertIsNone(s.selected())
        identify.return_value = (5, 2.0)
        s.view[:] = SLOT.pack(5, 2.0) * 2
        self.assertEqual(s.selected(), (5, 2.0))
        s.view[: SLOT.size] = SLOT.pack(6, 3.0)
        self.assertEqual(s.selected(), (5, 2.0))
        s.view[:] = SLOT.pack(5, 2.0) * 2
        identify.return_value = (5, 3.0)
        self.assertIsNone(s.selected())
        self.assertEqual(s.view, bytes(2 * SLOT.size))

    def test_widget_distinguishes_profile_from_capture(self):
        s = dict(
            game="playing",
            game_focus=False,
            target="code",
            adjusted=0,
            raised=True,
            protect_disk=True,
        )
        self.assertEqual(description(s), "Code")
        self.assertIn("raised", work(s))
        self.assertIn("disk", queue(s))

    @patch("pcguvnah.auto.read", return_value=[])
    def test_advice_is_per_task_even_within_one_category(self, read):
        a = Advisor()
        a.step(True, "browser", {}, 0, "CPU load", 1)
        a.results.put((a.generation, "focus"))
        self.assertEqual(a.step(True, "browser", {}, 0, "CPU load", 2), "balanced")
        self.assertEqual(a.status, "settling")

    @patch("pcguvnah.target.psutil.net_io_counters")
    @patch("pcguvnah.target.psutil.disk_io_counters")
    def test_latency_needs_two_busy_periods_and_releases(self, disk, net):
        rates = Rates()

        def sample(n):
            disk.return_value = SimpleNamespace(
                read_bytes=n * 2**21,
                write_bytes=0,
                read_count=n * 50,
                write_count=0,
                read_time=min(n, 2) * 1500,
                write_time=0,
            )
            net.return_value = SimpleNamespace(bytes_sent=n * 2**22, bytes_recv=0)
            return rates.sample(2 + n * 2)

        self.assertFalse(sample(0))
        self.assertFalse(sample(1)["disk_pressure"])
        data = sample(2)
        self.assertTrue(data["disk_pressure"])
        self.assertEqual(data["net_mib"], 2)
        self.assertEqual(data["disk_mib"], 1)
        self.assertEqual(unresolved(dict(free=4000, cpu=30), data), "Disk delay")
        self.assertFalse(sample(3)["disk_pressure"])

    def test_priority_does_not_waive_capacity(self):
        b = Reservations(
            Policy(3),
            lambda _: dict(cpu=30, free=5000, gpu=None),
            signal=lambda: dict(protect_disk=True),
        )
        self.assertFalse(b.request(1, 256, 0, 5)["granted"])
        self.assertTrue(b.request(1, 256, 0, 5, foreground=True)["granted"])
        self.assertFalse(b.request(3, 256, 0, 5, foreground=True)["granted"])
        self.assertFalse(b.request(1, 5000, 0, 5, foreground=True)["granted"])
        with self.assertRaises(ValueError):
            b.request(1, 256, 0, 5, foreground=1)

    def test_resume_only_same_capture_and_clear_rolling_window(self):
        row = dict(start=3, **FrameStats().add([50.0] * 20))
        result = FrameStats.resume(3, row).add([5.0] * 200)
        self.assertEqual(result["frames"], 220)
        self.assertEqual(result["windows"], 2)
        self.assertEqual(result["recent"], 200)
        self.assertEqual(result["hitches"], 20)
        self.assertEqual(result["fps"], 110)
        self.assertEqual(result["worst"], 50)
        self.assertEqual(FrameStats.resume(4, row).frames, 0)
        self.assertEqual(FrameStats.resume(3, {"start": 3}).frames, 0)

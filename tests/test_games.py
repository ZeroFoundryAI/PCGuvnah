import ntpath
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from pcguvnah.games import Game, recognized, eligible
from pcguvnah.target import primary
from pcguvnah.widget import description


def installed(relative):
    return ntpath.join("Q:", ntpath.sep, relative)


class Games(unittest.TestCase):
    def test_other_windows_do_not_pollute_game_metrics(self):
        from pcguvnah.activity import Evidence

        evidence = Evidence()
        limits = dict(reserve=0, protect_gpu=False, protect_ram=False)
        evidence.record(1, "games", "playing", dict(cpu=22, gpu=None), [], {}, limits)
        evidence.record(
            2,
            "browser",
            "playing",
            dict(cpu=97, gpu=None),
            [],
            {},
            limits,
            foreground=False,
        )
        self.assertEqual(evidence.game["samples"], 1)
        self.assertEqual(evidence.game["peak_cpu"], 22)

    def test_layouts_and_exclusions(self):
        self.assertTrue(
            recognized(installed("SteamApps/common/Arcade/arcade.exe"), set())
        )
        self.assertTrue(recognized(installed("XboxGames/Orbit/play.exe"), set()))
        self.assertTrue(
            recognized(
                installed("demo/Binaries/Win64/SomeTitle-Win64-Shipping.exe"), set()
            )
        )
        self.assertFalse(recognized(installed("Documents/unknown.exe"), set()))
        self.assertFalse(recognized(installed("XboxGames/common/launcher.exe"), set()))
        for n in (
            "discord.exe",
            "zoom.exe",
            "obs64.exe",
            "steam.exe",
            "chrome.exe",
            "explorer.exe",
        ):
            self.assertFalse(eligible(n))

    def setUp(self):
        self.names = {
            1: "orbit.exe",
            2: "arcade.exe",
            3: "chrome.exe",
            4: "untitled.exe",
        }
        self.born = {i: i * 10.0 for i in self.names}
        self.paths = {
            1: installed("games/Orbit.exe"),
            2: installed("xboxgames/arcade.exe"),
            4: installed("other/untitled.exe"),
        }

        def process(pid):
            return SimpleNamespace(
                exe=lambda: self.paths[pid],
                is_running=lambda: True,
                create_time=lambda: self.born[pid],
            )

        for target, arg in {
            "pcguvnah.games.catalog": lambda: {ntpath.normcase(self.paths[1])},
            "pcguvnah.games.protected": lambda pid: False,
            "pcguvnah.target.identify": lambda pid: (pid, self.born[pid]),
            "pcguvnah.games.psutil.Process": process,
        }.items():
            patcher = patch(target, arg)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.track = Game()

    def pick(self, pid, manual=None):
        return self.track.detect(pid, self.names, None, manual, 0)

    def test_game_to_browser_to_another_game(self):
        self.assertEqual(self.pick(1), (1, 10.0))
        self.assertEqual(self.pick(3), (1, 10.0))
        self.assertEqual(
            primary(3, "browser", self.names, None, self.track.key),
            (3, "browser", False),
        )
        self.assertEqual(self.pick(2), (2, 20.0))
        self.assertEqual(
            primary(2, "interactive", self.names, None, self.track.key),
            (2, "games", True),
        )
        del self.names[2]
        self.assertIsNone(self.pick(3))
        self.assertEqual(description(dict(game_focus=True, game="playing")), "GAME")

    def test_manual_does_not_follow_reused_pid(self):
        self.assertIsNone(self.pick(4))
        self.assertEqual(self.pick(4, (4, 40.0)), (4, 40.0))
        self.assertIsNone(self.pick(4))
        self.assertEqual(self.pick(4, (4, 40.0)), (4, 40.0))
        self.born[4] = 99
        self.assertIsNone(self.pick(4, (4, 40.0)))

    def test_focus_override_and_different_manual_title(self):
        self.assertIsNone(self.pick(3, (3, 30.0)))
        self.assertEqual(self.pick(1), (1, 10.0))
        self.assertEqual(self.pick(4, (4, 40.0)), (4, 40.0))
        self.assertEqual(self.pick(1, (4, 40.0)), (1, 10.0))
        self.assertEqual(
            primary(1, "interactive", self.names, (3, 30.0), self.track.key),
            (3, "browser", False),
        )

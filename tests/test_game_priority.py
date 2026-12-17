"""Exercise the foreground handoff without touching any running applications."""

import unittest
from unittest.mock import Mock, patch

import psutil

from pcguvnah.activity import names_for
from pcguvnah.auto import GameBackground
from pcguvnah.priority import GAME_BACKGROUND, PriorityLease


class GameTargets(unittest.TestCase):
    def test_only_foreground_and_busy(self):
        policy = GameBackground()
        names = {
            1: "example-game.exe",
            2: "chrome.exe",
            3: "chatgpt.exe",
            4: "discord.exe",
            5: "obs64.exe",
        }
        load = [(5, (4, 1)), (4, (5, 1)), (0.5, (2, 1)), (0.49, (3, 1))]
        self.assertFalse(policy.pick(0, False, load, names, []))
        self.assertEqual(policy.pick(1, True, load, names, []), [(2, 1)])
        self.assertEqual(policy.pick(6, True, [], names, []), [(2, 1)])
        self.assertFalse(policy.pick(7, True, [], names, []))
        policy.pick(8, True, load, names, [])
        self.assertFalse(policy.pick(8.1, False, [], names, []))
        self.assertFalse(policy.pick(8.2, True, [], names, []))
        self.assertFalse(set(names[i] for i in (1, 4, 5)) & GAME_BACKGROUND)

    def test_largest_first_and_fixed_names_only(self):
        names = {i: "chrome.exe" for i in range(1, 12)}
        policy = GameBackground()
        keys = policy.pick(0, True, [(20 - i, (i, 1)) for i in names], names, [])
        self.assertEqual(keys, [(i, 1) for i in range(1, 9)])
        names[2] = "unknown.exe"
        self.assertEqual(names_for(keys, names), {"chrome.exe": 7})
        self.assertNotIn((2, 1), policy.pick(1, True, [], names, []))


class GameHandoff(unittest.TestCase):
    def setUp(self):
        self.procs = {}
        self.hwnd = 10
        self.front = 1
        self.normal = 32
        self.above = 32768
        self.below = 16384
        self.nice = {1: self.normal, 2: self.normal, 3: self.normal}
        self.names = {1: "example-game.exe", 2: "chrome.exe", 3: "discord.exe"}

        def process(pid=None):
            if pid in self.procs:
                return self.procs[pid]
            p = Mock(pid=pid)
            p.username.return_value = "owner"
            p.create_time.return_value = 42
            p.name.side_effect = lambda: self.names[pid]
            p.is_running.return_value = True

            def priority(value=None):
                if value is not None:
                    self.nice[pid] = value
                return self.nice[pid]

            p.nice.side_effect = priority
            self.procs[pid] = p
            return p

        def inventory(parents):
            parents.update({1: 0, 2: 0, 3: 0})
            return self.names

        patches = {
            "psutil.NORMAL_PRIORITY_CLASS": self.normal,
            "psutil.ABOVE_NORMAL_PRIORITY_CLASS": self.above,
            "psutil.BELOW_NORMAL_PRIORITY_CLASS": self.below,
            "pcguvnah.priority.psutil.Process": process,
            "pcguvnah.priority.session": lambda pid: 1,
            "pcguvnah.priority.user": Mock(GetForegroundWindow=lambda: self.hwnd),
            "pcguvnah.priority.focus": lambda *args: (self.front, "games"),
            "pcguvnah.priority.inventory": inventory,
            "pcguvnah.priority.protected": lambda pid: False,
        }
        for path, value in patches.items():
            mock = patch(path, value, create=True)
            mock.start()
            self.addCleanup(mock.stop)
        self.lease = PriorityLease()

    def test_alt_tab_releases_both_before_next_sample(self):
        self.assertEqual(self.lease.sync([(2, 42), (3, 42)], 1, True), 1)
        self.assertTrue(self.lease.favor((1, 42), False))
        self.assertEqual(self.nice, {1: self.above, 2: self.below, 3: self.normal})
        self.hwnd = 20
        self.lease.check_window()
        self.assertEqual(set(self.nice.values()), {self.normal})
        self.assertFalse(self.lease.changed)
        self.assertIsNone(self.lease.raised)

    def test_deny_game_change_does_not_block_background_or_retry(self):
        self.lease.sync([(2, 42)], 1, True)
        p = psutil.Process(1)
        p.nice.side_effect = [self.normal, psutil.AccessDenied(1)]
        for _ in range(3):
            self.assertFalse(self.lease.favor((1, 42), False))
        self.assertEqual(p.nice.call_count, 2)
        self.assertTrue(self.lease.denied)
        self.assertEqual(self.nice[2], self.below)
        self.hwnd = 20
        self.lease.check_window()
        self.assertFalse(self.lease.denied)
        self.assertEqual(self.nice[2], self.normal)

    def test_eco_only_for_confirmed_desktop_leases_and_release_on_blur(self):
        memory = self.lease.memory
        eco = self.lease.eco
        key = (2, 42)
        memory.sync = Mock()
        memory.read = Mock(return_value=memory.reduced)
        eco.sync = Mock()
        self.lease.sync([key], 1, True, True)
        eco.sync.assert_called_with({})
        memory.owned[key] = (123, self.procs[2])
        self.lease.sync([key], 1, True, True)
        eco.sync.assert_called_with({key: self.procs[2]})
        self.lease.sync([key], 1, True, False)
        eco.sync.assert_called_with({})
        self.lease.sync([key], 1, True, True)
        self.hwnd = 22
        self.lease.check_window()
        eco.sync.assert_called_with({})
        memory.sync.assert_called_with({})
        self.assertEqual(self.nice[2], self.normal)

    def test_never_overwrite_user_change(self):
        self.lease.sync([(2, 42)], 1, True)
        self.lease.favor((1, 42), False)
        self.nice[1] = self.below
        self.nice[2] = self.above
        self.hwnd = 20
        self.lease.check_window()
        self.assertEqual((self.nice[1], self.nice[2]), (self.below, self.above))

    def test_stale_request_and_pinned_background_game(self):
        self.front = 2
        self.assertEqual(self.lease.sync([(2, 42)], 1, True), 0)
        self.assertFalse(self.lease.favor((1, 42), True))
        self.assertFalse(self.lease.favor((1, 42), False))
        self.front = 1
        self.assertEqual(self.lease.sync([(2, 42)], 1, False), 0)
        self.assertEqual(self.lease.sync([(2, 41)], 1, True), 0)
        self.assertEqual(set(self.nice.values()), {self.normal})

import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import psutil

from pcguvnah.auto import GameBackground
from pcguvnah import memory_priority as mp


class Hints(unittest.TestCase):
    def test_threshold_and_switch(self):
        policy = GameBackground()
        for front, ram, expected in [
            (True, 2100, False),
            (True, 2000, True),
            (True, 2500, True),
            (True, 2560, False),
            (True, 1600, True),
            (False, 1600, False),
        ]:
            self.assertEqual(policy.memory_pressure(front, ram), expected)

    def setUp(self):
        self.key = (23, 6.5)
        self.process = Mock(pid=23)
        self.process.is_running.return_value = True
        self.process.create_time.return_value = 6.5
        self.active = {self.key: self.process}
        self.hints = mp.MemoryHints()
        self.api = Mock()
        self.api.OpenProcess.return_value = 77
        self.state = mp.NORMAL

        def write(handle, level):
            self.state = level
            return True

        self.write = Mock(side_effect=write)
        for k, v in {
            "api": self.api,
            "read_priority": lambda handle: self.state,
            "write_priority": self.write,
        }.items():
            p = patch.object(mp, k, v, create=True)
            p.start()
            self.addCleanup(p.stop)

    def test_release(self):
        self.hints.sync(self.active)
        self.hints.sync(self.active)
        self.assertEqual(self.hints.confirmed(), 1)
        self.hints.sync({})
        self.assertEqual(self.state, mp.NORMAL)
        self.assertEqual(self.write.call_count, 2)
        self.api.CloseHandle.assert_called_once_with(77)

    def test_externally_changed(self):
        self.hints.sync(self.active)
        self.state = 2
        self.hints.sync({})
        self.assertEqual(self.state, 2)

    def test_reused_or_denied(self):
        self.process.create_time.return_value = 7
        self.hints.sync(self.active)
        self.hints.sync({})
        self.api.OpenProcess.return_value = None
        for _ in range(3):
            self.hints.sync(self.active)
        self.write.assert_not_called()
        self.assertEqual(self.api.OpenProcess.call_count, 2)
        self.assertEqual(self.hints.confirmed(), 0)

    def test_failed_restore_retried(self):
        self.hints.sync(self.active)
        with patch.object(mp, "write_priority", return_value=False):
            self.hints.sync({})
        self.assertEqual(self.hints.confirmed(), 1)
        self.hints.sync({})
        self.assertEqual(self.hints.confirmed(), 0)
        self.assertEqual(self.state, mp.NORMAL)

    def test_skip_existing_lower_priority(self):
        self.state = mp.BELOW_NORMAL
        self.hints.sync(self.active)
        self.hints.sync({})
        self.write.assert_not_called()
        self.api.CloseHandle.assert_called_once_with(77)


@unittest.skipUnless(os.name == "nt", "Windows memory priority")
class WindowsHint(unittest.TestCase):
    def test_disposable_process(self):
        child = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.read()"],
            stdin=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        hints = mp.MemoryHints()
        handle = None
        try:
            process = psutil.Process(child.pid)
            handle = mp.api.OpenProcess(0x1000, False, child.pid)
            self.assertTrue(handle)
            if mp.read_priority(handle) != mp.NORMAL:
                self.skipTest("Worker already has non-default memory priority")
            hints.sync({(child.pid, process.create_time()): process})
            self.assertEqual(mp.read_priority(handle), mp.BELOW_NORMAL)
            hints.sync({})
            self.assertEqual(mp.read_priority(handle), mp.NORMAL)
        finally:
            hints.sync({})
            if handle:
                mp.api.CloseHandle(handle)
            child.stdin.close()
            child.wait(timeout=5)

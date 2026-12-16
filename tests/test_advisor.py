import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch
import unittest
from pcguvnah.advisor import MODEL, advise, payload, DISABLED
from pcguvnah.policy import Need, Policy


def reply(text="", err="", code=0):
    return subprocess.CompletedProcess([], code, text, err)


class AdvisorTests(unittest.TestCase):
    def setUp(self):
        self.state = dict(
            cpu=20,
            free=4000,
            total=8192,
            processes=["sensitive-name"],
            volumes={"sensitive-drive": 100},
            gpu=dict(
                busy=20, free=3200, total=4096, temp=60, serial="sensitive-serial"
            ),
        )
        self.policy = Policy(4)
        self.need = Need(2, 1024, 1024)
        self.login = reply(err="Logged in using ChatGPT")
        self.valid = json.dumps(
            dict(
                decision="FITS",
                why="Enough RAM.",
                next_measurement="Measure peak usage.",
            )
        )
        self.banner = "model: " + MODEL
        exe = patch("pcguvnah.advisor.executable", return_value="codex.exe")
        exe.start()
        self.addCleanup(exe.stop)
        run = patch("pcguvnah.advisor.subprocess.run")
        self.run_cli = run.start()
        self.addCleanup(run.stop)

    def ask(self):
        return advise(self.state, self.need, "", self.policy)

    @patch.dict(
        os.environ,
        {
            "OPENAI_API_KEY": "sensitive-key",
            "CODEX_API_KEY": "sensitive-key",
            "CODEX_THREAD_ID": "sensitive-thread",
        },
    )
    def test_isolated_chatgpt_request(self):
        self.run_cli.side_effect = [self.login, reply(self.valid, self.banner)]
        self.assertEqual(self.ask(), "Enough RAM. Measure peak usage.")
        call = self.run_cli.call_args
        args = call.args[0]
        self.assertEqual(args[args.index("--model") + 1], MODEL)
        self.assertEqual(args[args.index("--sandbox") + 1], "read-only")
        for flag in (
            "--ephemeral",
            "--ignore-user-config",
            "--output-schema",
            *DISABLED,
        ):
            self.assertIn(flag, args)
        self.assertNotIn("sensitive", call.kwargs["input"])
        self.assertNotIn("sensitive-key", call.kwargs["env"].values())
        self.assertNotIn("CODEX_THREAD_ID", call.kwargs["env"])
        self.assertFalse(Path(call.kwargs["cwd"]).exists())

    def test_rejects_unknown_inputs(self):
        with self.assertRaises(ValueError):
            payload(self.state, self.need, "untrusted-text", self.policy)
        self.state["gpu"]["free"] = "sensitive"
        with self.assertRaises(ValueError):
            self.ask()
        self.run_cli.assert_not_called()

    def test_no_api_fallback(self):
        self.run_cli.return_value = reply("Logged in using an API key")
        with self.assertRaisesRegex(RuntimeError, "ChatGPT"):
            self.ask()
        self.assertEqual(self.run_cli.call_count, 1)

    def test_output_must_match_policy_and_model(self):
        for result in (
            reply(self.valid.replace("FITS", "HOLD"), self.banner),
            reply(self.valid, "model: different"),
            reply("not JSON", self.banner),
            reply("{}", self.banner),
            reply(err="sensitive-error", code=1),
        ):
            self.run_cli.side_effect = [self.login, result]
            with self.assertRaises(RuntimeError) as error:
                self.ask()
            self.assertNotIn("sensitive", str(error.exception))

    def test_timeout(self):
        self.run_cli.side_effect = [self.login, subprocess.TimeoutExpired("codex", 90)]
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            self.ask()

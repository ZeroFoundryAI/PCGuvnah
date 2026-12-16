import importlib.util
import json
import unittest
from unittest.mock import patch

from pcguvnah.advisor import advise
from pcguvnah.benchmark import compare
from pcguvnah.policy import Need
from pcguvnah.telemetry import nvidia


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.s = dict(
            cpu=20,
            free=4000,
            processes=["sensitive-name"],
            gpu=dict(busy=20, free=500, temp=60, serial="sensitive-serial"),
        )

    @patch("pcguvnah.advisor.local_request")
    def test_advice_fields(self, request):
        request.side_effect = [
            {"models": [{"name": "test"}]},
            {"capabilities": ["completion"]},
            {"response": "explanation"},
        ]
        self.assertEqual(advise("test", self.s, Need(), ""), "explanation")
        data = json.dumps(request.call_args.args)
        self.assertNotIn("sensitive", data)
        self.assertNotIn("processes", data)
        self.assertEqual(request.call_args.args[0], "/api/generate")

    @patch("pcguvnah.advisor.local_request")
    def test_declines_remote_and_embedding_models(self, request):
        with self.assertRaises(ValueError):
            advise("test-cloud", self.s, Need(), "")
        request.assert_not_called()
        for info in [
            {"remote_host": "remote", "capabilities": ["completion"]},
            {"capabilities": ["embedding"]},
        ]:
            request.side_effect = [{"models": [{"name": "test"}]}, info]
            with self.assertRaises(ValueError):
                advise("test", self.s, Need(), "")

    @patch.dict("os.environ", {"SystemRoot": "system"})
    @patch("pcguvnah.telemetry.subprocess.check_output")
    def test_sensor(self, call):
        call.side_effect = ["3, 150, 400, 70", "N/A, 0, 0, N/A", OSError()]
        self.assertEqual(nvidia()["free"], 250)
        self.assertIsNone(nvidia())
        self.assertIsNone(nvidia())

    @patch("pcguvnah.benchmark.snapshot", return_value={"free": 8000})
    @patch("pcguvnah.benchmark.run")
    def test_reject_changed_search_results(self, run, _):
        values = dict(first=1, seconds=2, peak=50, rss=44)
        run.side_effect = [dict(values, digest="a"), dict(values, digest="b")]
        with self.assertRaisesRegex(RuntimeError, "mismatch"):
            compare(1, report=lambda s: None)

    @patch("pcguvnah.benchmark.snapshot", return_value={"free": 8000})
    @patch("pcguvnah.benchmark.run")
    def test_warmup_and_alternation(self, run, _):
        run.return_value = dict(first=1, seconds=2, peak=50, rss=44, digest="same")
        result = compare(2, report=lambda s: None)
        self.assertEqual(len(result["pairs"]), 2)
        self.assertEqual(
            [call.kwargs["unmanaged"] for call in run.call_args_list],
            [False, True, True, False, False, True],
        )
        self.assertEqual(result["summary"]["seconds"][2], 0)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "optional render check")
    def test_pixel_verification(self):
        from pcguvnah.renderbench import check_pixels
        import numpy as np

        images = np.array([np.ones(10000), np.zeros(10000)], dtype=np.int16)
        new = images.copy()
        new[0, 0] += 1
        self.assertEqual(check_pixels(new, images), (1, 1))
        new[0, 0] += 1
        with self.assertRaises(RuntimeError):
            check_pixels(new, images)
        with self.assertRaises(RuntimeError):
            check_pixels(images + 1, images)


@unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK")
class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        import sys
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=sys.executable, args=["-m", "pcguvnah", "mcp"]
        )
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                tools = await session.list_tools()
                self.assertEqual(
                    {t.name for t in tools.tools},
                    {"capacity_snapshot", "request_resources", "release_resources"},
                )
                result = await session.call_tool("capacity_snapshot", {})
                data = json.loads(result.content[0].text)
                self.assertEqual(
                    set(data), {"slots", "free", "total", "gpu", "cpu", "leases"}
                )
                result = await session.call_tool(
                    "request_resources", {"threads": 1, "ram_mib": 1}
                )
                reservation = json.loads(result.content[0].text)
                self.assertIn("granted", reservation)
                if reservation["granted"]:
                    result = await session.call_tool(
                        "release_resources", {"lease": reservation["lease"]}
                    )
                    self.assertFalse(result.isError)
                    self.assertTrue(json.loads(result.content[0].text))

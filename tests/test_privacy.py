import unittest
from pcguvnah.privacy import inspect_text, ALLOWED


class PrivacyTests(unittest.TestCase):
    def test_sensitive_examples(self):
        for sample in [
            "person" + "@" + "example.org",
            "X" + ":/" + "Users/example",
            "ghp_" + "x" * 24,
            "192." + "0.2.4",
            "password" + "='test123'",
        ]:
            with self.assertRaises(ValueError):
                inspect_text(sample.encode())

    def test_runtime_data_denied(self):
        for path in (
            ".env",
            "out.jsonl",
            "bench.csv",
            "logs/debug.log",
            "examples/other.json",
            "data.db",
        ):
            self.assertIsNone(ALLOWED.fullmatch(path))
        self.assertIsNotNone(ALLOWED.fullmatch("examples/demo.json"))

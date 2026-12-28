import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("summary.py")


def run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
    )


class SummaryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def summarize(self, content: bytes):
        path = self.dir / "events.jsonl"
        path.write_bytes(content)
        return run(path)

    def test_counts_valid_invalid_and_types(self):
        result = self.summarize(
            b'{"session_id":"1","event_type":"call.started"}\n'
            b'{"session_id":"2","event_type":"call.started"}\n'
            b'{"session_id":"1","event_type":"call.ended"}\n'
            b"{broken\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout,
            "Valid events: 3\n"
            "Invalid lines: 1\n"
            "Events by type:\n"
            "  call.started: 2\n"
            "  call.ended: 1\n",
        )

    def test_json_that_is_not_a_valid_event_is_invalid(self):
        lines = [
            b"null",
            b"[]",
            b'"text"',
            b'{"event_type":"call.started"}',
            b'{"session_id":"1"}',
            b'{"session_id":"1","event_type":"  "}',
            b'{"session_id":"1","event_type":["x"]}',
            b"\xff\xfe",
            b"[" * 200000,
        ]
        result = self.summarize(b"\n".join(lines))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Valid events: 0\n", result.stdout)
        self.assertIn(f"Invalid lines: {len(lines)}\n", result.stdout)

    def test_blank_lines_are_ignored(self):
        result = self.summarize(b'\n{"session_id":"1","event_type":"a"}\n  \n\n')
        self.assertIn("Valid events: 1\nInvalid lines: 0\n", result.stdout)

    def test_unprintable_event_type_does_not_crash(self):
        result = self.summarize(b'{"session_id":"1","event_type":"\\ud800"}\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("  \\ud800: 1\n", result.stdout)

    def test_empty_file(self):
        result = self.summarize(b"")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Valid events: 0\nInvalid lines: 0\n", result.stdout)

    def test_missing_file_reports_error_without_traceback(self):
        result = run(self.dir / "missing.jsonl")
        self.assertEqual(result.returncode, 1)
        self.assertIn("error:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_directory_reports_error_without_traceback(self):
        result = run(self.dir)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()

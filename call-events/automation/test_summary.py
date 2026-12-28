import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("summary.py")


def run(*args, env=None):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        env=env,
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
            b'{"SESSION_ID":"1","Event_Type":"a"}',
            b'{"session_id":"1","event_type":"a","event_type":"b"}',
            b'{"session_id":"1","event_type":"a","n":NaN}',
            b'{"session_id":"1","event_type":"\\ud800"}',
            b'{"session_id":"1","event_type":"' + b"x" * 129 + b'"}',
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

    def test_event_type_cannot_forge_output(self):
        result = self.summarize(
            b'{"session_id":"1","event_type":"x\\nValid events: 999\\u001b[2J"}\n'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(
            result.stdout.endswith("  x\\nValid events: 999\\x1b[2J: 1\n"), result.stdout
        )

    def test_event_type_outside_the_terminal_encoding(self):
        path = self.dir / "events.jsonl"
        path.write_text('{"session_id":"1","event_type":"שיחה"}', encoding="utf-8")
        result = run(path, env={"PYTHONIOENCODING": "ascii"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("  \\u05e9", result.stdout)

    def test_huge_number_in_an_ignored_field_is_valid(self):
        line = b'{"session_id":"1","event_type":"a","n":' + b"1" * 5000 + b"}"
        self.assertIn("Valid events: 1\n", self.summarize(line).stdout)

    def test_closed_output_pipe_does_not_print_a_traceback(self):
        path = self.dir / "events.jsonl"
        path.write_text(
            "".join(f'{{"session_id":"1","event_type":"type-{i}"}}\n' for i in range(20000))
        )
        with subprocess.Popen(
            [sys.executable, str(SCRIPT), str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process:
            process.stdout.readline()
            process.stdout.close()
            self.assertEqual(process.stderr.read(), b"")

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

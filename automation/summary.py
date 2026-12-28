#!/usr/bin/env python3
"""Print a summary of a JSONL file of call events."""

import argparse
import json
import sys
from collections import Counter


def parse_event_type(line: bytes) -> str | None:
    """Return the event type, or None if the line is not a valid event.

    The rules match the Go service: a JSON object whose session_id and
    event_type are both non-empty strings.
    """
    try:
        event = json.loads(line.decode("utf-8-sig"))
    except (ValueError, RecursionError):  # bad UTF-8, bad JSON, absurd nesting
        return None
    if not isinstance(event, dict):
        return None
    for field in ("session_id", "event_type"):
        value = event.get(field)
        if not isinstance(value, str) or not value.strip():
            return None
    return event["event_type"]


def summarize(lines) -> tuple[Counter, int]:
    """Return (events per type, number of invalid lines). Blank lines are skipped."""
    counts = Counter()
    invalid = 0
    for line in lines:
        if not line.strip():
            continue
        event_type = parse_event_type(line)
        if event_type is None:
            invalid += 1
        else:
            counts[event_type] += 1
    return counts, invalid


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="path to the JSONL file")
    args = parser.parse_args()

    try:
        # Binary mode: one badly encoded line must not abort the whole file.
        with open(args.file, "rb") as lines:
            counts, invalid = summarize(lines)
    except OSError as err:
        print(f"error: cannot read {args.file}: {err.strerror}", file=sys.stderr)
        return 1

    sys.stdout.reconfigure(errors="backslashreplace")
    print(f"Valid events: {counts.total()}")
    print(f"Invalid lines: {invalid}")
    print("Events by type:")
    for event_type, count in counts.most_common():
        print(f"  {event_type}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

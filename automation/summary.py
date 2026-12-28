#!/usr/bin/env python3
"""Print a summary of a JSONL file of call events."""

import argparse
import json
import os
import sys
from collections import Counter


MAX_EVENT_TYPE_BYTES = 128


def _object(pairs: list) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _reject_constant(name: str):
    raise ValueError(f"{name} is not valid JSON")


def parse_event_type(line: bytes) -> str | None:
    """Return the event type, or None if the line is not a valid event.

    The rules match decodeEvent in the Go service, so json.loads is made as
    strict as Go's decoder.
    """
    try:
        event = json.loads(
            line.decode("utf-8-sig"),
            object_pairs_hook=_object,
            parse_constant=_reject_constant,  # NaN, Infinity
            parse_int=float,  # int() refuses very long numbers
        )
        if not isinstance(event, dict):
            return None
        for field in ("session_id", "event_type"):
            value = event.get(field)
            if not isinstance(value, str) or not value.strip():
                return None
            value.encode()  # fails on half of a surrogate pair
    except (ValueError, RecursionError):  # bad UTF-8, bad JSON, absurd nesting
        return None
    event_type = event["event_type"]
    return event_type if len(event_type.encode()) <= MAX_EVENT_TYPE_BYTES else None


def printable(text: str) -> str:
    """Escape control characters, so that an event cannot forge output lines."""
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in text)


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
        print(f"  {printable(event_type)}: {count}")
    return 0


if __name__ == "__main__":
    try:
        exit_code = main()
        sys.stdout.flush()
    except BrokenPipeError:  # the reader stopped early, e.g. "| head"
        # Python flushes stdout again at exit; give it somewhere to write.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        exit_code = 1
    sys.exit(exit_code)

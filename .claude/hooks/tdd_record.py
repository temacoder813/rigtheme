"""PostToolUse and PostToolUseFailure hook for Bash and PowerShell: remember whether the last test run in this
session was red or green.

The record (.claude/tdd-state.json, not committed) is what `automated-kit prove` reads to show the hooks work. A
command counts as a test run when it runs pytest or vitest, directly or through npm test or scripts/quality_report.py,
and its output carries the runner's summary line ("2 failed, 7 passed in 0.12s" from pytest; "Tests  1 failed | 2
passed (3)" from Vitest). A red run exits non-zero, which Claude Code reports as a failed call
(PostToolUseFailure, the output in "error"); a green one comes through PostToolUse (the output in "tool_response").
Anything else leaves the last result alone. The state is written in the repository the session works in
(guardlib.session_root), never the one this file sits in. The hook never blocks and prints nothing.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import UTC, datetime
from typing import Any

import tdd_state
from guardlib import load_manifest, session_root

TEST_COMMAND = re.compile(r"\b(?:pytest|vitest)\b|quality_report\.py|\bnpm\s+(?:run\s+)?test\b")
PYTEST_SUMMARY = re.compile(r"\b\d+ (?:passed|failed|errors?)\b.* in \d+(?:\.\d+)?s\b")
VITEST_TESTS = re.compile(r"Tests\s+.*\d+ (?:passed|failed)")
VITEST_FILES = re.compile(r"Test Files\s+.*\d+ failed")
FAILED_TEST = re.compile(r"^[ \t]*(?:FAILED|FAIL)[ \t]+(\S+)", re.MULTILINE)
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def output_text(response: object) -> str:
    """All the text in a tool response, which is a plain string for some tools and a dict of streams for others."""
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        return "\n".join(output_text(value) for value in response.values())
    return ""


def summaries(output: str) -> list[str]:
    """The summary line of each runner that ran in this output: pytest's last, and Vitest's. Empty when no runner
    got as far as running a test."""
    lines = [ANSI.sub("", line).strip() for line in output.splitlines()]
    found = [line.strip(" =") for line in lines if PYTEST_SUMMARY.search(line)][-1:]
    tests = [line for line in lines if VITEST_TESTS.match(line)][-1:]
    files = [line for line in lines if VITEST_FILES.match(line)][-1:]   # a test file that failed to load
    return found + (tests or files)


def count(outcome: str, summary: str) -> int:
    """How many tests a summary line reports with this outcome (a regular expression such as "errors?")."""
    match = re.search(rf"(\d+) {outcome}\b", summary)
    return int(match.group(1)) if match else 0


def main() -> None:
    """Record the outcome of a finished test run; ignore every other command."""
    event = json.load(sys.stdin)
    command = str(event.get("tool_input", {}).get("command", ""))
    if not TEST_COMMAND.search(command):
        return
    output = output_text(event.get("tool_response", event.get("error")))  # "error" on a failed call, as a red run is
    found = summaries(output)
    root = session_root(event)
    if not found or load_manifest(root) is None:
        return
    failed = sum(count("failed", line) + count("errors?", line) for line in found)
    state: dict[str, Any] = {
        "command": command,
        "status": "red" if failed else "green",
        "session_id": event.get("session_id", ""),
        "failed": FAILED_TEST.findall(output),
        "summary": " | ".join(found),
        "tests": sum(count("passed", line) for line in found),
        "recorded_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
    }
    tdd_state.write(root, state)


if __name__ == "__main__":
    main()

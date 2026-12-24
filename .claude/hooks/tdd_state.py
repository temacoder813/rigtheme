"""The test record the hooks share, `.claude/tdd-state.json` (not committed): the last test run of a session, written by
tdd_record.py and read by `automated-kit prove`.

The record belongs to a working tree, so each function takes the repository root the caller found (guardlib.py).
A damaged file, such as one a write cut off, reads as no test run at all, and the next test run writes a whole file
again (F-HOOK-03). A write goes to a temporary file first and replaces the state in one step, so no reader sees half
of one.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from guardlib import STATE


def read(root: Path) -> dict[str, Any]:
    """The recorded state; empty when nothing is recorded or the file is not a JSON object."""
    try:
        found = json.loads((root / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing or unreadable; cut off, not JSON, or not UTF-8
        return {}
    return found if isinstance(found, dict) else {}


def write(root: Path, state: dict[str, Any]) -> None:
    """Replace the recorded state in one step."""
    target = root / STATE
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".tmp")
    partial.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    os.replace(partial, target)

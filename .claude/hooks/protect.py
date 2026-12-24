"""PreToolUse hook for Edit, Write and MultiEdit: the edits Claude may not make on its own.

Checked in this order, for the repository that holds the file (guardlib.guarded_root), never for the one this
file sits in (decision Q-12):

1. Suppressions: deny an edit that ADDS `# noqa`, `# type: ignore`, `# pyright: ignore`, `# pragma: no cover` or
   `pytest.mark.skip`/`xfail` to a .py file, or `eslint-disable`, `@ts-ignore`, `@ts-expect-error`,
   `@ts-nocheck`, a coverage-ignore comment or a skipped test to a TypeScript or JavaScript file. Editing a line
   that already carries one is fine.
2. The guardrails (guardrails.json: the philosophy's core list, the kit's files, the project's own). In normal mode
   the owner approves every edit to them, and to the tests and the dependency lists. In unattended mode (mode.json)
   the agent works alone: tests are its to write, requirements.txt and the dependencies of package.json may list
   only what approved_requirements.txt lists (for every agent), and every other guardrail is refused to a subagent.
   Only the lead (the main agent: the hook input carries no agent_id) edits one, and only one the slice's design
   names in its Owned paths (guardlib.slice_owned_paths); when those cannot be read, the edit is refused.

No edit waits for a failing test: the code is written first, then the tests for the critical paths the design names
(.claude/rules/tdd.md, decision Q-42).

Only repositories the kit governs (.automated-kit.json) are judged. Prints a permission decision as JSON and exits 0;
prints nothing to allow.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from guardlib import (
    APPROVED_REQUIREMENTS,
    Guardrails,
    KitConfigError,
    guarded_root,
    language_of,
    load_manifest,
    profile_dirs,
    read_mode,
    relative_path,
    slice_owned_paths,
)

PY_SUPPRESS = re.compile(
    r"#\s*(?:noqa|ruff:\s*noqa|type:\s*ignore|pyright:\s*ignore|pragma:\s*no\s*cover)\b|pytest\.mark\.(?:skip|xfail)\b"
)
TS_SUPPRESS = re.compile(
    r"eslint-disable|@ts-ignore|@ts-expect-error|@ts-nocheck|\b(?:istanbul|v8|c8)\s+ignore\b"
    r"|\b(?:it|test|describe)\.(?:skip|fixme)\b|\b(?:xit|xtest|xdescribe)\("
)
PY_TEST_FILE = re.compile(r"(?:^|/)(?:conftest\.py|test_[^/]*\.py|[^/]*_test\.py)$")
TS_TEST_FILE = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?$|(?:^|/)__tests__/")
LEAD_RULE = "only the lead edits one, and only one the slice's design names in its Owned paths."
OBJECT = ("If you believe it is wrong, record it under 'Owner decisions' in docs/decision-log.md and carry on "
          "with the work that does not depend on it.")


@dataclass(frozen=True)
class Scene:
    """What the hook knows about the repository an edit belongs to."""

    root: Path
    manifest: dict[str, Any]
    guards: Guardrails
    mode: str


def decide(kind: str, why: str) -> None:
    """Emit a permission decision for Claude Code and stop."""
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": kind, "permissionDecisionReason": why,
    }}))
    sys.exit(0)


def edited_text(before: str | None, tool_input: dict[str, Any]) -> str | None:
    """The file's text once the edit is applied, or None when the tool itself would refuse the edit. An edit with an
    empty old_string creates the file (or fills an empty one) with its new_string, as the tool does."""
    if "content" in tool_input:                        # Write replaces the whole file
        return str(tool_input["content"])
    text = before
    for edit in tool_input.get("edits") or [tool_input]:  # MultiEdit applies its edits in order; Edit has one
        old, new = str(edit.get("old_string") or ""), str(edit.get("new_string") or "")
        if not old and not text:
            text = new
        elif text is None or not old or old not in text:
            return None
        else:
            text = text.replace(old, new) if edit.get("replace_all") else text.replace(old, new, 1)
    return text


def is_test(scene: Scene, rel: str) -> bool:
    """Whether a path is a test: in a profile's test folder, or named like one."""
    if PY_TEST_FILE.search(rel) or TS_TEST_FILE.search(rel):
        return True
    folders = profile_dirs(scene.manifest, "test_dirs").values()
    return any(rel == folder or rel.startswith(folder + "/") for folder in folders)


def check_suppressions(rel: str, before: str | None, after: str) -> None:
    """Deny when the edit leaves the file with more suppression markers than it had."""
    language = language_of(rel)
    if language is None:
        return
    pattern = PY_SUPPRESS if language == "python" else TS_SUPPRESS
    if len(pattern.findall(after)) > len(pattern.findall(before or "")):
        decide("deny", "This edit adds a suppression (noqa, type-ignore, no-cover, eslint-disable, ts-ignore, "
                       "ts-expect-error, a coverage-ignore comment, or a skipped test). Fix the cause; if a check "
                       "is wrong, stop and say why. There is no baseline to add to.")


def _approved(scene: Scene) -> list[str]:
    path = scene.root / APPROVED_REQUIREMENTS
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    stripped = (line.split("#", 1)[0].strip() for line in text.splitlines())
    return [line for line in stripped if line]


def _check_requirements(scene: Scene, after: str | None) -> None:
    if after is None:
        return
    approved = _approved(scene)
    stripped = (line.split("#", 1)[0].strip() for line in after.splitlines())
    unapproved = [line for line in stripped if line and line not in approved]
    if unapproved:
        decide("deny", "Unattended mode: requirements.txt may list only lines from .claude/hooks/"
                       f"approved_requirements.txt, exactly as written there. Not approved: {'; '.join(unapproved)}. "
                       + OBJECT)


def _json_object(text: str | None) -> dict[str, Any] | None:
    try:
        found = json.loads(text) if text is not None else {}
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def _check_package_json(scene: Scene, before: str | None, after: str | None) -> None:
    """In unattended mode only `dependencies` may change in package.json, and only to approved name@range lines."""
    if after is None:
        return
    new, old = _json_object(after), _json_object(before) or {}
    if new is None:
        decide("deny", "Unattended mode: package.json must stay a valid JSON object. " + OBJECT)
        return
    others = {key for key in {*new, *old} if key != "dependencies" and new.get(key) != old.get(key)}
    if others:
        decide("deny", "Unattended mode: package.json defines the toolchain, which the kit set "
                       f"({', '.join(sorted(others))} changed). Only `dependencies` may change, to lines from "
                       ".claude/hooks/approved_requirements.txt written as name@range. " + OBJECT)
    approved = _approved(scene)
    unapproved = [f"{name}@{wanted}" for name, wanted in (new.get("dependencies") or {}).items()
                  if f"{name}@{wanted}" not in approved]
    if unapproved:
        decide("deny", "Unattended mode: package.json may list only dependencies from .claude/hooks/"
                       f"approved_requirements.txt, written as name@range. Not approved: {'; '.join(unapproved)}. "
                       + OBJECT)


def _guardrail_refusal(scene: Scene, event: dict[str, Any], rel: str, why: str) -> str | None:
    """Why an unattended edit of a guardrail path is refused, or None when the lead edits an Owned path of the slice."""
    head = f"Unattended mode: {rel} is a guardrail ({why}); {LEAD_RULE} "
    if event.get("agent_id"):
        return head + "You are a subagent: hand the edit to the lead. " + OBJECT
    try:
        tech, owned = slice_owned_paths(scene.root)
    except KitConfigError as error:
        return head + f"The slice's Owned paths cannot be read: {error}. " + OBJECT
    if any(rel == item or (item.endswith("/") and rel.startswith(item)) for item in owned):
        return None
    return head + f"It is not one of the Owned paths of {tech}. " + OBJECT


def check_guarded(scene: Scene, event: dict[str, Any], rel: str, before: str | None, after: str | None) -> None:
    """Ask (normal mode) or decide (unattended mode) about the files that define what counts as correct."""
    why = scene.guards.why(rel)
    if scene.mode == "unattended":
        if rel == "requirements.txt":
            _check_requirements(scene, after)
        elif rel == "package.json":
            _check_package_json(scene, before, after)
        elif why and (refusal := _guardrail_refusal(scene, event, rel, why)):
            decide("deny", refusal)
        return
    if why or is_test(scene, rel) or rel in {"requirements.txt", "package.json"}:
        decide("ask", f"{rel} defines what counts as correct (tests, references, dependencies, the gate or the "
                      f"hooks{f': {why}' if why else ''}); the owner approves edits to it.")


def judge(event: dict[str, Any]) -> None:
    """Decide on one edit event; return, saying nothing, to allow it."""
    tool_input = event.get("tool_input", {})
    file_path = str(tool_input.get("file_path") or "")
    if file_path and not Path(file_path).is_absolute():
        file_path = str(Path(str(event.get("cwd") or Path.cwd())) / file_path)   # relative to where the session is
    root = guarded_root(file_path) if file_path else None
    manifest = load_manifest(root) if root else None
    if root is None or manifest is None:
        return  # a file the kit has no say over
    rel = relative_path(root, file_path)
    if rel is None:
        return  # resolves outside the repository, through a link
    scene = Scene(root, manifest, Guardrails.load(root), read_mode(root))
    path = root / rel
    before = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None
    after = edited_text(before, tool_input)
    if after is not None:
        check_suppressions(rel, before, after)
    check_guarded(scene, event, rel, before, after)


def refuse_what_crashed(kind: type[BaseException], value: BaseException, _trace: object) -> None:
    """Fail closed: a crash in this hook exits non-zero, which Claude Code lets through, so say deny instead."""
    reason = f"protect.py crashed ({kind.__name__}: {value}) and refuses what it cannot judge. Tell the owner."
    decision = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": decision}))
    sys.stdout.flush()
    os._exit(0)


def main() -> None:
    """Read the hook input from stdin and decide: deny, ask, or stay silent to allow."""
    try:
        judge(json.load(sys.stdin))
    except KitConfigError as error:
        decide("deny", f"The kit's files for this repository cannot be read, so this edit cannot be judged: {error}. "
                       "The owner repairs them (.automated-kit.json, .claude/hooks/guardrails.json).")


if __name__ == "__main__":
    sys.excepthook = refuse_what_crashed
    main()

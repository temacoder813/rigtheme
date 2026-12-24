"""Stop hook: "done" means the gate is green.

Runs the repository's scripts/quality_report.py --quick (every blocking check of every profile the repository has:
lint, types, tests under coverage, critical-path coverage, import contracts, the dependency and complexity checks)
and returns its output to Claude through exit code 2, so the turn cannot end red. Skips everything when nothing the
gate cares about changed since the last gate run that passed, so a conversation that only answered a question is not
held up. Claude Code caps consecutive Stop-hook blocks on its own, so there is no early exit here. The repository is
the one the session works in (guardlib.session_root), never the one this file sits in; a repository without a manifest
inside another one is gated by the nearest repository around it that has one (guardlib.kit_root), and blocked when
there is none.

The gate runs when a watched file changed in the working tree (of the session's repository or of the one whose gate
runs), and also when the last run did not pass at the commit now checked out: a record in the kit repository's git
directory (automated-kit-stop-gate.json) keeps the verdict of the last run and the commit it covered, so committed work
that was red does not slip through a clean tree. A hook that cannot judge exits 2 with the cause: a damaged manifest, a
process that cannot start, a record that cannot be written, or a crash. Exit code 1 would let the stop through.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from guardlib import KitConfigError, git_top, kit_root, load_manifest, session_root

WATCHED = (".py", ".toml", ".txt", ".json", ".jsonl", ".yaml", ".yml", ".ini", ".cfg", ".lock", ".ts", ".tsx", ".mts",
           ".cts", ".js", ".jsx", ".mjs", ".cjs", ".sha256")
RECORD = "automated-kit-stop-gate.json"


class BlockedError(Exception):
    """The stop is blocked: the message is the reason Claude sees."""


@dataclass(frozen=True)
class Record:
    """The last gate run: the commit it covered (None when uncommitted changes were in the tree) and its verdict. In a
    nested repository, `session_commit` is the HEAD of the session's own repository at that run."""

    commit: str | None
    passed: bool
    session_commit: str | None = None


def run(command: list[str], root: Path) -> subprocess.CompletedProcess[str]:
    """Run one command from the repository root and capture its output as text; one that cannot start blocks."""
    try:
        return subprocess.run(command, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              check=False)
    except OSError as error:
        raise BlockedError(f"GATE DID NOT START: {command[0]}: {error}. Tell the owner.") from error


def something_changed(root: Path) -> bool:
    """True when the working tree has a changed file the gate cares about, or when this is not a git checkout."""
    # --untracked-files=all lists the files inside a new folder; without it git shows only "?? folder/".
    status = run(["git", "status", "--porcelain", "--untracked-files=all"], root)
    if status.returncode != 0:
        return True  # not a git checkout: always check
    return any(line[3:].strip().strip('"').endswith(WATCHED) for line in status.stdout.splitlines())


def head_id(root: Path) -> str | None:
    """The commit checked out in the working tree; None when there is none."""
    found = run(["git", "rev-parse", "HEAD"], root)
    return found.stdout.strip() or None if found.returncode == 0 else None


def changed_since(root: Path, commit: str | None) -> bool:
    """True when a watched file differs between `commit` and HEAD, or when git cannot say (no commit, a commit that is
    gone): then the gate must run."""
    if commit is None:
        return True
    diff = run(["git", "diff", "--name-only", commit, "HEAD"], root)
    return diff.returncode != 0 or any(line.strip().endswith(WATCHED) for line in diff.stdout.splitlines())


def record_path(kit: Path) -> Path | None:
    """Where the kit repository keeps the record, inside its git directory so it is never tracked; None when this is
    not a git checkout."""
    found = run(["git", "rev-parse", "--git-path", RECORD], kit)
    return kit / found.stdout.strip() if found.returncode == 0 and found.stdout.strip() else None


def read_record(path: Path | None) -> Record | None:
    """The last run's record; None when there is none. One that cannot be read, or has another shape, is a run that
    did not pass."""
    if path is None or not path.is_file():
        return None
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        commit, passed, session = found["commit"], found["passed"], found.get("session_commit")
    except (OSError, ValueError, KeyError, TypeError):
        return Record(None, False)
    if not all(isinstance(value, str) or value is None for value in (commit, session)) or not isinstance(passed, bool):
        return Record(None, False)
    return Record(commit, passed, session)


def write_record(path: Path | None, record: Record) -> None:
    """Replace the record in one step (a temporary file, then os.replace); a record that cannot be written blocks."""
    if path is None:
        return
    temporary = path.with_name(path.name + ".tmp")
    body = {"commit": record.commit, "passed": record.passed}
    if record.session_commit is not None:
        body["session_commit"] = record.session_commit
    try:
        temporary.write_text(json.dumps(body), encoding="utf-8")
        os.replace(temporary, path)
    except OSError as error:
        raise BlockedError(f"GATE RECORD NOT WRITTEN: {path}: {error}. Tell the owner.") from error


def unverified(kit: Path, root: Path, record: Record | None) -> bool:
    """True when the last gate run does not cover the commit now checked out. No record yet: nothing was ever run in
    this checkout, so a conversation that changed nothing is not held up."""
    if record is None:
        return False
    if not record.passed or changed_since(kit, record.commit):
        return True
    return root != kit and changed_since(root, record.session_commit)


def gate_root(root: Path) -> Path | None:
    """The repository whose gate judges this session: the nearest one with a manifest; None when the session's
    repository is not governed by the kit. A repository inside another, with no manifest around it, blocks."""
    kit = kit_root(root)
    if kit is None and git_top(root) == root and git_top(root.parent) is not None:
        raise BlockedError(f"NO KIT ROOT: {root} is a repository inside {git_top(root.parent)}, and no repository "
                           "around it has .automated-kit.json, so no gate can say this work is done.")
    return kit


def run_gate(kit: Path, root: Path, dirty: bool) -> None:
    """Run the gate, record its verdict, and block when it is red. The record is red while the gate runs, so a run
    that is cut off leaves no older green record behind."""
    path = record_path(kit)
    write_record(path, Record(None, False))
    gate = kit / "scripts" / "quality_report.py"
    if not gate.is_file():
        raise BlockedError(f"GATE MISSING: {gate} does not exist, so nothing can say this work is done. "
                           "Tell the owner.")
    result = run([sys.executable, str(gate), "--quick"], kit)
    # Uncommitted changes were in the tree, so the verdict covers no commit: HEAD alone was never gated.
    commit = None if dirty else head_id(kit)
    session = None if dirty or root == kit else head_id(root)
    write_record(path, Record(commit, result.returncode == 0, session))
    if result.returncode != 0:
        report = result.stdout[-6000:] + result.stderr[-2000:]
        raise BlockedError(f"GATE FAILED (python scripts/quality_report.py --quick):\n{report}")


def stop_if_red(event: dict[str, object]) -> None:
    """Run the gate when the stop needs it; raise BlockedError when the stop cannot be let through."""
    root = session_root(event)
    kit = gate_root(root)
    if kit is None:
        return
    load_manifest(kit)   # a damaged manifest blocks, whatever the tree holds
    dirty = something_changed(kit) or (root != kit and something_changed(root))
    if dirty or unverified(kit, root, read_record(record_path(kit))):
        run_gate(kit, root, dirty)


def block_what_crashed(kind: type[BaseException], value: BaseException, _trace: object) -> None:
    """Fail closed: a crash in this hook exits 1, which Claude Code lets through, so exit 2 with the cause instead."""
    print(f"stop_gate.py crashed ({kind.__name__}: {value}) and blocks what it cannot judge. Tell the owner.",
          file=sys.stderr)
    sys.stderr.flush()
    os._exit(2)


def main() -> None:
    """Run the gate and fail the stop when it is red."""
    try:
        event = json.load(sys.stdin)
    except ValueError:
        event = {}
    try:
        stop_if_red(event if isinstance(event, dict) else {})
    except KitConfigError as error:
        print(f"KIT CONFIG DAMAGED: {error}. The owner repairs the kit's files.", file=sys.stderr)
        sys.exit(2)
    except BlockedError as error:
        print(error, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    sys.excepthook = block_what_crashed
    main()

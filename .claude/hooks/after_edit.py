"""PostToolUse hook for Edit, Write and MultiEdit: lint the file that was just written.

A .py file goes to Ruff: its safe fixes are applied (import order, deprecated aliases, unused `noqa`, empty
f-strings: "the meaning and intent of your code will be retained"), then anything left comes back to Claude
through exit code 2. A .ts or .tsx file goes to the repository's own ESLint, with --fix, the same way. No formatter
runs here: the explanatory trailing comments are column-aligned on purpose. The rules come from the repository's
ruff.toml and eslint.config.mjs, at the tool versions .automated-kit.json pins (the same pins as the gate and CI), and
the repository is the one that holds the edited file (guardlib.guarded_root), never the one this file sits in.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from guardlib import guarded_root, language_of, load_manifest, tool_pin

ESLINT_SUFFIXES = (".ts", ".tsx", ".mts", ".cts")


def run(command: list[str], root: Path) -> subprocess.CompletedProcess[str]:
    """Run one command from the repository root and capture its output as text."""
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=root,
                              check=False)
    except OSError as error:
        print(f"Cannot lint: {command[0]} did not start ({error}). Install it (uv, or `npm ci`) and edit again.",
              file=sys.stderr)
        sys.exit(2)


def hand_back(found: subprocess.CompletedProcess[str]) -> None:
    """Show Claude what the linter left to fix by hand, and stop with exit code 2."""
    print((found.stdout or found.stderr)[-4000:], file=sys.stderr)
    sys.exit(2)


def lint_python(root: Path, manifest: dict[str, Any], path: str) -> None:
    """Ruff on one file: safe fixes first, then what is left."""
    config = root / "ruff.toml"
    if not config.is_file():
        return
    ruff = ["uvx", f"ruff@{tool_pin(manifest, 'RUFF')}", "check", "--config", str(config)]
    run([*ruff, "--fix", "--quiet", path], root)
    left = run([*ruff, path], root)
    if left.returncode != 0:
        hand_back(left)


def lint_typescript(root: Path, path: str) -> None:
    """The repository's ESLint on one file, fixing what it can."""
    eslint = shutil.which("eslint", path=str(root / "node_modules" / ".bin"))
    if eslint is None:
        print("ESLint is not installed in this checkout: run `npm ci`, then edit again.", file=sys.stderr)
        sys.exit(2)
    left = run([eslint, "--fix", "--no-warn-ignored", "--max-warnings", "0", path], root)
    if left.returncode != 0:
        hand_back(left)


def main() -> None:
    """Lint the edited file in the repository that holds it."""
    path = str(json.load(sys.stdin).get("tool_input", {}).get("file_path", ""))
    if not path or not os.path.exists(path):
        return
    root = guarded_root(path)
    manifest = load_manifest(root) if root else None
    if root is None or manifest is None:
        return
    language = language_of(path)
    if language == "python":
        lint_python(root, manifest, path)
    elif language == "typescript" and path.endswith(ESLINT_SUFFIXES):
        lint_typescript(root, path)


if __name__ == "__main__":
    main()

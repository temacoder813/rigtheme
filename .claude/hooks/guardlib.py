"""What the hooks share: which repository a hook guards, what the kit recorded for it, and the guardrail paths.

A hook never takes the repository root from where its own file sits (decision Q-12, F-HOOK-05). It takes the root
from the working tree it guards: the top level of the git repository that holds the edited file, or for a hook with
no file, the session's working directory, then CLAUDE_PROJECT_DIR. A second clone or a worktree of the repository is
therefore judged by its own files, with its own mode, guardrails and test record.

The hooks share this module, so there is one definition of "a guardrail path".
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MANIFEST = ".automated-kit.json"
GUARDRAILS = ".claude/hooks/guardrails.json"
MODE = ".claude/hooks/mode.json"
APPROVED_REQUIREMENTS = ".claude/hooks/approved_requirements.txt"
STATE = ".claude/tdd-state.json"
MODES = ("normal", "unattended")
TS_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")


class KitConfigError(Exception):
    """A file the kit wrote, and the hooks rely on, is missing or damaged."""


# --- which repository ----------------------------------------------------------------------------------------

GIT_TOP_TIMEOUT = 5.0   # seconds; it runs before the slice budget, and the two together stay under the hook's timeout


def git_top(start: Path) -> Path | None:
    """The top level of the working tree that holds `start` (a file or a folder, which need not exist yet)."""
    folder = start
    if ".git" in folder.parts:   # inside the git directory itself, where `git rev-parse` refuses to answer
        folder = Path(*folder.parts[:folder.parts.index(".git")])
    while not folder.is_dir():
        if folder.parent == folder:
            return None
        folder = folder.parent
    command = ["git", "-C", str(folder), "rev-parse", "--show-toplevel"]
    try:
        found = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False,
                               timeout=GIT_TOP_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    top = found.stdout.strip()
    return Path(top).resolve() if found.returncode == 0 and top else None


def _inside(path: Path, folder: Path) -> bool:
    return folder == path or folder in path.parents


def guarded_root(file_path: str) -> Path | None:
    """The repository an edit of this file belongs to: the file's own git top level, else CLAUDE_PROJECT_DIR when the
    file is inside it, else None (a file the kit has no say over)."""
    path = Path(file_path)
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()   # `..` segments and links, as relative_path resolves them, before the root is looked for
    top = git_top(path.parent)
    if top is not None:
        return top
    project = os.environ.get("CLAUDE_PROJECT_DIR")
    if project and _inside(path, Path(project).resolve()):
        return Path(project).resolve()
    return None


def kit_root(root: Path) -> Path | None:
    """The repository whose kit governs a working tree: the tree itself when it holds .automated-kit.json, else the
    nearest working tree around it that does; None when no working tree around it has one. Reads no manifest."""
    found: Path | None = root
    while found is not None:
        if (found / MANIFEST).is_file():
            return found
        found = git_top(found.parent)
    return None


def session_root(event: dict[str, Any]) -> Path:
    """The repository a session works in, for a hook with no file: the event's working directory, then
    CLAUDE_PROJECT_DIR, then the process's own."""
    candidates = [event.get("cwd"), os.environ.get("CLAUDE_PROJECT_DIR"), str(Path.cwd())]
    for candidate in candidates:
        if candidate:
            top = git_top(Path(str(candidate)))
            if top is not None:
                return top
    return Path(str(next(c for c in candidates if c))).resolve()


def relative_path(root: Path, file_path: str) -> str | None:
    """The file's path relative to the root with forward slashes; None when it resolves to outside the root."""
    path = Path(file_path)
    if not path.is_absolute():
        path = root / path
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:  # relative_to raises ValueError for a path outside the root
        return None


def language_of(path: str) -> str | None:
    """"python" for a .py file, "typescript" for a TypeScript or JavaScript one, else None."""
    if path.endswith(".py"):
        return "python"
    return "typescript" if path.endswith(TS_SUFFIXES) else None


# --- what the kit recorded -----------------------------------------------------------------------------------

def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise KitConfigError(f"{path} cannot be read ({type(error).__name__}: {error})") from error


def load_manifest(root: Path) -> dict[str, Any] | None:
    """The repository's .automated-kit.json; None when the kit does not govern this repository."""
    path = root / MANIFEST
    if not path.is_file():
        return None
    data = _read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("parameters"), dict):
        raise KitConfigError(f"{path} is damaged: it has no parameters")
    return data


def profile_dirs(manifest: dict[str, Any], kind: str) -> dict[str, str]:
    """Each profile's source or test folder (kind is "source_dirs" or "test_dirs")."""
    found = manifest["parameters"].get(kind)
    if not isinstance(found, dict):
        raise KitConfigError(f"{MANIFEST} has no {kind}")
    return {str(profile): str(folder) for profile, folder in found.items()}


def tool_pin(manifest: dict[str, Any], name: str) -> str:
    """The version a tool is pinned to, the same pin as the gate and the CI."""
    try:
        return str(manifest["tools"][name])
    except (KeyError, TypeError) as error:
        raise KitConfigError(f"{MANIFEST} pins no {name}") from error


def read_mode(root: Path) -> str:
    """"normal" (the owner is pairing) or "unattended". No mode file means normal; one that is damaged or names an
    unknown mode reads as unattended, the strict case."""
    path = root / MODE
    if not path.is_file():
        return "normal"
    try:
        mode = json.loads(path.read_text(encoding="utf-8")).get("mode")
    except (OSError, ValueError, AttributeError):
        return "unattended"
    return mode if mode in MODES else "unattended"


# --- the slice a branch builds ------------------------------------------------------------------------------

SLICE_BUDGET = 20.0   # seconds for all of slice_owned_paths; the protect hook's own timeout (30 s) lets an edit through


def _run_git(root: Path, deadline: float, *args: str) -> subprocess.CompletedProcess[bytes]:
    """`git -C root <args>` with what is left of the deadline (a time.monotonic() value) as its timeout; KitConfigError
    naming the cause when git cannot run, times out, or no time is left. Every pathspec is literal, so a folder name
    with glob characters is matched as written."""
    left = deadline - time.monotonic()
    if left <= 0:
        raise KitConfigError(f"git timed out: the slice's Owned paths were not read within {SLICE_BUDGET:g} s")
    command = ["git", "--literal-pathspecs", "-C", str(root), *args]
    try:
        return subprocess.run(command, capture_output=True, check=False, timeout=left)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise KitConfigError(f"git cannot be run ({type(error).__name__}: {error})") from error


def _git_output(root: Path, deadline: float, *args: str) -> str:
    """What `git -C root <args>` prints; KitConfigError naming the cause when it fails."""
    found = _run_git(root, deadline, *args)
    if found.returncode != 0:
        why = found.stderr.decode("utf-8", "replace").strip() or f"exit {found.returncode}"
        raise KitConfigError(f"git {' '.join(args)} failed ({why})")
    return found.stdout.decode("utf-8", "replace")


def _added_slice_folder(root: Path, deadline: float) -> str:
    """The one specs/<n> folder the branch adds against the merge base with origin/main."""
    if _run_git(root, deadline, "rev-parse", "--verify", "--quiet", "origin/main").returncode != 0:
        raise KitConfigError("origin/main is missing")
    base = _git_output(root, deadline, "merge-base", "HEAD", "origin/main").strip()
    added = _git_output(root, deadline, "diff", "--no-renames", "--name-only", "--diff-filter=A", base, "HEAD",
                        "--", "specs/").splitlines()
    folders = sorted({"/".join(parts[:2]) for parts in (line.strip().split("/") for line in added) if len(parts) > 2})
    if not folders:
        raise KitConfigError("the branch adds no specs/<n>/ folder")
    if len(folders) > 1:
        raise KitConfigError(f"the branch adds several specs/<n>/ folders ({', '.join(folders)})")
    return folders[0]


def _owned_items(text: str) -> list[str]:
    """The `- item` lines of the first `## Owned paths` section, backticks stripped, with forward slashes. The section
    ends at the next heading and a later one adds nothing; a TECH.md with no such section yields no items."""
    items: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("#"):
            if inside:
                break
            inside = line.strip().lower() == "## owned paths"
        elif inside and line.startswith("- "):
            item = line[2:].strip().replace("`", "").replace("\\", "/")
            if item:
                items.append(item)
    return items


def slice_owned_paths(root: Path) -> tuple[str, list[str]]:
    """The slice a branch builds: the TECH.md of the one specs/<n>/ the branch adds against its merge base with
    origin/main (its path relative to the root), and the Owned paths that file lists as HEAD has it, so an uncommitted
    edit cannot widen them. KitConfigError names the cause when git fails or runs out of its shared 20 s, origin/main is
    missing, no folder or several are added, or the TECH.md is missing at HEAD, differs from HEAD or is unreadable."""
    deadline = time.monotonic() + SLICE_BUDGET
    tech = f"{_added_slice_folder(root, deadline)}/TECH.md"
    if not _git_output(root, deadline, "ls-tree", "--name-only", "HEAD", "--", tech).strip():
        raise KitConfigError(f"{tech} is missing")
    shown = _run_git(root, deadline, "show", f"HEAD:{tech}")
    if shown.returncode != 0:
        why = shown.stderr.decode("utf-8", "replace").strip() or f"exit {shown.returncode}"
        raise KitConfigError(f"git show HEAD:{tech} failed ({why})")
    if (root / tech).exists():
        same = _run_git(root, deadline, "diff", "--quiet", "HEAD", "--", tech)
        if same.returncode == 1:
            raise KitConfigError(f"{tech} differs from HEAD")
        if same.returncode != 0:
            raise KitConfigError(f"git diff --quiet HEAD failed ({same.stderr.decode('utf-8', 'replace').strip()})")
    try:
        text = shown.stdout.decode("utf-8")
    except ValueError as error:
        raise KitConfigError(f"{tech} cannot be read ({type(error).__name__}: {error})") from error
    return tech, _owned_items(text)


# --- guardrail paths -----------------------------------------------------------------------------------------

def _glob(pattern: str) -> str:
    """A path glob as a regular expression: * and ? stay inside one folder name, ** crosses folders."""
    out = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            out.append(".*")
            index += 2
        elif pattern[index] == "*":
            out.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            out.append("[^/]")
            index += 1
        else:
            out.append(re.escape(pattern[index]))
            index += 1
    return "".join(out)


def matches(pattern: str, rel: str) -> bool:
    """Whether a repository-relative path falls under a guardrail pattern. Case does not matter, because the
    machines that edit the repository do not all tell `.Claude` from `.claude`.

    - A pattern with no slash, such as `CLAUDE.md` or `*.lock`, names a file or folder at any depth.
    - A trailing slash, such as `.github/`, names a folder; with no other slash it is a folder at any depth.
    - Any other slash anchors the pattern to the repository root: `data/policy.yaml`, `src/app/oracle/`.
    """
    path = rel.lower().strip("/")
    text = pattern.lower()
    folder_only = text.endswith("/")
    text = text.rstrip("/")
    expression = _glob(text)
    if "/" in text:
        return re.fullmatch(f"{expression}(?:/.*)?", path) is not None
    names = path.split("/")
    names = names[:-1] if folder_only else names
    return any(re.fullmatch(expression, name) for name in names)


@dataclass(frozen=True)
class Guardrails:
    """The paths an agent never rewrites: the philosophy's core list, the kit's own files, and the project's."""

    entries: tuple[tuple[str, str], ...]   # (pattern, what it protects)

    @classmethod
    def load(cls, root: Path) -> Guardrails:
        """Read .claude/hooks/guardrails.json; a missing or damaged file is an error, never an empty list."""
        data = _read_json(root / GUARDRAILS)
        try:
            entries = [(path, str(group["what"])) for group in data["core"] for path in group["paths"]]
            entries += [(path, "a file of the automated kit") for path in data["kit"]]
            entries += [(path, "a guardrail of this project") for path in data["project"]]
        except (KeyError, TypeError) as error:
            raise KitConfigError(f"{root / GUARDRAILS} is damaged ({type(error).__name__}: {error})") from error
        return cls(tuple(entries))

    def why(self, rel: str) -> str | None:
        """What the first matching pattern protects, or None when the path is not a guardrail."""
        for pattern, what in self.entries:
            if matches(pattern, rel):
                return what
        return None

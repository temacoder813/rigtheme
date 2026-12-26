"""Records what 0.3.2 does into reference/, and compares a fresh record with what is there (specs/4).

`record` writes reference/colors.json, rotation.json, lights.json and SHA256SUMS. `verify` writes nothing: it exits 0
when a fresh record agrees, 1 with the differences when it does not, and 2 when 0.3.2 could not be run. 0.3.2 runs in
a process and an environment of its own, from an export of the commit that reference/baseline.json pins.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import NoneType
from typing import IO, Any, Protocol

from rigtheme.core.errors import RigThemeError

REFERENCE = "reference"
STAGING = ".reference-new"                     # at the repository's root; never staged
BASELINE, LOCK, SUMS = "baseline.json", "old-program.lock", "SHA256SUMS"
COLORS, ROTATION, LIGHTS = "colors.json", "rotation.json", "lights.json"
RECORDED = (COLORS, ROTATION, LIGHTS)

# The longest each step may wait on something outside, in seconds.
FETCH_SECONDS, EXPORT_SECONDS, ENVIRONMENT_SECONDS, RUN_SECONDS = 120, 60, 300, 120

SHOWN = 20             # differences printed
OUTPUT_LINES = 20      # of a failed program's output


@dataclass(frozen=True)
class _Mapping:
    """The shape of a JSON object with any keys, each value of one shape."""

    item: object


# A shape is: a tuple of the types a value may have, a one-item list (every item of a list), a dict (exactly these
# keys) or a _Mapping.
_TEXT, _WHOLE, _NUMBER = (str,), (int,), (int, float)
_SHAPES: dict[str, object] = {
    COLORS: {"looks": [{"id": _TEXT, "name": _TEXT, "color": _TEXT, "themes": [_TEXT]}], "replaced": _Mapping(_TEXT)},
    ROTATION: {"runs": [{"name": _TEXT, "start": _Mapping([_TEXT]), "themes": [_TEXT], "steps": [(str, NoneType)]}]},
    LIGHTS: {"frames": [{"effect": _TEXT, "role": _TEXT, "lights": _WHOLE, "speed": _NUMBER, "time": _NUMBER,
                         "colors": _TEXT}]},
}
_FRAME_FIELDS = ("effect", "role", "lights", "speed", "time")          # what names a frame
_BASELINE_KEYS = {"repository", "branch", "commit", "python", "suite"}
_BASELINE_FORMS = {"commit": r"[0-9a-f]{40}", "branch": r"[A-Za-z0-9][\w./-]*", "python": r"\d+\.\d+\.\d+"}


class ReferenceRunError(RigThemeError):
    """0.3.2 could not be run: the step that failed and what it printed."""

    def __init__(self, step: str, output: str) -> None:
        super().__init__(f"{step}: {output}")
        self.step = step
        self.output = output


class Runner(Protocol):
    """Runs one program to its end within a time limit."""

    def __call__(self, command: list[str], *, cwd: Path, env: dict[str, str],
                 timeout: float) -> subprocess.CompletedProcess[str]:
        """The exit code and the text of both streams; subprocess.TimeoutExpired or OSError when there is none."""
        ...


@dataclass(frozen=True)
class _Baseline:
    """What baseline.json pins."""

    commit: str
    branch: str
    python: str


class _Step:
    """The commands of one step, which share the step's time limit."""

    def __init__(self, name: str, limit: int, *, runner: Runner, cwd: Path) -> None:
        self._name, self._limit, self._runner, self._cwd = name, limit, runner, cwd
        self._ends = time.monotonic() + limit

    def call(self, command: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        """Run one command, whatever its exit code."""
        try:
            return self._runner(command, cwd=self._cwd, env=env, timeout=self._ends - time.monotonic())
        except subprocess.TimeoutExpired as error:
            raise ReferenceRunError(self._name, f"no end within {self._limit} seconds") from error
        except OSError as error:
            raise ReferenceRunError(self._name, str(error)) from error

    def run(self, command: list[str], env: dict[str, str]) -> str:
        """Run one command that must succeed; what it wrote to its output."""
        done = self.call(command, env)
        if done.returncode != 0:
            raise ReferenceRunError(self._name, _tail(f"{done.stdout}\n{done.stderr}"))
        return done.stdout


def run_command(command: list[str], *, cwd: Path, env: dict[str, str],
                timeout: float) -> subprocess.CompletedProcess[str]:
    """The real Runner. The program is ended when the time limit passes."""
    # Into files, not pipes: a program's own child that outlives it would hold a pipe open past the time limit.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as errors:
        done = subprocess.run(command, cwd=cwd, env=env, timeout=timeout, stdin=subprocess.DEVNULL,
                              stdout=out, stderr=errors)
        return subprocess.CompletedProcess(command, done.returncode, _text_of(out), _text_of(errors))


def compare(recorded: dict[str, Any], now: dict[str, Any]) -> list[str]:
    """Each difference between the recorded documents, by file name, and a fresh record. A file that `recorded` does
    not hold is not compared."""
    comparers = {COLORS: _compare_colors, ROTATION: _compare_rotation, LIGHTS: _compare_lights}
    return [line for name, differ in comparers.items() if name in recorded
            for line in differ(recorded[name], now[name])]


def record(repo: Path, *, runner: Runner) -> None:
    """Run 0.3.2 and write what it does into the repository's reference/."""
    staging = repo / STAGING
    if staging.exists():
        shutil.rmtree(staging)
    now = _run_old_program(repo, runner)
    folder = repo / REFERENCE
    staging.mkdir()
    for name in RECORDED:
        (staging / name).write_bytes((json.dumps(now[name], indent=2, sort_keys=True) + "\n").encode())
    (staging / SUMS).write_bytes(_sums(folder, staging).encode())
    for name in (*RECORDED, SUMS):             # SHA256SUMS last: a record stopped halfway fails the hash test
        (staging / name).replace(folder / name)
    staging.rmdir()


def verify(repo: Path, *, runner: Runner) -> list[str]:
    """Run 0.3.2 again and return how what it does differs from the repository's reference/."""
    now = _run_old_program(repo, runner)
    recorded, differences = {}, []
    for name in RECORDED:
        try:
            recorded[name] = _recorded_document(repo / REFERENCE / name)
        except FileNotFoundError:
            differences.append(f"{name}: missing")
        except (OSError, ValueError):
            differences.append(f"{name}: cannot be read")
    return differences + compare(recorded, now)


def _run_old_program(repo: Path, runner: Runner) -> dict[str, Any]:
    """The three documents as 0.3.2 gives them now, by file name."""
    baseline = _baseline(repo / REFERENCE / BASELINE)
    lock = repo / REFERENCE / LOCK
    _require_readable(lock)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        work = Path(folder)
        _fetch(repo, baseline, _Step("fetch", FETCH_SECONDS, runner=runner, cwd=work))
        export = _export(repo, baseline, _Step("export", EXPORT_SECONDS, runner=runner, cwd=work), work)
        python = _environment(lock, baseline, _Step("environment", ENVIRONMENT_SECONDS, runner=runner, cwd=work), work)
        output = _child_output(python, export, _Step("run", RUN_SECONDS, runner=runner, cwd=work), work)
    now = _read_output(output)
    _check(now)
    return now


def _baseline(path: Path) -> _Baseline:
    """The pinned commit, its branch and the Python version, or a ReferenceRunError that names the file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ReferenceRunError(path.name, "missing") from error
    except (OSError, ValueError) as error:
        raise ReferenceRunError(path.name, "cannot be read") from error
    if not isinstance(data, dict) or data.keys() != _BASELINE_KEYS or not all(
            isinstance(data[key], str) and re.fullmatch(form, data[key]) for key, form in _BASELINE_FORMS.items()):
        raise ReferenceRunError(path.name, "cannot be read")
    return _Baseline(data["commit"], data["branch"], data["python"])


def _require_readable(path: Path) -> None:
    try:
        path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ReferenceRunError(path.name, "missing") from error
    except (OSError, ValueError) as error:
        raise ReferenceRunError(path.name, "cannot be read") from error


def _fetch(repo: Path, baseline: _Baseline, step: _Step) -> None:
    """Fetch the pinned commit when the clone lacks it."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}    # a fetch that wants a password fails instead of waiting
    git = ["git", "-C", str(repo)]
    if step.call([*git, "cat-file", "-e", f"{baseline.commit}^{{commit}}"], env).returncode != 0:
        step.run([*git, "fetch", "origin", baseline.branch], env)


def _export(repo: Path, baseline: _Baseline, step: _Step, work: Path) -> Path:
    """The folder that holds the pinned commit's files."""
    archive, export = work / "export.tar", work / "export"
    step.run(["git", "-C", str(repo), "archive", "--format=tar", f"--output={archive}", baseline.commit],
             dict(os.environ))
    try:
        with tarfile.open(archive) as tar:
            tar.extractall(export, filter="data")
    except (tarfile.TarError, OSError) as error:
        raise ReferenceRunError("export", str(error)) from error
    return export


def _environment(lock: Path, baseline: _Baseline, step: _Step, work: Path) -> Path:
    """The Python of a new environment that holds what the lock names."""
    folder = work / "environment"
    step.run(["uv", "venv", "--python", baseline.python, str(folder)], dict(os.environ))
    step.run(["uv", "pip", "install", "--python", str(folder), "--require-hashes", "--no-deps", "-r", str(lock)],
             dict(os.environ))
    return folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _child_output(python: Path, export: Path, step: _Step, work: Path) -> str:
    """What old_program.py printed, run with an empty RigTheme folder of its own."""
    home = work / "home"
    home.mkdir()
    env = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}   # it names the new rigtheme
    env["RIGTHEME_HOME"] = str(home)
    program = Path(__file__).with_name("old_program.py")
    return step.run([str(python), "-P", str(program), str(export)], env)


def _read_output(output: str) -> dict[str, Any]:
    try:
        data = json.loads(output)
        if not isinstance(data, dict):
            raise ValueError("not an object")
        return {name: _document(name, data.get(name.removesuffix(".json"))) for name in RECORDED}
    except ValueError as error:
        raise ReferenceRunError("read", _tail(output)) from error


def _check(now: dict[str, Any]) -> None:
    """Refuse a value outside its range: a channel that is not 0 to 255, a theme that is not in its run."""
    for frame in now[LIGHTS]["frames"]:
        if not _channels_fit(frame):
            raise ReferenceRunError("check", f"{_frame_name(_frame_key(frame))}: a channel is not 0 to 255")
    for run in now[ROTATION]["runs"]:
        for theme in run["steps"]:
            if theme is not None and theme not in run["themes"]:
                raise ReferenceRunError("check", f"run {run['name']}: {theme} is not a theme of the run")


def _recorded_document(path: Path) -> dict[str, Any]:
    """One recorded file; OSError or ValueError when it cannot be used."""
    document = _document(path.name, json.loads(path.read_text(encoding="utf-8")))
    if path.name == LIGHTS and not all(_channels_fit(frame) for frame in document["frames"]):
        raise ValueError("a frame's colors are not one RRGGBB for each light")
    return document


def _document(name: str, data: object) -> dict[str, Any]:
    """The data as the document `name`, or ValueError when it has another shape or names one thing twice."""
    if not (isinstance(data, dict) and _fits(data, _SHAPES[name])):
        raise ValueError(f"{name} has another shape")
    keys: dict[str, Callable[[], list[Any]]] = {
        COLORS: lambda: [row["id"] for row in data["looks"]],
        ROTATION: lambda: [run["name"] for run in data["runs"]],
        LIGHTS: lambda: [_frame_key(frame) for frame in data["frames"]],
    }
    named = keys[name]()
    if len(set(named)) != len(named):
        raise ValueError(f"{name} names one thing twice")
    return data


def _fits(value: object, shape: object) -> bool:
    if isinstance(shape, dict):
        return (isinstance(value, dict) and value.keys() == shape.keys()
                and all(_fits(value[key], item) for key, item in shape.items()))
    if isinstance(shape, list):
        return isinstance(value, list) and all(_fits(item, shape[0]) for item in value)
    if isinstance(shape, _Mapping):
        return isinstance(value, dict) and all(_fits(item, shape.item) for item in value.values())
    return isinstance(shape, tuple) and type(value) in shape      # by exact type: a bool is not a number


def _channels_fit(frame: dict[str, Any]) -> bool:
    return re.fullmatch(f"(?:[0-9A-F]{{6}}){{{max(frame['lights'], 0)}}}", frame["colors"]) is not None


def _frame_key(frame: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(frame[field] for field in _FRAME_FIELDS)


def _frame_name(key: tuple[Any, ...]) -> str:
    return " ".join(f"{field}={value}" for field, value in zip(_FRAME_FIELDS, key, strict=True))


def _compare_keyed(recorded: dict[Any, Any], now: dict[Any, Any], label: Callable[[Any], str],
                   differ: Callable[[Any, Any, Any], list[str]]) -> list[str]:
    """What is on one side only, then what `differ` finds in each thing both sides have."""
    lines = [f"{label(key)}: missing" for key in recorded if key not in now]
    lines += [f"{label(key)}: not expected" for key in now if key not in recorded]
    for key, value in recorded.items():
        if key in now:
            lines += differ(key, value, now[key])
    return lines


def _unequal(label: str, recorded: object, now: object) -> list[str]:
    return [] if recorded == now else [f"{label}: recorded {_shown(recorded)}, now {_shown(now)}"]


def _shown(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value)


def _compare_colors(recorded: dict[str, Any], now: dict[str, Any]) -> list[str]:
    before = {row["id"]: row for row in recorded["looks"]}
    after = {row["id"]: row for row in now["looks"]}
    order_before = [key for key in before if key in after]
    order_after = [key for key in after if key in before]

    def differ(key: str, old: dict[str, Any], new: dict[str, Any]) -> list[str]:
        label = f"colors: looks.{key}"
        lines = [line for field in ("name", "color", "themes")
                 for line in _unequal(f"{label}.{field}", old[field], new[field])]
        # The order of the looks is the order the rotation takes them in.
        return lines + _unequal(f"{label}.position", order_before.index(key) + 1, order_after.index(key) + 1)

    return (_compare_keyed(before, after, lambda key: f"colors: looks.{key}", differ)
            + _compare_keyed(recorded["replaced"], now["replaced"], lambda color: f"colors: replaced.{color}",
                             lambda color, old, new: _unequal(f"colors: replaced.{color}", old, new)))


def _compare_rotation(recorded: dict[str, Any], now: dict[str, Any]) -> list[str]:
    def differ(name: str, old: dict[str, Any], new: dict[str, Any]) -> list[str]:
        label = f"rotation: run {name}"
        lines = _unequal(f"{label} start", old["start"], new["start"])
        lines += _unequal(f"{label} themes", old["themes"], new["themes"])
        return lines + _compare_keyed(dict(enumerate(old["steps"], 1)), dict(enumerate(new["steps"], 1)),
                                      lambda number: f"{label} step {number}",
                                      lambda number, a, b: _unequal(f"{label} step {number}", a, b))

    return _compare_keyed({run["name"]: run for run in recorded["runs"]}, {run["name"]: run for run in now["runs"]},
                          lambda name: f"rotation: run {name}", differ)


def _compare_lights(recorded: dict[str, Any], now: dict[str, Any]) -> list[str]:
    """Frames match when every channel is within 1: rounding can differ by one step between Windows and Linux."""
    def differ(key: tuple[Any, ...], old: str, new: str) -> list[str]:
        lines = []
        for light, start in enumerate(range(0, len(old), 6)):
            before, after = old[start:start + 6], new[start:start + 6]
            if any(abs(a - b) > 1 for a, b in zip(bytes.fromhex(before), bytes.fromhex(after), strict=True)):
                lines.append(f"lights: {_frame_name(key)} light {light}: recorded {before}, now {after}")
        return lines

    return _compare_keyed({_frame_key(frame): frame["colors"] for frame in recorded["frames"]},
                          {_frame_key(frame): frame["colors"] for frame in now["frames"]},
                          lambda key: f"lights: {_frame_name(key)}", differ)


def _sums(folder: Path, staging: Path) -> str:
    """SHA256SUMS for reference/ as it will be: the files it has, with the newly recorded ones from `staging`."""
    files = {path.name: path for path in folder.iterdir() if path.is_file() and path.name != SUMS}
    files |= {name: staging / name for name in RECORDED}
    return "".join(f"{_digest(files[name])}  {name}\n" for name in sorted(files))


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _tail(output: str) -> str:
    return "\n".join(output.strip().splitlines()[-OUTPUT_LINES:])


def _text_of(stream: IO[bytes]) -> str:
    stream.seek(0)
    return stream.read().decode("utf-8", errors="replace")


def main(argv: list[str], *, runner: Runner = run_command) -> int:
    """`record` or `verify`; returns the exit code."""
    parser = argparse.ArgumentParser(prog="python -m rigtheme.devtools.reference",
                                     description="Record what 0.3.2 does, or compare it with the record.")
    parser.add_argument("command", choices=("record", "verify"))
    parser.add_argument("--repo", type=Path, default=Path(), metavar="DIR", help="default: the current folder")
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    try:
        if args.command == "record":
            record(repo, runner=runner)
            return 0
        differences = verify(repo, runner=runner)
    except ReferenceRunError as error:
        print(f"reference: {error}", file=sys.stderr)
        return 2
    if not differences:
        print("reference: ok")
        return 0
    for line in differences[:SHOWN]:
        print(line)
    print(f"reference: {len(differences)} differences")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

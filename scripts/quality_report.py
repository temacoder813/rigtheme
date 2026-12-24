"""One report from the whole quality toolchain, for every profile this repository has; the --quick part is the gate.

    python scripts/quality_report.py                 # every check, the slow ones too, then the advisory tools
    python scripts/quality_report.py --quick         # the fast checks, which .claude/hooks/stop_gate.py runs
    python scripts/quality_report.py --profile python --only ruff --only pytest   # named checks, as the bench runs them
    python scripts/quality_report.py --list-checks   # one `<profile>/<name>` and its heading title a line; runs nothing

Python profile, all blocking: Ruff, basedpyright, pytest under coverage, coverage (the critical paths at every line
and branch, and a floor of 75 percent for the whole source), the suite time (the tests not marked slow, timed without
coverage across the cores; measured and printed with the ten slowest files, never gated on the time), import-linter
(the dependency direction in .claude/rules/architecture.md; and, when .automated-kit.json names a fakes package, that
only the tests and the composition root import it), deptry (requirements.txt matches the imports), the .env.example
check (every name the source reads from the environment is listed there), the boundaries check (files, the environment
and the clock are touched only in the modules .automated-kit.json lists as entry points and adapters), complexipy (no
function over cognitive complexity 15) and the domain-classes check (a class vulture reports unused in a module
.automated-kit.json lists as a domain module). The suite time check fails only when the timing run itself fails (pytest
exit 1, 5 or another error), in --quick and in the full gate alike. TypeScript profile, all blocking: ESLint,
`tsc --strict`, Vitest under coverage, coverage (the critical paths at every line and branch, and the same floor for the
whole source, from the Vitest summary), and Playwright (slow, so not in --quick). Advisory, not in --quick: vulture;
only its unused classes in the listed domain modules block, through domain-classes.

Coverage (decisions Q-43 and Q-60, F-TEST-08): every line and branch of the critical paths must be covered, and the
whole source the coverage tool measures must have at least 75 percent of its lines and at least 75 percent of its
branches covered, each rounded down; there is no ratchet and no other figure is gated. The floor is judged even when no
critical path is named, from coverage.py's JSON totals for Python and from the `total` of Vitest's
coverage-summary.json for TypeScript; a source with nothing counted passes. A critical path is named in
parameters.critical_paths of .automated-kit.json or in the `## Critical paths` or `### Critical paths` section of a
specs/<n>/TECH.md: a Python module, a package, or a function or method with a colon (pantry.stages.rules:decide,
pantry.stages.rules:Rule.apply), or a TypeScript file under the source folder; a TECH.md item may also be written
`<file> (<name>, ...)`, a file and the functions it holds. A TECH.md item the gate cannot read is printed as
ignored; a TECH.md that cannot be opened fails the check. A path in a TECH.md that is no longer in the source is
printed as ignored; one in the manifest that is not in the source fails. With no path named, only the floor is judged.
Each run writes coverage-summary/<profile>.json with the figures of the named paths and of the floor.

Tools run at the pins in .automated-kit.json, the same pins as the hooks and CI; Python tools through uvx, JavaScript
tools from node_modules (npm ci). pytest and coverage run in the project's .venv when there is one, so a package
installed on this machine for other work never reaches the gate. There is no baseline: every finding is fixed, never
listed. Every check runs even after one fails, so one run shows everything that is red.

A selection that matches nothing is red, never a quiet pass: a --profile that names no profile of the repository, an
--only that names no check of the selected profiles, or --quick, --profile and --only together leaving no check. A
repository with no checks yet (no flag given) still passes.
"""
from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / ".automated-kit.json"
VENV_PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
COMPLEXITY_LIMIT = 15
ENV_EXAMPLE = ".env.example"
COVERAGE_FLOOR = 75   # percent of the whole source's lines and of its branches, each rounded down (F-TEST-08, Q-60)
SLOWEST_FILES = 10
BUDGET_OUTPUT_TAIL = 2000   # of pytest's own output when the timing run fails, so the time line survives TAIL
TAIL = 3000
ANSI = re.compile(chr(27) + r"\[[0-9;]*m")   # a tool that colours its output anyway
DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)s\s+(?:setup|call|teardown)\s+(\S.*?)\s*$")   # `0.01s call  tests/a.py::t`
PASSED = (0,)   # the exit code of a timing run that finished
NO_TEST_TIMED = 5   # pytest's exit code when no test was collected or selected
EXIT_5_LINE = "no test was timed (pytest exit 5): every test is marked slow, or none was collected"
EXIT_1_LINE = ("the timing run ended in pytest exit 1 (a failed test, a collection error or a lost worker): "
               "its time does not count")
MODULE_KEYS = ("fakes_packages", "composition_roots", "boundary_modules",
               "domain_modules")   # the manifest's module-name lists
FAKES_HEADING = "fakes package contract (parameters.fakes_packages; A-MOCK-02, A-MODEL-06):"
FAKES_CONTRACT_NAME = "Only the tests and the composition root import the fakes package (A-MOCK-02, A-MODEL-06)"
CRITICAL_HEADING = re.compile(r"^(#{2,3})\s+Critical paths\s*$")   # the section of a specs/<n>/TECH.md that names them
CRITICAL_ITEM = re.compile(r"^-\s+(\S.*?)\s*$")   # one `- <path>` line of it
PYTHON_PATH = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*(?::[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)?")   # pkg.mod[:Class.fn]
TYPESCRIPT_SUFFIXES = (".ts", ".tsx", ".js", ".jsx")
CRITICAL_FILE = re.compile(r"(\S+)(?:\s+\((.*)\))?")   # `<file>` or `<file> (<name>, ...)`
MODULE_PART = re.compile(r"[A-Za-z_]\w*")   # one folder or file name of a module's dotted name
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")   # a function, or Class.method
NO_FORM = "in no form this repository's profiles read"
MANIFEST_SOURCE = f"{MANIFEST.name} (parameters.critical_paths)"
CRITICAL_NOTHING = "no critical paths are named (parameters.critical_paths or specs/*/TECH.md): nothing to check"
FAKES_NOTHING = "nothing outside the fakes package and the composition root to check"
DOMAIN_NOTHING = "no domain modules are named (parameters.domain_modules): vulture stays advisory"
VULTURE_MIN_CONFIDENCE = "60"
UNUSED_CLASS = re.compile(r"^(?P<path>.+?):(?P<line>\d+): unused class '(?P<name>[^']+)' \(\d+% confidence\)\s*$")
BOUNDARIES_NOTHING = "no entry points or adapters are named (parameters.boundary_modules): nothing to check"
FILE_FUNCTIONS = frozenset({
    "io.open", "os.remove", "os.unlink", "os.rename", "os.replace", "os.mkdir", "os.makedirs", "os.rmdir",
    "os.removedirs", "os.listdir", "os.scandir", "os.walk", "os.path.exists", "os.path.isfile", "os.path.isdir",
    "os.path.getsize", "glob.glob", "glob.iglob"})
FILE_PACKAGES = ("shutil.", "tempfile.")   # any call of these modules
FILE_METHODS = frozenset({"open", "read_text", "write_text", "read_bytes", "write_bytes", "mkdir", "unlink", "rmdir",
                          "touch", "rename", "iterdir", "glob", "rglob", "exists", "is_file", "is_dir"})
ZIP_ARCHIVE = "zipfile.ZipFile"   # the one class whose .open() reads a member, not a file on disk
BYTES_BUFFER = "io.BytesIO"       # the bytes a ZipFile may be opened over without touching a file
ENVIRONMENT_NAMES = frozenset({"os.environ", "os.environb"})
ENVIRONMENT_FUNCTIONS = frozenset({"os.getenv", "os.getenvb", "os.putenv", "os.unsetenv"})
CLOCK_FUNCTIONS = frozenset({
    "time.time", "time.time_ns", "time.monotonic", "time.monotonic_ns", "time.perf_counter", "time.perf_counter_ns",
    "time.process_time", "time.process_time_ns", "time.sleep", "time.localtime", "time.gmtime", "time.ctime",
    "time.asctime", "datetime.datetime.now", "datetime.datetime.utcnow", "datetime.datetime.today",
    "datetime.date.today"})


def module_names(parameters: Mapping[str, object], key: str) -> tuple[str, ...]:
    """The list of module names under one key of the manifest's parameters; an absent key is none."""
    found = parameters.get(key, [])
    if not isinstance(found, list) or not all(isinstance(name, str) for name in found):
        raise ValueError(f"parameters.{key} must be a list of strings")
    return tuple(found)


@dataclass(frozen=True)
class Setup:
    """What the checks need to know about this repository."""

    root: Path
    profiles: tuple[str, ...]
    source: dict[str, str]
    tests: dict[str, str]
    tools: dict[str, str]
    python: str
    summary_dir: Path
    modules: dict[str, tuple[str, ...]] = field(default_factory=dict)   # MODULE_KEYS -> the names the manifest lists
    critical: tuple[str, ...] = ()   # parameters.critical_paths

    @classmethod
    def load(cls, root: Path) -> Setup:
        """Read .automated-kit.json; the project's own .venv is the Python when there is one."""
        try:
            manifest = json.loads((root / ".automated-kit.json").read_text(encoding="utf-8"))
            parameters = manifest["parameters"]
            return cls(root, tuple(manifest["profiles"]), parameters["source_dirs"], parameters["test_dirs"],
                       manifest["tools"], str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable,
                       root / "coverage-summary", {key: module_names(parameters, key) for key in MODULE_KEYS},
                       module_names(parameters, "critical_paths"))
        except (OSError, ValueError, KeyError) as error:
            reason = f"{type(error).__name__}: {error}"
            raise SystemExit(f"quality_report: cannot read .automated-kit.json ({reason})") from error


@dataclass(frozen=True)
class Outcome:
    """What one check printed, and whether it passed."""

    passed: bool
    output: str
    code: int | None = None   # the process's exit code; None when the command could not start


@dataclass(frozen=True)
class Check:
    """One named check of a profile."""

    name: str
    title: str
    run: Callable[[Setup], Outcome]
    needs_source: bool = False
    slow: bool = False


def execute(setup: Setup, command: Sequence[str], env: dict[str, str] | None = None) -> Outcome:
    """Run one command from the repository root; its combined output and exit code, and passed when it exits 0."""
    env = {**os.environ, "NO_COLOR": "1", **(env or {})}   # plain text, so a log and a pull request read cleanly
    try:
        done = subprocess.run(list(command), cwd=setup.root, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, check=False)
    except OSError as error:
        return Outcome(False, f"cannot run {command[0]}: {error}")
    return Outcome(done.returncode == 0, ANSI.sub("", done.stdout + done.stderr).strip(), done.returncode)


def uvx(setup: Setup, tool: str, *args: str, env: dict[str, str] | None = None) -> Outcome:
    """Run a Python tool at its pin through uvx."""
    return execute(setup, ["uvx", f"{tool.lower()}@{setup.tools[tool]}", *args], env)


def node_tool(setup: Setup, name: str, *args: str) -> Outcome:
    """Run a tool from node_modules/.bin; a missing one says to run npm ci instead of passing."""
    found = shutil.which(name, path=str(setup.root / "node_modules" / ".bin"))
    if found is None:
        return Outcome(False, f"{name} is not installed in this checkout: run `npm ci`")
    return execute(setup, [found, *args])


# --- Python --------------------------------------------------------------------------------------------------

def check_ruff(setup: Setup) -> Outcome:
    """Lint with Ruff (ruff.toml)."""
    return uvx(setup, "RUFF", "check", ".", "--statistics")


def check_basedpyright(setup: Setup) -> Outcome:
    """Type-check with basedpyright (pyrightconfig.json) against the project's own Python."""
    return uvx(setup, "BASEDPYRIGHT", "--pythonpath", setup.python)


def check_pytest(setup: Setup) -> Outcome:
    """Run the tests under coverage (pytest.ini, .coveragerc)."""
    return execute(setup, [setup.python, "-m", "coverage", "run", "-m", "pytest", "-q"])


def slowest_files(output: str) -> list[tuple[str, float]]:
    """The test files of pytest's durations section with their seconds (setup, call and teardown summed), slowest
    first and at most SLOWEST_FILES; a line before the section or not shaped like a duration is skipped."""
    seconds: dict[str, float] = {}
    in_section = False
    for line in output.splitlines():
        if "slowest durations" in line:
            in_section = True
        found = DURATION.match(line) if in_section else None
        if found:
            path = found.group(2).split("::", 1)[0]
            seconds[path] = seconds.get(path, 0.0) + float(found.group(1))
    return sorted(seconds.items(), key=lambda item: (-item[1], item[0]))[:SLOWEST_FILES]


def budget_outcome(seconds: float, output: str, code: int | None) -> Outcome:
    """Report a timing run: the time is measured, never judged, so a run that finished always passes; a run that timed
    no test (exit 5) fails with a line that says so; a run that ended in exit 1 (a failed test, a collection error or a
    lost worker under xdist) and any other code (a run that could not start, a usage error) fail whatever the time,
    with the end of pytest's own output."""
    time_line = (f"suite time: {seconds:.1f} s for the tests not marked slow, across the cores; "
                 "measured, not gated")
    if code == 1:
        return Outcome(False, f"{time_line}\n{EXIT_1_LINE}\n{output[-BUDGET_OUTPUT_TAIL:]}", code)
    if code == NO_TEST_TIMED:
        return Outcome(False, f"{time_line}\n{EXIT_5_LINE}", code)
    if code not in PASSED:
        return Outcome(False, f"{time_line}\n{output[-BUDGET_OUTPUT_TAIL:]}", code)
    files = slowest_files(output)
    listing = [f"  {taken:.2f} s  {path}" for path, taken in files]
    lines = [time_line, "slowest test files:" if files else "slowest test files: none", *listing]
    return Outcome(True, "\n".join(lines), code)


def check_budget(setup: Setup) -> Outcome:
    """Time the tests not marked slow, without coverage, spread over the machine's cores (pytest-xdist -n auto;
    F-TEST-07), as wall clock; the time is reported, not gated."""
    started = time.perf_counter()
    done = execute(setup, [setup.python, "-m", "pytest", "-q", "-m", "not slow", "-n", "auto",
                           "--durations=0", "--durations-min=0"])
    return budget_outcome(time.perf_counter() - started, done.output, done.code)


def source_modules(setup: Setup) -> dict[str, Path]:
    """Every module of the python source folder with its file, in sorted path order: its dotted name relative to the
    folder's parent (the folder import-linter's PYTHONPATH is), a package by its __init__.py."""
    folder = setup.root / setup.source["python"]
    found = {}
    for path in sorted(folder.rglob("*.py")):
        parts = list(path.relative_to(folder.parent).with_suffix("").parts)
        found[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path
    return found


def within(module: str, name: str) -> bool:
    """The module is `name` or is under it."""
    return module == name or module.startswith(f"{name}.")


def unfound(setup: Setup, key: str, modules: Mapping[str, Path]) -> list[str]:
    """One line for each name the manifest lists under `key` that no module of the source is within."""
    return [f"{name} is named in {MANIFEST.name} (parameters.{key}) but is not under {setup.source['python']}"
            for name in setup.modules.get(key, ()) if not any(within(module, name) for module in modules)]


def importable(module: str, path: Path) -> bool:
    """Every folder from the package down to the module's file holds an __init__.py, so import-linter can find it."""
    folders = len(module.split(".")) - (0 if path.name == "__init__.py" else 1)
    return all((folder / "__init__.py").exists() for folder in list(path.parents)[:folders])


def ini_list(key: str, names: Sequence[str]) -> list[str]:
    """One INI key whose value is a name a line."""
    return [f"{key} =", *(f"    {name}" for name in names)]


def fakes_contract(package: str, modules: Mapping[str, Path], fakes: Sequence[str], roots: Sequence[str]) -> str | None:
    """The import-linter config that keeps the fakes packages out of the source: no module outside the fakes and the
    composition roots imports a fakes module directly (a module may import the fakes through a root, and the fakes may
    import each other). None when no fakes package is named or no module is left outside them."""
    found = sorted(module for module, path in modules.items() if importable(module, path))
    outside = [module for module in found if not any(within(module, name) for name in (*fakes, *roots))]
    forbidden = [module for module in found if any(within(module, name) for name in fakes)]
    if not fakes or not outside:
        return None
    return "\n".join(["[importlinter]", f"root_package = {package}", "", "[importlinter:contract:fakes]",
                      f"name = {FAKES_CONTRACT_NAME}", "type = forbidden", *ini_list("source_modules", outside),
                      *ini_list("forbidden_modules", forbidden), "as_packages = False",
                      "allow_indirect_imports = True", ""])


def lint_imports(setup: Setup, *args: str) -> Outcome:
    """Run import-linter at its pin, with the source folder's parent on the path."""
    env = {"PYTHONPATH": str(setup.root / Path(setup.source["python"]).parent)}
    return execute(setup, ["uvx", "--from", f"import-linter=={setup.tools['IMPORT_LINTER']}", "lint-imports", *args],
                   env)


def fakes_outcome(setup: Setup, modules: Mapping[str, Path]) -> Outcome:
    """The fakes contract, run on a config written outside the repository; its own line when no module is left."""
    text = fakes_contract(Path(setup.source["python"]).name, modules, setup.modules.get("fakes_packages", ()),
                          setup.modules.get("composition_roots", ()))
    if text is None:
        return Outcome(True, FAKES_NOTHING)
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder) / "fakes.importlinter"
        config.write_text(text, encoding="utf-8")
        return lint_imports(setup, "--config", str(config))


def check_import_linter(setup: Setup) -> Outcome:
    """The dependency direction (.importlinter), read from source; then, when .automated-kit.json names a fakes package
    or a composition root, the fakes contract, or the names that are not in the source."""
    first = lint_imports(setup)
    if not any(setup.modules.get(key) for key in MODULE_KEYS):
        return first
    modules = source_modules(setup)
    missing = [*unfound(setup, "fakes_packages", modules), *unfound(setup, "composition_roots", modules)]
    if missing:
        part = Outcome(False, "\n".join(missing))
    elif setup.modules.get("fakes_packages"):
        part = fakes_outcome(setup, modules)
    else:
        return first
    second = f"{FAKES_HEADING}\n{part.output}".rstrip()
    return Outcome(first.passed and part.passed, f"{first.output}\n\n{second}".strip(),
                   part.code if first.passed else first.code)


def check_deptry(setup: Setup) -> Outcome:
    """requirements.txt matches the imports."""
    return uvx(setup, "DEPTRY", ".")


def is_environ(node: ast.expr) -> bool:
    """A Name or an attribute called environ: os.environ, or a Mapping parameter named environ."""
    return (isinstance(node, ast.Name) and node.id == "environ") or (
        isinstance(node, ast.Attribute) and node.attr == "environ")


def literal(node: ast.expr | None) -> str | None:
    """The text of a string literal; None for anything else, a name held in a variable included."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def read_name(node: ast.AST) -> str | None:
    """The name a node reads from the environment: getenv("X"), environ.get("X") or environ["X"] (not assigned)."""
    if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and is_environ(node.value):
        return literal(node.slice)
    if not isinstance(node, ast.Call) or not node.args:
        return None
    func = node.func
    is_getenv = (isinstance(func, ast.Name) and func.id == "getenv") or (
        isinstance(func, ast.Attribute) and func.attr == "getenv")
    is_get = isinstance(func, ast.Attribute) and func.attr == "get" and is_environ(func.value)
    return literal(node.args[0]) if is_getenv or is_get else None


def names_read(source: str) -> list[tuple[str, int]]:
    """The environment names one file's code reads with a string literal, each with the line of its first read, in the
    order of those lines; a comment or docstring that mentions one is no read. Raises SyntaxError for code that does
    not parse."""
    found = [(node.lineno, node.col_offset, name) for node in ast.walk(ast.parse(source))
             if isinstance(node, ast.expr) and (name := read_name(node)) is not None]
    first: dict[str, int] = {}
    for line, _column, name in sorted(found):
        first.setdefault(name, line)
    return list(first.items())


def names_listed(text: str) -> set[str]:
    """The names an .env.example lists: its uncommented NAME=value lines, a leading `export ` allowed."""
    names = set()
    for raw in text.splitlines():
        line = raw.strip().removeprefix("export ")
        name = line.partition("=")[0].strip() if "=" in line and not line.startswith("#") else ""
        if name.isidentifier():
            names.add(name)
    return names


def env_example_listing(root: Path) -> tuple[set[str], OSError | None]:
    """The names .env.example lists, and the error when it cannot be read (an absent file lists nothing)."""
    try:
        text = (root / ENV_EXAMPLE).read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        return set(), error
    return names_listed(text), None


def check_env_example(setup: Setup) -> Outcome:
    """Every name the source reads from the environment is a line of .env.example (F-SECRET-01); a source file that
    does not parse fails the check, and so does a missing .env.example when the source reads a name."""
    first: dict[str, tuple[str, int]] = {}   # name -> its first read: the first file in path order, its lowest line
    unparsed = []
    for path in sorted(setup.root.joinpath(setup.source["python"]).rglob("*.py")):
        shown = path.relative_to(setup.root).as_posix()
        try:
            reads = names_read(path.read_text(encoding="utf-8-sig"))
        except UnicodeDecodeError:
            unparsed.append(f"cannot parse {shown}: not UTF-8")
        except SyntaxError as error:
            unparsed.append(f"cannot parse {shown}: {error.msg} (line {error.lineno})")
        except OSError as error:
            unparsed.append(f"cannot parse {shown}: {error}")
        else:
            for name, line in reads:
                first.setdefault(name, (shown, line))
    listing, error = env_example_listing(setup.root)
    absent = isinstance(error, FileNotFoundError)
    lines = []
    if error is not None and not (absent and not first):
        lines.append(f"{ENV_EXAMPLE} does not exist" if absent else f"cannot read {ENV_EXAMPLE}: {error}")
    lines += unparsed
    lines += [f"missing from {ENV_EXAMPLE}: {name} ({where}:{line})" for name, (where, line) in sorted(first.items())
              if name not in listing]
    if lines:
        return Outcome(False, "\n".join(lines))
    return Outcome(True, f"every name the code reads is in {ENV_EXAMPLE} ({len(first)} names)")


def import_bindings(tree: ast.AST) -> dict[str, str]:
    """The dotted name each name an import binds stands for, at any depth of the module (`import os.path as p` binds
    p to os.path, `import os.path` binds os to os, `from time import perf_counter as pc` binds pc to
    time.perf_counter); a relative import binds its name to a dotted name that no list holds."""
    bound = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.partition(".")[0]
                bound[alias.asname or top] = alias.name if alias.asname else top
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level + (node.module or "")
            for alias in node.names:
                bound[alias.asname or alias.name] = f"{prefix}.{alias.name}"
    return bound


def bound_names(tree: ast.AST) -> set[str]:
    """Every name the module binds some other way than an import: a def, a class, an assignment target, a parameter,
    an except or match capture."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
    return names


def chain(node: ast.expr) -> list[str] | None:
    """The names of a pure Name or Attribute chain, `a.b.c` as [a, b, c]; None when anything else is in it."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return [node.id, *reversed(parts)]


def resolved(node: ast.expr, imports: Mapping[str, str]) -> str | None:
    """The dotted name of a pure chain whose first name an import binds; None for any other expression."""
    parts = chain(node)
    if parts is None or parts[0] not in imports:
        return None
    return ".".join([imports[parts[0]], *parts[1:]])


def binding_names(node: ast.AST) -> list[str]:
    """The names this one node binds or declares in its scope: a store or del target, a parameter, an import, a def or
    class, an except, match or type-parameter name, a global or nonlocal; [] for any other node."""
    names: list[str | None] = []
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
        names.append(node.id)
    elif isinstance(node, ast.arg):
        names.append(node.arg)
    elif isinstance(node, ast.alias):
        names.append(node.asname or node.name.partition(".")[0])
    elif isinstance(node, ast.Global | ast.Nonlocal):
        names.extend(node.names)
    elif isinstance(node, ast.MatchMapping):
        names.append(node.rest)
    elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.ExceptHandler | ast.MatchAs
                    | ast.MatchStar | ast.TypeVar | ast.ParamSpec | ast.TypeVarTuple):
        names.append(node.name)
    return [name for name in names if name]


def own_nodes(function: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[ast.AST]:
    """The nodes of a def's own body: a nested def, lambda or class is yielded but not entered."""
    stack: list[ast.AST] = [*function.body]
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            stack.extend(ast.iter_child_nodes(node))


def made_binding(node: ast.AST) -> tuple[ast.expr | None, ast.expr | None]:
    """(target, value) of `X = V` with X the only target, `X: A = V` and `with V as X`; (None, None) for any other
    node."""
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        return node.targets[0], node.value
    if isinstance(node, ast.AnnAssign):
        return node.target, node.value
    if isinstance(node, ast.withitem):
        return node.optional_vars, node.context_expr
    return None, None


def zip_target(node: ast.AST, memory: set[ast.AST]) -> ast.expr | None:
    """The name a statement or with item binds to a new in-memory zipfile.ZipFile (software-factory#144): `X = C(...)`
    with X the only target, `X: A = C(...)`, `with C(...) as X`, C a call in the memory set; None for anything else."""
    target, value = made_binding(node)
    return target if value is not None and value in memory and isinstance(target, ast.Name) else None


def buffer_target(node: ast.AST, imports: Mapping[str, str]) -> ast.expr | None:
    """The name a statement or with item binds to a new io.BytesIO, in the three forms zip_target accepts; None for
    anything else."""
    target, value = made_binding(node)
    made = isinstance(value, ast.Call) and resolved(value.func, imports) == BYTES_BUFFER
    return target if made and isinstance(target, ast.Name) else None


def zip_bindings(function: ast.FunctionDef | ast.AsyncFunctionDef, imports: Mapping[str, str],
                 memory: set[ast.AST]) -> set[ast.AST]:
    """The nodes that bind a zip archive in the def's own body: a parameter annotated zipfile.ZipFile and the targets
    zip_target finds."""
    arguments = function.args
    found: set[ast.AST] = {arg for arg in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
                           if arg.annotation is not None and resolved(arg.annotation, imports) == ZIP_ARCHIVE}
    for node in own_nodes(function):
        target = zip_target(node, memory)
        if target is not None:
            found.add(target)
    return found


def sole_bindings(function: ast.FunctionDef | ast.AsyncFunctionDef, wanted: set[ast.AST]) -> set[str]:
    """The names that have a binding in the def's node and whose every binding there (the def's own name excepted, a
    bare `X: A` ignored) is one of the wanted nodes."""
    bare = {node.target for node in ast.walk(function) if isinstance(node, ast.AnnAssign) and node.value is None}
    bindings: dict[str, list[ast.AST]] = {}
    for node in ast.walk(function):
        if node is not function and node not in bare:
            for name in binding_names(node):
                bindings.setdefault(name, []).append(node)
    return {name for name, nodes in bindings.items() if all(node in wanted for node in nodes)}


def held_archives(function: ast.FunctionDef | ast.AsyncFunctionDef, imports: Mapping[str, str],
                  memory: set[ast.AST]) -> set[str]:
    """The names that the def shows to be a zip archive: each has a binding in the def's node, and every binding of it
    there is one zip_bindings finds."""
    return sole_bindings(function, zip_bindings(function, imports, memory))


def file_argument(call: ast.Call) -> ast.expr | None:
    """The file argument of a call: the first positional argument, or the `file` keyword; None when it has neither."""
    if call.args:
        return call.args[0]
    return next((keyword.value for keyword in call.keywords if keyword.arg == "file"), None)


def argument_name(call: ast.Call) -> str | None:
    """The name given as the call's file argument; None when that argument is not a plain name."""
    argument = file_argument(call)
    return argument.id if isinstance(argument, ast.Name) else None


def is_buffer(node: ast.expr | None, imports: Mapping[str, str]) -> bool:
    """Whether this expression is an io.BytesIO(...) call."""
    return isinstance(node, ast.Call) and resolved(node.func, imports) == BYTES_BUFFER


def memory_archives(tree: ast.AST, imports: Mapping[str, str]) -> set[ast.AST]:
    """The zipfile.ZipFile calls that are in memory (software-factory#144): the file argument is an io.BytesIO call,
    or a name that the innermost def holding the call binds, every time, to an io.BytesIO call. Anything else, a path,
    a parameter or another call, is not."""
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    zips = {node for node in calls if resolved(node.func, imports) == ZIP_ARCHIVE}
    found: set[ast.AST] = {node for node in zips if is_buffer(file_argument(node), imports)}
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        own = set(own_nodes(function))
        named = [call for call in zips if call in own and argument_name(call) is not None]
        if named:
            targets = {buffer_target(node, imports) for node in own}
            buffers = sole_bindings(function, {target for target in targets if target is not None})
            found.update(call for call in named if argument_name(call) in buffers)
    return found


def open_receiver(node: ast.AST) -> str | None:
    """X for a call `X.open(...)` on a plain name; None for any other node."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "open":
        return node.func.value.id if isinstance(node.func.value, ast.Name) else None
    return None


def archive_opens(tree: ast.AST, imports: Mapping[str, str], memory: set[ast.AST]) -> set[ast.AST]:
    """The `X.open(...)` calls that read a member of a zip archive: the innermost def that holds the call shows X to be
    an in-memory zipfile.ZipFile (held_archives). A call in a lambda, a class body or at module level is never one."""
    found: set[ast.AST] = set()
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        opens = [node for node in own_nodes(function) if open_receiver(node) is not None]
        if opens:
            held = held_archives(function, imports, memory)
            found.update(node for node in opens if open_receiver(node) in held)
    return found


def import_modules(tree: ast.AST) -> set[str]:
    """The local names that `import` statements (not `from ... import`) bind at any depth of the module: X for
    `import X` and `import X.Y`, Y for `import X as Y` and `import X.Y as Y`."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.asname or alias.name.partition(".")[0] for alias in node.names)
    return names


def resolved_touch(node: ast.Call, name: str, modules: set[str], memory: set[ast.AST]) -> tuple[str, str] | None:
    """(shown, kind) for a call whose func resolves through an import to name: a name on the file, environment or
    clock lists is shown by that name; for a name on none, a method in FILE_METHODS is a file touch shown by that
    method, unless its receiver is a plain name an import statement binds."""
    if name in FILE_FUNCTIONS or name.startswith(FILE_PACKAGES) or (name == ZIP_ARCHIVE and node not in memory):
        return f"{name}()", "file"
    if name in ENVIRONMENT_FUNCTIONS:
        return f"{name}()", "environment"
    if name in CLOCK_FUNCTIONS:
        return f"{name}()", "clock"
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr in FILE_METHODS and not (
            isinstance(func.value, ast.Name) and func.value.id in modules):
        return f".{func.attr}()", "file"
    return None


def call_touch(node: ast.Call, imports: Mapping[str, str], bound: set[str], memory: set[ast.AST],
               modules: set[str]) -> tuple[str, str] | None:
    """(shown, kind) when this call is a file or clock call or an environment function: a call through an import is
    judged by its resolved name (a zipfile.ZipFile not over io.BytesIO is a file call) and a file method on an
    imported name that is no module by its method name; a call of the builtin open, or on anything else, by its
    method name."""
    name = resolved(node.func, imports)
    if name is not None:
        return resolved_touch(node, name, modules, memory)
    func = node.func
    if isinstance(func, ast.Name):
        return ("open()", "file") if func.id == "open" and "open" not in bound and "open" not in imports else None
    if isinstance(func, ast.Attribute) and func.attr in FILE_METHODS:
        return f".{func.attr}()", "file"
    return None


def touches(source: str) -> list[tuple[int, int, str, str]]:
    """The (line, column, shown, kind) of each file, environment and clock touch in one module's text, in line and
    column order: a call of a file or clock function, a file method, an environment function, and any use of
    os.environ. A function passed as a value, a Mapping parameter named environ, and the .open() of a zip archive
    over io.BytesIO that the enclosing function shows it holds are not touches; a zipfile.ZipFile on anything else is
    a file touch. Raises SyntaxError for text that does not parse."""
    tree = ast.parse(source)
    imports, bound = import_bindings(tree), bound_names(tree)
    memory, modules = memory_archives(tree, imports), import_modules(tree)
    archive = archive_opens(tree, imports, memory)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.expr):
            continue
        if isinstance(node, ast.Call):
            touch = None if node in archive else call_touch(node, imports, bound, memory, modules)
        elif isinstance(node, ast.Name | ast.Attribute) and resolved(node, imports) in ENVIRONMENT_NAMES:
            touch = (resolved(node, imports) or "", "environment")
        else:
            touch = None
        if touch is not None:
            found.append((node.lineno, node.col_offset, *touch))
    return sorted(found)


def check_boundaries(setup: Setup) -> Outcome:
    """Files, the environment and the clock are touched only in the modules .automated-kit.json lists as entry points
    and adapters, or under a listed package (A-PORTS-04). A listed name that is not in the source, and a source file
    that cannot be parsed, fail the check; with nothing listed it passes."""
    listed = setup.modules.get("boundary_modules", ())
    if not listed:
        return Outcome(True, BOUNDARIES_NOTHING)
    modules = source_modules(setup)
    checked = {name: path for name, path in modules.items() if not any(within(name, item) for item in listed)}
    unparsed, outside = [], []
    for path in checked.values():
        shown = path.relative_to(setup.root).as_posix()
        try:
            found = touches(path.read_text(encoding="utf-8-sig"))
        except UnicodeDecodeError:
            unparsed.append(f"cannot parse {shown}: not UTF-8")
        except SyntaxError as error:
            unparsed.append(f"cannot parse {shown}: {error.msg} (line {error.lineno})")
        except OSError as error:
            unparsed.append(f"cannot parse {shown}: {error}")
        else:
            outside += [(shown, line, column, what, kind) for line, column, what, kind in found]
    lines = [*unfound(setup, "boundary_modules", modules), *unparsed,
             *[f"{shown}:{line}: {what} ({kind}) outside the entry points and adapters"
               for shown, line, _column, what, kind in sorted(outside)]]
    if lines:
        return Outcome(False, "\n".join(lines))
    return Outcome(True, "files, the environment and the clock are touched only in the entry points and adapters "
                         f"({len(checked)} modules checked)")


def check_complexipy(setup: Setup) -> Outcome:
    """No function over the cognitive complexity limit."""
    return uvx(setup, "COMPLEXIPY", setup.source["python"], "--max-complexity-allowed", str(COMPLEXITY_LIMIT),
               "--failed", "--plain")


def unused_domain_classes(output: str, domain_files: set[str]) -> list[tuple[str, int, str]]:
    """(path, line, class name) for each vulture `unused class` line whose file is one of the domain files; every
    other line is ignored. Sorted by path, then line."""
    found = []
    for text in output.splitlines():
        match = UNUSED_CLASS.match(text)
        path = match["path"].replace("\\", "/") if match else ""
        if match and path in domain_files:
            found.append((path, int(match["line"]), match["name"]))
    return sorted(found)


def check_domain_classes(setup: Setup) -> Outcome:
    """A class vulture reports unused in a module within a listed domain module fails the check (A-DOMAIN-02); the
    advisory run still prints every finding. A listed name that is not in the source, and a vulture that cannot run
    or exits other than 0 and 3, fail it too; with nothing listed it passes without running vulture."""
    listed = setup.modules.get("domain_modules", ())
    if not listed:
        return Outcome(True, DOMAIN_NOTHING)
    modules = source_modules(setup)
    domain = {name: path.relative_to(setup.root).as_posix() for name, path in modules.items()
              if any(within(name, item) for item in listed)}
    folders = [folder for folder in (setup.source["python"], setup.tests["python"]) if (setup.root / folder).is_dir()]
    found = uvx(setup, "VULTURE", *folders, "--min-confidence", VULTURE_MIN_CONFIDENCE)
    lines = unfound(setup, "domain_modules", modules)
    shown = [found.output] if found.output else []
    if found.code is None:
        lines += [*shown, "vulture could not start"]
    elif found.code not in (0, 3):
        lines += [*shown, f"vulture could not check the source (exit {found.code})"]
    lines += [f"unused class {name} in the domain ({path}:{line})"
              for path, line, name in unused_domain_classes(found.output, set(domain.values()))]
    if lines:
        return Outcome(False, "\n".join(lines))
    return Outcome(True, f"no unused class in the domain modules ({len(domain)} modules checked)")


# --- TypeScript ----------------------------------------------------------------------------------------------

def check_eslint(setup: Setup) -> Outcome:
    """Lint with ESLint (eslint.config.mjs), warnings included."""
    return node_tool(setup, "eslint", ".", "--max-warnings", "0")


def check_tsc(setup: Setup) -> Outcome:
    """Type-check with strict mode on, whatever tsconfig.json says."""
    return node_tool(setup, "tsc", "--noEmit", "--strict", "-p", "tsconfig.json")


def check_vitest(setup: Setup) -> Outcome:
    """Run the unit tests under V8 coverage (vitest.config.ts)."""
    return node_tool(setup, "vitest", "run", "--coverage")


def check_playwright(setup: Setup) -> Outcome:
    """Run the end-to-end tests (playwright.config.ts); none yet is not a failure."""
    return node_tool(setup, "playwright", "test", "--pass-with-no-tests")


# --- critical-path coverage ----------------------------------------------------------------------------------

def head_commit(setup: Setup) -> str:
    """The commit the numbers belong to, for the coverage summary."""
    done = execute(setup, ["git", "rev-parse", "HEAD"])
    return done.output if done.passed else os.environ.get("GITHUB_SHA", "unknown")


def percent_down(covered: int, total: int) -> int:
    """Covered over total as a whole percent, rounded down (exact integer arithmetic, no float)."""
    return covered * 100 // total


def lower_percent(sides: Sequence[tuple[int, int]]) -> int:
    """The lowest percentage, rounded down, of the (covered, total) sides that counted anything; 100 when none did."""
    return min((percent_down(covered, total) for covered, total in sides if total), default=100)


@dataclass(frozen=True)
class Floor:
    """What the whole source of one profile counted, held to COVERAGE_FLOOR (F-TEST-08, Q-60): lines and branches
    each."""

    lines_covered: int
    lines_total: int
    branches_covered: int
    branches_total: int

    @property
    def percent(self) -> int:
        """The lower of the lines' and the branches' percentage, rounded down; 100 when nothing was counted."""
        return lower_percent(((self.lines_covered, self.lines_total), (self.branches_covered, self.branches_total)))

    @property
    def passed(self) -> bool:
        """Whether both the lines and the branches are at the floor or above."""
        return self.percent >= COVERAGE_FLOOR

    def describe(self) -> str:
        """The line of the whole source, then one `under the floor` line for each of lines and branches under it."""
        lines_percent = lower_percent(((self.lines_covered, self.lines_total),))
        branches_percent = lower_percent(((self.branches_covered, self.branches_total),))
        lines = [f"whole source: lines {self.lines_covered}/{self.lines_total} ({lines_percent}%), "
                 f"branches {self.branches_covered}/{self.branches_total} ({branches_percent}%); "
                 f"floor {COVERAGE_FLOOR}%"]
        lines += [f"under the floor: {side} {percent}%"
                  for side, percent in (("lines", lines_percent), ("branches", branches_percent))
                  if percent < COVERAGE_FLOOR]
        return "\n".join(lines)

    def to_json(self) -> dict[str, object]:
        """The floor as coverage-summary/<profile>.json holds it, beside the named paths' figures."""
        return {"lines": {"covered": self.lines_covered, "total": self.lines_total},
                "branches": {"covered": self.branches_covered, "total": self.branches_total},
                "percent": self.percent, "limit": COVERAGE_FLOOR}


def floor_from_python(report: Mapping[str, Any]) -> Floor:
    """The floor of coverage.py's JSON report, from its `totals`; a KeyError when the report has none."""
    totals = report["totals"]
    return Floor(totals["covered_lines"], totals["num_statements"], totals["covered_branches"], totals["num_branches"])


def floor_from_typescript(summary: Mapping[str, Any]) -> Floor:
    """The floor of Vitest's coverage-summary.json, from its `total`; a KeyError when the summary has none."""
    total = summary["total"]
    return Floor(total["lines"]["covered"], total["lines"]["total"], total["branches"]["covered"],
                 total["branches"]["total"])


@dataclass(frozen=True)
class Figures:
    """What the named paths of one profile counted: the last line of the check and the coverage summary hold these."""

    named: int
    covered: int
    lines_covered: int
    lines_total: int
    branches_covered: int
    branches_total: int

    @property
    def percent(self) -> int:
        """The lower of the lines' and the branches' percentage, rounded down; 100 when nothing was counted."""
        return lower_percent(((self.lines_covered, self.lines_total), (self.branches_covered, self.branches_total)))

    def describe(self) -> str:
        """The last line of the check."""
        return (f"critical paths: {self.covered} of {self.named} fully covered (lines "
                f"{self.lines_covered}/{self.lines_total}, branches {self.branches_covered}/{self.branches_total}, "
                f"{self.percent}%)")

    def to_json(self) -> dict[str, object]:
        """The figures as coverage-summary/<profile>.json holds them."""
        return {"named": self.named, "covered": self.covered,
                "lines": {"covered": self.lines_covered, "total": self.lines_total},
                "branches": {"covered": self.branches_covered, "total": self.branches_total},
                "percent": self.percent}


@dataclass(frozen=True)
class Scope:
    """The lines and branches coverage.py reports for a file or for one function of it."""

    executed_lines: frozenset[int]
    missing_lines: frozenset[int]
    executed_branches: frozenset[tuple[int, int]]
    missing_branches: frozenset[tuple[int, int]]

    @classmethod
    def of(cls, entry: Mapping[str, Any]) -> Scope:
        """Read one `files` entry, or one entry of its `functions` table, of coverage.py's JSON report."""
        return cls(frozenset(entry["executed_lines"]), frozenset(entry["missing_lines"]),
                   frozenset((a, b) for a, b in entry["executed_branches"]),
                   frozenset((a, b) for a, b in entry["missing_branches"]))

    def together(self, other: Scope) -> Scope:
        """Both scopes' lines and branches, each counted once."""
        return Scope(self.executed_lines | other.executed_lines, self.missing_lines | other.missing_lines,
                     self.executed_branches | other.executed_branches, self.missing_branches | other.missing_branches)

    @property
    def missed(self) -> bool:
        """Whether a line or a branch is not covered."""
        return bool(self.missing_lines or self.missing_branches)

    def describe(self) -> str:
        """`lines missed 7, 9; branches missed 5->7`, each part only when something of it is missed."""
        parts = []
        if self.missing_lines:
            parts.append("lines missed " + ", ".join(str(line) for line in sorted(self.missing_lines)))
        if self.missing_branches:
            parts.append("branches missed " + ", ".join(f"{start}->{'exit' if end < 0 else end}"
                                                         for start, end in sorted(self.missing_branches)))
        return "; ".join(parts)


@dataclass(frozen=True)
class Resolution:
    """The named paths of the python profile resolved against coverage.py's report."""

    found: dict[str, list[tuple[str, Scope]]]   # path -> the (file, scope) pieces it names
    failures: list[str]
    ignored: list[str]


def tech_paths(text: str) -> list[tuple[int, str]]:
    """The (line number, item) of each `- <item>` line under a `## Critical paths` or `### Critical paths` heading of
    one TECH.md, up to the next heading with as many `#` or fewer."""
    found = []
    depth = 0   # the `#` count of the open section's heading; 0 outside one
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("#"):
            if not depth or len(line) - len(line.lstrip("#")) <= depth:   # not under the open section's heading
                opened = CRITICAL_HEADING.match(line)
                depth = len(opened.group(1)) if opened else 0
        elif depth and (item := CRITICAL_ITEM.match(line)):
            found.append((number, item.group(1)))
    return found


def file_fault(setup: Setup, profile: str, file: str, listed: Sequence[str]) -> str | None:
    """Why a `<file> (<names>)` item of this profile cannot be read, or None: the repository lacks the profile, the file
    is not under its source folder, or a name is not an identifier."""
    folder = setup.source.get(profile)
    where = PurePosixPath(file)
    bad = [name for name in listed if not IDENTIFIER.fullmatch(name)]
    shown = ", ".join(name or '""' for name in bad)
    if folder is None:
        return NO_FORM
    if not where.is_relative_to(folder) or ".." in where.parts:
        return f"not under {folder}"
    return f"{shown} {'is not an identifier' if len(bad) == 1 else 'are not identifiers'}" if bad else None


def python_module(folder: str, file: str) -> str | None:
    """The module a python file under the source folder is, named as source_modules names it (relative to the folder's
    parent, a package by its __init__.py), or None when no import can name it (my-mod.py, 2x.py, a.b.py)."""
    parts = list(PurePosixPath(file).relative_to(PurePosixPath(folder).parent).with_suffix("").parts)
    if not all(MODULE_PART.fullmatch(part) for part in parts):
        return None
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def read_item(setup: Setup, item: str) -> tuple[list[str], str | None]:
    """The paths one TECH.md item names, or why the gate cannot read it. `<file>` and `<file> (<names>)` are read for a
    python file under the python source folder (the module named as source_modules names it, and `module:name` for each
    name) and for a TypeScript file under its source folder (the file; its names are checked as identifiers only), each
    only when the repository has that profile. The dotted `pkg.module[:Class.fn]` is read with the python profile."""
    found = CRITICAL_FILE.fullmatch(item)
    file, names = found.groups() if found else (item, None)
    profile = "python" if file.endswith(".py") else "typescript" if file.endswith(TYPESCRIPT_SUFFIXES) else None
    if profile is None:
        return ([item], None) if PYTHON_PATH.fullmatch(item) and "python" in setup.source else ([], NO_FORM)
    listed = [] if names is None else [name.strip() for name in names.split(",")]
    if why := file_fault(setup, profile, file, listed):
        return [], why
    if profile == "typescript":
        return [file], None
    module = python_module(setup.source[profile], file)
    if module is None:
        return [], NO_FORM
    return [f"{module}:{name}" for name in listed] or [module], None


def critical_paths(setup: Setup) -> tuple[list[tuple[str, str]], list[str]]:
    """The (path, source) pairs the gate holds to every line and branch, and the lines for the items it ignores: the
    manifest's critical_paths, then the `## Critical paths` or `### Critical paths` of every specs/<n>/TECH.md in path
    order, each item read by read_item. A path named by several sources appears once, with the first of them. An item
    read_item cannot read is a line ending ': ignored', not a pair. Raises ValueError, one line for each, for a
    TECH.md that cannot be opened."""
    pairs = [(path, MANIFEST_SOURCE) for path in setup.critical]
    unreadable, ignored = [], []
    for tech in sorted(setup.root.glob("specs/*/TECH.md")):
        shown = tech.relative_to(setup.root).as_posix()
        try:
            text = tech.read_text(encoding="utf-8-sig")
        except (OSError, ValueError) as error:
            unreadable.append(f"cannot read {shown}: {error}")
            continue
        for number, item in tech_paths(text):
            paths, why = read_item(setup, item)
            if why:
                ignored.append(f"{shown}:{number}: cannot read critical path: {item}: {why}: ignored")
            pairs += [(path, f"specs/{tech.parent.name}/TECH.md (## Critical paths)") for path in paths]
    if unreadable:
        raise ValueError("\n".join(unreadable))
    first: dict[str, str] = {}
    for path, source in pairs:
        first.setdefault(path, source)
    return list(first.items()), ignored


def form_of(setup: Setup, path: str) -> str | None:
    """`python` or `typescript` for the form a path is written in when the repository has that profile, else None."""
    if PYTHON_PATH.fullmatch(path):
        return "python" if "python" in setup.source else None
    if "/" in path or path.endswith(TYPESCRIPT_SUFFIXES):
        return "typescript" if "typescript" in setup.source else None
    return None


def stray_paths(setup: Setup, pairs: Sequence[tuple[str, str]]) -> list[str]:
    """One line for each pair in no form that a profile of this repository reads."""
    return [f"{path} from {source} is in no form this repository's profiles read"
            for path, source in pairs if form_of(setup, path) is None]


def relative_key(root: Path, key: str) -> str:
    """A key of a coverage report (a path relative to the run, or an absolute one) as a path relative to the root, with
    forward slashes."""
    path = Path(key)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            pass
    return key.replace("\\", "/")


def python_pieces(setup: Setup, modules: Mapping[str, Path], files: Mapping[str, Any], path: str
                  ) -> tuple[list[tuple[str, Scope]], str | None]:
    """The (file, scope) pieces a python path names, or the reason it names none: a module or package names its files,
    `module:name` one entry of the file's functions table (a method as Class.method)."""
    name, _, function = path.partition(":")
    named = [name] if function and name in modules else [m for m in modules if not function and within(m, name)]
    if not named:
        return [], f"is not under {setup.source['python']}"
    pieces = []
    for module in named:
        file = modules[module].relative_to(setup.root).as_posix()
        entry = files[file]
        if function and function not in entry["functions"]:
            return [], f"{file} defines no {function}"
        pieces.append((file, Scope.of(entry["functions"][function] if function else entry)))
    return pieces, None


def resolve_python_paths(setup: Setup, files: Mapping[str, Any], pairs: Sequence[tuple[str, str]]) -> Resolution:
    """Resolve each python path. One the manifest names that is not in the source fails, naming it; one a TECH.md names
    that is not in the source was retired by a later slice, and is only printed as ignored."""
    modules = source_modules(setup)
    found: dict[str, list[tuple[str, Scope]]] = {}
    failures, ignored = [], []
    for path, source in pairs:
        pieces, reason = python_pieces(setup, modules, files, path)
        if reason is None:
            found[path] = pieces
        elif source == MANIFEST_SOURCE:
            failures.append(f"{path} is named in {source} but {reason}")
        else:
            ignored.append(f"{path} is named in {source} but is no longer in {setup.source['python']}: ignored")
    return Resolution(found, failures, ignored)


def judged(figures: Figures | None, lines: list[str], *, failed: bool) -> tuple[Outcome, Figures | None]:
    """The outcome of one profile's judging: the lines, then the figures' line, or the nothing-to-check line when no
    path is left to hold."""
    last = figures.describe() if figures else CRITICAL_NOTHING
    return Outcome(not failed, "\n".join([*lines, last])), figures


def judge_python(setup: Setup, report: Mapping[str, Any], pairs: Sequence[tuple[str, str]]
                 ) -> tuple[Outcome, Figures | None]:
    """Judge the python paths against coverage.py's JSON report: every line and branch of each must be covered. Lines
    and branches that several paths share are counted once, and a miss is printed once for its file."""
    files = {relative_key(setup.root, key): entry for key, entry in report["files"].items()}
    resolution = resolve_python_paths(setup, files, pairs)
    per_file: dict[str, Scope] = {}
    for pieces in resolution.found.values():
        for file, scope in pieces:
            per_file[file] = per_file[file].together(scope) if file in per_file else scope
    named = len(resolution.found) + len(resolution.failures)
    if not named:
        return judged(None, resolution.ignored, failed=False)
    figures = Figures(
        named, sum(not any(scope.missed for _, scope in pieces) for pieces in resolution.found.values()),
        sum(len(scope.executed_lines) for scope in per_file.values()),
        sum(len(scope.executed_lines | scope.missing_lines) for scope in per_file.values()),
        sum(len(scope.executed_branches) for scope in per_file.values()),
        sum(len(scope.executed_branches | scope.missing_branches) for scope in per_file.values()))
    misses = [f"{file}: {scope.describe()}" for file, scope in sorted(per_file.items()) if scope.missed]
    lines = [*resolution.failures, *resolution.ignored, *misses]
    return judged(figures, lines, failed=bool(resolution.failures or misses))


def judge_typescript(setup: Setup, summary: Mapping[str, Any], pairs: Sequence[tuple[str, str]]
                     ) -> tuple[Outcome, Figures | None]:
    """Judge the TypeScript files against Vitest's coverage-summary.json, whose per-file keys are absolute paths: every
    line and branch of each must be covered."""
    entries = {relative_key(setup.root, key): entry for key, entry in summary.items() if key != "total"}
    folder = setup.source["typescript"]
    found: dict[str, Mapping[str, Any]] = {}
    failures, ignored = [], []
    for path, source in pairs:
        in_source = path.startswith(f"{folder}/") and (setup.root / path).is_file()
        if in_source and path in entries:
            found[path] = entries[path]
        elif in_source:
            failures.append(f"{path} is named in {source} but has no entry in coverage/coverage-summary.json")
        elif source == MANIFEST_SOURCE:
            failures.append(f"{path} is named in {source} but is not under {folder}")
        else:
            ignored.append(f"{path} is named in {source} but is no longer in {folder}: ignored")
    named = len(found) + len(failures)
    if not named:
        return judged(None, ignored, failed=False)
    counts = {path: (entry["lines"]["covered"], entry["lines"]["total"], entry["branches"]["covered"],
                     entry["branches"]["total"]) for path, entry in found.items()}
    short = {path: count for path, count in counts.items() if count[0] != count[1] or count[2] != count[3]}
    figures = Figures(named, len(found) - len(short), sum(count[0] for count in counts.values()),
                      sum(count[1] for count in counts.values()), sum(count[2] for count in counts.values()),
                      sum(count[3] for count in counts.values()))
    misses = [f"{path}: lines {c[0]} of {c[1]} covered; branches {c[2]} of {c[3]} covered"
              for path, c in sorted(short.items())]
    return judged(figures, [*failures, *ignored, *misses], failed=bool(failures or misses))


def write_summary(setup: Setup, profile: str, figures: Figures | None, floor: Floor) -> None:
    """Write coverage-summary/<profile>.json: the commit, the figures of the named paths (null when none) and the
    figures of the whole source's floor."""
    summary = {"profile": profile, "commit": head_commit(setup),
               "critical_paths": figures.to_json() if figures else None, "floor": floor.to_json()}
    setup.summary_dir.mkdir(exist_ok=True)
    (setup.summary_dir / f"{profile}.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8",
                                                        newline="\n")


def remove_summary(setup: Setup, profile: str) -> None:
    """Remove coverage-summary/<profile>.json, so that a run that could not judge leaves no summary, neither an earlier
    run's nor one that says nothing was named."""
    (setup.summary_dir / f"{profile}.json").unlink(missing_ok=True)


def critical_outcome(setup: Setup, profile: str,
                     judge: Callable[[Sequence[tuple[str, str]]], tuple[Outcome, Figures | None]],
                     floor: Callable[[], tuple[Floor | None, str | None]]) -> Outcome:
    """Judge the critical paths of one profile's form with `judge`, then the whole source against the floor with
    `floor` (the Floor and no line, or no Floor and the line that says why it cannot be read), write the profile's
    summary, and fail for a path in no form this repository reads; with no path of its form there are no paths to
    check, and the floor is judged all the same. The floor's lines, or the line that says why it cannot be read, come
    after the critical paths' on every branch, even when a TECH.md cannot be read: the reader sees both causes.
    A run that could not judge (a TECH.md, a coverage report or the floor that cannot be read) writes no summary and
    removes the one an earlier run left."""
    measured, problem = floor()
    floor_lines = [measured.describe()] if measured else []
    try:
        pairs, ignored = critical_paths(setup)
    except ValueError as error:
        remove_summary(setup, profile)
        return Outcome(False, "\n".join([str(error), *floor_lines, *([problem] if problem else [])]))
    stray = stray_paths(setup, [pair for pair in pairs if pair[1] == MANIFEST_SOURCE])   # read_item judged the others
    own = [pair for pair in pairs if form_of(setup, pair[0]) == profile]
    figures, code, unjudged = None, None, False
    if own:
        outcome, figures = judge(own)
        lines, paths_passed, code = [*stray, outcome.output], outcome.passed and not stray, outcome.code
        unjudged = figures is None and not outcome.passed
    else:
        lines, paths_passed = stray or [CRITICAL_NOTHING], not stray
    if measured is None or unjudged:
        remove_summary(setup, profile)
    else:
        write_summary(setup, profile, figures, measured)
    shown = [line for line in (*ignored, *lines, *floor_lines, problem) if line]
    return Outcome(paths_passed and measured is not None and measured.passed, "\n".join(shown), code)


def check_python_coverage(setup: Setup) -> Outcome:
    """Report coverage, then hold every line and branch of the critical paths to being covered and the whole source to
    the floor. coverage.py reports and exports its JSON once, whatever paths are named."""
    shown = execute(setup, [setup.python, "-m", "coverage", "report"])
    setup.summary_dir.mkdir(exist_ok=True)
    raw = setup.summary_dir / "python-raw.json"
    exported = execute(setup, [setup.python, "-m", "coverage", "json", "-o", str(raw), "--quiet"])
    report: Mapping[str, Any] | None = None
    unreadable = f"{shown.output}\n{exported.output}"   # why there is no report; the floor says it for the check
    if exported.passed:
        try:
            report = json.loads(raw.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            unreadable = f"cannot read {raw} ({type(error).__name__}: {error})"

    def judge(pairs: Sequence[tuple[str, str]]) -> tuple[Outcome, Figures | None]:
        if report is None:
            return Outcome(False, ""), None
        try:
            outcome, figures = judge_python(setup, report, pairs)
        except (OSError, ValueError, KeyError, TypeError) as error:
            return Outcome(False, f"{shown.output}\ncannot read {raw} ({type(error).__name__}: {error})"), None
        return Outcome(outcome.passed, f"{shown.output}\n{outcome.output}", outcome.code), figures

    def floor() -> tuple[Floor | None, str | None]:
        if report is None:
            return None, unreadable
        try:
            return floor_from_python(report), None
        except (KeyError, TypeError) as error:
            return None, f"cannot read {raw} ({type(error).__name__}: {error})"

    return critical_outcome(setup, "python", judge, floor)


def check_typescript_coverage(setup: Setup) -> Outcome:
    """Hold every line and branch of the critical files to being covered and the whole source to the floor, from
    Vitest's coverage summary."""
    path = setup.root / "coverage" / "coverage-summary.json"
    summary: Mapping[str, Any] | None = None
    unreadable = ""
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        unreadable = f"cannot read {path} ({type(error).__name__}): run the vitest check first"

    def judge(pairs: Sequence[tuple[str, str]]) -> tuple[Outcome, Figures | None]:
        if summary is None:
            return Outcome(False, ""), None
        try:
            return judge_typescript(setup, summary, pairs)
        except (KeyError, TypeError) as error:
            return Outcome(False, f"cannot read {path} ({type(error).__name__}: {error})"), None

    def floor() -> tuple[Floor | None, str | None]:
        if summary is None:
            return None, unreadable
        try:
            return floor_from_typescript(summary), None
        except (KeyError, TypeError) as error:
            return None, f"cannot read {path} ({type(error).__name__}: {error})"

    return critical_outcome(setup, "typescript", judge, floor)


# --- the registry --------------------------------------------------------------------------------------------

COVERAGE_TITLE = (f"coverage (every line and branch of the named paths; the whole source at {COVERAGE_FLOOR}%; "
                  "F-TEST-08, Q-60)")

CHECKS: dict[str, list[Check]] = {
    "python": [
        Check("ruff", "Ruff", check_ruff),
        Check("basedpyright", "basedpyright", check_basedpyright),
        Check("pytest", "pytest under coverage", check_pytest, needs_source=True),
        Check("coverage", COVERAGE_TITLE, check_python_coverage, needs_source=True),
        Check("budget", "suite time (slow tests left out; measured, not gated)", check_budget, needs_source=True),
        Check("import-linter", "import-linter", check_import_linter, needs_source=True),
        Check("deptry", "deptry", check_deptry),
        Check("env-example", ".env.example (every name the code reads; F-SECRET-01)", check_env_example,
              needs_source=True),
        Check("boundaries", "files, environment and clock only in entry points and adapters (A-PORTS-04)",
              check_boundaries, needs_source=True),
        Check("complexipy", f"complexipy (nothing over {COMPLEXITY_LIMIT})", check_complexipy, needs_source=True),
        Check("domain-classes", "unused classes in the domain modules (A-DOMAIN-02)", check_domain_classes,
              needs_source=True),
    ],
    "typescript": [
        Check("eslint", "ESLint", check_eslint),
        Check("tsc", "tsc --strict", check_tsc, needs_source=True),
        Check("vitest", "Vitest under coverage", check_vitest, needs_source=True),
        Check("coverage", COVERAGE_TITLE, check_typescript_coverage, needs_source=True),
        Check("playwright", "Playwright (end to end; not in --quick)", check_playwright, needs_source=True,
              slow=True),
    ],
}


def heading(title: str) -> None:
    """Print a section heading."""
    print(f"\n== {title}")


def report(check: Check, profile: str, outcome: Outcome) -> bool:
    """Print one check's output under a heading, then its verdict; True when it passed."""
    heading(f"{profile}: {check.title}")
    print(outcome.output[-TAIL:] or "clean")
    print("-> pass" if outcome.passed else "-> FAIL")
    return outcome.passed


def gate(setup: Setup, *, quick: bool, only: Sequence[str]) -> tuple[bool, int]:
    """Run every selected check, even after a failure, so one run shows everything that is red. Returns whether all
    passed and how many checks were selected (one skipped for a source folder that does not exist yet counts)."""
    results = []
    selected = 0
    for profile in setup.profiles:
        for check in CHECKS[profile]:
            if (quick and check.slow) or (only and check.name not in only):
                continue
            selected += 1
            if check.needs_source and not (setup.root / setup.source[profile]).is_dir():
                heading(f"{profile}: {check.title}")
                print(f"nothing to check yet: {setup.source[profile]} does not exist\n-> pass")
                continue
            results.append(report(check, profile, check.run(setup)))
    return all(results), selected


def list_checks() -> None:
    """Print every registered check as `<profile>/<name>`, a tab and the title its heading carries in a report: the
    table that maps a report's headings to check names, for the bench."""
    for profile, checks in CHECKS.items():
        for check in checks:
            print(f"{profile}/{check.name}\t{check.title}")


def listed(names: Sequence[str]) -> str:
    """Names separated by commas; "none" for an empty list."""
    return ", ".join(names) or "none"


def selection_faults(setup: Setup, requested: Sequence[str], only: Sequence[str]) -> list[str]:
    """One line for each --profile that names no profile of this repository (`setup` still holds all of them), and for
    each --only that names no check of the profiles selected."""
    chosen = [profile for profile in setup.profiles if not requested or profile in requested]
    known = {check.name for profile in chosen for check in CHECKS[profile]}
    faults = [f"--profile {name} matches no profile of this repository ({listed(setup.profiles)})"
              for name in requested if name not in setup.profiles]
    faults += [f"--only {name} matches no check of {listed(chosen)}" for name in only if name not in known]
    return faults


def advisory(setup: Setup) -> None:
    """The tools that inform but do not block."""
    if "python" not in setup.profiles:
        return
    heading("vulture (possible dead code, confidence >= 60; advisory)")
    folders = [folder for folder in (setup.source["python"], setup.tests["python"]) if (setup.root / folder).is_dir()]
    found = uvx(setup, "VULTURE", *folders, "--min-confidence", "60") if folders else Outcome(True, "")
    print(found.output or "nothing")


def main(argv: Sequence[str] | None = None) -> int:
    """Command line entry point; exit code 1 when the gate is red."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--quick", action="store_true", help="the fast checks only; no Playwright, no advisory tools")
    parser.add_argument("--profile", action="append", default=[], help="limit to a profile; repeat for more")
    parser.add_argument("--only", action="append", default=[], help="run only the named check (ruff, pytest, ...)")
    parser.add_argument("--list-checks", action="store_true",
                        help="print `<profile>/<name>` and the heading title of every check, run nothing, exit 0")
    args = parser.parse_args(argv)
    if args.list_checks:
        list_checks()
        return 0
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # a tool prints UTF-8, a console may not
    setup = Setup.load(ROOT)
    faults = selection_faults(setup, args.profile, args.only)
    selected = tuple(p for p in setup.profiles if not args.profile or p in args.profile)
    setup = replace(setup, profiles=selected)
    ok, count = gate(setup, quick=args.quick, only=args.only)
    if not faults and (args.only or args.profile) and count == 0:
        faults = ["--quick, --profile and --only together select no check "
                  f"(--only: {listed(args.only)}; --profile: {listed(args.profile)})"]
    if not args.quick and not args.only:
        advisory(setup)
    if faults:
        heading("selection")
        print("\n".join(faults))
        ok = False
    print("\nGATE:", "green" if ok else "RED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

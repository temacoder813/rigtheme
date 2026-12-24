"""The weakened-tests check (F-TEST-02): a pull request does not delete a test or change an expected value unless it
cites a reason that exists.

    python .github/scripts/weakened_tests.py --base origin/main --head refs/remotes/pull/7/head
        --description-env PR_BODY

It compares the merge base of base and head with head (so what main changed after the branch point is not the pull
request's) and reads only git objects (`git diff`, `git show <rev>:<path>`, `git ls-tree`, `git log`): the pull
request's code is never checked out or run. The decision log is the exception: it is read at the tip of the base
branch, so an entry merged there after the branch was cut counts. A test is a pytest test (a `test_` function, or a
`test_` method of a `Test` class, in a `test_*.py` or `*_test.py` file, read with `ast`) or a Vitest or Playwright case
(an `it(...)` or `test(...)` call with a literal name in a `*.test.*` or `*.spec.*` file, read by a small scanner). It
is identified by file and name: `tests/test_a.py::test_total`, `web/tests/a.test.ts > math > adds two numbers`. A
renamed test file keeps its tests when git detects the rename.

    unreadable base      a changed test file whose base version does not parse: it cannot be shown that its tests
                         survived, so it is a finding, and deleting it is one too
    deleted test         an id on the base that is gone on the head, with its file if the file is gone
    changed literal      a constant inside an assertion (`assert`, `assert...(...)`, `expect(...)` chains, a
                         parametrize or `.each` table) that the base's version of a test has and the head's lacks
    cited reason         the pull request's description (read from the environment variable named by
                         --description-env) or a commit message in merge-base..head names a criterion id that is
                         a `### S1-AC-001` heading of a specs/<n>/PRODUCT.md on the head, or
                         `decision-log: YYYY-MM-DD, issue #N` for an entry `### YYYY-MM-DD, issue #N`
                         of docs/decision-log.md on the base branch (an entry merged there after the branch point
                         counts; an entry the pull request adds does not); a citation that does not resolve there
                         does not count, and every finding is excused by one
    runner configuration a changed pytest.ini, tox.ini, conftest.py, pytest section of pyproject.toml, vitest,
                         vitest workspace or playwright configuration is a warning, never a failure by itself

Adding tests, assertions or literals is never a finding. Nothing here reads who opened the pull request. Exit code 0
when nothing is found or every finding is excused, 1 when a finding has no cited reason, 2 when the check could not
run (git failed on a revision or an object, a revision is missing). Standard library only.
"""
import argparse
import ast
import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

CRITERION = re.compile(r"\bS\d+-AC-\d{3}\b")
HEADING = re.compile(r"^### (S\d+-AC-\d{3})[ \t]*$", re.MULTILINE)
DECISION = re.compile(r"decision-log:[ \t]*(\d{4}-\d{2}-\d{2}),[ \t]*issue[ \t]*#(\d+)")
ENTRY = re.compile(r"^### (\d{4}-\d{2}-\d{2}), issue #(\d+)(?!\d)", re.MULTILINE)
PRODUCT = re.compile(r"^specs/[^/]+/PRODUCT\.md$")
DECISION_LOG = "docs/decision-log.md"
PYTHON_TEST = re.compile(r"^(?:test_.*|.*_test)\.py$")
SCRIPT_TEST = re.compile(r".+\.(?:test|spec)\.(?:ts|tsx|js|jsx|mts|mjs|cts|cjs)$")
RUNNER_FILE = re.compile(r"^(?:pytest\.ini|tox\.ini|conftest\.py"
                         r"|(?:vitest\.(?:config|workspace)|playwright\.config)\..+)$")
TOML_HEADER = re.compile(r"""^\[\[?\s*(?:[\w.-]|"[^"]*"|'[^']*'|\s)+\]\]?\s*(?:#.*)?$""")
LABELS = {"id", "ids", "msg"}            # keywords that name or explain a case, not what it expects
MODIFIERS = {"only", "skip", "todo", "fixme", "fails", "concurrent", "sequential", "serial", "parallel", "each",
             "describe", "skipIf", "runIf", "shuffle", "retry", "repeats"}
ROOTS = {"it", "test", "describe"}
BEFORE_REGEX = {"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "else", "do", "yield",
                "await"}
NUMBER = re.compile(r"(?:0[xXbBoO][\da-fA-F_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?)n?")
NAME = re.compile(r"[A-Za-z_$\u0080-￿][\w$\u0080-￿]*")
HOW_TO_CITE = ("Name the reason in the pull request description or in a commit message: a criterion id "
               "(S<n>-AC-<nnn>) that is a '### <id>' heading of a specs/<n>/PRODUCT.md, or 'decision-log: YYYY-MM-DD, "
               "issue #N' for an entry of docs/decision-log.md that is on the base branch now: an entry this pull "
               "request adds does not count, so merge it first. Editing the description runs this check again.")

Tests = dict[str, Counter[str]]          # a test's name inside its file, and the literals its assertions hold
Token = tuple[str, str]                  # (kind, text): name, num, str, punct, regex or tpl


class CheckError(Exception):
    """The check could not run (a revision is missing, git failed)."""


@dataclass(frozen=True)
class Change:
    """One path of the diff from the merge base to the head: git's status letter, the old path and the new one."""

    status: str
    old: str
    new: str


# --- git objects, read only ----------------------------------------------------------------------------------------

def git(root: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git in the repository and return what it said, without judging it."""
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False)


def git_out(root: str, *args: str) -> str:
    """The output of a git command that must succeed."""
    done = git(root, *args)
    if done.returncode != 0:
        raise CheckError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def show(root: str, rev: str, path: str) -> str | None:
    """A file as a revision has it. None only when git read the revision and the path is not in it; any other git
    failure (a revision it cannot read, a damaged object) is a CheckError, never an absent file."""
    listed = git(root, "ls-tree", "--name-only", rev, "--", path)
    if listed.returncode == 0 and not listed.stdout.strip():
        return None
    done = listed if listed.returncode != 0 else git(root, "show", f"{rev}:{path}")
    if done.returncode != 0:
        raise CheckError(f"cannot read {path} at {rev}: {done.stderr.strip()}")
    return done.stdout


def changes_between(root: str, base: str, head: str) -> list[Change]:
    """What the head changes since the base, with renames detected."""
    parts = git_out(root, "diff", "-M", "--name-status", "-z", base, head).split("\0")
    found, i = [], 0
    while i < len(parts) and parts[i]:
        width = 3 if parts[i][0] in "RC" else 2
        names = parts[i + 1:i + width]
        found.append(Change(parts[i][0], names[0], names[-1]))
        i += width
    return found


# --- Python tests --------------------------------------------------------------------------------------------------

def constants(node: ast.AST) -> Iterator[str]:
    """Every literal constant under a node as Python writes it; -5 is one literal, and a label is not a value."""
    if isinstance(node, ast.Constant):
        if node.value is not Ellipsis:
            yield repr(node.value)
        return
    operand = node.operand if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) else None
    if isinstance(operand, ast.Constant) and isinstance(operand.value, int | float) and operand.value is not True:
        yield repr(-operand.value)
        return
    for child in ast.iter_child_nodes(node):
        if not (isinstance(child, ast.keyword) and child.arg in LABELS):
            yield from constants(child)


def parametrized(decorators: Sequence[ast.expr]) -> Iterator[str]:
    """The literals in the values of the `parametrize` decorators."""
    for decorator in decorators:
        if isinstance(decorator, ast.Call) and getattr(decorator.func, "attr", "") == "parametrize":
            for value in [*decorator.args[1:2], *(kw.value for kw in decorator.keywords if kw.arg == "argvalues")]:
                yield from constants(value)


def asserted(node: ast.AST) -> Iterator[str]:
    """The literals of one `assert` statement's test (not its message), or of one `assert...(...)` call."""
    if isinstance(node, ast.Assert):
        yield from constants(node.test)
    elif isinstance(node, ast.Call):
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
        if name.startswith("assert"):
            for part in [*node.args, *(kw.value for kw in node.keywords if kw.arg not in LABELS)]:
                yield from constants(part)


def python_literals(test: ast.FunctionDef | ast.AsyncFunctionDef, inherited: Sequence[ast.expr] = ()) -> Counter[str]:
    """The expected literals of a test: its assertions' constants and the values of its parametrize tables."""
    found = Counter(parametrized([*inherited, *test.decorator_list]))
    for statement in test.body:
        for node in ast.walk(statement):
            found.update(asserted(node))
    return found


def python_tests(source: str) -> Tests:
    """The tests of a Python file by name: `test_x` at module level, `TestX::test_y` in a class. Raises SyntaxError."""
    found: Tests = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test_"):
            found[node.name] = python_literals(node)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and item.name.startswith("test_"):
                    found[f"{node.name}::{item.name}"] = python_literals(item, node.decorator_list)
    return found


# --- Vitest and Playwright cases -----------------------------------------------------------------------------------

def quoted(source: str, i: int, tokens: list[Token]) -> int:
    """Skip a quoted string that starts at i, record it, and return where it ends."""
    quote, j = source[i], i + 1
    while j < len(source) and source[j] not in (quote, "\n"):
        j += 2 if source[j] == "\\" else 1
    tokens.append(("str", source[i + 1:j]))
    return j + 1


def template(source: str, i: int, tokens: list[Token], braces: list[str], opening: bool) -> int:
    """Skip template text from i. A template with no `${` is one string; a `${` puts the code inside back in the
    token stream and remembers to come back here at its closing brace."""
    j = i
    while j < len(source):
        if source[j] == "\\":
            j += 2
        elif source[j] == "`":
            if opening and "${" not in source[i:j]:
                tokens.append(("str", source[i:j]))
            return j + 1
        elif source.startswith("${", j):
            if opening:
                tokens.append(("tpl", ""))
            braces.append("${")
            return j + 2
        else:
            j += 1
    return j


def regex_allowed(tokens: list[Token]) -> bool:
    """Whether a `/` here starts a regular expression and not a division."""
    if not tokens:
        return True
    kind, text = tokens[-1]
    if kind in ("num", "str", "tpl", "regex"):
        return False
    return text in BEFORE_REGEX if kind == "name" else text not in ")]}"


def regex_end(source: str, i: int) -> int | None:
    """Where the regular expression that starts at i ends (flags included), or None when it is not one."""
    j, in_class = i + 1, False
    while j < len(source) and source[j] != "\n":
        if source[j] == "\\":
            j += 1
        elif source[j] == "[":
            in_class = True
        elif source[j] == "]":
            in_class = False
        elif source[j] == "/" and not in_class:
            flags = NAME.match(source, j + 1)
            return flags.end() if flags else j + 1
        j += 1
    return None


def comment_end(source: str, i: int) -> int | None:
    """Where the comment that starts at i ends, or None when there is no comment at i."""
    if source.startswith("//", i):
        end = source.find("\n", i)
        return len(source) if end < 0 else end + 1
    if source.startswith("/*", i):
        end = source.find("*/", i + 2)
        return len(source) if end < 0 else end + 2
    return None


def number_at(source: str, i: int) -> re.Match[str] | None:
    """The number literal that starts at i, if one does."""
    if source[i].isdigit() or (source[i] == "." and source[i + 1:i + 2].isdigit()):
        return NUMBER.match(source, i)
    return None


def track_braces(braces: list[str], char: str) -> None:
    """Remember an opening `{`, and forget it again at its `}`."""
    if char == "{":
        braces.append("{")
    elif char == "}" and braces:
        braces.pop()


def tokenize(source: str) -> list[Token]:
    """Names, numbers, strings and punctuation, with comments, regular expressions and template text left out."""
    tokens: list[Token] = []
    braces: list[str] = []
    i = 0
    while i < len(source):
        char = source[i]
        if char.isspace():
            i += 1
        elif (end := comment_end(source, i)) is not None:
            i = end
        elif char in "'\"":
            i = quoted(source, i, tokens)
        elif char == "`":
            i = template(source, i + 1, tokens, braces, True)
        elif char == "}" and braces and braces[-1] == "${":
            braces.pop()
            i = template(source, i + 1, tokens, braces, False)
        elif char == "/" and regex_allowed(tokens) and (end := regex_end(source, i)) is not None:
            tokens.append(("regex", ""))
            i = end
        elif match := (number_at(source, i) or NAME.match(source, i)):
            tokens.append(("num" if match.re is NUMBER else "name", match.group()))
            i = match.end()
        else:
            track_braces(braces, char)
            tokens.append(("punct", char))
            i += 1
    return tokens


def paren_pairs(tokens: list[Token]) -> dict[int, int]:
    """For each `(` the index of its `)`."""
    pairs: dict[int, int] = {}
    stack: list[int] = []
    for i, token in enumerate(tokens):
        if token == ("punct", "("):
            stack.append(i)
        elif token == ("punct", ")") and stack:
            pairs[stack.pop()] = i
    return pairs


def literals(tokens: list[Token], lo: int, hi: int) -> Iterator[str]:
    """The strings, numbers, booleans and nulls in tokens[lo:hi]; a number after a unary minus keeps its sign."""
    for k in range(lo, hi):
        kind, text = tokens[k]
        if kind == "str":
            yield repr(text)
        elif kind == "num":
            unary = k - 2 < lo or (tokens[k - 2][0] == "punct" and tokens[k - 2][1] not in ")]")
            yield f"-{text}" if tokens[k - 1] == ("punct", "-") and unary else text
        elif kind == "name" and text in ("true", "false", "null"):
            yield text


def chain_end(tokens: list[Token], pairs: dict[int, int], j: int) -> int:
    """Where a call chain such as `(x).not.toBe(5)` ends, starting after its first name."""
    while j < len(tokens):
        if j in pairs:
            j = pairs[j] + 1
        elif tokens[j] == ("punct", ".") and j + 1 < len(tokens) and tokens[j + 1][0] == "name":
            j += 2
        else:
            break
    return j


def expected(tokens: list[Token], pairs: dict[int, int], lo: int, hi: int) -> Iterator[str]:
    """The literals in the `expect(...)` chains and `assert...(...)` calls between lo and hi."""
    i = lo
    while i < hi:
        kind, text = tokens[i]
        if kind == "name" and (text == "expect" or text.startswith("assert")):
            end = chain_end(tokens, pairs, i + 1)
            yield from literals(tokens, i + 1, end)
            i = max(end, i + 1)
        else:
            i += 1


@dataclass(frozen=True)
class Call:
    """A recognised `it(...)`, `test(...)` or `describe(...)` call: its literal name, whether it is a suite, where its
    last argument list opens and closes, and the argument lists before it (an `.each` table)."""

    name: str
    suite: bool
    opening: int
    closing: int
    tables: tuple[tuple[int, int], ...]


def modifiers(tokens: list[Token], j: int) -> tuple[list[str], int]:
    """The `.only`, `.skip`, `.each`... after a call's first name, and where they end."""
    chain: list[str] = []
    while j + 1 < len(tokens) and tokens[j] == ("punct", ".") and tokens[j + 1][0] == "name":
        chain.append(tokens[j + 1][1])
        j += 2
    return chain, j


def argument_lists(tokens: list[Token], pairs: dict[int, int], j: int, each: bool) -> list[tuple[int, int]]:
    """The argument lists that follow, as (open, close): `.each(table)` and then the call's own. The table of
    ``it.each`a | b`(...)`` is one string token."""
    groups: list[tuple[int, int]] = []
    if each and j < len(tokens) and tokens[j][0] == "str":
        groups.append((j, j + 1))
        j += 1
    while j in pairs:
        groups.append((j, pairs[j]))
        j = pairs[j] + 1
    return groups


def parse_call(tokens: list[Token], pairs: dict[int, int], i: int) -> Call | None:
    """The call that starts at token i, or None when it is not a test or suite with a literal name."""
    if tokens[i][0] != "name" or tokens[i][1] not in ROOTS or tokens[i - 1:i] == [("punct", ".")]:
        return None
    chain, j = modifiers(tokens, i + 1)
    groups = argument_lists(tokens, pairs, j, "each" in chain)
    if not groups or not set(chain) <= MODIFIERS or groups[-1][0] not in pairs:
        return None
    start, end = groups[-1]
    if tokens[start + 1][0] != "str" or tokens[start + 2][1] not in (",", ")" if "todo" in chain else ","):
        return None
    return Call(tokens[start + 1][1], tokens[i][1] == "describe" or "describe" in chain, start, end,
                tuple(groups[:-1]))


def scan(tokens: list[Token], pairs: dict[int, int], span: range, names: tuple[str, ...], found: Tests) -> None:
    """Collect the cases in the span of tokens, named by the suites around them."""
    i = span.start
    while i < span.stop:
        call = parse_call(tokens, pairs, i)
        if call is None:
            i += 1
        elif call.suite:
            scan(tokens, pairs, range(call.opening + 1, call.closing), (*names, call.name), found)
            i = call.closing + 1
        else:
            name = " > ".join((*names, call.name))
            while name in found:
                name += " (again)"
            found[name] = Counter(expected(tokens, pairs, call.opening + 2, call.closing))
            for table_lo, table_hi in call.tables:
                found[name].update(literals(tokens, table_lo, table_hi))
            i = call.closing + 1


def script_tests(source: str) -> Tests:
    """The cases of a Vitest or Playwright file by name: `math > adds two numbers`."""
    tokens = tokenize(source)
    found: Tests = {}
    scan(tokens, paren_pairs(tokens), range(len(tokens)), (), found)
    return found


# --- comparing the two sides ---------------------------------------------------------------------------------------

def kind_of(path: str) -> str | None:
    """"python" or "script" for a test file, None for any other file."""
    name = PurePosixPath(path).name
    return "python" if PYTHON_TEST.match(name) else "script" if SCRIPT_TEST.match(name) else None


def full_name(path: str, name: str) -> str:
    """A test as the check names it: `path::name` for pytest, `path > name` for a case."""
    return f"{path}::{name}" if kind_of(path) == "python" else f"{path} > {name}"


def tests_in(path: str, source: str | None) -> Tests:
    """The tests of a file's text; none for a file that is not a test file or has no text. Raises SyntaxError."""
    kind = kind_of(path)
    if source is None or kind is None:
        return {}
    try:
        return python_tests(source) if kind == "python" else script_tests(source)
    except ValueError as error:
        raise SyntaxError(str(error)) from error


def weakened(change: Change, before: str | None, after: str | None) -> list[str]:
    """The findings for one changed path: tests that are gone, and expected literals the head's version lacks."""
    found: list[str] = []
    old: Tests | None
    try:
        old = tests_in(change.old, before) if change.status != "A" else {}
    except SyntaxError:
        old = None
        found.append(f"{change.old} could not be read on the base: it does not parse, so it cannot be shown that "
                     "its tests survived")
    try:
        new = tests_in(change.new, after) if change.status != "D" else {}
    except SyntaxError:
        return [*found, f"{change.new} does not parse on the head, so it cannot be shown that its tests survived"]
    if old is None:
        return found
    found += [f"{full_name(change.old, name)} was deleted" for name in old if name not in new]
    for name in old.keys() & new.keys():
        found += [f"{full_name(change.new, name)}: the expected literal {literal} changed"
                  for literal in sorted((old[name] - new[name]).elements())]
    return found


def pytest_sections(text: str | None) -> str:
    """The lines of the `[tool.pytest...]` tables of a pyproject.toml, without blank lines and comments."""
    keep, lines = False, []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if TOML_HEADER.match(stripped):
            keep = stripped.strip("[] ").replace(" ", "").startswith("tool.pytest")
        if keep and stripped and not stripped.startswith("#"):
            lines.append(stripped)
    return "\n".join(lines)


def pytest_changed(root: str, base: str, head: str, change: Change) -> bool:
    """Whether the pytest tables of a pyproject.toml differ between the base's version and the head's."""
    return pytest_sections(show(root, base, change.old)) != pytest_sections(show(root, head, change.new))


def runner_files(root: str, base: str, head: str, changes: Sequence[Change]) -> list[str]:
    """The changed test-runner configuration files, a pyproject.toml only when its pytest section differs."""
    found: list[str] = []
    for change in changes:
        for path in dict.fromkeys((change.new, change.old)):
            name = PurePosixPath(path).name
            if RUNNER_FILE.match(name) or (name == "pyproject.toml" and pytest_changed(root, base, head, change)):
                found.append(path)
                break
    return found


# --- the cited reasons ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Citations:
    """What the description and commit messages cite: the citations that resolve (a criterion on the head, a decision
    on the base branch), and those that do not."""

    resolved: tuple[str, ...]
    missing: tuple[str, ...]


def citations(root: str, base: str, head: str, text: str) -> Citations:
    """Look each criterion id in the text up in the head's PRODUCT.md files, and each decision-log reference up in the
    decision log at the tip of the base branch `base` (the decision is read on the base branch, the criterion on the
    head), so a pull request cannot add the entry that excuses its own finding."""
    tree = git_out(root, "ls-tree", "-r", "--name-only", "-z", head).split("\0")
    headings = {found: path for path in tree if PRODUCT.match(path)
                for found in HEADING.findall(show(root, head, path) or "")}
    entries = set(ENTRY.findall(show(root, base, DECISION_LOG) or ""))
    resolved, missing = [], []
    for criterion in dict.fromkeys(CRITERION.findall(text)):
        if criterion in headings:
            resolved.append(f"{criterion} ({headings[criterion]})")
        else:
            missing.append(f"{criterion} was not found: no '### {criterion}' heading in a specs/<n>/PRODUCT.md "
                           "on the head")
    for date, issue in dict.fromkeys(DECISION.findall(text)):
        label = f"decision-log: {date}, issue #{issue}"
        if (date, issue) in entries:
            resolved.append(f"{label} ({DECISION_LOG})")
        else:
            missing.append(f"{label} was not found: no '### {date}, issue #{issue}' entry in {DECISION_LOG} "
                           "on the base branch; merge the entry to the base branch first")
    return Citations(tuple(resolved), tuple(missing))


# --- the verdict ---------------------------------------------------------------------------------------------------

def annotation(level: str, message: str, file: str | None = None) -> str:
    """A GitHub workflow command, with the characters it reserves escaped."""
    where = ""
    if file is not None:
        where = " file=" + file.replace("%", "%25").replace(":", "%3A").replace(",", "%2C").replace("\n", "%0A")
    return f"::{level}{where}::" + message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def verdict(findings: Sequence[str], warnings: Sequence[str], cited: Citations) -> tuple[int, list[str]]:
    """The exit code and the lines to print."""
    lines = [annotation("warning", "Test-runner configuration changed: check that it does not hide, skip or loosen "
                        "tests.", path) for path in warnings]
    if not findings:
        return 0, [*lines, "weakened tests: passed"]
    if cited.resolved:
        lines += [f"weakened tests: {len(findings)} finding(s), excused by {', '.join(cited.resolved)}:",
                  *(f"  {found}" for found in findings), *(f"  {note}" for note in cited.missing)]
        return 0, lines
    lines += [annotation("error", found) for found in findings]
    lines += ["weakened tests: a test was deleted or an expected literal changed, with no cited reason."]
    lines += [f"  {note}" for note in cited.missing]
    return 1, [*lines, HOW_TO_CITE]


def check(root: str, base: str, head: str, description: str) -> tuple[int, list[str]]:
    """Compare the head with the merge base and judge the findings against the cited reasons."""
    found_base = git(root, "merge-base", base, head)
    if found_base.returncode != 0:
        raise CheckError(found_base.stderr.strip() or f"{base} and {head} have no history in common")
    origin = found_base.stdout.strip()
    changes = changes_between(root, origin, head)
    findings: list[str] = []
    for change in changes:
        if kind_of(change.old) or kind_of(change.new):
            findings += weakened(change, show(root, origin, change.old), show(root, head, change.new))
    messages = git_out(root, "log", "--format=%B", f"{origin}..{head}")
    cited = citations(root, base, head, f"{description}\n{messages}") if findings else Citations((), ())
    return verdict(findings, runner_files(root, origin, head, changes), cited)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the check; see the module docstring for the exit codes."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, help="the branch the pull request targets, such as origin/main")
    parser.add_argument("--head", required=True, help="the pull request's head, such as refs/remotes/pull/7/head")
    parser.add_argument("--description-env", help="the environment variable that holds the pull request description")
    parser.add_argument("--root", default=".", help="the repository to read (default: the current folder)")
    args = parser.parse_args(argv)
    try:
        code, lines = check(args.root, args.base, args.head, os.environ.get(args.description_env or "", ""))
    except CheckError as error:
        print(f"weakened tests: could not run: {error}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())

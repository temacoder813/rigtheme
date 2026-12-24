"""The spec check (F-WORK-06): the spec files a pull request commits must be the ones filed on the issue.

A slice issue carries PRODUCT.md and TECH.md between markers that state each file's SHA-256. The orchestrator commits
them unchanged to specs/<issue>/ as the branch's first commit, and no builder edits them. This check refuses a pull
request whose spec files differ from what was filed, that changes any other file under specs/, or that closes a slice
issue without committing its spec files; and an issue edited after filing, which the orchestrator re-gates and
re-files instead of building from the edited text.

In CI it runs from main's copy on pull_request_target and reads the pull request through the API: no code from the
pull request runs. The orchestrator runs the same check on its pushed branch before opening the pull request:

    GH_TOKEN=$(gh auth token) python .github/scripts/spec_check.py --repo OWNER/NAME --branch BRANCH --issue 42
"""
import argparse
import hashlib
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

SPEC_FILES = ("PRODUCT.md", "TECH.md")
OPEN = re.compile(r"<!-- spec-file: (?P<name>\S+) sha256=(?P<sha>[0-9a-f]{64}) -->")
MARKER_TEXT = re.compile(r"<!-- spec-file", re.IGNORECASE)  # such text, however damaged, means the issue carries specs
CLOSE = "<!-- /spec-file -->"
SPEC_PATH = re.compile(r"specs/(?P<issue>\d+)/(?P<name>[^/]+)")
CLOSING = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+(?:https://github\.com/(?P<url>[\w.-]+/[\w.-]+)"
                     r"/issues/|(?P<repo>[\w.-]+/[\w.-]+)#|#)(?P<number>\d+)\b", re.IGNORECASE)
PAGE = 100                                  # items per page of a pull request's files or commits
COMPARE_LIMIT = 300                         # the most files GitHub's compare lists
ISSUE_QUERY = ("query($owner: String!, $name: String!, $number: Int!) "
               "{ repository(owner: $owner, name: $name) { issue(number: $number) { body lastEditedAt } } }")
LINKED_QUERY = ("query($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) "
                "{ pullRequest(number: $number) { closingIssuesReferences(first: 100) "
                "{ nodes { number repository { nameWithOwner } } } } } }")


class SpecError(ValueError):
    """An issue body whose spec markers cannot be read."""


@dataclass(frozen=True)
class Filed:
    """A slice issue as GitHub holds it: its body, and whether anyone edited it after filing."""

    body: str
    edited: bool


def normalised(text: str) -> bytes:
    """A spec file's bytes as both sides hash them: LF endings, no blank first or last line, one final LF."""
    lines = text.replace("\r\n", "\n").split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return ("\n".join(lines) + "\n").encode("utf-8")


def digest(text: str) -> str:
    """The SHA-256 a spec marker states for this text."""
    return hashlib.sha256(normalised(text)).hexdigest()


def spec_files(body: str) -> dict[str, tuple[str, str]]:
    """Each spec file in an issue body, by name: the hash its marker states, and the text between its markers."""
    found: dict[str, tuple[str, str]] = {}
    lines = body.replace("\r\n", "\n").split("\n")
    opened: tuple[str, str, int] | None = None
    for index, line in enumerate(lines):
        marker = OPEN.fullmatch(line.strip())
        if marker and opened is not None:
            raise SpecError(f"{marker['name']} opens inside another spec file")
        if marker:
            opened = (marker["name"], marker["sha"], index)
        elif line.strip() == CLOSE:
            if opened is None:
                raise SpecError("a closing spec marker with no opening one")
            name, sha, first = opened
            if name in found:
                raise SpecError(f"{name} is filed twice")
            found[name] = (sha, "\n".join(lines[first + 1:index]))
            opened = None
    if opened is not None:
        raise SpecError(f"{opened[0]} has no closing marker")
    return found


def closing_numbers(text: str, repo: str) -> set[int]:
    """The issues of `repo` a text closes as GitHub reads it: `Closes #7`, `fixes: owner/name#7`, or the issue's URL."""
    found: set[int] = set()
    for match in CLOSING.finditer(text):
        named = match["url"] or match["repo"]
        if named is None or named.lower() == repo.lower():
            found.add(int(match["number"]))
    return found


def _spec_folders(changed: Sequence[tuple[str, str]]) -> tuple[dict[int, set[str]], list[str]]:
    """The spec files a change adds, by issue, and the reasons any other change under specs/ is refused."""
    folders: dict[int, set[str]] = {}
    refused: list[str] = []
    for status, path in changed:
        if path.split("/", 1)[0].lower() != "specs":
            continue
        spec = SPEC_PATH.fullmatch(path)
        if spec is None or spec["name"] not in SPEC_FILES:
            refused.append(f"{path}: only specs/<issue>/PRODUCT.md and TECH.md belong under specs/")
        elif status != "added":
            refused.append(f"{path} is {status}: a slice's spec files are added once and never changed")
        else:
            folders.setdefault(int(spec["issue"]), set()).add(spec["name"])
    if len(folders) > 1:
        refused.append(f"a pull request carries one slice's specs, not those of {sorted(folders)}")
    return folders, refused


def _against_issue(number: int, names: set[str], committed: Callable[[str], str | None],
                   filed: Filed | None) -> list[str]:
    """The reasons specs/<number>/ is not what was filed on issue #number."""
    if filed is None:
        return [f"specs/{number}/: there is no issue #{number}"]
    refused = []
    if filed.edited:
        refused.append(f"#{number} was edited after filing; re-gate and re-file it, do not build from the edit")
    try:
        on_issue = spec_files(filed.body)
    except SpecError as error:
        return [*refused, f"#{number}: {error}"]
    for name in SPEC_FILES:
        if name not in on_issue:
            refused.append(f"#{number} files no {name}")
            continue
        stated, text = on_issue[name]
        if digest(text) != stated:
            refused.append(f"#{number}'s {name} does not match the hash its own marker states")
        if name not in names:
            refused.append(f"specs/{number}/{name} is missing")
            continue
        content = committed(f"specs/{number}/{name}")
        if content is None or digest(content) != stated:
            refused.append(f"specs/{number}/{name} is not the file filed on #{number}")
    return refused


def problems(changed: Sequence[tuple[str, str]], committed: Callable[[str], str | None],
             issue: Callable[[int], Filed | None], closes: Iterable[int]) -> list[str]:
    """Every reason a change fails the spec check; none when it passes.

    `changed` holds (status, path) for each file the change touches, a rename also listing its old path as removed;
    `committed` reads a file as the change commits it; `issue` reads an issue, or gives None for no such issue;
    `closes` holds the issues the change says it closes.
    """
    folders, refused = _spec_folders(changed)
    for number in sorted(set(closes) - set(folders)):
        filed = issue(number)
        if filed is not None and MARKER_TEXT.search(filed.body):
            refused.append(f"closes #{number}, which carries spec files, but commits no specs/{number}/")
    for number, names in sorted(folders.items()):
        refused.extend(_against_issue(number, names, committed, issue(number)))
    return refused


class GitHub:
    """The repository's pull requests, branches, files and issues, read through GitHub's API with a token."""

    def __init__(self, repo: str, token: str) -> None:
        self.repo = repo
        self.owner, self.name = repo.split("/", 1)
        self.token = token

    def _get(self, path: str, accept: str = "application/vnd.github+json", body: bytes | None = None) -> bytes:
        headers = {"Accept": accept, "Authorization": f"Bearer {self.token}", "X-GitHub-Api-Version": "2022-11-28"}
        with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/{path}", data=body,
                                                           headers=headers), timeout=30) as answer:
            return answer.read()

    def _json(self, path: str) -> Any:  # GitHub's JSON, read by the field names its API documents
        return json.loads(self._get(path))

    def _pages(self, path: str) -> list[Any]:
        items: list[Any] = []
        page = 1
        while True:
            batch = self._json(f"{path}?per_page={PAGE}&page={page}")
            items.extend(batch)
            if len(batch) < PAGE:
                return items
            page += 1

    def _graphql(self, query: str, number: int) -> dict[str, Any]:
        """A query's repository data; any error but "not found" stops the check, so an error never reads as no
        issue."""
        variables = {"owner": self.owner, "name": self.name, "number": number}
        answer = json.loads(self._get("graphql", body=json.dumps({"query": query, "variables": variables}).encode()))
        errors = [error for error in answer.get("errors") or [] if error.get("type") != "NOT_FOUND"]
        if errors or not (answer.get("data") or {}).get("repository"):
            reason = errors[0].get("message", errors[0]) if errors else "no repository in the answer"
            raise RuntimeError(f"GitHub's API: {reason}")
        return answer["data"]["repository"]

    def committed(self, ref: str) -> Callable[[str], str | None]:
        """Reads a file as `ref` commits it, or gives None when `ref` has no such file."""
        def read(path: str) -> str | None:
            try:
                raw = self._get(f"repos/{self.repo}/contents/{path}?ref={ref}",
                                accept="application/vnd.github.raw+json")
            except urllib.error.HTTPError as error:
                if error.code == 404:
                    return None
                raise
            return raw.decode("utf-8")
        return read

    def issue(self, number: int) -> Filed | None:
        """Issue #number's body and whether it was edited after filing, or None when no issue has that number."""
        found = self._graphql(ISSUE_QUERY, number).get("issue")
        if found is None:
            return None
        return Filed(body=found["body"] or "", edited=found["lastEditedAt"] is not None)

    def pull_request(self, number: int) -> tuple[list[tuple[str, str]], Callable[[str], str | None], list[int]]:
        """A pull request's changed files, a reader of its head commit, and every issue it closes: by its title or
        body (a squash merge puts the title in the commit), its commit messages, or a link in its sidebar."""
        pull = self._json(f"repos/{self.repo}/pulls/{number}")
        files = self._pages(f"repos/{self.repo}/pulls/{number}/files")
        commits = self._pages(f"repos/{self.repo}/pulls/{number}/commits")
        if len(files) != pull["changed_files"]:      # the files API lists at most 3,000
            raise RuntimeError(f"the API listed {len(files)} of {pull['changed_files']} changed files")
        if len(commits) != pull["commits"]:          # the commits API lists at most 250
            raise RuntimeError(f"the API listed {len(commits)} of {pull['commits']} commits")
        closes = closing_numbers(pull["title"], self.repo) | closing_numbers(pull.get("body") or "", self.repo)
        for commit in commits:
            closes |= closing_numbers(commit["commit"]["message"], self.repo)
        linked = self._graphql(LINKED_QUERY, number)["pullRequest"]["closingIssuesReferences"]["nodes"]
        closes |= {n["number"] for n in linked if n["repository"]["nameWithOwner"].lower() == self.repo.lower()}
        return _changes(files), self.committed(pull["head"]["sha"]), sorted(closes)

    def branch(self, name: str, base: str = "main") -> tuple[list[tuple[str, str]], Callable[[str], str | None],
                                                             list[int]]:
        """A pushed branch's files changed against `base`, a reader of its head commit, and the issues its commit
        messages close. A compare GitHub cannot list whole is refused, never read as fewer changes."""
        compared = self._json(f"repos/{self.repo}/compare/{base}...{name}")
        if "files" not in compared:
            raise RuntimeError(f"GitHub's compare of {base}...{name} lists no files")
        if len(compared["files"]) >= COMPARE_LIMIT:
            raise RuntimeError(f"the compare lists at most {COMPARE_LIMIT} files; open the pull request and let CI "
                               "check it")
        closes: set[int] = set()
        for commit in compared.get("commits") or []:
            closes |= closing_numbers(commit["commit"]["message"], self.repo)
        return _changes(compared["files"]), self.committed(name), sorted(closes)


def _changes(files: Iterable[dict[str, str]]) -> list[tuple[str, str]]:
    """(status, path) for each changed file; a renamed file's old path is listed as removed."""
    changed: list[tuple[str, str]] = []
    for item in files:
        changed.append((item["status"], item["filename"]))
        if item.get("previous_filename"):
            changed.append(("removed", item["previous_filename"]))
    return changed


def main(argv: Sequence[str] | None = None) -> int:
    """Runs the check on a pull request or a pushed branch; exit 1 with each reason when it fails."""
    parser = argparse.ArgumentParser(description="The spec check (F-WORK-06).")
    parser.add_argument("--repo", required=True, help="OWNER/NAME")
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--pr", type=int, help="the pull request to check (CI)")
    where.add_argument("--branch", help="a pushed branch to check against main, before its pull request exists")
    parser.add_argument("--issue", type=int, action="append", default=[], help="with --branch: an issue it closes")
    args = parser.parse_args(argv)
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        print("spec check: set GH_TOKEN, for example GH_TOKEN=$(gh auth token)", file=sys.stderr)
        return 2
    github = GitHub(args.repo, token)
    try:
        if args.pr is not None:
            changed, committed, closes = github.pull_request(args.pr)
        else:
            changed, committed, closes = github.branch(args.branch)
            closes = sorted({*closes, *args.issue})
        refused = problems(changed, committed, github.issue, closes)
    except (RuntimeError, OSError, ValueError, LookupError, TypeError, http.client.HTTPException) as error:
        # Every failure to look exits 2, never 0: network and timeouts (OSError), bad JSON or text (ValueError),
        # an answer without the expected fields (LookupError, TypeError).
        print(f"spec check: could not check: {error}", file=sys.stderr)
        return 2
    for reason in refused:
        print(f"spec check: {reason}", file=sys.stderr)
    print("spec check: failed" if refused else "spec check: passed")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())

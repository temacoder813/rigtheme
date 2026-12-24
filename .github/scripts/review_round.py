"""The AI review's ladder (decision Q-06, F-REVIEW-06): which model and effort review round N of a pull request, and
what the earlier rounds found.

    python .github/scripts/review_round.py --comments comments.jsonl --head <sha> [--light]
        [--previous-findings-out FILE] [--bot LOGIN]
    python .github/scripts/review_round.py --comments comments.jsonl --head <sha> --record --round N --model M
        --effort E --outcome O [--if-block] [--bot LOGIN]

Rounds 1 to 3 run at the starting level. From round 4 the reviewer steps up one level per round until Opus 5.5 at max
effort, then holds there. The starting level is the one the first project's review ran at: Opus 5.5 for a pull
request that changes code or instructs agents, Sonnet 5.5 for one that changes only Markdown that is not an
instruction (--light). The levels, in order:

    Sonnet 5.5 at medium, high, extra high, max; then Opus 5.5 at medium, high, extra high, max.

The round comes from the bench's own earlier comments on the pull request: each one is a record whose first
line is a marker that states its round and the commit it reviewed. The next round is one more than the highest round
stated, except that a second run on a commit that already has a record is that commit's round again (a re-run is not a
new round). A review that was cancelled after it posted its findings block is recorded too, as cancelled, so its round
is used up; when no record could be posted, a block of the next round for another unrecorded commit moves the round on
by one, so the next review does not give its findings the same ids. Only comments by the bot login (--bot; the
default is github-actions[bot], and the bench's review job passes the login its GitHub CLI is signed in as) that are
exactly the bench's record count: the AI reviewer posts as the same login, and a comment of its that quotes a marker
(or that a pull request's text talked it into writing) is not one. The coder's ladder and the `blocked-owner` label
belong to the orchestrator, not to CI.

Findings. Each review ends its summary with a findings block,
`<!-- automated-kit-findings round=N head=<sha> {json} -->`,
whose JSON is {"findings": [{id, lens, severity, path, line, status}]}: the same findings as the summary lists, by
stable id (`R<round that raised it>-<n>`, never reused), the lens that raised it, severity B or M, status open or
fixed. A finding keeps its id in every later round, where the block lists it again as open or fixed. A block that is
not exactly that shape is ignored whole. A block counts as an earlier finding only once its round and head are recorded:
the block of a cancelled run whose record was never posted, or of a commit whose round was recorded for another commit,
is never given to a later round. From the blocks this script works out, for each lens, how many findings it has
raised (and how many of those are B and M, and how many are fixed), which earlier findings are still open, and so the
`Yield:` line of the bench's record; the agent writes none of it. The reviewer's blocks come from comments by
the bot login and are checked here, but a finding is still only a proposal (F-REVIEW-01). The lenses are correctness,
silent-failures, tests, security and dependencies; a block written before kit 0.8 may still carry a finding with the
lens workflows, which keeps its id and status but is counted under no lens.

The recorded head is the commit the latest earlier round reviewed, read only from a record of the exact shape the
bench posts (never from a comment that merely quotes a marker): the next review looks at the change since it. A round
recorded as cancelled reviewed nothing, so it is no recorded head.

Prints round, model, effort and previous_head (empty when there is no recorded head). With
--previous-findings-out it also writes the earlier findings that are still open to a file for the reviewer to read.
With --record it prints the record comment instead; with --if-block as well, only when this round's findings block for
this commit was posted since the last record of that round and commit, and otherwise it prints nothing and exits 3.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path

DEFAULT_BOT = "github-actions[bot]"
BOT = DEFAULT_BOT   # set_bot changes it for a run: --bot
LENSES = ("correctness", "silent-failures", "tests", "security", "dependencies")
LEGACY_LENSES = ("workflows",)   # a block written before kit 0.8 may carry it; no review raises it any more
SEVERITIES = ("B", "M")
STATUSES = ("open", "fixed")
YIELD_LENS = r"(?:0|[1-9]\d*(?: \((?:B\d+ M\d+|B\d+|M\d+), fixed \d+\)))"   # how yield_line writes one lens
YIELD_LINE = r"Yield: " + "; ".join(rf"{lens} {YIELD_LENS}" for lens in LENSES)
OLD_YIELD_LINE = r"Yield: " + "; ".join(   # kit 0.3.0 to 0.7 wrote the legacy lens between tests and security
    rf"{lens} {YIELD_LENS}" for lens in (*LENSES[:3], *LEGACY_LENSES, *LENSES[3:]))
RECORD = re.compile(   # the whole comment the bench's review job posts as a round's record, and nothing else
    r"<!-- automated-kit-review round=(\d+) head=([0-9a-f]{7,40}) -->\n"
    r"AI review round \1 of this pull request: [\w.-]+ at \w+ effort, on commit [0-9a-f]{12} \((?P<outcome>\w+)\)\."
    rf"(?:\n(?:{YIELD_LINE}|{OLD_YIELD_LINE}))?")   # optional (kit 0.3.0); the six-lens line of kit 0.3 to 0.7 counts
BLOCK = re.compile(r"<!-- automated-kit-findings round=(\d+) head=([0-9a-f]{7,40}) (\{.*?\}) -->", re.DOTALL)
FINDING_ID = re.compile(r"R([1-9]\d{0,3})-([1-9]\d{0,3})")
FINDING_KEYS = {"id", "lens", "severity", "path", "line", "status"}
PATH = re.compile(r"[\w.@+=,~-][\w.@+=,~/-]{0,299}")   # a repository path; no spaces, quotes or other prose
MAX_LINE = 10_000_000
LADDER = (
    ("claude-sonnet-5-5", "medium"), ("claude-sonnet-5-5", "high"), ("claude-sonnet-5-5", "xhigh"),
    ("claude-sonnet-5-5", "max"),
    ("claude-opus-5-5", "medium"), ("claude-opus-5-5", "high"), ("claude-opus-5-5", "xhigh"),
    ("claude-opus-5-5", "max"),
)
STARTING_ROUNDS = 3        # rounds 1 to 3 run at the starting level
FULL_START = 4             # Opus 5.5 at medium: code, and Markdown that instructs agents
LIGHT_START = 0            # Sonnet 5.5 at medium: Markdown that is only wording


def level(round_number: int, *, light: bool) -> tuple[str, str]:
    """The model and effort for a review round: the starting level through round 3, then one step up per round."""
    if round_number < 1:
        raise ValueError(f"review rounds start at 1, not {round_number}")
    start = LIGHT_START if light else FULL_START
    return LADDER[min(start + max(0, round_number - STARTING_ROUNDS), len(LADDER) - 1)]


def records(comments: list[dict[str, str]]) -> list[tuple[int, str, str]]:
    """The bench's own records, in the order posted, as (round, head, outcome of the review step): only a
    comment by the bot login that is exactly the record counts."""
    found = []
    for comment in comments:
        match = RECORD.fullmatch(comment.get("body", "").replace("\r\n", "\n").strip())
        if comment.get("user") == BOT and match is not None:
            found.append((int(match.group(1)), match.group(2), match.group("outcome")))
    return found


def next_round(comments: list[dict[str, str]], head: str) -> int:
    """The round a review of this commit is, from the bench's own earlier comments (author and body)."""
    rounds: dict[str, int] = {}
    for number, reviewed, _ in records(comments):
        rounds[reviewed] = max(rounds.get(reviewed, 0), number)
    if head in rounds:
        return rounds[head]
    top = max(rounds.values(), default=0)
    cut_short = any(number == top + 1 and posted not in (head, *rounds)   # a block of the next round, no record
                    for _, number, posted, _ in bot_blocks(comments))
    return top + 1 + cut_short


def previous_head(comments: list[dict[str, str]], head: str) -> str | None:
    """The commit the latest earlier round reviewed, from the bench's records alone (never from a marker that a
    comment merely quotes): the head of the highest round below this review's own, or None for a first review. Only a
    round whose review step succeeded counts: one that failed, was cancelled or was skipped reviewed nothing, and the
    change since its commit would hide what no review has seen (the rounds still count for the ladder)."""
    current = next_round(comments, head)
    earlier = [(number, reviewed) for number, reviewed, outcome in records(comments)
               if number < current and reviewed != head and outcome == "success"]
    return sorted(earlier, key=lambda found: found[0])[-1][1] if earlier else None   # a tie: the one posted last


@dataclass(frozen=True)
class Finding:
    """One finding of a review block."""

    id: str
    lens: str
    severity: str
    path: str
    line: int
    status: str

    @property
    def raised_in(self) -> int:
        """The round that raised it, which its id states."""
        return int(self.id[1:].split("-")[0])

    def sort_key(self) -> tuple[int, int]:
        """Raised-in round, then number."""
        return self.raised_in, int(self.id.split("-")[1])


def valid_finding(raw: object, round_number: int) -> Finding | None:
    """A finding of a round's block, or None unless every field is exactly as the format says."""
    if not isinstance(raw, dict) or set(raw) != FINDING_KEYS:
        return None
    ident, path, line = raw["id"], raw["path"], raw["line"]
    named = FINDING_ID.fullmatch(ident) if isinstance(ident, str) else None
    ok = (named is not None and int(named.group(1)) <= round_number          # an id of this round or an earlier one
          and raw["lens"] in (*LENSES, *LEGACY_LENSES) and raw["severity"] in SEVERITIES and raw["status"] in STATUSES
          and isinstance(path, str) and PATH.fullmatch(path) is not None and ".." not in path.split("/")
          and isinstance(line, int) and not isinstance(line, bool) and 1 <= line <= MAX_LINE)
    return Finding(ident, raw["lens"], raw["severity"], path, line, raw["status"]) if ok else None


def parse_block(round_number: int, text: str) -> list[Finding] | None:
    """The findings of a block's JSON, or None when the block is malformed: JSON that does not parse, a shape other
    than {"findings": [...]}, a finding with a field out of place, or an id used twice."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict) or set(data) != {"findings"} or not isinstance(data["findings"], list):
        return None
    found = [valid_finding(raw, round_number) for raw in data["findings"]]
    if None in found or len({f.id for f in found if f is not None}) != len(found):
        return None
    return [f for f in found if f is not None]


def bot_blocks(comments: list[dict[str, str]]) -> list[tuple[int, int, str, list[Finding]]]:
    """The well-formed findings blocks of the bot's comments, in the order posted, as (position of the comment, round,
    head, findings)."""
    blocks = []
    for position, comment in enumerate(comments):
        if comment.get("user") != BOT:
            continue
        for match in BLOCK.finditer(comment.get("body", "").replace("\r\n", "\n")):
            parsed = parse_block(int(match.group(1)), match.group(3))
            if parsed is not None:
                blocks.append((position, int(match.group(1)), match.group(2), parsed))
    return blocks


def findings_blocks(comments: list[dict[str, str]]) -> list[tuple[int, list[Finding]]]:
    """The well-formed findings blocks of the bot's comments, in the order posted, as (round, findings)."""
    return [(round_number, found) for _, round_number, _, found in bot_blocks(comments)]


def block_since_record(comments: list[dict[str, str]], round_number: int, head: str) -> bool:
    """Whether a well-formed findings block of this round and head is posted after the last record of that round and
    head, or there is no such record: the block of the run that is about to be recorded."""
    last_record = max((position for position, comment in enumerate(comments)
                       if any(found[:2] == (round_number, head) for found in records([comment]))), default=-1)
    return any(position > last_record and (number, posted) == (round_number, head)
               for position, number, posted, _ in bot_blocks(comments))


def ledger(comments: list[dict[str, str]], *, before: int | None = None) -> dict[str, Finding]:
    """Every finding by id as the blocks leave it. A round's block defines the findings it raises (an id belongs to the
    first block of its own round that names it, and is never redefined) and states each earlier finding open or fixed;
    the latest round's word stands. An earlier finding that no well-formed block of its own round raised is not known,
    so naming it changes nothing. With `before`, only the rounds below it count, and only blocks whose round and head
    are recorded; without it a block is skipped only when its round is recorded for other heads alone."""
    found: dict[str, Finding] = {}
    stated: dict[str, int] = {}     # the round whose block gave each finding its status
    recorded = {(number, reviewed) for number, reviewed, _ in records(comments)}
    recorded_rounds = {number for number, _ in recorded}
    for _, round_number, head, findings in bot_blocks(comments):
        unrecorded = (round_number, head) not in recorded and (before is not None or round_number in recorded_rounds)
        if unrecorded or (before is not None and round_number >= before):
            continue
        for finding in findings:
            if finding.id not in found and finding.raised_in == round_number:
                found[finding.id], stated[finding.id] = finding, round_number
            elif finding.id in found and round_number >= stated[finding.id]:
                found[finding.id] = replace(found[finding.id], status=finding.status)
                stated[finding.id] = round_number
    return found


def open_earlier(comments: list[dict[str, str]], round_number: int) -> list[Finding]:
    """The findings of the rounds before this one that are still open, in the order they were raised."""
    found = ledger(comments, before=round_number).values()
    return sorted((f for f in found if f.status == "open"), key=Finding.sort_key)


def tally(comments: list[dict[str, str]]) -> dict[str, dict[str, int]]:
    """For each lens, the findings it has raised on the pull request so far: all, B, M and verified fixed."""
    counts = {lens: {"raised": 0, "B": 0, "M": 0, "fixed": 0} for lens in LENSES}
    for finding in ledger(comments).values():
        if finding.lens not in counts:   # a legacy lens keeps its status in the ledger and counts under no lens
            continue
        found = counts[finding.lens]
        found["raised"] += 1
        found[finding.severity] += 1
        found["fixed"] += finding.status == "fixed"
    return counts


def yield_line(counts: dict[str, dict[str, int]]) -> str:
    """The record's tally: `Yield: correctness 3 (B1 M2, fixed 2); silent-failures 1 (M1, fixed 0); tests 0; ...`"""
    parts = []
    for lens in LENSES:
        found = counts[lens]
        severities = " ".join(f"{name}{found[name]}" for name in SEVERITIES if found[name])
        parts.append(f"{lens} {found['raised']} ({severities}, fixed {found['fixed']})" if found["raised"]
                     else f"{lens} 0")
    return "Yield: " + "; ".join(parts)


def marker(round_number: int, head: str) -> str:
    """The hidden line a review comment carries to state its round."""
    return f"<!-- automated-kit-review round={round_number} head={head} -->"


def record(round_number: int, head: str, reviewer: tuple[str, str], outcome: str,
           counts: dict[str, dict[str, int]] | None = None) -> str:
    """The comment the bench posts after a review: the marker, one line of words and the yield line (the shape
    RECORD accepts). The reviewer is the (model, effort) pair `level` gives. Without counts every lens is at 0."""
    model, effort = reviewer
    counts = counts or tally([])
    return (f"{marker(round_number, head)}\nAI review round {round_number} of this pull request: {model} at {effort} "
            f"effort, on commit {head[:12]} ({outcome}).\n{yield_line(counts)}")


def findings_file(found: list[Finding]) -> str:
    """The earlier findings that are still open, for the reviewer to read: ids, lens, severity and place, no prose."""
    if not found:
        return "No finding of an earlier round is open.\n"
    lines = [f"{f.id} [{f.lens}] {f.severity} {f.path}:{f.line} open" for f in found]
    return "Findings of earlier rounds that are still open (id, lens, severity, file:line):\n" + "\n".join(lines) + "\n"


def read_comments(path: Path) -> list[dict[str, str]]:
    """Comments as `gh api ... --jq '.[] | {user: .user.login, body: .body}'` prints them: one JSON object a line."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def set_bot(login: str) -> None:
    """Make `login` the account whose comments count as records and findings blocks."""
    global BOT
    BOT = login


def main(argv: list[str] | None = None) -> int:
    """Print the round, model, effort and recorded head for the review that is about to run, or the record to post."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--comments", required=True, type=Path, help="the pull request's comments, one JSON per line")
    parser.add_argument("--head", required=True, help="the commit being reviewed")
    parser.add_argument("--bot", default=DEFAULT_BOT, help="the login whose comments are records and findings blocks; "
                        "the bench passes the login its GitHub CLI is signed in as")
    parser.add_argument("--light", action="store_true", help="a Markdown-only pull request: start at Sonnet")
    parser.add_argument("--previous-findings-out", type=Path, help="write the earlier findings still open to this file")
    parser.add_argument("--record", action="store_true", help="print the record comment instead (needs the four below)")
    parser.add_argument("--round", type=int, help="with --record: the round that ran")
    parser.add_argument("--model", help="with --record: the model it ran at")
    parser.add_argument("--effort", help="with --record: the effort it ran at")
    parser.add_argument("--outcome", help="with --record: how the review step ended")
    parser.add_argument("--if-block", action="store_true",
                        help="with --record: only if this round's findings block was posted since its last record")
    args = parser.parse_args(argv)
    if args.if_block and not args.record:
        print("--if-block needs --record", file=sys.stderr)
        return 2
    set_bot(args.bot)
    comments = read_comments(args.comments)
    if args.record:
        return print_record(args, comments)
    round_number = next_round(comments, args.head)
    model, effort = level(round_number, light=args.light)
    recorded = previous_head(comments, args.head) or ""
    print(f"round={round_number}\nmodel={model}\neffort={effort}\nprevious_head={recorded}")
    if args.previous_findings_out is not None:
        args.previous_findings_out.write_text(findings_file(open_earlier(comments, round_number)), encoding="utf-8")
    return 0


def print_record(args: argparse.Namespace, comments: list[dict[str, str]]) -> int:
    """Print the record for the review that ran, its yield worked out from the comments; refuse a record that the
    ladder would not read."""
    if None in (args.round, args.model, args.effort, args.outcome):
        print("--record needs --round, --model, --effort and --outcome", file=sys.stderr)
        return 2
    body = record(args.round, args.head, (args.model, args.effort), args.outcome, tally(comments))
    if RECORD.fullmatch(body) is None:
        print("the record would not be one the ladder reads", file=sys.stderr)
        return 1
    if args.if_block and not block_since_record(comments, args.round, args.head):
        print(f"no findings block of round {args.round} on {args.head[:12]} since its last record; nothing to record",
              file=sys.stderr)
        return 3
    print(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())

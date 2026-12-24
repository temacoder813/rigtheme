## What this changes

<!-- One or two sentences: the task, and what must not change. A slice's pull request says "Closes #<issue>". -->

## Evidence

<!-- Paste the real output of `python scripts/quality_report.py --quick`, and the proof command named in the issue. -->

## Checklist

- [ ] Every line and branch of the critical paths the design names is covered, and the whole source keeps its floor of
      75 percent of lines and of branches (.claude/rules/tdd.md); a structural change was pinned by a
      characterization test first
- [ ] No check was weakened: no new per-file ignore, coverage exclusion, import-linter exception or
      `.gitleaksignore` entry
- [ ] No new suppression (`# noqa`, `# type: ignore`, `eslint-disable`, `@ts-ignore`, `@ts-expect-error`) and no new
      skipped test
- [ ] Any new dependency was approved first (name it, with its PyPI or npm link) and is in the lock
- [ ] No test was deleted and no expected value changed, or the reason is cited here or in a commit message: a
      criterion id of a `specs/<n>/PRODUCT.md`, or `decision-log: YYYY-MM-DD, issue #N` for an entry already on the
      base branch (the bench's weakened-tests job checks)
- [ ] Structural and behavioural changes are in separate commits
- [ ] A guardrail path changed? It merges through the factory's merge path, as a dashboard row with a revert (Q-40, Q-57).

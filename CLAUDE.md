# rigtheme

<!-- Replace this paragraph with what the project is, in the owner's words from vision.md. -->
rigtheme is built in the software factory: an agent takes one issue at a time, from its brief in `specs/<issue>/`
(`PRODUCT.md` for behaviour and criteria, `TECH.md` for the code shape), on its own branch, and ends in a pull request.
Its vision, roadmap and stack are `vision.md`, `roadmap.md` and `stack.md`; the stack decisions are in `decisions.md`.

## Design is decided before you code

The lead (Opus, or the owner with Opus) decides every design choice and writes it into the brief. You write the code and
enforce the rules (software-factory decision Q-36). Where a choice falls:

| Design: the lead or the owner decides | Latitude: you decide |
| --- | --- |
| What others see: names, commands, formats, config, messages | Private names and layout |
| Anything new: a dependency, a module, a file outside the owned paths, a process, a trigger, state | Test helpers |
| Approaches that differ in behaviour, cost or failure | Tidying with no change in behaviour |
| Error and retry policy | What the rules and the gate already settle |
| Changing a pattern the repository already follows | |

In doubt, it is design. The lead's answers go in `docs/decision-log.md` under "Lead decisions"; you never write there.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead
the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Guardrails: installed by the automated kit, owned by the owner

`.automated-kit.json` records the kit version and what was installed (profiles: python). The kit installed the
hooks in `.claude/`, the rules in `.claude/rules/`, the gate in `scripts/`, the bench's runner in `bench/` and the
scripts it calls in `.github/scripts/`. The automated-kit plugin's `automated-kit check --repo .` lists any drift from
the kit's current version.

`.claude/hooks/mode.json` says `unattended` and stays so while agents build; `normal` is for pairing with the owner.
In unattended mode:

- Tests are yours to write. Guardrail paths are refused to you: hooks and `.claude/`, the bench's `bench/`, `.github/`,
  `CLAUDE.md` and `AGENTS.md` at any depth, dependency manifests and lock files, `.env*` and `.gitignore`, `mode.json`,
  suppression baselines such as `.gitleaksignore`, the kit's configuration files, and this project's own
  (`.claude/hooks/guardrails.json` lists them all). Only the lead edits a guardrail path, and only one the slice's
  design names in its Owned paths; a subagent never does. A change to one merges through the factory's merge path, as a
  dashboard row with a revert (Q-40, Q-57, Q-58).
- `requirements.txt` and the `dependencies` of `package.json` take only lines from
  `.claude/hooks/approved_requirements.txt`. A new package is the owner's decision: name it with its PyPI or npm link.
- Anything you would have asked the owner that is not a design choice goes under "Owner decisions" in
  `docs/decision-log.md`: what you did, and how to overrule it. Then carry on with the work that does not depend on it.
  A design choice is not yours to log and carry on from: stop and hand it to the lead (the section above).
- Never commit to `main`, never merge. One branch and one pull request per issue, cut from current `main`; the pull
  request says `Closes #<issue>` and carries the gate's real output.

## Version control

- Run `git status` before starting work. Stage specific paths (`git add <path>`), never `git add -A` or `git add .`.
  Never discard or revert changes you did not make. Never commit secrets: keys live in a git-ignored `.env` locally and
  in the runtime's credential store when deployed; `.env.example` holds names and non-secret values only.
- Behaviour and structure land in separate commits.

## Code quality

- **Code first, then the tests for the critical paths the design names: `.claude/rules/tdd.md`.** One test per rule at a
  public boundary; variations are rows of one table; arithmetic gets properties; reference answers and the corpus come
  before hand-built cases.
- **Every line and branch of the critical paths the design names is covered** (`## Critical paths` or
  `### Critical paths` of `specs/<n>/TECH.md`, or `parameters.critical_paths`; rule 23 of `tdd.md`), and the whole
  source has a floor of 75 percent of its lines and 75 percent of its branches.
- **The suite is timed, not budgeted**: the gate prints its time for the tests not marked `slow`, across the machine's
  cores, and no time fails it. Tests that start processes are marked `slow` and their time is logged in the pull
  request.
- Lint, type-check, dependency-check, import contracts, coverage and test. **No formatter**: the explanatory trailing
  comments are column-aligned on purpose; keep that style and keep lines under 120 characters.
- The gate runs itself. `.claude/hooks/after_edit.py` lints every file you write (safe fixes applied, the rest comes
  back to you). `.claude/hooks/tdd_record.py` records every test run. `.claude/hooks/protect.py` refuses suppressions and
  guards the files that define "correct". `.claude/hooks/stop_gate.py` runs
  `python scripts/quality_report.py --quick` before a turn can end.
- **There is no baseline.** A tool's finding is fixed, never listed or suppressed. If a check is wrong, stop and say
  why (in unattended mode: "Owner decisions"). A reviewer's suggestion or a surviving mutant is not a tool finding:
  `tdd.md` says which become tests.
- `python scripts/quality_report.py` prints the whole picture. Run it before claiming the code is clean, and paste its
  real output into the pull request.
- Before writing a helper, search for one. Never swallow an error. No new dependency without approval; name the package
  and link its PyPI or npm page.
- The written rules load by themselves when a matching file is edited: `readability.md`, `composability.md` and `tdd.md`
  for code, `architecture.md` for the source folders and `scripts/`.

## Python profile

- Source: `src/rigtheme`; tests: `tests`. Install once, into the project's own environment, so nothing
  installed on this machine for other work reaches the tests or the gate:
  `uv venv .venv --python 3.12.11`, then
  `uv pip install --python .venv --require-hashes --no-deps -r requirements.lock`. Run Python as `.venv\Scripts\python`
  (`.venv/bin/python` on Linux); the gate picks it by itself. The bench installs the same lock into a clean Python.
- After a change to `requirements.txt` or `requirements-dev.txt` (the owner's, or an approved line), regenerate the lock:
  `uv pip compile requirements.txt requirements-dev.txt --universal --generate-hashes --python-version 3.12 --output-file requirements.lock`.
- The tools are Ruff, basedpyright (standard mode, ignore comments off), pytest and coverage (every line and branch of
  the critical paths the design names, and a floor of 75 percent of the lines and of the branches of the whole
  source), import-linter, deptry and complexipy (no function over cognitive complexity
  15), at the pins in `.automated-kit.json`.
- The gate's own checks: `budget` (it times the tests not marked `slow`, run without coverage across the cores
  (`-n auto`), prints the `suite time:` line and the ten slowest files, and never fails on time) and `env-example`
  (every name the source reads from the environment is a `NAME=` line of `.env.example`); and,
  for the modules `.automated-kit.json` names, the fakes contract in import-linter (only the tests and the composition
  root import the fakes package), `boundaries` (files, the environment and the clock only in the entry points and
  adapters) and `domain-classes` (no unused class in the domain modules).

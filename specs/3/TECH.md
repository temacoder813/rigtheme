# S2: code shape

- Points: 5
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: sequential
- Needs: S1 must merge first.

## Owned paths

- .automated-kit.json
- .claude/
- .github/
- bench/
- scripts/
- docs/decision-log.md
- CLAUDE.md
- .coveragerc
- .env.example
- .gitattributes
- .gitignore
- .gitleaksignore
- .importlinter
- pyproject.toml
- pyrightconfig.json
- pytest.ini
- requirements.txt
- requirements-dev.txt
- requirements.lock
- ruff.toml
- tests/conftest.py
- tests/test_package.py
- src/rigtheme/__init__.py
- src/rigtheme/core/__init__.py
- src/rigtheme/ports/__init__.py
- src/rigtheme/adapters/__init__.py
- src/rigtheme/services/__init__.py
- src/rigtheme/apps/__init__.py
- src/rigtheme/devtools/__init__.py

## Design (binding)

### Interfaces

- `rigtheme.__version__` (new in this slice): the string `1.0.0.dev0`, and the same version in pyproject.toml.
- `rigtheme.core, .ports, .adapters, .services, .apps, .devtools` (new in this slice): packages that hold only a one-sentence docstring saying what belongs there.
- `automated-kit` (existing code): the kit's helper at version 0.12.1 or later: render, prove, check, files.
- `stack.md` (from S1): the languages, layers and guarded files.

### Approach

The scaffold skill's steps run on this slice's branch, so the kit arrives in this pull request and not in one of its own. The lead renders and commits the kit; the coder writes only the seven package files and tests/test_package.py.

1. `automated-kit render --profile python --project rigtheme --source-dir src/rigtheme --test-dir tests --python-version 3.12.11 --guardrail reference/ --out <clone>`. Commit exactly the files that `automated-kit files` lists.
2. In pyproject.toml set the version to 1.0.0.dev0.
3. Write the packages. `rigtheme/__init__.py` holds a docstring and `__version__`.
4. Replace the layers in .importlinter with these four lines, top to bottom: `rigtheme.apps | rigtheme.devtools`, `rigtheme.adapters | rigtheme.services`, `rigtheme.ports`, `rigtheme.core`. No parentheses: every layer exists. The contract keeps the id layers and is named `Dependencies point down: apps and devtools, adapters and services, ports, core`.
5. Fill the layout table of .claude/rules/architecture.md with the six packages and the sentence each docstring holds: core is values and rules with no input, output or clock; ports are the interfaces core's callers depend on; adapters hold one module per outside thing; services hold the running logic over ports; apps put services and adapters together and are the entry points; devtools are for development and are never shipped. The composition root is rigtheme.apps.
6. Make the environment as the rendered CLAUDE.md says: `uv venv .venv --python 3.12.11`, then `uv pip install --python .venv --require-hashes --no-deps -r requirements.lock`.
7. With that environment's Python, run prove, check and the gate, and the three planted imports of S2-AC-003 in a scratch clone.

No workflow file is added. This pull request is merged by hand by its thread, because the merge script cannot merge a kit install (temacoder813/automated-factory#276).

### Failures

- The gate is red on the fresh kit, for example for coverage with almost no code: fix it inside the owned paths by adding a test that is true and useful. If only a kit file could fix it, stop and file the finding in temacoder813/automated-kit.
- render prints a `kept` line: a kit file was already there, so S1 did not merge; stop.
- prove does not print `the hooks hold`: stop. Nothing is built without the hooks.

### Tests

- `prove and check output, pasted in the pull request` covers S2-AC-001, S2-AC-004: the hooks hold, the kit's files are the kit's, and reference/ is in guardrails.json.
- `proof command` covers S2-AC-002: the whole gate.
- `test_version_matches_the_package_metadata` covers S2-AC-002: rigtheme.__version__ equals the version in pyproject.toml, read with tomllib.
- `three planted imports, output pasted in the pull request` covers S2-AC-003: each exits 1 naming the contract; the clean tree exits 0.

### Critical paths

- .importlinter

### Budgets

- coder tokens: 150,000 (Sonnet 5.5, high). Basis: Seven docstrings and one test; the kit is rendered by the lead.
- proof wall time: 120 seconds. Basis: Provisional: the gate on a nearly empty package, first uvx downloads not counted.

### Design check

- C-01 Naming the package's __init__.py made every later module a critical path.: in the design (critical_paths)
- C-02 What a kept line of render means.: in the design (failures)
- C-03 The environment step was missing.: in the design (approach)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python scripts/quality_report.py
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

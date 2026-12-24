# S3: code shape

- Points: 5
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: sequential
- Needs: S2 must merge first.

## Owned paths

- src/rigtheme/devtools/reference.py
- src/rigtheme/devtools/old_program.py
- tests/devtools/test_reference.py
- reference/

## Design (binding)

### Interfaces

- `PYTHONPATH=src python -m rigtheme.devtools.reference record | verify` (new in this slice): python is the one in .venv; the package is not installed, so PYTHONPATH names src. record writes reference/; verify writes nothing, prints `reference: ok` and exits 0, or prints each difference (the first 20 and the total) and exits 1. Either exits 2 when baseline.json or the lock is missing or cannot be read, or 0.3.2 could not be run. A recorded file that is missing or cannot be read is a difference that names the file. A difference reads `lights: effect=wave role=fans lights=12 speed=0.3 time=1.7 light 4: recorded RRGGBB, now RRGGBB`, `rotation: run everything step 12: recorded <id>, now <id>` or `colors: looks.<id>.<field>: recorded <value>, now <value>` (`colors: replaced.<old color>` for the replaced ones). A run's start or themes reads `rotation: run <name> start` or `themes`, then recorded and now. A frame on one side only reads `lights: effect=... time=...: missing` or `: not expected`. A file reads `<file>: missing` or `<file>: cannot be read`. verify does not read SHA256SUMS; the hash test does. Option --repo DIR, default the current folder.
- `reference/baseline.json` (new in this slice): written by hand by the lead: `repository` temacoder813/rigtheme (for a reader; the fetch uses the remote origin), `branch` baseline-0.3.2, `commit` eb7f41a6cbb0e6bf84735162b120e36c3645bf66, `python` 3.12.11, and `suite` with `packages` (each installed package and version), `passed`, `failed` and `failures`, a list of `test` and `missing_file`.
- `reference/old-program.lock` (new in this slice): the hashed lock of numpy 2.5.5 and pillow 13.0.0, the versions installed in the lighting session's environment on 2026-12-23, made with `uv pip compile <a file with the two pins> --universal --generate-hashes --python-version 3.12 --output-file reference/old-program.lock`.
- `reference/colors.json` (new in this slice): `looks`: DEFAULT_LOOKS as it is (id, name, color, themes); `replaced`: RETIRED.
- `reference/rotation.json` (new in this slice): `runs`: each with `name`, `start` (the state), `themes` (the ids installed, a list in DEFAULT_LOOKS order, and that list is what looks() gets) and `steps`, the theme id after each step.
- `reference/lights.json` (new in this slice): `frames`: each with `effect`, `role`, `lights`, `speed`, `time` and `colors`, one string of RRGGBB per light with no separator. Runs, rotation_skip and frames keep the order this file writes them in; frames are nested effect, role, lights, speed, time.
- `reference/SHA256SUMS` (new in this slice): a line per other file in reference/, in name order, two spaces between hash and name; the hash is of the file's bytes with CRLF read as LF.
- `ReferenceRunError` (new in this slice): in reference.py, a subclass of Exception with the step and the output, until E1 makes the root of the error hierarchy.
- `rigtheme.looks and rigtheme.lighting of 0.3.2` (existing code): looks(installed, state), rotation helpers and step_rotation; render_effect(spec, n, t). They import only numpy and pillow beyond the standard library.

### Approach

reference.py reads baseline.json; fetches the commit if the clone lacks it; exports it with `git archive` and unpacks it with tarfile's data filter into a temporary folder; makes an environment there with `uv venv --python 3.12.11` and `uv pip install --require-hashes --no-deps -r reference/old-program.lock`; and starts that Python on old_program.py with the export's path and the option -P. Its environment is the current one without PYTHONPATH, plus RIGTHEME_HOME set to an empty temporary folder. The child prints one JSON object. record writes the files with sorted keys, two-space indent and LF, then SHA256SUMS. verify compares in memory.

old_program.py uses only the standard library and imports nothing from the new rigtheme. Its main puts the export first on sys.path, loads rigtheme.looks and rigtheme.lighting with importlib, and passes them to three functions that take the modules as arguments, so tests run them in process with small stand-ins: read_colors(looks), read_rotation(looks), read_lights(lighting).

Rotation runs, 300 steps each, one after another in the one child, which is the only writer and reader of RIGTHEME_HOME. Before each run, write the run's start state over the last one with looks.paths.write_json(looks.paths.home() / "state.json", start), and compute rows = looks.looks(installed, start) once. Before each step read active = looks.paths.get_state().get("active_theme") or "", last = looks.rotation_at() and stamps = looks.played(); then nxt = next_theme(active, rows, last, stamps), followed by step_rotation(nxt, rows) when nxt is not None. After a step that is not None, check that the state's active_theme is nxt and that played() still holds every theme it held before; if not, the child exits 1 and says which run and step, because 0.3.2 reads a state file it cannot open as empty and says nothing. The start state is {} for every run but `some taken out`. The runs: `everything`, all themes of DEFAULT_LOOKS from an empty state; `some taken out`, all themes, start state rotation_skip holding ufo-city, moon-cave, skull-emblem-red and sunset-shore, so two looks have nothing left; `one look`, only the nine light green themes installed; `one theme`, only gold-vortex; `nothing`, no theme. A None is recorded as null and the active theme stays. The timer (Rotator) is not recorded: it is a time rule that E1 designs with its own invariants.

Light frames: effects off, static, breathing, pulse, rotate, cycle, rainbow, gradient, wave, meadow, chase, sparkle, snowfall, stream, stream2, streamout, screen; roles fans and strip (the spec's _role); 1, 5, 12 and 36 lights; speeds 0, 0.3 and 1; times 0, 0.4, 1.7, 5 and 12.3 seconds; colors #FF0000 and #0004FF. screen gets no screen colors.

The suite of 0.3.2 (S3-AC-005) is run once by the lead on the Windows build PC, in an export of the pinned commit with an environment of its own and RIGTHEME_HOME in a temporary folder, never in the lighting session's folder. That environment gets the versions installed in the lighting session's: pillow 13.0.0, numpy 2.5.5, psutil 7.2.2, pyserial 3.5, hidapi 0.16.0, openrgb-python 0.3.8, nvidia-ml-py 13.620.70, pywebview 6.2.1 and pytest 9.2.0. Order of work: the suite, then baseline.json and the lock, then record last, because SHA256SUMS covers them too.

Files in reference/ are written by the lead running record, because the hook refuses a coder's edit there. No test in the suite starts 0.3.2: the kit's gate runs every test, slow ones too, and must not need the network or 0.3.2. verify runs only as this slice's proof and when a later slice's proof names it.

Time limits per step, each a wait on something outside: fetch 120 seconds with GIT_TERMINAL_PROMPT=0, export 60, environment 300, run 120. When one passes, the child is ended.

### Failures

- A step passes its time limit, or git or uv is not installed: ReferenceRunError with the step's name, exit 2, reference/ as it was.
- The commit cannot be fetched, git archive fails, uv fails, or the child exits other than 0 or prints something that is not the expected JSON: raise ReferenceRunError with the step's name and the last 20 lines it printed, exit 2, and leave reference/ as it was.
- record is stopped halfway: files are written to the folder .reference-new at the repository's root and moved in one at a time with SHA256SUMS last, so the hash test fails until record is run again. record deletes a leftover .reference-new when it starts, and the folder is never staged.
- A value from the child is outside its range (a channel not 0 to 255, a theme id not in the run): ReferenceRunError, step `check`.
- The suite of 0.3.2 has a failure that no left-out file explains: stop. The pushed copy is damaged and is not used as the reference; the lead reports the test names.

### Tests

- `test_reads_colors_rotation_and_lights_from_modules` covers S3-AC-001: the three functions with stand-in modules: counts, shapes and the null step.
- `test_recorded_counts` covers S3-AC-001: 13 looks, 3 replaced colors, 5 runs of 300 steps, 2,040 frames, each frame 6 characters per light.
- `test_recorded_rotation_moves_color_every_step` covers S3-AC-002: the run `everything` in reference/rotation.json against the two statements of the criterion.
- `test_compare` covers S3-AC-003: equal, one step off in a light channel, two steps off, a changed theme id, a missing frame.
- `verify in the proof command` covers S3-AC-003: it exits 0. Its output from Windows and from Linux is pasted in the pull request.
- `test_rotation_runs_start_clean` covers S3-AC-001: with a stand-in looks module: each run's start state is written before its first step, and last and stamps are read again before every step; themes come out in DEFAULT_LOOKS order; a step whose state was lost ends the child with an error.
- `test_unreadable_files` covers S3-AC-003: a missing and a broken baseline.json and lock exit 2; a missing and a broken recorded file exit 1 and are named.
- `test_failed_steps_leave_reference_alone` covers S3-AC-003: a table with one row per step (fetch, export, environment, run, read, check), each failing through a stand-in runner; for the first four also a passed time limit and a program that is not installed.
- `test_reference_files_match_their_hashes` covers S3-AC-004: SHA256SUMS against the files, and the same on a copy with one byte changed.
- `suite result in baseline.json, output pasted in the pull request` covers S3-AC-005: each failed test with its missing file; the reviewer checks that each named file is absent from the commit.

### Critical paths

- src/rigtheme/devtools/reference.py (compare, record, verify)
- src/rigtheme/devtools/old_program.py (read_rotation, read_lights)

### Budgets

- coder tokens: 300,000 (Sonnet 5.5, high). Basis: Two modules, a child process and a failure table; no ledger baseline yet.
- proof wall time: 120 seconds. Basis: Provisional: one small environment built from a lock and one run; the render itself is arithmetic.

### Design check

- C-01 0.3.2 has 13 looks, not 14.: in the design (tests)
- C-02 The proof could not import the package.: in the design (interfaces)
- C-03 A test that starts 0.3.2 would run in every gate.: in the design (tests)
- C-04 How the state is set between rotation runs.: in the design (approach)
- C-05 No time limit on git, uv or the child.: in the design (failures)
- C-06 Missing or broken files in reference/.: in the design (interfaces)
- C-07 The order of the suite, baseline.json and record.: in the design (approach)
- C-08 Which packages the 0.3.2 suite runs with.: in the design (approach)
- C-09 The temporary folder's name and a leftover one.: in the design (failures)
- C-10 The form of a difference, the repository field, where the error lives.: in the design (interfaces)
- C-11 Where the two pinned versions come from.: in the design (interfaces)
- C-12 The order of themes in rotation.json, which a set would shuffle.: in the design (interfaces)
- C-13 The form of a missing frame or file.: in the design (interfaces)
- C-14 0.3.2 reads a state file it cannot open as empty.: in the design (approach)
- C-15 The child would inherit PYTHONPATH.: in the design (approach)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python -m pytest tests/devtools/test_reference.py -q && PYTHONPATH=src python -m rigtheme.devtools.reference verify
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

# S9: code shape

- Points: 3
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: sequential
- Needs: S2 must merge first.

## Owned paths

- src/rigtheme/core/config.py
- src/rigtheme/core/build_profile.py
- src/rigtheme/core/looks_format.py
- tests/core/test_config.py
- tests/core/test_build_profile.py
- tests/core/data/builds/

## Design (binding)

### Interfaces

- `Fields, DocumentError, NewerFormatError, Problem, or_default, upgrade` (from S1): core/document.py: strict reading and format numbers.
- `Color, LightColor, RAINBOW, parse_color, parse_light_color` (from S1): core/color.py.
- `Look, DEFAULT_LOOKS` (from S2): core/looks.py.
- `rigtheme.core.looks_format` (new in this slice): `read_look(fields: Fields) -> Look`, `look_document(look) -> JsonObject` ({id, name, color, themes}), `pc_looks(config: tuple[Look, ...], build: tuple[Look, ...]) -> tuple[Look, ...]`.
- `rigtheme.core.config` (new in this slice): `Config(openrgb_host="127.0.0.1", openrgb_port=6742, lhm_url="", ffmpeg="", lighting_fps=30.0, companions=True, looks: tuple[Look, ...] = ())`, frozen and keyword-only; `read_config(document) -> ReadConfig(config, problems)`; `config_document(config) -> JsonObject`; `CONFIG_FORMAT = 1`.
- `rigtheme.core.build_profile` (new in this slice): `BuildMatch(maker, board, screen)`, each str or None; `BuildProfile(note: str = "", match: BuildMatch, looks: tuple[Look, ...] = (), screen_turns: Mapping[str, Literal[0, 90, 180, 270]], lighting: JsonObject)`; `read_build(document) -> ReadBuild(profile, problems)`; `build_document(profile) -> JsonObject`; `BUILD_FORMAT = 1`.
- `config.json and build.json, format 1` (new in this slice): `schema: 1` and 0.3.2's names. config: the fields of Config, all written, looks only when there are any. build: note, match{maker, board, screen}, looks, screens{`<serial or driver>`: {rotate}}, lighting; each only when it holds something.
- `the three build profiles` (existing code): deploy/builds/*.json of 0.3.2 at eb7f41a6cbb0e6bf84735162b120e36c3645bf66, readable with `git show eb7f41a6cbb0e6bf84735162b120e36c3645bf66:<path>` after `git fetch origin baseline-0.3.2`.

### Approach

Both readers call upgrade(document, first=0, steps=(from_0_to_1,)) and read each key through or_default, as D-01 says; an unknown key is a Problem. Entries of looks and screens are read one by one, so a bad one costs itself.

Limits: host 1 to 255 characters; port 1 to 65,535; lhm_url empty or starting with http:// or https://; ffmpeg any text; lighting_fps 1 to 120; rotate a whole number that is a multiple of 90, held to 0 to 270 by remainder, as 0.3.2 did. An entry of screens with no rotate is left out silently; another key in it is a Problem. A look needs id and name (not blank), a light color, and themes (a list of texts, not empty).

Migration of both: a look with the old single `theme` and no `themes` gets a list of one. config: hub_url and hub_token go, with no Problem. build: lights_only goes, and so does looks_note, a remark for the builder that no program reads, with no Problem. An unknown key inside a look or a screens entry is taken out with `not known; left out`, and the rest of the entry is read. A migration never raises; a value of the wrong kind is left for the reader.

`lighting` must be an object and is kept as given, its notes too (D-11).

pc_looks: the config's looks when there are any, else DEFAULT_LOOKS; then the build's; a second one with an id that is there is left out.

The three profiles are copied into tests/core/data/builds/ with `git show`, byte for byte, by the coder: they are test data, not guarded reference. The first reviewer compares them with the pinned commit.

### Failures

- Not an object, or a schema that is not a format number: DocumentError.
- A newer format: NewerFormatError.
- One wrong value: a Problem and the default. lighting that is not an object: a Problem and an empty map.
- The library's key is dropped before anything reads it, so no message can hold it.

### Tests

- `test_config_defaults` covers S9-AC-001: an empty file gives Config(), with the criterion's values.
- `test_config_and_builds_round_trip` covers S9-AC-001, S9-AC-002: a property over both records.
- `test_shipped_builds_read` covers S9-AC-002: the three files: no problems, match and looks as in the file, lighting equal to the file's.
- `test_pc_looks` covers S9-AC-003: a table: neither, build only, config only, both, a double id.
- `test_what_is_left_behind` covers S9-AC-004: a config with a marked key and a build with lights_only: neither in the document written nor in any problem, also when other values are wrong.
- `test_bad_and_newer_files` covers S9-AC-005: one bad value per key for both files; an unknown key; schema 2; a list instead of an object.

### Critical paths

- src/rigtheme/core/config.py (read_config)
- src/rigtheme/core/build_profile.py (read_build)
- src/rigtheme/core/looks_format.py (read_look, pc_looks)

### Budgets

- coder tokens: 180,000 (Sonnet 5.5, high). Basis: Two small formats on the pattern of the settings file.
- proof wall time: 20 seconds. Basis: Provisional: arithmetic on values in memory, on one core.

### Design check

- C-01 looks_note is left behind too.: in the design (approach)
- C-03 An unknown key inside a look costs only itself.: in the design (approach)
- C-02 A screens entry with no rotate.: in the design (approach)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python -m pytest tests/core/test_config.py tests/core/test_build_profile.py -q
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

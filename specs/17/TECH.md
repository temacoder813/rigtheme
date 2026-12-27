# S8: code shape

- Points: 5
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: sequential
- Needs: S7 must merge first.

## Owned paths

- src/rigtheme/core/settings_format.py
- src/rigtheme/core/settings_migration.py
- tests/core/test_settings_format.py
- tests/core/test_settings_migration.py

## Design (binding)

### Interfaces

- `Fields, DocumentError, NewerFormatError, Problem, or_default, upgrade` (from S1): core/document.py: strict reading and format numbers.
- `Color, LightColor, RAINBOW, parse_color, parse_light_color` (from S1): core/color.py.
- `read_part, part_document, PartKind, usual_lights, usual_lanes` (from S5): core/parts.py.
- `read_style, read_part_style, read_own_look, read_levels and their writers` (from S6): core/styles.py.
- `Settings and its records` (from S7): core/settings.py.
- `RotationSettings` (from S2): core/rotation.py.
- `rigtheme.core.settings_format` (new in this slice): `read_settings(document: object) -> ReadSettings`; `ReadSettings(settings: Settings, problems: tuple[Problem, ...])`; `settings_document(settings) -> JsonObject`, always format 1; `SETTINGS_FORMAT = 1`.
- `rigtheme.core.settings_migration.from_0_to_1` (new in this slice): a Migration (core/document.py).
- `state.json, format 1` (new in this slice): `schema: 1`, and 0.3.2's names: active_theme, appearance, screen_brightness and light_brightness (Settings.everywhere), theme_levels, light_styles, own_looks, own_look, own_parts, part_styles, rotate{on, seconds}, rotation_skip (taken_out, sorted), played, readouts, panel_opacity, text_size, weather{unit}, weather{unit, off: true} or weather{unit, lat, lon, place, from}, lights_on, lights_delay, seen_lit{devices: sorted list, headers: {`<device>\n<zone>`: lights}}, left_alone (sorted), lit_walk{done: sorted list} (asked_devices), tray_told, update_check, update_seen. Always written: schema, rotate, lights_on, lights_delay, update_check, tray_told, weather. A field whose default is None is written whenever it is not None, also when it is empty (readouts, lit_walk, seen_lit); a list or mapping whose default is empty is written when it holds something. So a PC put back on 0.3.2 still reads its settings.
- `state.json, 0.3.x` (existing code): rigtheme/looks.py, lighting.py and ui/server.py of 0.3.2 at eb7f41a6cbb0e6bf84735162b120e36c3645bf66, readable with `git show eb7f41a6cbb0e6bf84735162b120e36c3645bf66:<path>` after `git fetch origin baseline-0.3.2`; and three later changes that the pinned commit does not have. `board:<name>` is no longer an effect (the pinned looks.py shows its form). `left_alone` is a list of device keys, which are texts. `lit_walk` is {done: list of device keys, this_time: list of device keys}, either one may be missing. Files have no schema key.

### Approach

read_settings calls upgrade(document, first=0, steps=(from_0_to_1,)) and reads format 1, giving the migration's problems first. Every top-level key is read through or_default. In a mapping or a list, each entry is read on its own with entry=True, so a bad entry is left out and costs nothing else. Inside weather, rotate and seen_lit a bad value costs the whole section; a header key without exactly one line break, or a count that is not whole from 0 to 2,000, is a bad value. A style, a part's style, an own look or a theme's levels with a wrong field loses that field only: the reader takes the field out, with the Problem `expected <what>; left out` at the field's path, and reads the rest. A key that is not known inside any entry, a part's too, is taken out the same way with `not known; left out`, so the strict readers of S5 and S6 never see it; an own look with a bad id or name is left out whole. A part's style under a `part:` key loses an `own:` effect, and one under any other key a brightness, each with a Problem. Extra rules: at most 24 parts and 24 own looks, the first ones kept; a second entry with an id, or an own look with a name, that is already there is left out with a Problem; own_look naming no saved look becomes None with a Problem; readouts are put in order and doubles dropped; that, taking a nearest step and holding seconds are silent; panel_opacity and text_size take the nearest step (a tie goes to the larger, as in 0.3.2's lists for opacity; for text size to the smaller); seconds are held by RotationSettings.held; lights_delay 0 to 5; played whole, 0 or more; latitude -90 to 90, longitude -180 to 180; a place's name at most 60 characters, may be empty; update_seen a text, or a number kept as its text; theme ids and device keys 1 to 120 characters. An unknown key is a Problem, inside a section too, and costs nothing else.

from_0_to_1, in this order, each a small function on the copy:
1. Drop note, device_styles, identify, light_test, light_walk, lights_hold, and lit_walk's this_time, with no Problem: they carry nothing of the user's.
2. own_under, when it is an object with a theme: that theme's light_styles entry becomes its style (or is taken away when that is empty), its theme_levels light becomes own_under's light (or is taken away when there is none), and own_look goes. Then drop own_under.
3. rotation_at: each theme it names that is not in played gets the stamp 0. Then drop it.
4. An effect that starts with `board:` in light_styles and own_looks is dropped with no Problem (D-10).
5. Own parts: kind `cable` becomes board_strimer when the name matches 24, board or atx in any case, else gpu_strimer. Missing fields get 0.3.2's values: name empty, device and zone empty, start 0, lanes 1, fans 1, ring 0, reverse, outside and self_lit false, serpentine true when the kind is not a fan or cooler and lanes is 2 or more, else false, also an empty list. The name's spaces are squeezed. A ring larger than leds becomes 0. A part with no device and no leds gets usual_lights, and usual_lanes when it has no lanes, only when its kind is known and its fans are whole from 1 to 12.
6. weather: unit F when missing; from typed when missing or not windows; place an empty text when there is a lat and no place.
7. Keys that 0.3.2 let be missing: rotate gets on false and seconds 60, seen_lit gets an empty devices and an empty headers, and a lit_walk with no done is dropped (never asked).
A value of the wrong kind on the way is left as it is, so the reader names it. A migration never raises.

Shared state: this slice reads and writes no file. The one writer, the replace and the lock are the store's (epic E5).

Real external data: 0.3.x wrote these files on every PC. What is known of them: a key may be missing; whole numbers may be floats; colors may be in small letters or a replaced value; styles may name themes that are gone; rows were checked when written, but the builder edited some by hand. Real ones hold a user's town, so none is copied into the repository, a pull request or a log; the test's file is made up. The first reviewer runs read_settings on the settings files of the builder's PCs that this PC holds (`deploy/builds/*.state.json` in the lighting session's folder, and this PC's own RigTheme settings), read only, counts parts, looks, styles and videos taken out by a second means, and reports only counts and problem paths. If reading them is refused, that check goes under NOT PROVEN.

### Failures

- Not an object, or a schema that is not a format number: DocumentError, and no settings. The caller decides what to do with a damaged file (epic E5).
- A newer format: NewerFormatError.
- Any one wrong value: a Problem, and the default.
- Every value wrong: Settings() and a Problem for each.

### Tests

- `test_whole_old_file` covers S8-AC-001, S8-AC-007: a made-up 0.3.x file with every key, against the Settings written out by hand; no problems.
- `test_migration_steps` covers S8-AC-001, S8-AC-004, S8-AC-005: a table with rows for each of the seven steps and each missing key in step 7, a place with no name, a value of the wrong kind in each step, and running on an empty file.
- `test_board_effects_are_gone` covers S8-AC-004: in light_styles and own_looks: color and speed stay.
- `test_settings_round_trip` covers S8-AC-002: a property over whole Settings that keep the rules above, without the three replaced colors, and with None and empty for each field that knows both: equal, no problems; and through json.dumps and json.loads.
- `test_one_bad_value_costs_one_value` covers S8-AC-003: one row per top-level key except schema, and a bad entry in each mapping and list: the rest is kept, one problem, its path, and a marked value is not in its text.
- `test_limits_and_doubles` covers S8-AC-003: 25 parts, 25 looks, double ids and names, an own_look that is not there, readouts out of order, the nearest steps.
- `test_any_json_gives_settings_or_a_named_error` covers S8-AC-003, S8-AC-006: a property over any JSON value: a ReadSettings or a DocumentError, never another exception; schema 2 gives NewerFormatError; schema null, 1.5 and -1 a DocumentError.

### Critical paths

- src/rigtheme/core/settings_format.py
- src/rigtheme/core/settings_migration.py

### Budgets

- coder tokens: 280,000 (Sonnet 5.5, high). Basis: The widest format, with a reader, a writer and seven migration steps.
- proof wall time: 20 seconds. Basis: Provisional: arithmetic on values in memory, on one core.

### Design check

- C-01 Weather off together with a place.: in the design (interfaces)
- C-02 Never asked, and asked about nothing, must stay different in the file.: in the design (interfaces)
- C-03 The texts of the problems.: in the design (approach)
- C-04 Parts 0.3.2 kept that the stricter rules would refuse.: in the design (approach)
- C-05 Which corrections are silent.: in the design (approach)
- C-06 A bad format number refuses the whole file.: in the design (failures)
- C-09 Keys 0.3.2 let be missing inside rotate, weather, seen_lit and lit_walk.: in the design (approach)
- C-10 Unknown keys and wrong fields inside an entry, and their texts.: in the design (approach)
- C-07 The limits of the lights seen before.: in the design (approach)
- C-08 The form of the settings newer than the pinned commit.: in the design (interfaces)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python -m pytest tests/core/test_settings_format.py tests/core/test_settings_migration.py -q
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

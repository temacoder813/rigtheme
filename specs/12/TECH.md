# S3: code shape

- Points: 5
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: sequential
- Needs: S1 must merge first.

## Owned paths

- src/rigtheme/core/theme.py
- src/rigtheme/core/theme_format.py
- tests/core/test_theme_format.py
- reference/themes.json
- reference/SHA256SUMS

## Design (binding)

### Interfaces

- `Fields, DocumentError, NewerFormatError, Problem, or_default, upgrade` (from S1): core/document.py: strict reading and format numbers.
- `Color, LightColor, RAINBOW, parse_color, parse_light_color` (from S1): core/color.py.
- `rigtheme.core.theme` (new in this slice): Frozen, slotted, keyword-only records. `Theme(id, name, version: int, author, license, tags: tuple[str, ...], screen: ThemeScreen, lighting: ThemeLighting)`. `ThemeScreen(fps: float, brightness: int, fast_screens_only: bool, background: Background, overlay: Overlay | None)`. `Background = VideoBackground(file, loop_seconds: float | None, pulse_seconds: float | None, focus: Focus | None, zoom: float) | ImageBackground(file, focus, zoom) | GeneratedBackground(generator, params: JsonObject)`; `Focus(across, down)`. `Overlay(layout, text: Tint, label: Tint, accent: Tint, track: Tint, warn: Tint, font, clock, outline: Tint | None, shadow: Tint | None, card: Tint | None, scrim: Tint | None, contrast: Literal["auto", "off"] | None, key: Color | Literal["rainbow", "neutral"] | None)`. `ThemeLighting(effect, colors: tuple[Color, ...], speed: float, brightness: float, hue_cycle: float | None, min: float | None, rest: float | None, pulse_seconds: float | None, board: BoardLook | None, parts: Mapping[str, PartLook])`; `BoardLook(color: Color | None, effect: str | None, speed: float | None)`; `PartLook(colors: tuple[Color, ...], effects: tuple[str, ...], speed: float | None)`. Closed sets are Literal aliases: `ThemeEffect` static, breathing, pulse, rotate, gradient, wave, chase, sparkle, snowfall, meadow, stream, stream2, streamout, screen, off; `OverlayLayout` gauges, minimal, clock, gpu, none; `OverlayFont` sans, light; `ClockStyle` 12h, 24h. `light_color(theme) -> LightColor`: rainbow when hue_cycle is set, else the first color. `is_own(theme) -> bool`: the tag `custom` is there.
- `rigtheme.core.theme_format` (new in this slice): `read_theme(document: object) -> ReadTheme`; `ReadTheme(theme: Theme, problems: tuple[Problem, ...])`; `theme_document(theme) -> JsonObject`, always format 2; `THEME_FORMAT = 2`.
- `theme.json, format 2` (new in this slice): The key names of format 1, with these rules. Always written: schema, id, name, version, author, license, tags, screen{fps, brightness, fast_screens_only, background, overlay}, lighting{effect, colors, speed, brightness, parts}. overlay is null when the screen shows no readouts. background is {type: video, file, zoom}, {type: image, file, zoom} or {type: generated, generator, params}; a video may have params{loop_seconds, pulse_seconds} (one shipped theme, snowfall-forest, has the second), and a video or image a focus of two numbers. overlay always has layout, text, label, accent, track, warn, font, clock. Left out when not set: focus, a video's params and what is in it, outline, shadow, card, scrim, contrast, key, hue_cycle, min, rest, pulse_seconds, board, and the fields inside board and parts that are not set. An unknown key is an error.
- `reference/themes.json` (new in this slice): an object from theme id to the parsed theme.json of every folder in `themes/` at eb7f41a6cbb0e6bf84735162b120e36c3645bf66, 65 of them, written with two-space indent, sorted keys and one LF at the end.
- `theme.json, format 1` (existing code): rigtheme/theme.py validate(), rigtheme/layouts.py DEFAULTS and the readers in render.py and lighting.py of 0.3.2 at eb7f41a6cbb0e6bf84735162b120e36c3645bf66, readable with `git show eb7f41a6cbb0e6bf84735162b120e36c3645bf66:<path>` after `git fetch origin baseline-0.3.2`.

### Approach

Reading follows document.py: every value is read once, strictly, into a typed record. read_theme calls upgrade(document, first=1, steps=(from_1_to_2,)), then reads format 2 with no leniency.

Limits, both formats: id `[a-z0-9][a-z0-9-]{1,48}`, whole; name not blank; version whole, 1 or more; fps above 0 to 60; brightness of the screen whole 0 to 100; file as below; focus two numbers 0 to 1; zoom 1 to 4; loop_seconds and a video's pulse_seconds above 0; effect in ThemeEffect; colors at least one; speed 0 to 1; lighting brightness 0 to 1; hue_cycle above 0; min and rest 0 to 1; pulse_seconds above 0. file is relative with forward slashes: not empty, no part `..`, no leading slash or backslash, no colon. `board.effect` and a part's `effect` are texts of at most 40 characters, because epic E2 decides what they may name; a part's `effect` is a list of such texts in format 2 (PartLook.effects); one text in format 1 becomes a list of one, and a missing one stays missing. The keys of `parts` are kept as given.

from_1_to_2 builds a new document. It writes the defaults 0.3.2 used where a key is missing and, except for effect, also where it is null or an empty text or list: version 1, author and license empty, tags empty, fps 24, brightness 100, fast_screens_only false, zoom 1, effect static, colors [#FFFFFF], speed 0.3, lighting brightness 1, layout gauges, (for layout only when it is missing: null or empty is left for the reader to refuse), text #FFFFFF, label #FFFFFFAA, accent #FFFFFF, track #FFFFFF33, warn #FF4D6D, font light, clock 12h. A missing background or background type, and an effect that is null, are left as they are, so the reader refuses them as 0.3.2 does. A generated background with no generator gets solid, and one with no params an empty object. overlay missing, null or an empty object becomes null: no readouts. An overlay field that may be left out (outline, shadow, card, scrim, contrast, key) and is null or empty is left out. overlay.key is taken in any case; rainbow and neutral are written in small letters. A light color of #RRGGBBAA loses its last two digits, which 0.3.2 never used. A font, clock or contrast that is not in its set takes the default (contrast: left out) with a Problem. It carries over every known key as it is, so a wrong value fails in format 2's reader with its own path. widgets, layouts and zones are dropped with a Problem each when they hold anything; so is every other key that format 2 does not have, at every level. A key 0.3.2 ignored cannot make a theme fail.

The records hold what the reader checked; they check nothing again.

reference/themes.json is made by the lead, because reference/ is guarded, with a script kept in the pull request's text: `git ls-tree -r --name-only eb7f41a6cbb0e6bf84735162b120e36c3645bf66 themes`, `git show` for each theme.json, one json.dump. The lead then adds its line to SHA256SUMS in name order, two spaces between hash and name, the hash of the file with LF line ends. `record` keeps other files' lines, so nothing else changes.

Real external data: the 65 files are all there is; each folder has one, and its id is the folder's name. The first reviewer counts and compares them by other means than the slice's code (for example `git ls-tree` and jq) and reports both totals.

### Failures

- A wrong value: DocumentError with the field's path; no theme is returned.
- A newer format: NewerFormatError.
- Several wrong values: the first is named; the rest are not listed.
- The recorded count is not 65, or a folder's name is not its theme's id: the lead stops, because the pinned commit is not what the first epic recorded.

### Tests

- `test_every_shipped_theme_reads` covers S3-AC-001: one row per theme in reference/themes.json: no problems, and each key of the original is in theme_document() with an equal value (a color compared as a color, a part's single effect as a list of one).
- `test_recorded_themes_are_complete` covers S3-AC-001: 65 entries, each key equal to its theme's id.
- `test_themes_round_trip` covers S3-AC-002: a property over generated themes, and the 65: read_theme(theme_document(t)).theme == t with no problems.
- `test_wrong_values_are_refused` covers S3-AC-003: one table in both formats: the change, the path in the error.
- `test_unknown_fields` covers S3-AC-004: format 1: dropped with a problem at top level, screen, background, overlay and lighting; widgets, layouts, zones; format 2: refused.
- `test_format_1_defaults` covers S3-AC-001: the smallest theme 0.3.2 accepts, and the same with an overlay that holds only clock, give every default above.
- `test_newer_theme_is_refused` covers S3-AC-005: schema 3.

### Critical paths

- src/rigtheme/core/theme_format.py

### Budgets

- coder tokens: 250,000 (Sonnet 5.5, high). Basis: One large record tree with its reader, writer and migration.
- proof wall time: 20 seconds. Basis: Provisional: arithmetic on values in memory, on one core.

### Design check

- C-01 A missing background, a null effect and a missing format number: what 0.3.2 refuses.: in the design (approach)
- C-02 Bad widgets, layouts and zones are dropped, not checked.: in the design (tests)
- C-03 An empty overlay shows no readouts.: in the design (approach)
- C-04 The case of overlay.key, and overlay fields that are empty.: in the design (approach)
- C-05 One shipped video theme has pulse_seconds.: in the design (interfaces)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python -m pytest tests/core/test_theme_format.py tests/devtools/test_reference.py -q
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

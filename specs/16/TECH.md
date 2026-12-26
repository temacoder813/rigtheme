# S7: code shape

- Points: 3
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: sequential
- Needs: S2, S5, S6 must merge first.

## Owned paths

- src/rigtheme/core/settings.py
- tests/core/test_settings.py

## Design (binding)

### Interfaces

- `OfferedLook, next_theme, stamp_step, RotationSettings` (from S2): core/looks.py and core/rotation.py.
- `Part, shared_parts` (from S5): core/parts.py.
- `LightStyle, PartStyle, OwnLook, Levels, ShownLevels, shown_levels, save_look, delete_look, PART_KEY` (from S6): core/styles.py.
- `rigtheme.core.settings.Settings` (new in this slice): Frozen, keyword-only, every field with a default: active_theme: str | None = None; appearance: Literal["dark", "light"] | None = None (None: as Windows is); everywhere: Levels; theme_levels: Mapping[str, Levels]; light_styles: Mapping[str, LightStyle]; own_looks: tuple[OwnLook, ...]; own_look: str | None (the id in use); parts: tuple[Part, ...]; part_styles: Mapping[str, Mapping[str, PartStyle]] (theme id, then a device's key or `part:<id>`); rotation: RotationSettings; taken_out: frozenset[str]; played: Mapping[str, int]; readouts: tuple[Readout, ...] | None (None: as the theme has them; empty: none); panel_opacity: int | None; text_size: int | None; weather: Weather; lights_on: bool = True; lights_delay: float = 0.0; seen_lights: SeenLights | None; left_alone: frozenset[str]; asked_devices: frozenset[str] | None (the devices a user has decided about; None: never asked); tray_told: bool = False; update_check: bool = True; update_seen: str | None. `Readout = Literal["time", "weather", "gpu", "cpu"]`, always in this order. `Place(name, latitude, longitude, found_by: Literal["windows", "typed"])`; `Weather(unit: Literal["F", "C"] = "F", place: Place | Literal["off"] | None = None)`: off is the user's choice of no weather, None is not chosen yet. `SeenLights(devices: frozenset[str], headers: Mapping[Header, int])`. READOUTS, PANEL_OPACITIES (100 down to 0 in steps of 5) and TEXT_SIZES (80, 90, 100, 110, 120).
- `rigtheme.core.settings functions` (new in this slice): Each takes a Settings first and returns a new one. A theme_id is `str | None`, None when no theme is showing. `show_theme(settings, theme_id)`: also ends the use of an own look. `switch_rotation(settings, *, on: bool)`. `set_level(settings, theme_id, *, screen: int | None = None, light: int | None = None)`; `clear_level(settings, theme_id, which: Literal["screen", "light"])`. `set_style(settings, theme_id, style: LightStyle)`; an empty style takes the entry away. `set_part_style(settings, theme_id, key, style: PartStyle)`, the same. `keep_look(settings, look: OwnLook, *, new: bool)`, which also makes it own_look and changes no light; `use_look(settings, look_id, theme_id)`; `drop_look(settings, look_id)`. `leave_device(settings, key)` and `set_up_device(settings, key)`: both add it to asked_devices; the first adds it to left_alone, the second takes it out. `rotate(settings, looks: Sequence[OfferedLook])`. Two give a value: `levels_of(settings, theme_id) -> ShownLevels` and `part_styles_of(settings, theme_id) -> dict[str, PartStyle]`, without those of parts that share their lights.

### Approach

One module of records and small functions built with dataclasses.replace; an entry that would be empty is taken away, as in 0.3.2. Mappings given in are never changed. Settings itself checks nothing across its fields (a saved own_look, 24 looks, the order of readouts, the steps of panel_opacity): the functions here keep those rules, and the reader (S8) puts a file right. With theme_id None, set_style, set_part_style and use_look raise SettingsError(RigThemeError) `No theme is showing`, and part_styles_of gives none.

switch_rotation: from off to on, everywhere becomes what levels_of gives for the active theme (or for none) before the change; every other case changes only `on`. set_level writes to the theme's own levels, or to everywhere while rotating or when theme_id is None; clear_level always takes away the theme's own, and does nothing for None. use_look: the theme's style becomes the look's style whole, so what the look does not set goes back to the theme's own; its light level, when it has one, goes through set_level; own_look becomes its id. drop_look clears own_look when it is the one in use, and leaves the lights. rotate: next_theme on active_theme and played; None gives the same object back; else active_theme and played change, and own_look stays, as in 0.3.2.

### Failures

- use_look with an unknown id: LookError `That look was deleted`, from core/styles.py.
- keep_look and drop_look pass LookError on; the settings given are unchanged.
- A device or theme that no longer exists: kept, because a drive or a device may come back; who shows the theme deals with a missing one (epic E5).

### Tests

- `test_settings_never_set` covers S7-AC-001: Settings() against the criterion's values.
- `test_rotation_on_keeps_the_brightness` covers S7-AC-002: a property: levels_of the active theme is equal before and after; and on to on changes nothing.
- `test_levels` covers S7-AC-002: set and clear, rotating and not, no theme.
- `test_using_a_look` covers S7-AC-003: a table: whole look, no speed, no light, while rotating, no theme showing, unknown id, dropped while in use, kept again.
- `test_shared_parts_have_no_style_of_their_own` covers S7-AC-004: the parts of S5-AC-003; a device's own key stays.
- `test_rotate_changes_two_fields` covers S7-AC-005: a property over settings and looks; and the same object when there is no step.
- `test_devices_left_alone` covers S7-AC-006: leave, set up, leave again; and left_alone is unchanged by every other function.

### Critical paths

- src/rigtheme/core/settings.py (switch_rotation, set_level, clear_level, use_look, drop_look, rotate, part_styles_of, leave_device, set_up_device)

### Budgets

- coder tokens: 180,000 (Sonnet 5.5, high). Basis: One record and fourteen short functions.
- proof wall time: 20 seconds. Basis: Provisional: arithmetic on values in memory, on one core.

### Design check

- C-01 What keeping a look does to the lights.: in the design (interfaces)
- C-02 What the functions do when no theme is showing.: in the design (approach)
- C-03 Whether Settings checks its fields together.: in the design (approach)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python -m pytest tests/core/test_settings.py -q
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

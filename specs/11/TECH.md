# S2: code shape

- Points: 5
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: sequential
- Needs: S1 must merge first.

## Owned paths

- src/rigtheme/core/looks.py
- src/rigtheme/core/rotation.py
- tests/core/test_looks.py
- tests/core/test_rotation.py

## Design (binding)

### Interfaces

- `Color, LightColor, RAINBOW, parse_color, parse_light_color` (from S1): core/color.py.
- `rigtheme.core.looks` (new in this slice): `Look(id, name, color: LightColor, themes: tuple[str, ...])`, frozen and keyword-only; an empty id, name or list of themes raises LookDataError(RigThemeError). `DEFAULT_LOOKS: tuple[Look, ...]`, the 13 of 0.3.2 in order, with one comment that they are the owner's own values and none are changed without them. `REPLACED: Mapping[Color, Color]`; `current_color(color: LightColor) -> LightColor` gives the replacing color, or the color itself. `OfferedLook(look, themes, rotating)`: `themes` are the installed ones and `rotating` those left in the rotation, both in the look's order. `offered_looks(looks, *, installed: Collection[str], too_heavy: Collection[str], taken_out: Collection[str]) -> tuple[OfferedLook, ...]`. `pick(offered: OfferedLook, active: str | None) -> str`.
- `rigtheme.core.rotation` (new in this slice): `RotationSettings(on: bool = False, seconds: int = 60)` with `RotationSettings.held(on, seconds)`, which holds seconds to 10..86,400; the plain constructor raises RotationError(RigThemeError) outside them. `next_theme(active: str | None, looks: Sequence[OfferedLook], played: Mapping[str, int]) -> str | None`. `stamp_step(active: str | None, chosen: str, looks, played) -> dict[str, int]`: the playing history after the step. `RotationTimer(on: bool, active: str | None, since: float)`; `tick(timer: RotationTimer | None, now: float, settings: RotationSettings, active: str | None) -> tuple[RotationTimer, bool]`: the timer to keep, and whether to step now.
- `reference/colors.json, reference/rotation.json` (existing code): the recorded answers of 0.3.2; a run's `start` holds at most `rotation_skip`.

### Approach

pick: from the rotating videos, or all of the look's when none rotate, the one after `active`, wrapping. When `active` is one of the look's but was taken out, the first rotating one after its place, else the first. When it is not of this look, the first.

next_theme: a video's home is the first offered look whose OfferedLook.themes, the installed ones, holds it (D-07); `lists` below means the same. Start after the active video's home, or at the first look when it has none, and go once round all looks, the home look last. In each, the candidates are its rotating videos whose home it is, without the active one. The first look with a candidate gives the one with the lowest stamp; one never played counts as -1; a tie goes to the look's order. None when no look has a candidate. This rule was run against reference/rotation.json at intake: 0 of 1,500 steps differ.

stamp_step: now is the highest stamp or 0; first `active`, then `chosen`, gets the next number, each only if an offered look lists it; stamps of videos no offered look lists are dropped.

tick is a time rule. now is seconds from a clock that does not follow the wall clock. Invariants: (1) never true less than `seconds` after `since`; (2) `since` becomes now, with no step, when there is no timer yet, when `on` or `active` differs from the timer's, or when now is before `since`; (3) when due, it is true once and `since` becomes now, however long the gap; (4) never true while off; (5) a new `seconds` counts at once from the same `since`. The step itself changes the active video, so the next tick starts the count again by (2).

### Failures

- A look with an empty id, name or list of themes: LookDataError. A rotation time outside the limits: RotationError.
- pick on a look with no installed video cannot happen: offered_looks leaves such a look out.

### Tests

- `test_named_colors_are_the_recorded_ones` covers S2-AC-001: DEFAULT_LOOKS and REPLACED against reference/colors.json; no video is in two looks.
- `test_offered_looks` covers S2-AC-002: a table: installed, too heavy, taken out, a look with nothing.
- `test_pick` covers S2-AC-003: a table: the next, the wrap, another color, on a video taken out, all taken out.
- `test_rotation_matches_the_recorded_runs` covers S2-AC-004: one row per run of reference/rotation.json: next_theme and stamp_step from an empty history, all steps.
- `test_color_changes_at_every_step` covers S2-AC-005: a property over looks, some sharing a video, history and videos taken out: when another look has a candidate, the home look changes.
- `test_longest_unplayed_is_picked` covers S2-AC-005: a property: no other candidate of the look has a lower stamp, and the choice is never taken out, too heavy or the active one.
- `test_every_color_gets_its_turn` covers S2-AC-005: a property: with two or more looks that have a rotating video of their own, in as many steps as there are such looks each comes once.
- `test_timer_never_fires_early` covers S2-AC-006: a property over a list of ticks and changes: at least `seconds` between any change and the next step (invariants 1 and 2).
- `test_timer_table` covers S2-AC-006: a row each: first tick, exactly due, picked by hand, switched off and on, 10 hours asleep, a clock that went back, seconds changed (invariants 2 to 5).
- `test_rotation_seconds_are_held` covers S2-AC-007: 3, 10, 60, 86,400, 100,000, and the plain constructor's refusal.

### Critical paths

- src/rigtheme/core/rotation.py (next_theme, stamp_step, tick)
- src/rigtheme/core/looks.py (offered_looks, pick)

### Budgets

- coder tokens: 200,000 (Sonnet 5.5, high). Basis: The brief's own figure for the rotation.
- proof wall time: 20 seconds. Basis: Provisional: arithmetic on values in memory, on one core.

### Design check

- C-01 Whether a video's home counts installed videos only.: in the design (approach)
- C-02 The turn-taking property was false for a single video.: in the design (tests)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python -m pytest tests/core/test_looks.py tests/core/test_rotation.py -q
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

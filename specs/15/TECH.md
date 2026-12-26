# S6: code shape

- Points: 3
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: sequential
- Needs: S2 must merge first.

## Owned paths

- src/rigtheme/core/styles.py
- tests/core/test_styles.py

## Design (binding)

### Interfaces

- `Fields, DocumentError, NewerFormatError, Problem, or_default, upgrade` (from S1): core/document.py: strict reading and format numbers.
- `Color, LightColor, RAINBOW, parse_color, parse_light_color` (from S1): core/color.py.
- `current_color` (from S2): core/looks.py.
- `RigThemeError` (from S1): core/errors.py.
- `rigtheme.core.styles records` (new in this slice): `ChosenEffect = Literal["breathing", "pulse", "static", "rotate", "cycle", "rainbow", "stream", "stream2", "streamout"]`. `LightStyle(effect: ChosenEffect | None = None, color: LightColor | None = None, color2: Color | None = None, speed: int | None = None)`. `DrawnEffect(name: ChosenEffect)` and `DeviceEffect(name: str)`: an effect RigTheme draws, or one a graphics card or memory stick runs itself. `PartStyle(effect: DrawnEffect | DeviceEffect | None = None, speed: int | None = None, colors: tuple[Color, ...] | Literal["rainbow"] = (), brightness: int | None = None)`. `OwnLook(id, name, style: LightStyle, light: int | None)`. `Levels(screen: int | None = None, light: int | None = None)`; `ShownLevels(screen: int, light: int)`. All frozen, and each checks itself when it is made: levels, speeds and brightness whole, 0 to 100; at most 7 colors; a device effect's name and an own look's id in the forms below. StyleError(RigThemeError) says which field and what is expected, without the value. OwnLook's name is not checked by the record: save_look and read_own_look check it, with words of their own.
- `rigtheme.core.styles functions` (new in this slice): `shown_levels(own: Levels, everywhere: Levels, *, rotating: bool) -> ShownLevels`; `save_look(looks: Sequence[OwnLook], look: OwnLook, *, new: bool) -> tuple[OwnLook, ...]`; `delete_look(looks, look_id) -> tuple[OwnLook, ...]`; `looks_name(text: str) -> str`, the name as it is kept, with spaces squeezed. LookError(RigThemeError), whose text is for the user. `read_style`, `read_part_style`, `read_own_look`, `read_levels`, each from Fields, and `style_document`, `part_style_document`, `own_look_document`, `levels_document`. MOST_OWN_LOOKS 24, MOST_LOOK_NAME 24, MOST_PART_COLORS 7. `PART_KEY = "part:"`, what the key of a part's style starts with.
- `in state.json` (new in this slice): 0.3.2's names and forms: a style is {effect, color, color2, speed}; a part's style is {effect: `draw:<name>` or `own:<name>`, speed, colors: a list, or [`rainbow`], brightness}; an own look is {id, name, effect, color, color2, speed, light}; levels are {screen, light}. What is not set is left out.

### Approach

Reading follows document.py: every value is read once, strictly, into a typed record. color, color2 and part colors go through current_color, so a replaced color reads as the new one (it is then saved as the new one). A device effect's name matches `[A-Za-z0-9 ._+()/&'-]{1,40}`. An own look's id matches `own-[0-9a-f]{8}`; the caller makes new ids, because core has no randomness.

save_look checks in this order, with 0.3.2's words from S6-AC-002: an empty name, a name over 24 characters, a look that is not there any more (new is false and its id is unknown), a name another look has (compared with casefold()), and, for a new look, 24 already saved. A new look goes last; a saved one keeps its place. The name is compared and kept as looks_name gives it. read_own_look squeezes the name the same way and then refuses one that is empty or over 24 characters. The readers turn StyleError into DocumentError at the value's own path.

The records do not know the key they are kept under: that an `own:` effect is not for a part the user added, and brightness only for one, is checked by the settings reader (S8).

shown_levels: for each of the two, the theme's own unless rotating, else the PC's, else 100.

### Failures

- LookError with the words above; nothing is changed.
- delete_look with an unknown id: LookError `That look was deleted`.
- A new look whose id is already there: StyleError, because the caller made a bad id.
- A wrong value in a document: DocumentError at its path; which values are then kept is the settings reader's choice (S8).

### Tests

- `test_effects_offered` covers S6-AC-001: each of the nine; `board:Breathing`, `gradient` and an empty text are refused in a style; both kinds of part effect.
- `test_saving_looks` covers S6-AC-002: a table: one row per message, a new look with an id that is there, a name with doubled spaces, a name that differs only in case, saving again under its own name, place kept.
- `test_deleting_looks` covers S6-AC-002: one there, one not there.
- `test_shown_levels` covers S6-AC-003: own, PC and none, for screen and light, rotating and not.
- `test_styles_round_trip` covers S6-AC-004: a property for each of the four pairs, over colors that are not one of the three replaced ones.
- `test_replaced_colors` covers S6-AC-005: each pair of reference/colors.json in a style, an own look and a part's style.

### Critical paths

- src/rigtheme/core/styles.py (save_look, delete_look, shown_levels, read_style, read_part_style, read_own_look)

### Budgets

- coder tokens: 180,000 (Sonnet 5.5, high). Basis: Small records, a rule table and four readers.
- proof wall time: 20 seconds. Basis: Provisional: arithmetic on values in memory, on one core.

### Design check

- C-01 Whether the records check their limits, and with which error.: in the design (interfaces)
- C-02 Replaced colors do not round-trip.: in the design (tests)
- C-03 Who checks which style a part may have.: in the design (approach)
- C-04 A saved name that is blank, long or badly spaced.: in the design (approach)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python -m pytest tests/core/test_styles.py -q
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

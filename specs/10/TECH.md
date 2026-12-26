# S1: code shape

- Points: 5
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: parallel
- Needs: None. Start now.

## Owned paths

- src/rigtheme/core/errors.py
- src/rigtheme/core/color.py
- src/rigtheme/core/document.py
- src/rigtheme/devtools/reference.py
- roadmap.md
- tests/core/test_errors.py
- tests/core/test_color.py
- tests/core/test_document.py

## Design (binding)

### Interfaces

- `rigtheme.core.errors.RigThemeError` (new in this slice): `class RigThemeError(Exception)`: the root. A docstring and nothing else.
- `rigtheme.core.color` (new in this slice): `Color(red, green, blue)`: a frozen, slotted, ordered dataclass of whole numbers 0 to 255, with a property `hex` that gives `#RRGGBB` in capitals; a channel out of range raises ColorError. `Tint(color, alpha)`: a color with an opacity 0 to 255; its `hex` gives `#RRGGBB` when alpha is 255, else `#RRGGBBAA`. `RAINBOW: Final = "rainbow"`; `LightColor = Color | Literal["rainbow"]`. `parse_color(text) -> Color` takes #RRGGBB; `parse_tint(text) -> Tint` takes #RRGGBB or #RRGGBBAA; `parse_light_color(text) -> LightColor` also takes rainbow in any case; `light_color_text(value) -> str` is its reverse. `ColorError(RigThemeError)` says `not a #RRGGBB color` (parse_tint: `not a #RRGGBB or #RRGGBBAA color`), without the text it was given.
- `rigtheme.core.document.JsonObject` (new in this slice): `dict[str, object]`, what json.loads gives for an object.
- `rigtheme.core.document errors` (new in this slice): `DocumentError(path, expected)` with both as attributes; its text is `<path>: expected <expected>`. path is dotted, with list places in brackets: `own_parts[2].leds`; the document itself is `the file`. `NewerFormatError(DocumentError)` with `found` and `newest`, path `schema` and expected `format <newest> or older`; its text is `made by a newer version (format <found>; this one reads up to <newest>)`.
- `rigtheme.core.document.Problem` (new in this slice): `Problem(path, text)`: a value that was dropped. text is one of these, each made by a small function here, so that no other module words one: `expected <what>; the default is used`; `expected <what>; left out` (an entry of a list or mapping); `not known; left out` (a key); `no longer used; left out` (a theme's widgets, layouts and zones); `there twice; left out`; `more than <n>; left out`; `names nothing that is saved; left out`.
- `rigtheme.core.document.Fields` (new in this slice): `Fields(value: object, path: str = "")` wraps an object; a value that is not one raises DocumentError. `path` is a public attribute. `has(key)` is true for a key that is present and not null, and marks the key as read either way. Each of these reads one key, marks it as read, also when it fails, and raises DocumentError when it is missing, null or wrong: `text(key, *, most=None)` (a str that is not blank, at most `most` characters), `words(key, *, most=None)` (a str that may be empty), `number(key, low, high) -> float`, `whole(key, low, high) -> int`, `flag(key) -> bool`, `choice(key, allowed: Collection[str]) -> str`, `items(key) -> list[object]`, `section(key) -> Fields`, `value(key) -> object`. `parsed(key, parse: Callable[[str], T]) -> T` reads a str and passes it to a parser, turning its RigThemeError into a DocumentError at the key's path with the parser's message as `expected`. `keys()` lists the keys. `skip(*keys)` marks keys as read. `unread() -> list[str]` gives the paths of keys not read, in order. `finish()` raises DocumentError for the first of them (`expected no such field`). `at(key) -> str` is the key's path.
- `rigtheme.core.document.or_default` (new in this slice): `or_default(read: Callable[[], T], default: T, problems: list[Problem], *, entry: bool = False) -> T`: read()'s value, or the default with one Problem appended when read raises DocumentError; entry chooses the words `left out` over `the default is used`. NewerFormatError is not caught.
- `rigtheme.core.document.upgrade` (new in this slice): `Migration = Callable[[JsonObject], tuple[JsonObject, tuple[Problem, ...]]]`; `upgrade(document: object, *, first: int, steps: Sequence[Migration]) -> tuple[JsonObject, tuple[Problem, ...]]`. The format number is the key `schema`; a missing one is `first`. steps[0] takes `first` to `first + 1`, and so on; the newest is first + len(steps). upgrade sets `schema` after each step. The document given is never changed: each step gets a deep copy.
- `ReferenceRunError` (existing code): in devtools/reference.py; its base becomes RigThemeError.

### Approach

Three small modules with no input, output or clock, standard library only. Numbers are read strictly: a bool is not a number, NaN and the infinities are refused, and `whole` takes an int or a float with no fraction (0.3.2 wrote some whole numbers as floats). Ranges include both ends. DocumentError and Problem never hold the value (D-02): the methods pass only the path and the words for what was expected, such as `a number from 0 to 1`, `one of: dark, light`, `text of at most 40 characters`, `yes or no`, `a list`, `an object`.

The lead changes two cells of roadmap.md's table: E0's State to `done`, E1's to `in work`.

### Failures

- schema is there but is null, not a whole number, or below `first`: DocumentError at `schema`. Only a missing key means `first`.
- schema is above the newest: NewerFormatError, and no step runs.
- A step raises DocumentError: it goes through to the caller; the document given is unchanged.
- A document that is not an object: DocumentError at `the file`.
- A document nested so deep that copying it raises RecursionError: DocumentError at `the file`, expected `less nesting`. upgrade copies the document before anything else, also when no step runs, so no reader after it meets one.

### Tests

- `test_errors_have_one_root` covers S1-AC-001: each error class of core and ReferenceRunError; the texts of DocumentError and NewerFormatError.
- `test_colors_round_trip` covers S1-AC-002: a property over channels for Color and Tint, and a table of refused texts for the three parsers.
- `test_upgrade_runs_each_step_once` covers S1-AC-003: a table: no schema, first, middle, newest, newer, below first, null, true, 1.5, a document nested 5,000 deep; and the given document is unchanged, nested values too.
- `test_fields_refuse_what_does_not_fit` covers S1-AC-004: one table: method, value, expected words; missing and null for each method; NaN; bool as a number; 3.0 as a whole number is 3.
- `test_messages_never_show_the_value` covers S1-AC-004: a property: a marked text put in as each kind of wrong value is in no error or problem text.
- `test_unread_keys_are_found` covers S1-AC-004: unread, skip and finish, with a section and a list place in the path.
- `roadmap diff, pasted in the pull request` covers S1-AC-005: git diff of roadmap.md shows the two cells only.

### Critical paths

- src/rigtheme/core/document.py (upgrade, or_default, Fields)
- src/rigtheme/core/color.py (parse_color, parse_tint, parse_light_color)

### Budgets

- coder tokens: 200,000 (Sonnet 5.5, high). Basis: Three small modules that the other eight slices stand on; no ledger baseline yet.
- proof wall time: 20 seconds. Basis: Provisional: arithmetic on values in memory, on one core.

### Design check

- C-01 Does asking for a key, or failing to read it, count as reading it?: in the design (interfaces)
- C-02 What path and words a newer-format error carries, and whether schema null is missing or wrong.: in the design (failures)
- C-03 The path of a section must be public.: in the design (interfaces)
- C-04 The exact texts a problem may have.: in the design (interfaces)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python -m pytest tests/core/test_errors.py tests/core/test_color.py tests/core/test_document.py tests/devtools/test_reference.py -q
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

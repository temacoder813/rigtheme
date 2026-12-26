# S5: code shape

- Points: 3
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: sequential
- Needs: S1 must merge first.

## Owned paths

- src/rigtheme/core/parts.py
- tests/core/test_parts.py

## Design (binding)

### Interfaces

- `Fields, DocumentError, NewerFormatError, Problem, or_default, upgrade` (from S1): core/document.py: strict reading and format numbers.
- `RigThemeError` (from S1): core/errors.py.
- `rigtheme.core.parts records` (new in this slice): `PartKind = Literal["fan", "cooler", "gpu_strimer", "board_strimer", "strip"]`; `Header(device, zone)`; `Run(first, count)`; `Part(id, kind, name, header: Header | None, start, leds, lanes, fans, ring, reverse, serpentine, outside, self_lit, also: tuple[Run, ...])`, frozen and keyword-only. header None is a part on no header. ring is the lights in one ring, 0 when they are shared evenly between the fans. also are lights of other parts this one shows too. PartError(RigThemeError) is raised by Part's own checks.
- `rigtheme.core.parts functions` (new in this slice): `usual_lights(kind, fans=1) -> int`; `usual_lanes(kind) -> int`; `shared_parts(parts: Sequence[Part]) -> dict[str, tuple[str, ...]]`, from the id of each part that cannot be set alone to the names (its kind when it has no name) of the parts whose lights change with it, in list order; `add_part(parts, part) -> tuple[Part, ...]`; `change_part(parts, part) -> tuple[Part, ...]`, which replaces the one with its id in its place; `remove_part(parts, part_id) -> tuple[Part, ...]`; `read_part(fields: Fields) -> Part`; `part_document(part) -> JsonObject`. MOST_PARTS 24, MOST_LEDS 2000, MOST_LANES 12, MOST_FANS 12, MOST_ALSO 4, MOST_NAME 40.
- `a part in state.json` (new in this slice): 0.3.2's names: id, kind, name, device, zone, start, leds, lanes, fans, ring, reverse, serpentine, outside, self_lit, and `also` as a list of [first, count]. All are always written; a part on no header has device and zone empty. An unknown key is an error.

### Approach

Part checks itself when it is made, in __post_init__ split into small helpers, so a wrong part cannot exist. Rules: id `[A-Za-z0-9_-]{1,24}`; name at most 40 characters, with no space at either end and none doubled; device and zone each 1 to 120 characters; start 0 or more and start + leds at most 2,000; leds 1 or more; fan and cooler have 1 lane and serpentine false; the others have 1 fan, ring 0 and lanes 1 to 12, and serpentine only with 2 lanes or more; fans 1 to 12; ring 0 to leds; a part on no header has start 0 and no `also`; self_lit only on no header; at most 4 runs in also, each first 0 or more, count 1 or more, end at most 2,000.

Nothing is held to a limit in silence: 0.3.2 pushed a wrong number into its range, here the caller is told.

shared_parts: a part on a header shares when another part on the same device and zone has any light, its own or in `also`, inside this part's own lights (start to start + leds). Parts on no header are in neither side. Reading follows document.py: every value is read once, strictly, into a typed record.

### Failures

- A broken rule: PartError with the sentence for it, checked in this order. id: `That part has a bad id`. kind: `Pick a fan, a cooler, a strimer or a strip`. name: `Use 40 characters or fewer`, also for spaces that are not squeezed. device or zone empty or over 120: `Pick a light header`. self_lit on a header: `A part on a light header is run by RigTheme, so it has no controller of its own`. leds under 1 or over 2,000: `Use 1 to 2,000 lights`. start below 0, an end past 2,000, or start or also with no header: `Those lights are not on this header`. lanes: `Use 1 to 12 light guides`, and for a fan or cooler `A fan or a cooler has no light guides`. serpentine where it is not allowed: `Only a part with light guides side by side can fold back`. fans: `Use 1 to 12 fans`, and for another kind, also for a ring, `Only a fan or a cooler has fans`. ring below 0 or over leds: `One ring cannot have more lights than the part`. more than 4 in also: `A part can share up to 4 runs of lights`; a run outside 0 to 2,000: `Those lights are not on this header`.
- add_part with 24 parts there: PartError `You can add up to 24 parts`; with an id that is there: PartError `That part is there already`.
- change_part or remove_part with an unknown id: PartError `That part was removed`.
- read_part turns PartError into DocumentError at the part's path, expected `a part that keeps the rules`, with the PartError as its cause.

### Tests

- `test_part_rules` covers S5-AC-001, S5-AC-002: one table: the change to a good part, and the words of the refusal; each limit at its edge and one past.
- `test_shared_parts` covers S5-AC-003: 0.3.2's example; the same lights on another header; a part on no header; two parts on one run.
- `test_sharing_is_about_own_lights` covers S5-AC-003: a property against a plain count: a part is listed exactly when one of its own lights is in another part's lights.
- `test_usual_lights` covers S5-AC-004: the criterion's table.
- `test_parts_round_trip` covers S5-AC-005: a property: read_part(Fields(part_document(p))) == p.
- `test_parts_list` covers S5-AC-001, S5-AC-002: add, change and remove, the full list, a double and an unknown id; order kept.

### Critical paths

- src/rigtheme/core/parts.py (Part, shared_parts, add_part, change_part, remove_part, read_part)

### Budgets

- coder tokens: 180,000 (Sonnet 5.5, high). Basis: One module with a rule table.
- proof wall time: 20 seconds. Basis: Provisional: arithmetic on values in memory, on one core.

### Design check

- C-01 The sentence for each broken rule.: in the design (failures)
- C-02 How a refused part reads as a document error.: in the design (failures)
- C-03 Who fills in the usual lights.: in the design (interfaces)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python -m pytest tests/core/test_parts.py -q
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

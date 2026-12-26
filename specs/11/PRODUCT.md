# S2: Named colors, and the rotation with its timer

Epic: RigTheme 1.0.0, E1: core

## Capability

Named colors, and the rotation with its timer

## Acceptance criteria

### S2-AC-001

The 13 named colors and the 3 replaced colors are 0.3.2's.

- Reference: reference/colors.json, `looks` and `replaced`, field for field and in order.
- Cites: repo reference/colors.json, L1; brief brief.md, ## 3. The owner's rules the rebuild must keep

### S2-AC-002

A color offers its installed themes, without those too heavy for this screen; a color with none is left out; themes taken out of the rotation stay offered.

- Reference: Provisional: with only gold-vortex and event-horizon installed and event-horizon too heavy, one color is offered: gold with gold-vortex.
- Cites: brief brief.md, ### 2.2 What the product does (0.3.2); brief brief.md, ## 7. Roadmap

### S2-AC-003

Pressing a color that is showing goes to its next video in the rotation and wraps round; pressing another color shows its first.

- Reference: Provisional: Light blue on prism-eye goes to rain-gaze; on its last video it goes to prism-eye; with rain-gaze taken out it goes to ghost-isle-cyan.
- Cites: brief brief.md, ### 2.2 What the product does (0.3.2)

### S2-AC-004

The rotation takes the same steps as 0.3.2.

- Reference: reference/rotation.json: all 300 steps of all 5 runs.
- Cites: repo reference/rotation.json, L1; philosophy factory.md, F-TEST-03

### S2-AC-005

At every step the color changes when another color has a video in the rotation; inside a color the video is the one not played for the longest; a video too heavy or taken out is never picked.

- Reference: Provisional: a property over generated colors, playing history and videos taken out.
- Cites: brief brief.md, ## 7. Roadmap; philosophy factory.md, F-TEST-04

### S2-AC-006

The timer never fires before the chosen time has passed since the last change, by whomever; it fires once however long the PC slept; switching it on, or a clock that went back, starts the count again.

- Reference: Provisional: at 60 seconds, a change at 0 gives nothing at 59.9 and a step at 60; a video picked by hand at 30 moves the next step to 90; after 10 hours asleep there is one step.
- Cites: brief brief.md, ## 7. Roadmap; brief brief.md, ### 5.8 Tests

### S2-AC-007

The time between steps is held to 10 seconds up to a day, and is 60 seconds when never set.

- Reference: Provisional: 3 becomes 10; 100,000 becomes 86,400.
- Cites: brief brief.md, ### 2.2 What the product does (0.3.2)

## Decisions

### D-06: How does a color choose its next video?

- Chosen: One rule: the longest unplayed one, never the one showing. The separate note of what each color showed last goes away.
- Not taken: 0.3.2's two rules and two notes (The simpler rule gives the same 1,500 recorded steps; it differs only after a video is picked by hand while a single color is in the rotation, or on a PC last updated before 2026-12-20.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ## 7. Roadmap; repo reference/rotation.json, L1

### D-07: A theme listed by two colors: which one is it?

- Chosen: For the rotation it belongs to the first color that lists it.
- Not taken: 0.3.2's way, the first for finding its place and both for playing (The rotation can then jump back to the first color for ever, or stop.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ## 7. Roadmap

## Owner's answers cited

None.

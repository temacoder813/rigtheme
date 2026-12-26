# S6: Light styles, the user's own looks, and brightness

Epic: RigTheme 1.0.0, E1: core

## Capability

Light styles, the user's own looks, and brightness

## Acceptance criteria

### S6-AC-001

A light style holds an effect, a color, a second color and a speed, each only when the user set it.

- Reference: Provisional: the 9 effects breathing, pulse, static, rotate, cycle, rainbow, stream, stream2, streamout; speed 0 to 100; `board:Breathing` is refused.
- Cites: brief brief.md, ### 2.2 What the product does (0.3.2); answer Q-05

### S6-AC-002

A look of the user's own is saved, saved again and deleted, and what cannot be saved is said in 0.3.2's words.

- Reference: `Type a name first`, `Use 24 characters or fewer`, `That look was deleted`, `That name is taken`, `You can save up to 24 looks. Delete one first.`
- Cites: brief brief.md, ### 2.2 What the product does (0.3.2); brief brief.md, ## 4. What 1.0.0 means

### S6-AC-003

The brightness shown is the theme's own when it has one, else the PC's, else 100; while the themes rotate it is always the PC's.

- Reference: Provisional: theme 40, PC 70: 40, and 70 while rotating; neither set: 100.
- Cites: brief brief.md, ### 2.2 What the product does (0.3.2); brief brief.md, ## 4. What 1.0.0 means

### S6-AC-004

Styles, own looks and brightness written and read again are the same.

- Reference: Provisional: a property over generated values.
- Cites: philosophy factory.md, F-TEST-04

### S6-AC-005

An old value of a replaced color reads as the color that replaced it.

- Reference: reference/colors.json, `replaced`.
- Cites: repo reference/colors.json, L1; brief brief.md, ## 3. The owner's rules the rebuild must keep

## Decisions

### D-01: What does a reader do with a value it cannot use?

- Chosen: A theme is refused, with the field named. Settings, config and the build profile lose only the bad value: it takes its default, and the reader returns a problem that names the field.
- Not taken: Refuse the whole settings file (One bad value would take a user's parts and looks away.)
- Not taken: 0.3.2's way, dropping it without a word (Nobody learns that something was lost.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.7 Errors and logs; philosophy factory.md, F-CODE-03

### D-10: What of a motherboard's own effect that a user had chosen?

- Chosen: The migration takes it out and the theme's effect returns, also inside a saved look.
- Not taken: Keep it but hide it (The lights would show an effect the app no longer offers.)
- Decided by: the owner
- Cites: answer Q-05

## Owner's answers cited

- Q-05: May the program offer a motherboard's own effects? (Said to the lighting session, after the first epic's copy was taken.) Answer: we should not randomly copy a board's own effect. we only show our, tested and approved effects. if you have to disable an effect, simply hide it

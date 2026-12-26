# S5: Lit parts, and which of them share their lights

Epic: RigTheme 1.0.0, E1: core

## Capability

Lit parts, and which of them share their lights

## Acceptance criteria

### S5-AC-001

A part is a fan, a cooler, a graphics card strimer, a motherboard strimer or a strip, on one light header or on none, within 0.3.2's limits.

- Reference: Provisional: 24 parts; 2,000 lights on a header; 12 light guides; 12 fans in one part; 4 shared runs; a name of 40 characters.
- Cites: brief brief.md, ### 2.2 What the product does (0.3.2); brief brief.md, ## 3. The owner's rules the rebuild must keep

### S5-AC-002

A part that breaks a rule is refused with a plain sentence.

- Reference: Provisional: a device with no header; a part on a header marked as lit by its own controller; a part that runs past light 2,000; a strip with fans.
- Cites: brief brief.md, ### 5.7 Errors and logs

### S5-AC-003

Parts that light the same lights are found, each with the names of the parts it shares with, so the app offers only parts that can be set alone.

- Reference: Provisional, 0.3.2's own example: Case fans 0-11 and Case fan frames 12-19 share with Case bars 20-119, which also show 0-19; Case bars, AIO strip and AIO fans are alone.
- Cites: brief brief.md, ## 3. The owner's rules the rebuild must keep

### S5-AC-004

The usual number of lights and light guides is known for each kind of part, for one on no header whose lights nobody counted.

- Reference: Provisional: fan 12, cooler 16, graphics card strimer 108 in 4 guides, motherboard strimer 120 in 6, strip 20; three fans 36.
- Cites: brief brief.md, ### 2.2 What the product does (0.3.2)

### S5-AC-005

A part written and read again is the same part.

- Reference: Provisional: a property over generated parts.
- Cites: philosophy factory.md, F-TEST-04

## Decisions

### D-01: What does a reader do with a value it cannot use?

- Chosen: A theme is refused, with the field named. Settings, config and the build profile lose only the bad value: it takes its default, and the reader returns a problem that names the field.
- Not taken: Refuse the whole settings file (One bad value would take a user's parts and looks away.)
- Not taken: 0.3.2's way, dropping it without a word (Nobody learns that something was lost.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.7 Errors and logs; philosophy factory.md, F-CODE-03

## Owner's answers cited

None.

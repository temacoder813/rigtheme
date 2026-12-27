# S8: The settings file: format 1, and the way from 0.3.x

Epic: RigTheme 1.0.0, E1: core

## Capability

The settings file: format 1, and the way from 0.3.x

## Acceptance criteria

### S8-AC-001

A settings file of 0.3.x becomes a format 1 file with nothing the user set lost, apart from what D-09 and D-10 name.

- Reference: Provisional: one made-up file that uses every 0.3.x key, against the Settings written out in the test.
- Cites: brief brief.md, ## 4. What 1.0.0 means; brief brief.md, ### 5.6 Data formats

### S8-AC-002

Settings written and read again are the same.

- Reference: Provisional: a property over generated settings.
- Cites: brief brief.md, ### 5.8 Tests; philosophy factory.md, F-TEST-04

### S8-AC-003

One bad value costs that value only: it takes its default and is named as a problem, without being shown.

- Reference: Provisional: a table with one bad value for each key; every other setting is kept; no problem text holds the value.
- Cites: brief brief.md, ### 5.7 Errors and logs; philosophy factory.md, F-CODE-03

### S8-AC-004

A board's own effect, chosen for a theme or saved in a look, is gone and the theme's effect returns.

- Reference: Provisional: `board:Breathing` in light_styles and in own_looks: the style keeps its color and speed and has no effect.
- Cites: answer Q-05

### S8-AC-005

The look that an older version kept aside is put back once.

- Reference: Provisional: own_under with a theme, a style and a light level ends as that theme's style and level.
- Cites: brief brief.md, ## 4. What 1.0.0 means

### S8-AC-006

A settings file from a newer version is refused as newer and left alone.

- Reference: Provisional: schema 2 raises NewerFormatError.
- Cites: brief brief.md, ### 5.6 Data formats

### S8-AC-007

Devices left alone are carried over.

- Reference: Provisional: left_alone with two device keys gives the same two.
- Cites: answer Q-06

## Decisions

### D-01: What does a reader do with a value it cannot use?

- Chosen: A theme is refused, with the field named. Settings, config and the build profile lose only the bad value: it takes its default, and the reader returns a problem that names the field.
- Not taken: Refuse the whole settings file (One bad value would take a user's parts and looks away.)
- Not taken: 0.3.2's way, dropping it without a word (Nobody learns that something was lost.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.7 Errors and logs; philosophy factory.md, F-CODE-03

### D-02: May a problem or an error show the value?

- Chosen: No. It names the field and what was expected. Settings hold a town and coordinates, and these texts reach logs.
- Not taken: Show the value (Easier to read, but it puts a user's place into a log.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: philosophy factory.md, F-SECRET-01

### D-08: What do the settings file's names become?

- Chosen: They stay 0.3.2's names, with a schema number added. The migration takes away only what is dead.
- Not taken: New names (A PC put back on 0.3.2 would lose its settings, and nothing is gained.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.6 Data formats

### D-09: Which 0.3.2 settings are left behind?

- Chosen: device_styles, rotation_at (folded into played), own_under (put back once), note, lit_walk's this_time, and the short-lived signals identify, light_test, light_walk and lights_hold, which programs used to talk to each other.
- Not taken: Keep the signals (One program owns the PC in 1.0.0, so they become calls to it.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.3 One process owns the PC

### D-10: What of a motherboard's own effect that a user had chosen?

- Chosen: The migration takes it out and the theme's effect returns, also inside a saved look.
- Not taken: Keep it but hide it (The lights would show an effect the app no longer offers.)
- Decided by: the owner
- Cites: answer Q-05

## Owner's answers cited

- Q-05: May the program offer a motherboard's own effects? (Said to the lighting session, after the first epic's copy was taken.) Answer: we should not randomly copy a board's own effect. we only show our, tested and approved effects. if you have to disable an effect, simply hide it
- Q-06: What happens to a light device the user chose not to set up? (Said to the lighting session, after the first epic's copy was taken.) Answer: do not touch devices that were declined to be setup

# S7: All of a PC's settings in one record, with what a user can change

Epic: RigTheme 1.0.0, E1: core

## Capability

All of a PC's settings in one record, with what a user can change

## Acceptance criteria

### S7-AC-001

Every setting 0.3.2 keeps has a place, with 0.3.2's value when never set.

- Reference: Provisional: lights on, update check on, rotation off at 60 seconds, brightness 100, no weather place, readouts as the theme has them.
- Cites: brief brief.md, ## 4. What 1.0.0 means

### S7-AC-002

Switching the rotation on changes nothing the user sees: the brightness showing becomes the PC's.

- Reference: Provisional: theme 40, PC 70, rotation switched on: shown 40, PC 40.
- Cites: brief brief.md, ## 4. What 1.0.0 means

### S7-AC-003

Using an own look puts its effect, colors, speed and brightness on the theme showing; deleting the one in use leaves the lights as they are.

- Reference: Provisional: a look with no speed takes the theme's own speed back.
- Cites: brief brief.md, ## 4. What 1.0.0 means

### S7-AC-004

A part that cannot be set alone shows what the theme shows: a style kept from before is not used.

- Reference: Provisional: the parts of S5-AC-003 with a style on Case fans: it is left out, the one on AIO fans stays.
- Cites: brief brief.md, ## 3. The owner's rules the rebuild must keep

### S7-AC-005

One rotation step changes the theme showing and the playing history, and nothing else.

- Reference: Provisional: all other fields compare equal; with nothing to step to, the settings are the same object.
- Cites: brief brief.md, ## 7. Roadmap

### S7-AC-006

A light device the user left alone is kept as such.

- Reference: Provisional: it stays in left_alone through every operation, and is only taken out when the user sets it up.
- Cites: answer Q-06

## Decisions

### D-09: Which 0.3.2 settings are left behind?

- Chosen: device_styles, rotation_at (folded into played), own_under (put back once), note, lit_walk's this_time, and the short-lived signals identify, light_test, light_walk and lights_hold, which programs used to talk to each other.
- Not taken: Keep the signals (One program owns the PC in 1.0.0, so they become calls to it.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.3 One process owns the PC

## Owner's answers cited

- Q-06: What happens to a light device the user chose not to set up? (Said to the lighting session, after the first epic's copy was taken.) Answer: do not touch devices that were declined to be setup

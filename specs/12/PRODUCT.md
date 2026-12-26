# S3: Theme format 2, and the way from format 1

Epic: RigTheme 1.0.0, E1: core

## Capability

Theme format 2, and the way from format 1

## Acceptance criteria

### S3-AC-001

Every theme 0.3.2 ships reads without a problem and keeps every value.

- Reference: The 65 theme.json files of eb7f41a6cbb0e6bf84735162b120e36c3645bf66, recorded in reference/themes.json.
- Cites: brief brief.md, ### 5.6 Data formats; philosophy factory.md, F-TEST-03

### S3-AC-002

A theme written in format 2 and read again is the same theme.

- Reference: Provisional: a property over generated themes, and the 65 real ones.
- Cites: brief brief.md, ### 5.8 Tests; philosophy factory.md, F-TEST-04

### S3-AC-003

A theme that 0.3.2 refuses is refused, with the field named.

- Reference: Provisional: a table with one row for each check in 0.3.2's validate(): id, name, background type, file outside the theme, focus, zoom, overlay layout and colors, key, effect, light colors, hue_cycle. Two exceptions, on purpose: a missing format number reads as format 1, and hand-placed widgets, layouts and zones are dropped with a problem and not checked.
- Cites: brief brief.md, ### 5.6 Data formats; brief brief.md, ### 5.7 Errors and logs

### S3-AC-004

In format 1 an unknown field is dropped and named as a problem. In format 2 it is refused.

- Reference: Provisional: `sparkles: 3` in `screen` gives one problem at `screen.sparkles` in format 1 and an error at the same path in format 2.
- Cites: brief brief.md, ### 5.7 Errors and logs

### S3-AC-005

A theme from a newer version is refused as newer, not as broken.

- Reference: Provisional: schema 3 raises NewerFormatError.
- Cites: brief brief.md, ### 5.6 Data formats

## Decisions

### D-01: What does a reader do with a value it cannot use?

- Chosen: A theme is refused, with the field named. Settings, config and the build profile lose only the bad value: it takes its default, and the reader returns a problem that names the field.
- Not taken: Refuse the whole settings file (One bad value would take a user's parts and looks away.)
- Not taken: 0.3.2's way, dropping it without a word (Nobody learns that something was lost.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.7 Errors and logs; philosophy factory.md, F-CODE-03

### D-03: What changes in theme format 2?

- Chosen: The same names as format 1, with every field written out and an unknown field refused. The hand-placed widgets, per-shape layouts and light zones of format 1 are dropped.
- Not taken: New names and grouping (Nobody asked for it, and every stored theme would be harder to compare with 0.3.2.)
- Not taken: Keep widgets, layouts and zones (None of the 65 themes and nothing the app makes uses them; they were for the builder's theme editor, which is not in 1.0.0.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.6 Data formats; answer Q-07

### D-04: Who checks the settings of a generated background?

- Chosen: Format 2 keeps them as given; epic E3, which draws the backgrounds, gives each generator its own typed settings.
- Not taken: Type them now (What each generator takes is decided by its drawing code, which this epic does not have.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ## 7. Roadmap

## Owner's answers cited

- Q-07: What is in 1.0.0? Answer: i only use the main rigtheme app. the shared library goes out with the versions. its part of the software

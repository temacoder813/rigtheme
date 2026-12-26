# S1: One root error, colors, and strict reading of versioned documents

Epic: RigTheme 1.0.0, E1: core

## Capability

One root error, colors, and strict reading of versioned documents

## Acceptance criteria

### S1-AC-001

Every error the program raises on purpose has one root, and the recording tool's error is under it.

- Reference: Provisional: issubclass(ReferenceRunError, RigThemeError) and issubclass(DocumentError, RigThemeError) are true.
- Cites: brief brief.md, ### 5.7 Errors and logs; philosophy factory.md, F-CODE-03

### S1-AC-002

A color is read from #RRGGBB in any case and written in capitals; anything else is refused.

- Reference: Provisional: `#0b9dff` reads and writes back as `#0B9DFF`; `0B9DFF`, `#FFF`, `#0B9DFG` and `` are refused.
- Cites: brief brief.md, ## 3. The owner's rules the rebuild must keep

### S1-AC-003

A document is brought to the newest format one step at a time, and one from a newer version is refused with both numbers and left as it was.

- Reference: Provisional: a schema 0 document with two steps ends at schema 2; schema 3 raises NewerFormatError with found 3 and newest 2; the given document is unchanged in both cases.
- Cites: brief brief.md, ### 5.6 Data formats

### S1-AC-004

A strict reader names the field that is wrong and what was expected, and never shows the value.

- Reference: Provisional: reading `weather.lat` = "SECRET" as a number gives an error whose text holds `weather.lat` and not `SECRET`; true is not a number; an unread key is refused by name.
- Cites: brief brief.md, ### 5.7 Errors and logs; philosophy factory.md, F-CODE-03

### S1-AC-005

roadmap.md says that E0 is done and E1 is in work.

- Reference: The State column reads `done` for E0 and `in work` for E1; no other line changes.
- Cites: repo roadmap.md, L7-L18; answer Q-03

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

## Owner's answers cited

- Q-03: What is this intake? Answer: Next epic of RigTheme 1.0.0, temacoder813/rigtheme. Start from C:\Claudes\project-research\rigtheme\brief.md. No diagram.

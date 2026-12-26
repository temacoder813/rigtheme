# S9: The config file and the build profile, with format numbers

Epic: RigTheme 1.0.0, E1: core

## Capability

The config file and the build profile, with format numbers

## Acceptance criteria

### S9-AC-001

config.json of 0.3.x reads with 0.3.2's defaults, and format 1 round-trips.

- Reference: openrgb_host 127.0.0.1, openrgb_port 6742, lhm_url and ffmpeg empty, lighting_fps 30, companions true.
- Cites: brief brief.md, ### 5.6 Data formats; brief brief.md, ## 4. What 1.0.0 means

### S9-AC-002

The three build profiles of 0.3.2 read without a problem.

- Reference: deploy/builds/cougar-cfv235-asrock-b860.json, gigabyte-b550m-trofeo.json and gigabyte-lights-only.json at eb7f41a6cbb0e6bf84735162b120e36c3645bf66, copied into tests/core/data/builds/.
- Cites: brief brief.md, ### 5.6 Data formats; philosophy factory.md, F-TEST-03

### S9-AC-003

The colors a PC offers are the config's when it has any, else the 13 named ones, followed by the build's own; the first of two with one id wins.

- Reference: Provisional: a build with a color `card-red` gives 14 colors, it last.
- Cites: brief brief.md, ## 4. What 1.0.0 means

### S9-AC-004

The theme library's address and key, and the lights-only mode, are left behind.

- Reference: Provisional: hub_url, hub_token and lights_only are in no format 1 file, and no problem or error shows the key.
- Cites: answer Q-07; answer Q-08; brief brief.md, ### 5.4 Capabilities, not modes

### S9-AC-005

A file from a newer version is refused as newer; one bad value costs that value only.

- Reference: Provisional: as S8-AC-003 and S8-AC-006.
- Cites: brief brief.md, ### 5.6 Data formats; brief brief.md, ### 5.7 Errors and logs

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

### D-11: What of a build profile's light map?

- Chosen: The profile keeps its `lighting` section as given; epic E2, which drives the lights, gives it its types.
- Not taken: Type it now (Its 20 keys are settings of light code this epic does not have.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ## 7. Roadmap

### D-12: Which config.json and build.json keys are left behind?

- Chosen: hub_url and hub_token (the separate theme library), and lights_only (a mode).
- Not taken: Keep them (The library is part of every version, and a PC with no screen is a PC whose screen list is empty.)
- Decided by: the owner
- Cites: answer Q-07; answer Q-08; brief brief.md, ### 5.4 Capabilities, not modes

## Owner's answers cited

- Q-07: What is in 1.0.0? Answer: i only use the main rigtheme app. the shared library goes out with the versions. its part of the software
- Q-08: Is there one flow for a PC with a screen and one without? Answer: we should not have two flows one for screen and one without. its one flow. adding a screen simply lets you upload a video, thats the only difference

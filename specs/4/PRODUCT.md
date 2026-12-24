# S3: The colors, rotation and light effects of 0.3.2 are recorded as reference answers

Epic: RigTheme 1.0.0, E0: baseline and adoption

## Capability

The colors, rotation and light effects of 0.3.2 are recorded as reference answers

## Acceptance criteria

### S3-AC-001

One command records the named colors, the rotation order and the light frames of 0.3.2 at the pinned commit into reference/.

- Reference: Provisional: reference/colors.json holds the 13 looks of DEFAULT_LOOKS and the 3 replaced colors; reference/lights.json holds 2,040 frames (17 effects, 2 roles, 4 light counts, 3 speeds, 5 times).
- Cites: brief brief.md, ## 4. What 1.0.0 means; brief brief.md, ### 5.8 Tests; philosophy factory.md, F-TEST-03

### S3-AC-002

The recorded rotation shows the next color at every step and, inside a color, the video that has gone longest without playing.

- Reference: Provisional: over 300 steps from the start with every theme in, no two steps in a row show the same look, and the first 13 steps show 13 different looks.
- Cites: brief brief.md, ### 2.2 What the product does (0.3.2)

### S3-AC-003

verify records again and compares: colors and rotation exactly, light frames within 1 per channel.

- Reference: Provisional: `reference: ok` and exit 0 on Windows and on Linux; one channel changed by 2 in lights.json gives exit 1 and names the frame.
- Cites: philosophy factory.md, F-TEST-03

### S3-AC-004

A changed file in reference/ is caught by the gate without running 0.3.2.

- Reference: Provisional: test_reference_files_match_their_hashes fails when one byte of reference/colors.json changes.
- Cites: philosophy factory.md, F-GUARD-01

### S3-AC-005

The tests of 0.3.2 were run on the pinned commit, and every failure is explained by a file that was left out on purpose.

- Reference: Before private details were replaced: 598 passed and 15 failed, all 15 for files left out. After: Provisional, the same 15 names or fewer, written with their missing file in reference/baseline.json.
- Cites: brief brief.md, ## 9. Where RigTheme and the factory's rules meet

## Decisions

### D-05: What is recorded from 0.3.2 in this epic?

- Chosen: Named colors, rotation order and light frames. Screen pictures are recorded in E3 and the app's flows in E6, with the same tool, from the newest copy.
- Not taken: Everything now (0.3.x keeps changing until then, the pictures need Windows' own fonts, and the slice would be too big to review.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 2.1 Repository; philosophy factory.md, F-TEST-03

### D-06: How exactly must light frames match?

- Chosen: Every channel within 1 of the recorded value; colors and rotation exactly.
- Not taken: Exact light frames (Sine and rounding can differ by one step between Windows and Linux, and nobody can see one step.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: philosophy factory.md, F-TEST-03

### D-07: How is 0.3.2 run for recording?

- Chosen: In a separate process, from an exported copy of the pinned commit, in its own environment built from a hashed lock.
- Not taken: Import it into the tool's process (Both programs are called rigtheme, so one would hide the other.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: philosophy factory.md, F-DEPS-03

## Owner's answers cited

None.

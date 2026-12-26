# S4: Theme bundles that are the same everywhere

Epic: RigTheme 1.0.0, E1: core

## Capability

Theme bundles that are the same everywhere

## Acceptance criteria

### S4-AC-001

The same files always give the same bundle, byte for byte, on Windows and on Linux.

- Reference: Provisional: the SHA-256 of a bundle of two fixed small files, written in the test, holds on both systems; the order the files are given in does not matter.
- Cites: brief brief.md, ### 5.6 Data formats

### S4-AC-002

A bundle gives back the files that went in.

- Reference: Provisional: a property over generated files, and one of the 65 themes.
- Cites: brief brief.md, ### 5.6 Data formats; philosophy factory.md, F-TEST-04

### S4-AC-003

A bundle that could write outside its folder, is too big or is broken is refused before any file is given out.

- Reference: Provisional: rows for `../x`, `/x`, `C:x`, `a\\b`, `a//b`, `CON`, `a.`, two names that differ only in case, over 200 files, over 300 MB unpacked, a password, a wrong checksum, no theme.json, and a background file that is missing.
- Cites: brief brief.md, ### 5.6 Data formats; philosophy factory.md, F-CODE-03

### S4-AC-004

A bundle that 0.3.2 made still opens.

- Reference: Provisional: a small bundle made by 0.3.2's bundle(), kept as bytes in the test.
- Cites: brief brief.md, ## 4. What 1.0.0 means

## Decisions

### D-05: How are the files in a theme bundle stored?

- Chosen: Uncompressed, with the date, rights and system mark fixed.
- Not taken: 0.3.2's way: compress theme.json (The compressed bytes depend on the zlib version, and 0.3.2 lets the zip's system mark differ between Windows and Linux, so one theme could have two hashes. Videos and pictures were never compressed, so nothing grows by more than a few kilobytes.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.6 Data formats

## Owner's answers cited

None.

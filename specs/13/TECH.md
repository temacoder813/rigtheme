# S4: code shape

- Points: 3
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: sequential
- Needs: S3 must merge first.

## Owned paths

- src/rigtheme/core/bundle.py
- tests/core/test_bundle.py

## Design (binding)

### Interfaces

- `read_theme, ReadTheme` (from S3): core/theme_format.py.
- `RigThemeError` (from S1): core/errors.py.
- `rigtheme.core.bundle` (new in this slice): `pack(files: Mapping[str, bytes]) -> bytes`; `open_bundle(blob: bytes) -> Bundle`; `Bundle(read: ReadTheme, files: Mapping[str, bytes])`, files in name order; `bundle_hash(blob) -> str`, the SHA-256 in small letters. `BundleError(RigThemeError)` with `reason`. `MOST_BYTES = 300 * 1024 * 1024`, `MOST_FILES = 200`.
- `bundle, 0.3.2` (existing code): rigtheme/theme.py bundle() of 0.3.2 at eb7f41a6cbb0e6bf84735162b120e36c3645bf66, readable with `git show eb7f41a6cbb0e6bf84735162b120e36c3645bf66:<path>` after `git fetch origin baseline-0.3.2`.

### Approach

pack works on bytes in memory; reading and writing folders is epic E5's. It first runs the checks below on the names, sizes and theme, and the size limit again on the finished bundle, so it never makes one that open_bundle refuses. Files are written in the order of their names (Python's str order) with ZipInfo: date 2020-01-01 00:00:00, ZIP_STORED, external_attr 0o644 << 16, create_system 3, no comment and no extra field. Directory entries are not written.

open_bundle: refuse a blob over MOST_BYTES; open it with zipfile; refuse an entry whose orig_filename differs from its filename (zipfile cuts a name at a null byte and, on Windows only, turns a backslash round) and one that is not ZIP_STORED or ZIP_DEFLATED; skip directory entries, after checking their names too; refuse more than MOST_FILES files, a declared total over MOST_BYTES, an entry marked as encrypted, a stored entry whose two sizes differ, and unsafe names; then read each file, at most its declared size, and refuse one that gives fewer bytes than declared; then parse theme.json (UTF-8) with json.loads and read_theme; then require the background's file, when it has one, to be in the bundle.

A name is safe when it splits on `/` into parts that are not empty, `.` or `..`, hold no backslash, colon, `<>"|?*` or character below 32, do not end in a dot or a space, and are not a Windows device name (CON, PRN, AUX, NUL, COM1 to COM9, LPT1 to LPT9, with or without an ending, any case). Two names that are equal with casefold() are refused, and so is a name that is also a folder of another one.

### Failures

- Not a zip, a wrong checksum, a cut file, another compression, an entry name that is not text, a bad offset: BundleError `the bundle is damaged`, raised from zipfile.BadZipFile, zlib.error, struct.error, EOFError, NotImplementedError, UnicodeDecodeError, ValueError, OverflowError, OSError and RuntimeError, caught around the opening and reading of the zip only.
- Too big or too many: BundleError that names the limit.
- An unsafe or double name: BundleError that names the entry.
- No theme.json, or one that is not UTF-8 JSON or is nested too deep (UnicodeDecodeError, ValueError, RecursionError): BundleError `the bundle has no theme it can read`.
- read_theme's DocumentError and NewerFormatError go through as they are, so a newer theme is told apart.

### Tests

- `test_same_files_same_bytes` covers S4-AC-001: a property over the order given; and the fixed SHA-256 of two small files, run on Windows and Linux with both outputs in the pull request.
- `test_files_come_back` covers S4-AC-002: a property over file contents and safe names, and gold-vortex from reference/themes.json with a stand-in video.
- `test_bad_bundles_are_refused` covers S4-AC-003: one row for each case of the criterion, and a theme.json nested 600 and 100,000 deep, each a RigThemeError; the size limits are lowered by monkeypatch, so nothing large is made; the rows with a backslash or a null byte in a name are built by changing the bytes of a good bundle, because ZipInfo would tidy them.
- `test_declared_size_is_not_trusted` covers S4-AC-003: an entry that says 10 bytes and holds more. Stored: refused as damaged, with the checksum of all of it and with that of the first 10. Deflated: refused, or its first 10 bytes and never more.
- `test_any_bytes_give_a_bundle_or_a_named_error` covers S4-AC-003: a property: any bytes, and a good bundle with bytes changed or cut, give a Bundle or a RigThemeError, never another exception.
- `test_pack_refuses_what_open_would` covers S4-AC-003: an unsafe name, a name that is also a folder, a missing background file, no theme.json, a finished bundle over the limit.
- `test_old_bundle_opens` covers S4-AC-004: bytes of a bundle made by 0.3.2's own code, in the test as base64, with how it was made.

### Critical paths

- src/rigtheme/core/bundle.py (pack, open_bundle)

### Budgets

- coder tokens: 150,000 (Sonnet 5.5, high). Basis: One module over zipfile.
- proof wall time: 20 seconds. Basis: Provisional: arithmetic on values in memory, on one core.

### Design check

- C-01 Errors a hostile zip can raise beyond a bad checksum.: in the design (failures)
- C-02 zipfile tidies names before they can be checked.: in the design (approach)
- C-03 A finished bundle can pass the size limit.: in the design (approach)
- C-04 A false declared size with a matching checksum.: in the design (tests)
- C-05 A name that is also a folder.: in the design (approach)
- C-06 A theme.json nested too deep to copy.: in the design (tests)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
python -m pytest tests/core/test_bundle.py -q
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

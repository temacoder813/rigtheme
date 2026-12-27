# Decision log

What an unattended agent would have asked the owner (F-LEARN-01), and what the lead decided in the owner's place. The
owner reads this log, and answers in the entry or on the issue.

## Owner decisions

<!-- One entry per question, newest last:
### YYYY-MM-DD, issue #N: the question in a line
- Done: what the agent did instead of waiting.
- To overrule: what the owner changes, and where.
-->

## Lead decisions

The lead (Opus) writes here, and the coder never does. A coder that meets a design choice stops and hands it to the lead;
the lead's answer is an entry, so the owner can overrule it later. The source is the brief, a decision or the owner's
words, or "Opus, with no source" when nothing settled it.

<!-- One entry per question, newest last:
### YYYY-MM-DD, issue #N: the question in a line
- Chosen: what was chosen.
- Source: where it comes from (or: Opus, with no source).
- To overrule: what the owner changes, and where.
-->

### 2026-12-26, issue #10: the names of the functions that word a problem
- Chosen: `unknown_key`, `no_longer_used`, `twice`, `over_limit`, `names_nothing` and `unusable` in `core/document.py`, each giving a `Problem`.
- Source: Opus, with no source; the design asked for one function per wording and named none.
- To overrule: rename them there; the slices after this one use them.

### 2026-12-26, issue #10: what the reader needs for the slices after this one (review round 1)
- Chosen: `whole` and `number` may have no upper limit, `number` may refuse its low end, `entries` reads a list with paths such as `colors[0]`, and a path shows a key cut to 60 characters with nothing unprintable in it.
- Source: Opus, with no source; the theme and settings formats (issues #12 and #17) have such limits and lists.
- To overrule: change `Fields` in `core/document.py`.

### 2026-12-26, issue #11: a video listed twice in one color (review round 1)
- Chosen: it counts once, at its first place.
- Source: Opus, with no source; 0.3.2 stuck on such a video when its color was pressed again.
- To overrule: change `offered_looks` in `core/looks.py`.

### 2026-12-26, issue #14: public field names, and line breaks in a header's name (review round 1)
- Chosen: `PART_FIELDS` in `core/parts.py`, and the same for each kind of document in `core/styles.py` (issue #15), so the settings reader does not repeat them. A device or zone name with a line break in it is refused.
- Source: Opus, with no source; state.json joins the two names with a line break.
- To overrule: change `Part` and `PART_FIELDS` in `core/parts.py`.

### 2026-12-26, issue #12: small forms of theme format 2
- Chosen: any backslash in a background's `file` is refused; `overlay` must be written, null for no readouts; the speed of a board or a part is 0 to 1 like the theme's; a background that is drawn drops `zoom` and `focus` in format 1 with a problem, even a wrong one.
- Source: Opus, with no source, for the first three; the design of issue #12 for the last.
- To overrule: change `core/theme_format.py`.

### 2026-12-26, issue #12: a blank zoom, and dotted paths (review round 1)
- Chosen: format 1 gives a background zoom 1 only when zoom is missing or null; an empty text is refused, as in 0.3.2. A part of `file` that is empty, `.` or `..` is refused, so `./a.png`, which 0.3.2 took, is not.
- Source: criterion S3-AC-003 for the zoom; Opus, with no source, for the path.
- To overrule: change `core/theme_format.py`.

### 2026-12-26, issue #18: small forms of config and build profile
- Chosen: a number written as text (`"6742"`) is a problem and takes the default, where 0.3.2 converted it; an empty maker, board or screen is a problem; `rotate` takes multiples of 90 below nothing too (-90 is 270).
- Source: the design of issue #18 for the first and the last; Opus, with no source, for the second.
- To overrule: change `core/config.py` and `core/build_profile.py`.

### 2026-12-26, issue #13: what a bundle may hold beyond the design (review round 1)
- Chosen: theme.json at most 1 MiB, told by its declared size before it is unpacked, because a small packed one could take gigabytes to parse; a name that is not UTF-8, is over 240 characters, or could be a short name Windows gives another file (`theme~1.jso`) is unsafe; device names are told as Windows tells them (`CON .txt`, `COM¹`); two entries at one place in the zip are damage.
- Source: Opus, with no source; the largest theme of 0.3.2 is about 1.2 KB, as reference/themes.json has it.
- To overrule: change `core/bundle.py`.

### 2026-12-26, issue #13: Hypothesis's time limit for one example
- Chosen: none (`deadline=None` in `tests/conftest.py`). `test_themes_round_trip` failed once and passed in the next run while the PC was busy; its examples take up to 32 milliseconds on an idle PC, and the limit is 200. The cause was not reproduced.
- Source: Opus, with no source; the gate measures the suite's time, and no rule here gives one example a limit.
- To overrule: take `deadline=None` out.

### 2026-12-27, issue #17: weather that is off, and a place
- Chosen: weather that is off holds no place, so a place beside `off: true` in a file is left out, with a Problem for each of its keys.
- Source: slice 8's design (the forms of `weather`), which does not name this case in words.
- To overrule: change `_weather_keys` in `core/settings_format.py`.

### 2026-12-27, issue #17: a place's name over 60 characters (review round 1)
- Chosen: bringing over a 0.3.x file cuts the name to its first 60 characters, because 0.3.2's command line could save a longer one, and refusing it would cost the whole weather section.
- Source: Opus, with no source; 0.3.2's app cuts it to 60 too.
- To overrule: change `_fill_weather` in `core/settings_migration.py`.

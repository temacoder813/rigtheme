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

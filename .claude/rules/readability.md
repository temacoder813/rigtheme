---
paths:
  - "**/*.py"
---
# Readability rules

Generalised from the first project's rules (F-CODE-01 to F-CODE-04). The code is also how its owner reads and learns
the system, so it is written to be read. The linters enforce the mechanical part (`ruff.toml`, `eslint.config.mjs`);
the AI review on the bench checks the rest.

- Lines under 120 characters. There is no formatter: when several consecutive lines carry explanatory comments, align
  the comments in a column; otherwise leave two spaces before a trailing comment.
- A comment explains why, or explains an idiom the reader may not know. Never narrate what the code plainly does.
  When the code changes, change or delete the comment in the same edit.
- Names say what a thing is: `promised_date` not `pd`, `line` not `l`, `is_late` for a boolean. Constants are
  UPPER_CASE.
- One function does one thing: under about 40 lines, nesting at most 3 deep, at most 5 parameters, cognitive
  complexity under 15 (a block in the gate). When a function outgrows that, split it along the names you would use to
  explain it.
- Prefer the plain construct: a loop over a clever chain, if/else over a nested conditional expression, a record over a
  dictionary of dictionaries.
- Errors surface. No bare or blind catch; never return `None` or a default to hide a failure; when you re-raise, add
  what the caller needs to know.
- Before writing a helper, search for one that exists. Before adding a class, option, layer or file, name the task that
  needs it; otherwise it is over-engineering.
- Module order: a header comment or docstring, imports (standard library, third party, first party), constants, public
  functions, private helpers, `main`.

## Python

- Exception classes end in `Error`. Public functions and classes carry a one-line docstring (what it returns, what it
  needs) and type hints on arguments and return values; private helpers (leading underscore) need neither unless the
  body is not obvious. Ruff checks both (`D101` to `D103`, `ANN001`, `ANN201`).
- Several statements on one line belong nowhere; Ruff's `E70x` rules stay on.
- Prefer a dataclass over a dict of dicts, `pathlib` over string paths, timezone-aware datetimes
  (`datetime.now(tz=UTC)`; Ruff's `DTZ` rules check it).
- No `# noqa`, `# type: ignore`, `# pyright: ignore` or `# pragma: no cover`: the hook refuses them. If a check is wrong,
  stop and say why (in unattended mode: "Owner decisions" in `docs/decision-log.md`).

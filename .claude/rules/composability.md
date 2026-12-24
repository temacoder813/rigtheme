---
paths:
  - "**/*.py"
---
# Composability rules

Generalised from the first project's rules. Every module follows all of it from its first line. The mechanical parts
are lint and type rules; the AI review on the bench checks the rest.

## Types at the boundaries
- A fixed set of values (tiers, kinds, actions, flags, issue codes) is one closed type defined once in the domain
  module and imported by everything that matches on it. Every match on it is exhaustive. Where the values enter from a
  file, model output or the command line, check them against the type once, at the edge, and raise.
- Records that cross a module boundary are immutable and checked when built; derived values are computed, not stored.
- Parse, don't validate: external input becomes a typed record exactly once, at the edge. Inside, functions take the
  record and never re-check it. Output another program reads has a declared type, an id and a `schema_version`, and a
  test.
- No SDK object crosses a port in either direction: a library's types stop in the adapter that owns them, which
  translates both ways.

## Functions and values
- Logic modules take data and return data. Files, the environment, the clock and the network are touched only in
  `main()`, handlers and adapters, which pass the values down (`as_of`, settings, rows).
- A function asks for the narrowest input it needs (an item, not the whole world) and returns a new record or
  collection. Never mutate an object another module returned or passed in; derive a variant with a copy.
- Values are built complete: compute every field, then construct.
- Optional and boolean parameters are named, never positional; a function with more than three parameters takes the
  rest by name.

## Classes and wiring
- A class receives its collaborators through its constructor; only the composition root and the entry points pick real
  implementations. A constructor never reads a file or the environment; a `from_file()` factory does.
- A port is a small interface owned by the code that calls it; adapters implement it; cross-cutting behaviour (retry,
  logging, guarding) is a decorator around the port, composed at the root.
- No module-level mutable state and no singletons. `print` only inside `main()`.

## Errors
- Across a module boundary, raise a named error from the package's own hierarchy, with the identifiers a person needs in
  the message. Catch only named errors; a built-in is caught only around the one call that raises it.
- Raise for a contract violation the run cannot continue past (missing config, unreadable input, a caller's bug).
  Record a typed issue (code, message, where) for a data problem the run reports and continues past. Never use an
  exception for control flow.
- `InvariantError` is raised only for a record our own code built wrongly; data from an edge is refused by the edge's
  named error.

## Tests as the proof
- Every port has a fake that implements the whole contract. One contract suite per port runs every adapter against the
  same expectations, the fake now and each real adapter when it arrives. Tests never patch private names.
- Logic modules take data and return data, so they are tested by their output: examples from the spec, the reference
  answers and the corpus, and properties for laws.
- Test-first is not optional, and neither is restraint: `.claude/rules/tdd.md`.

## Python
- A closed set is a `Literal` alias defined once in the domain module; every `match` on it ends in
  `case _ as unreachable: assert_never(unreachable)` (basedpyright's `reportMatchNotExhaustive` is an error). Records
  that cross a module boundary are dataclasses: `frozen=True`, `slots=True`, and `kw_only=True` once they have more than
  three fields; invariants in `__post_init__`. A `TypedDict` only for JSON-shaped data we write. A plain `dict` is a
  real mapping and always parameterised: `dict[str, Item]` (`reportMissingTypeArgument` is an error).
- Incoming data at an edge is parsed by a schema library only when the stack names one and the owner approved the
  package (`.claude/hooks/approved_requirements.txt`); otherwise by a frozen dataclass with a `from_*` classmethod.
- A port is a `typing.Protocol`. Boolean and optional parameters are keyword-only (`*` in the signature). Names starting
  with `_` stay inside their module. The one allowed global is `log = logging.getLogger(__name__)`.
- A clock read is `datetime.now(tz=UTC)`, never naive.
- The dependency direction is checked by import-linter (`.importlinter`); `.claude/rules/architecture.md` says which
  way it points.

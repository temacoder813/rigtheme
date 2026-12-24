---
paths:
  - "src/rigtheme/**"
  - "scripts/**"
---
# Architecture rules: where things live and which way dependencies point

The principles below hold for any project built in this factory. The tables carry placeholders in angle brackets: the
project's own architecture fills them in, in its first slices, from its `vision.md`, `roadmap.md` and `stack.md`. The
dependency direction is checked by a tool where the stack has one (import-linter for Python, `.importlinter`); the AI
review on the bench checks the rest. This file is the project's to write and a guardrail to change: the owner edits it.

## Layout

Source: `src/rigtheme`.

| Path | What lives there |
|---|---|
| `<domain module>` | The leaf: closed value types, immutable records, value objects, the named error hierarchy. No first-party import |
| `<ports module>` | Small interfaces owned by the code that calls them. They return domain records, never dicts, JSON or SDK objects |
| `<stages or services>` | Logic that takes records and returns records; each knows the domain and the ports, nothing else |
| `<adapters>` | One adapter per port and system, over its own SDK, translating both ways; a fake for each port |
| `<composition root>` | Runs the stages in order; the one place that picks real adapters |
| `scripts/`, `<entry points>` | Entry points: `main()`, handlers, command-line tools |

## Dependency direction: a DAG, never a cycle
- The domain is the leaf. Ports depend on the domain. Stages depend on the domain and the ports. Adapters depend on a
  port, the domain and their own SDK. The composition root depends on all of them. Entry points sit above the root.
- A stage never imports another stage and never an adapter; only the composition root composes stages; only the root
  and the entry points choose adapters.
- A function-level import is for an optional SDK only, and says why in a comment.
- Python: write these as layers in `.importlinter`, with each placeholder replaced by the real module name. TypeScript:
  keep to the same directions; the profile has no import-boundary tool yet.

## Patterns to use

| Area | Use | Not |
|---|---|---|
| Quantities, prices, dates | Value objects with their unit and conversion inside | Bare numbers and strings whose meaning lives in a variable name |
| Variation between customers or suppliers | An immutable profile built from the system of record and passed in | A table of special cases keyed by name, or `if supplier == ...` |
| Rules | A condition is an object that can hold and describe itself; the decision returns its trace; the policy stays in data | Predicates that cannot explain themselves |
| A pipeline | Named stages with typed inputs and outputs, composed in one place | Stages calling each other; reporting inside the stage |
| External data | One anti-corruption layer per edge, translating to domain records | SDK or JSON shapes inside logic |
| Retry, logging, guarding | A decorator around the port, composed at the root | Branches inside the code that uses the port |
| Problems found in data | A typed issue (code, message, where) shared by every stage | Lists of strings and ad-hoc dictionaries |
| Configuration | Settings validated at load, built in the entry point and passed down | Module-level constants read at import time |
| Anything that can run twice on the same input | Idempotent: ids built only from the input | Ids from random values or the clock; side effects that repeat |

## Data at the edges
Every edge receives data we did not create: model output, tool arguments a model chose, events, files. Parse it into a
typed record exactly once, at the edge, in strict mode (no coercion of `"100"` into `100`, no unknown fields), and turn a
failure into the project's named error carrying the edge's identifiers. Inside, build records from data already
checked and never validate again. Domain values are never the edge's schema objects.

## Policy stays outside the agent
Decisions an agent must not change (autonomy levels, trust thresholds, the policy file) are data the gate and the
agent's runtime read, pinned as guardrails (`--guardrail` paths in `.automated-kit.json`), and enforced again at the
platform's gateway where there is one. A test keeps the data file and the platform's policy in agreement.

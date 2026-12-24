# S2: The factory kit guards the repository, and the layers are enforced

Epic: RigTheme 1.0.0, E0: baseline and adoption

## Capability

The factory kit guards the repository, and the layers are enforced

## Acceptance criteria

### S2-AC-001

The automated kit is installed with the Python profile and its hooks hold.

- Reference: prove prints `the hooks hold`; check --repo . prints no missing, changed or outdated line and no unfilled line.
- Cites: brief brief.md, ## 6. How it runs in the factory; philosophy factory.md, F-HOOK-02

### S2-AC-002

The gate passes on main.

- Reference: python scripts/quality_report.py exits 0.
- Cites: philosophy factory.md, F-GATE-01

### S2-AC-003

The layers exist as packages, and an import that reaches upward or sideways fails the gate.

- Reference: Provisional: in a scratch clone, `import rigtheme.ports` in core, `import rigtheme.adapters` in services and `import rigtheme.devtools` in apps each make lint-imports exit 1 and name the layers contract; without them it exits 0.
- Cites: brief brief.md, ### 5.2 Layers; philosophy factory.md, F-CODE-04

### S2-AC-004

reference/ is a guarded path: the hook refuses a coder's edit to it.

- Reference: Provisional: .claude/hooks/guardrails.json lists reference/ under project.
- Cites: philosophy factory.md, F-GUARD-02

## Decisions

### D-02: Which kit profiles are installed now?

- Chosen: Python only; the TypeScript profile is added by the first slice of epic E6.
- Not taken: Both now (tsc and Vitest fail on a folder with no TypeScript in it, so the gate would be red for five epics or need a file that does nothing.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.1 Stack

### D-03: How is the layer rule arranged?

- Chosen: import-linter layers, top to bottom: apps and devtools side by side, adapters and services side by side, ports, core. Side by side means neither imports the other.
- Not taken: The kit's default of adapters above services (A service could then not be told apart from its adapter, and the brief has services depend on ports only.)
- Decided by: Opus, with no source; reported in the pull request
- Cites: brief brief.md, ### 5.2 Layers; philosophy factory.md, F-CODE-04

### D-04: Does the gate check for private details, as the brief planned?

- Chosen: No. Only keys and passwords are kept out, by the secret scan the kit's bench runs on every pull request.
- Not taken: A check for places, addresses and names (The owner does not mind small details being public.)
- Decided by: the owner
- Cites: answer Q-10

## Owner's answers cited

- Q-10: May small private details stay in the public repository? Answer: its fine to have some info leak, im not the cia

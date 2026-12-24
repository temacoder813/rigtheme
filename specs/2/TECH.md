# S1: code shape

- Points: 3
- Runner: claude-subagent
- Coder: Sonnet 5.5, high
- Designed by: Opus 5.6, low (intake)
- Schedule: parallel
- Needs: None. Start now.

## Owned paths

- vision.md
- roadmap.md
- stack.md
- decisions.md
- README.md
- .gitignore
- pyproject.toml
- deploy/
- docs/
- phase2/
- research/
- rigtheme/
- tests/
- themes/
- tools/

## Design (binding)

### Interfaces

- `vision.md, roadmap.md, stack.md, decisions.md, README.md` (new in this slice): the five texts under Approach, UTF-8, LF line ends, one LF at the end.
- `baseline-0.3.2` (existing code): the branch that holds the cleaned 0.3.2 code, at eb7f41a6cbb0e6bf84735162b120e36c3645bf66 on 2026-12-23. Read only.

### Approach

Branch from main (3280b2f5ff476f0b2d1a54e4b0085f34e79e6129). The slice only deletes and writes text; no program code is written. The lead makes the edits to .gitignore and pyproject.toml, which are guardrail paths.

1. Save the output of `git ls-remote origin` and `gh release list` for this repository to a scratch file.
2. In one commit, `git rm` every tracked file outside specs/ except README.md. Do not touch the branch baseline-0.3.2, a tag or a release, and do not rewrite history.
3. In a second commit, write the five files from the blocks below. The text between the fences is exact: copy it with a script from this TECH.md, not by hand, and compare each hash with `git show HEAD:<file> | sha256sum`, which is not affected by Windows line ends.
4. After the merge, run step 1 again and compare.

Commits use the author address of commit 3280b2f (the account's GitHub noreply address), set in the clone with git config, never the machine's global address.

vision.md, SHA-256 9ef9a89111883fdfb338cca24a6ec83943ffd490ede865f1041993d2c674fc49:

`````text
# RigTheme: vision

One Windows program that drives a gaming PC's screen and lights from one theme. It ships inside PCs the owner builds,
and from 1.0.0 anyone can download it. Version 1.0.0 is a rebuild of 0.3.2 that does everything 0.3.2 does and is
easy to extend and maintain.

## Who it is for

- The owner of a PC with RigTheme on it: picks a theme, sets the lights, adds parts, updates when they choose.
- The builder: sets a new PC up once and puts releases on GitHub.

## What 1.0.0 means

1. Every 0.3.2 behavior is there, proven against answers recorded from 0.3.2, except what this file leaves out.
2. The theme format, build profile, screen driver interface, light interface, local API and update file are documented
   and carry a version.
3. A PC on 0.3.2 can update to 1.0.0 and keeps its settings, parts and own themes.
4. Each screen family and each kind of light has been seen working on a real PC, or is listed as not proven.
5. A new screen, light effect, part kind, readout, known issue or theme is one small addition, and nothing else changes.

## Rules that are never broken

The words in quotes are the owner's.

1. One flow for every PC: "adding a screen simply lets you upload a video, thats the only difference".
2. Every feature works "with a screen or without".
3. The shipped program is plain code: no AI works anything out on the PC.
4. Outside connections are only api.weather.gov, this repository's GitHub Releases, and the maker's PawnIO release page.
5. Nothing is added that the owner did not ask for: "please do not add things i do not ask for".
6. The app is "modern, high resolution, and with no clutter or unecessary text", with help behind a tooltip. Every
   control has a word label and a tooltip.
7. PCs ship set up for the parts they have, and the user can add or change parts later.
8. The parts list shows only parts that can be controlled by themselves.
9. Named colors are the owner's own values, "the deepest unless i askd for alight color". Effects never mix colors or
   add white.
10. The supported screens are Jungle Leopard, Cougar and Thermalright, and perhaps other makers later.
11. No maker's program is ever needed, and only documented commands are sent to a chip.
12. PawnIO comes with RigTheme: downloaded from its maker and checked, never copied into this repository.
13. No Temperature or Music effects in 1.0.0.
14. American spelling and short plain labels.
15. No release is put on GitHub without the owner's yes.
16. Updates: "users check for updates and if a new one exists, have the option of updating". Nothing downloads or
    installs an update without that choice, and nothing is pushed, scheduled or forced.
17. The theme library is part of every version, not a separate service.
18. 1.0.0 has an installer a visitor can download: "an installer should be part of v1 yes. until then just dont show the
    install link".
19. RigTheme works "when first installed, regardless of what else may be installed on the host machine". It raises
    software problems it knows of as a popup, and on first install it walks the user through every light and screen.
20. "lets just keep ddr5 rgb lights off the menu": RigTheme never controls DDR5 memory lights, and on a PC with DDR5
    or unknown memory it never searches the memory's bus.
21. This repository is public. It never holds a key, a password or a theme video.

## Not in 1.0.0

- Studio, the builder's theme editor.
- Working out a whole PC's parts from one film. That is version 2.
`````

roadmap.md, SHA-256 57d1f76395ed43c48a4f8e32a064e317cf9eeb8fbd9c1abb97bb0d5664b2a725:

`````text
# RigTheme: roadmap

Ten epics take RigTheme from 0.3.2 to 1.0.0, one at a time. Each goes through intake on its own, and each leaves `main`
working. While they run, 0.3.x fixes go on in the lighting session, and its releases are the ones PCs update to.

| Epic | What it delivers | State |
|---|---|---|
| E0 Baseline and adoption | These files, the factory kit, the layer rule, and the first answers recorded from 0.3.2 | in work |
| E1 Core | Themes with a new format version, colors and looks, rotation, parts, settings and their migrations | next |
| E2 Lights | The effects, per-part styles, the lighting server, the light safety list and the DDR5 rule | planned |
| E3 Pictures | Backgrounds, readouts, the screen's picture, and the screen pictures recorded from 0.3.2 | planned |
| E4 Screens | The three screen families behind one interface | planned |
| E5 Agent | One program that owns the devices and the settings, its local API, sensors, weather, the known-issues check | planned |
| E6 App | The owner's app, the first-run walk-through, the Notices list | planned |
| E7 Builder tools | The bench command line, build profiles, light tests, the film reader | planned |
| E8 Install and update | The downloadable installer, uninstall, the update from 0.3.2 | planned |
| E9 Graduation | Comparison with 0.3.2, documents, license, version 1.0.0 | planned |

E1 comes after E0. E2, E3 and E4 come after E1, in any order. E5, E6 with E7, E8 and E9 follow in that order.

## How 0.3.x changes reach the rebuild

The branch `baseline-0.3.2` holds a cleaned copy of what the lighting session runs. A new copy is added to it at the start
of each epic. The difference from the copy before is the list of changes, and each one becomes a criterion, a slice, or
a question to the owner.

## Settled later, with what is assumed until then

| Question | Assumed | Settled at |
|---|---|---|
| Who signs a release | The factory builds it unsigned; one command on the builder's PC signs it after the owner's yes | E8 |
| License of this repository | None yet: published to be read, not reused | E8, before the installer is offered |
| Windows 10 | Windows 11 only | E8 |
| Certificate that stops Windows' download warning | Not bought; the download page explains the warning | E8 |
| Weather outside the United States | United States only | E5 |
| Jungle Leopard on a real screen | Listed as not proven | E4 |
| Where the master theme videos are kept | A private folder, never this repository | E3 |
`````

stack.md, SHA-256 cfeec28b88e0300ae89e5dab00d6e54e2dfe0a24c3f5d03aa515cf2041b2d110:

`````text
# RigTheme: stack

## Languages and tools

- Program language: Python 3.12, package `rigtheme` in `src/rigtheme`, tests in `tests`. Cites: decisions.md, ## SD-01: Program language
- App page language: TypeScript in `web/src`, tests in `web/tests`, built to static files; it starts in epic E6 and the
  kit's TypeScript profile is added then. Cites: decisions.md, ## SD-02: App page
- App window: the page shown in Windows' WebView2 through pywebview. Cites: decisions.md, ## SD-03: App window
- Lights: the OpenRGB server as a separate program, behind an interface. Cites: decisions.md, ## SD-04: Lights
- Video: ffmpeg as a separate program, behind an interface. Cites: decisions.md, ## SD-05: Video
- Windows build and installer: PyInstaller, PowerShell for the install routine, Inno Setup for the file a visitor
  downloads. Cites: decisions.md, ## SD-06: Build and installer
- Environment: a project-local virtual environment. Cites: philosophy factory.md, F-ENV-01
- Dependencies: hashed lock files. Cites: philosophy factory.md, F-DEPS-03
- Lint: Ruff at the kit's pin, with its complexity limits. Cites: philosophy factory.md, F-CODE-01
- Types: basedpyright in standard mode at the kit's pin. Cites: philosophy factory.md, F-CODE-02
- Errors: one hierarchy of named errors, no silent fallback. Cites: philosophy factory.md, F-CODE-03
- Layers: `core`, `ports`, `adapters`, `services`, `apps` and `devtools`, held by import-linter. Cites: philosophy factory.md, F-CODE-04
- Tests: pytest and Hypothesis, with answers recorded from 0.3.2 in `reference/`. Cites: philosophy factory.md, F-TEST-03

## Guarded files

- `reference/` is the oracle: a coder never edits it. Cites: philosophy factory.md, F-GUARD-02

## Where it runs

- Deploy target: none until the agent runs (epic E5). From then a build of `main` is started on the build PC in a folder
  of its own, beside the installed 0.3.x and never over it. Cites: philosophy factory.md, F-DEPLOY-01
- Health check: until then, the gate on `main` exits 0. From E5, the agent's status answers. Cites: philosophy factory.md, F-DEPLOY-01
- Releases: a GitHub Release is staged and waits for the owner's yes. Cites: decisions.md, ## SD-07: Releases
`````

decisions.md, SHA-256 1e36405fee619a4fa4ee615535b5c96b995e5e2925c9b9354fd6bf8c166cbc39:

`````text
# RigTheme: decisions

Proposed at the intake of 2026-12-23 and accepted by the owner with the first epic.

## SD-01: Program language

- Chosen: Python 3.12. What 0.3.2 knows about screens and lights is in Python, with its tests, and the factory has a
  Python profile.
- Not taken: C# or Rust. The factory has no profile for them, and the proven screen and light code would be thrown away.

## SD-02: App page

- Chosen: TypeScript with no page framework.
- Not taken: plain JavaScript, because nothing checks it and 0.3.2's largest page file is the hardest to change. React,
  because one offline page does not need it.

## SD-03: App window

- Chosen: WebView2 through pywebview, as in 0.3.2.
- Not taken: a native window toolkit, because the page and what was learned from it would be redone.

## SD-04: Lights

- Chosen: OpenRGB as a separate program, pinned by version and hash from epic E2.
- Not taken: writing to each maker's light chip directly, because that is a driver per board.

## SD-05: Video

- Chosen: ffmpeg as a separate program.
- Not taken: a Python video library, because it would put the same decoder inside the program as a large dependency.

## SD-06: Build and installer

- Chosen: PyInstaller and one PowerShell install routine, as in 0.3.2, wrapped by Inno Setup for the download: free, one
  file, and it brings uninstall.
- Not taken: a Windows Installer (MSI) package, because it is harder to write and brings nothing the owner asked for. A
  setup program of our own, because uninstall and the admin prompt would have to be built and proven.

## SD-07: Releases

- Chosen: PCs keep finding updates on this repository's GitHub Releases, and a release goes up only after the owner's yes.
- Not taken: releasing after every merge, because a PC would be offered work the owner has not seen.

## SD-08: Where the old program is kept

- Chosen: on the branch `baseline-0.3.2`, read at a pinned commit. `main` starts clean.
- Not taken: a `legacy/` folder on `main`, because the kit's checks allow no exceptions for old code, and every one of
  them would fail on it.

## SD-09: The layers

- Chosen: `core` knows nothing else; `ports` know `core`; `adapters` and `services` know `ports` and `core` and not each
  other; `apps` put them together; `devtools` are for development and are never shipped.
- Not taken: 0.3.2's flat package, because its modules import each other in circles.
`````

README.md, SHA-256 e6ed6bfccaeec36ebcd37d6190f1cb8e4eb606c048f46f24b0be72b5a762b0a5:

`````text
# RigTheme

One Windows program for a gaming PC's case or cooler screen and its ARGB lights, driven by one theme.

RigTheme is being rebuilt for version 1.0.0. This branch holds the rebuild, which is not usable yet.

- What it will be: [vision.md](vision.md)
- The order of the work: [roadmap.md](roadmap.md)
- What it is built with, and why: [stack.md](stack.md) and [decisions.md](decisions.md)

**Have RigTheme on your PC?** Nothing changes for you. It still finds its updates on this repository's Releases page, and
installs one only when you choose to.

**Looking for the code of version 0.3?** It is on the branch
[baseline-0.3.2](https://github.com/temacoder813/rigtheme/tree/baseline-0.3.2), without the theme videos and the other
programs it uses.

No license has been chosen for this code yet. Until one is, it is published to be read, not reused.
`````

### Failures

- main moved past the commit above: look at what was added. If it is only the lighting session's work and is also on baseline-0.3.2, go on; otherwise stop.
- A hash does not match: the text was changed on the way. Copy it again; never change the hash.
- The comparison after the merge differs in a tag or a release that this slice did not make: report it under NOT PROVEN with both outputs. The lighting session may have made a release meanwhile, and that is allowed. A 0.3.x release made after this merge gets a tag on the new main, because its script names no target; that is accepted, because PCs read the release's files and not its tag.

### Tests

- `proof command` covers S1-AC-001, S1-AC-002: the tracked files and the five hashes.
- `remote comparison, pasted in the pull request` covers S1-AC-003: git ls-remote and gh release list before the first commit and after the merge.

### Critical paths

- vision.md

### Budgets

- coder tokens: 100,000 (Sonnet 5.5, high). Basis: Deletes files and copies five given texts; the floor is the start-up reading.
- proof wall time: 5 seconds. Basis: Six git calls.

### Design check

- C-01 A 0.3.x release made after the merge gets its tag on the new main.: in the design (failures)
- C-02 Which noreply address?: in the design (approach)

## When the design does not settle it

The line between design and your latitude is Q-36 in `decisions/2026-10-12-philosophy-questions.md`. Design is what others see (names, commands, formats, config, messages), anything new (a dependency, a module, a file outside the owned paths, a process, a trigger, state), approaches that differ in behaviour, cost or failure, error and retry policy, and changing a pattern the repository follows. Your latitude is private names and layout, test helpers, tidying with no change in behaviour, and what the rules and the gate settle. In doubt, it is design.

When you meet a design choice this design does not settle, or the design does not fit the code, stop. Return to the lead the question, the options you see and what depends on the answer. Do not pick one, and do not code around it.

## Out of scope

Every path not listed above. `specs/`. Guardrail files. Other slices.

## Proof

```
test "$(git ls-files -- ':!specs/' | LC_ALL=C sort | tr '\n' ' ')" = 'README.md decisions.md roadmap.md stack.md vision.md ' && for p in 9ef9a89111883fdfb338cca24a6ec83943ffd490ede865f1041993d2c674fc49:vision.md 57d1f76395ed43c48a4f8e32a064e317cf9eeb8fbd9c1abb97bb0d5664b2a725:roadmap.md cfeec28b88e0300ae89e5dab00d6e54e2dfe0a24c3f5d03aa515cf2041b2d110:stack.md 1e36405fee619a4fa4ee615535b5c96b995e5e2925c9b9354fd6bf8c166cbc39:decisions.md e6ed6bfccaeec36ebcd37d6190f1cb8e4eb606c048f46f24b0be72b5a762b0a5:README.md; do test "$(git show HEAD:${p#*:} | sha256sum | cut -c1-64)" = "${p%%:*}" || exit 1; done && echo ok
```

## Done

Commit, push, and open the pull request. The proof command passes.
The Opus lead runs the build and spawns the coder as a subagent with that model.

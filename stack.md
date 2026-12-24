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

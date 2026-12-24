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

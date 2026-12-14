# RigTheme

One program for cooler/case LCD screens (Jungle Leopard, Cougar) and ARGB lighting, with themes
that are built once and reused on every build. Read `docs/index.html` for the research, design,
what is proven and what is not.

```powershell
.\.venv\Scripts\python.exe -m rigtheme --help
.\.venv\Scripts\python.exe -m pytest tests -q
```

Two apps sit on top of the command line:

```powershell
.\.venv\Scripts\python.exe -m rigtheme studio
```

```powershell
.\.venv\Scripts\python.exe -m rigtheme home
```

- **Studio** (builder): edit themes with a live preview, set up this build's screens and lights, record the build and make the installer.
- **Home** (PC owner): pick a theme, set brightness, lights on or off. This is the only app in the customer payload.
  The owner can also make a theme of their own: the **+** button takes one video or picture and one light colour
  (any of this PC's look colours, the colour cycle, or any colour). The video is converted on the PC (first minute,
  1080p, no sound, phone HDR mapped to normal colour) and nothing leaves the PC. Themes made this way carry the tag
  `custom`, and only those can be removed from Home (they go to the `trash` folder in RigTheme's data folder).
  The layout button in the bar switches the screen's readouts on and off: time, weather, GPU dial, CPU dial. It is one
  choice for the PC (`readouts` in `state.json`), drawn on every theme in that theme's colours; the screen follows
  within a couple of seconds without restarting its video.

Both are local pages (`rigtheme/ui/`) served on 127.0.0.1 and shown in a WebView2 window. Add `--home <folder>` before the
command to work in a throwaway folder instead of `C:\ProgramData\RigTheme`.

- `rigtheme/` the program (drivers in `devices/`, renderer, lighting, agent, theme library, `ui/` the two apps)
- `themes/` the starter themes. The video themes' footage is not in this repository (see below)
- `phase2/` standalone build and customer-PC installer
- `deploy/hub/` systemd unit and deploy issue for the cluster hub
- `research/` theme source catalogue and palettes

**Status:** drivers are tested against simulated panels built from published protocol notes.
No real LCD or OpenRGB server has been driven yet. Run `rigtheme probe` on the first real build.

## USB bench kit (test on a real build)

`phase2\make_usb_kit.ps1` turns `dist\payload` into `dist\usb-kit`. Copy what is inside that folder to a USB stick.

- **Install RigTheme.cmd**: installs RigTheme and turns on OpenSSH Server for the builder's key (key only, callers on the local network only). Writes `RigTheme report - <PC name>.txt` to the stick with the PC's name, address and detected screens.
- **Remove remote access.cmd**: run before the PC is sold. Puts the PC back as it was; RigTheme stays.

The stick carries only the public key. A popup at every logon reminds that access is on until it is removed.

## Updates and hardware

- `rigtheme hardware` lists what a PC has: its screen and every light device the lighting server (OpenRGB) found.
- An update is a signed file (`*.rtupdate`). `phase2\build_update.ps1` makes one; the owner opens it in the app, or the
  app finds it by itself at the address built into the program (`rigtheme\_update_feed.py`). A PC installs only files
  signed with the builder's key; the key is not in this repository and never should be. `rigtheme/update.py` explains
  the format and every check.

## Not in this repository

- **Theme videos** (`themes/*/assets/*.mp4`). The footage comes from Pixabay; each theme's `license` line names its
  source. The themes with a generated background are complete as they are. Tests that play a video theme need the files.
- **OpenRGB** (`vendor/OpenRGB`), the lighting server the installer ships. Get it from openrgb.org.
- The builder's own settings and bench tools: `deploy/builds/*.state.json`, `phase2/usb`, `tools/listing`.

No licence has been chosen for this code yet. Until one is, it is published to be read, not reused.

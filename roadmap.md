# RigTheme: roadmap

Ten epics take RigTheme from 0.3.2 to 1.0.0, one at a time. Each goes through intake on its own, and each leaves `main`
working. While they run, 0.3.x fixes go on in the lighting session, and its releases are the ones PCs update to.

| Epic | What it delivers | State |
|---|---|---|
| E0 Baseline and adoption | These files, the factory kit, the layer rule, and the first answers recorded from 0.3.2 | done |
| E1 Core | Themes with a new format version, colors and looks, rotation, parts, settings and their migrations | in work |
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

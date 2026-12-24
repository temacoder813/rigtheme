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

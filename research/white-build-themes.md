# White-build theme sources: catalog

Researched 2026-12-10. Catalog only: nothing was downloaded. Licences were checked against the
source's own page where it could be reached; where that failed, the entry says so.

Use case assumed throughout: themes ship **preinstalled on PCs that are sold**. That is
commercial use, and the background file sits on the disk where the buyer can copy it, so
"no standalone or unaltered redistribution" clauses matter, not only "commercial use OK".

Legend: **Commercial OK** = yes / no / unconfirmed for shipping on a sold PC.
**Attr** = attribution required.

## Read this first: licence traps

1. **Stock-video sites forbid redistributing the raw file.** Pexels: you may not sell unaltered
   copies or redistribute on other stock or wallpaper platforms. Pixabay: you may not distribute
   content "standalone" when no creative effort has been applied. Coverr: you may not sell or give
   away library files on their own. A video file copied unchanged into a theme folder is the grey
   zone. **Mitigation:** never ship the source clip as-is. Crop to the panel resolution, colour-grade
   to the theme palette, composite the overlay frame or vignette, and ship it inside your own theme
   package format. Keep a provenance record (source URL, author, download date, licence text
   snapshot) per asset. This lowers the risk; it is not a guarantee. Procedural or CC0 backgrounds
   remove the risk.
2. **Shadertoy is CC BY-NC-SA 3.0 by default** (no commercial use) unless the shader's author states
   another licence. Third-party sources agree on this; Shadertoy's own terms page returned 403, so it
   was not read first-hand. Any "Shadertoy on Kraken" style theme inherits this.
3. **WLED is EUPL-1.2, not MIT** (the repo now says "Licensed under the EUPL v1.2"). Copyleft for
   the code. Its 800+ palettes in v16 are hand-picked from cpt-city, so they carry cpt-city
   per-gradient licences, not WLED's.
4. **cpt-city: no stated licence means no right to distribute**, and converted versions keep the
   original's licence. FastLED's example gradient palettes and WLED's palettes come from cpt-city,
   so copying them into your product does not launder the licence.
5. **Artemis RGB is PolyForm Noncommercial 1.0.0.** Not usable in a commercial product.
6. **SignalRGB** terms grant a personal, non-commercial licence to the platform and its content.
   Do not lift its stock effects. Code you write yourself (or MIT lightscripts) is yours.
7. **AIDA64 SensorPanels, Thermalright TRCC cloud themes, Lian Li L-Connect content, Wallpaper
   Engine Workshop items**: freely downloadable, not openly licensed. Treat as not shippable.
8. **Rainmeter skins are often CC BY-NC-SA 3.0.** NC = unusable on sold PCs.
9. **Videvo now redirects to Freepik**; free clips use the Videvo Attribution Licence (credit
   required), some clips are editorial-only, and the third-party note says raw-clip redistribution
   is prohibited on all tiers. Avoid for this purpose.
10. **turing-smart-screen-python** ships themes that use brand and IP names (NZXT_*, AMD, NVIDIA,
    Cyberpunk 2077, DragonBall5inch). The code is GPL-3.0 but the trademarks and character art are
    not licensed by it. Do not ship those.
11. **Mixkit**: two licences exist per clip, Free (commercial OK, no attribution) and Restricted
    (personal non-commercial only). Check the badge on every clip. Its redistribution terms could
    not be read (the licence text did not render for the fetcher): unconfirmed.

---

## 1. Looping videos and animated backgrounds (26 entries)

| # | Name | URL | Licence | Commercial OK | Attr | Fit notes |
|---|------|-----|---------|---------------|------|-----------|
| 1.1 | Pexels licence (site-wide) | https://www.pexels.com/license/ | Pexels Licence | yes, if modified (see trap 1) | no | Biggest free pool of 4K cloud, sky and macro clips. Crop to 480x480 or 1920x480 and regrade. No people in shipped themes (people may not "appear in a bad light" and no implied endorsement). |
| 1.2 | Time-Lapse Video of White Clouds (6770670) | https://www.pexels.com/video/time-lapse-video-of-white-clouds-6770670/ | Pexels Licence | yes, if modified | no | 4K, 1:09, soft fluffy clouds on blue. Desaturate the blue toward #CFE6FF for a "cloud/sky" theme. Long enough to cut a seamless 20 s crossfade loop. |
| 1.3 | Blue Sky With White Clouds, timelapse (1860175) | https://www.pexels.com/video/blue-sky-with-white-clouds-timelapse-mode-1860175/ | Pexels Licence | yes, if modified | no | 4K, 9 s. Short: good for 320x320 round panels where file size matters. Needs a crossfade loop. |
| 1.4 | Time-Lapse Video of White Clouds (4182657) | https://www.pexels.com/video/time-lapse-video-of-white-clouds-4182657/ | Pexels Licence | yes, if modified | no | Cumulus. Alternate cut for the sky theme so two builds do not look identical. |
| 1.5 | Time Lapse of Moving Clouds in Sky (13516810) | https://www.pexels.com/video/time-lapse-of-moving-clouds-in-sky-13516810/ | Pexels Licence | yes, if modified | no | Candidate for a wide 1920x480 strip crop (horizontal drift reads well on bar displays). |
| 1.6 | White Clouds on Sky, vertical (11995874) | https://www.pexels.com/video/white-clouds-on-sky-11995874/ | Pexels Licence | yes, if modified | no | 1080x1920 portrait, 0:42. Use for portrait-mounted 480x1920 or rotated 1920x462 panels. |
| 1.7 | Pexels "Frost" collection (photos) | https://www.pexels.com/collections/frost-mcpqsra/ | Pexels Licence | yes, if modified | no | Stills only. Use with a slow pan/zoom (Ken Burns) plus your own sparkle particles for an ice theme. Frost macro is naturally white/cyan: perfect against white hardware. |
| 1.8 | Pixabay content licence | https://pixabay.com/service/license-summary/ | Pixabay Content Licence | yes, if creatively modified | no | Same standalone-distribution caveat. Full binding terms at pixabay.com/service/terms/. |
| 1.9 | Pixabay "falling sakura" video search | https://pixabay.com/videos/search/falling%20sakura/ | Pixabay Content Licence | yes, if modified | no | 786+ clips. Pick ones on plain or dark backgrounds so petals read on a small screen. Core of the sakura theme. |
| 1.10 | Pixabay "spring loop" search (seamless sakura petal wave loop) | https://pixabay.com/videos/search/spring%20loop/ | Pixabay Content Licence | yes, if modified | no | Listing describes a seamless-loop VFX of sakura petals flowing like waves. Seamless loops save you crossfade work. Verify the specific clip page before use. |
| 1.11 | Pixabay "white particles" search | https://pixabay.com/videos/search/white%20particles/ | Pixabay Content Licence | yes, if modified | no | Mostly white particles on black: the "dark screen that pops in a white case" look. Includes a bokeh-on-white clip for a light variant. |
| 1.12 | Pixabay "looping particles" search | https://pixabay.com/videos/search/looping%20particles/ | Pixabay Content Licence | yes, if modified | no | Seamless particle loops (e.g. a 30 s clip by olenchic). Tint toward cyan, pink or gold per theme. |
| 1.13 | Pixabay "white abstract background" search | https://pixabay.com/videos/search/white%20abstract%20background/ | Pixabay Content Licence | yes, if modified | no | 20k+ results; white silk, paper, liquid. Basis for "clean minimal" light screens. Check contrast: dark overlay text needed. |
| 1.14 | Pixabay "petals falling" search | https://pixabay.com/videos/search/petals%20falling/ | Pixabay Content Licence | yes, if modified | no | Backup pool for white-and-pink. |
| 1.15 | Mixkit loop category | https://mixkit.co/free-stock-video/loop/ | Mixkit Stock Video Free Licence / Restricted Licence (per clip) | Free clips: yes; Restricted: no; redistribution terms unconfirmed | no | 161 loops. Check each clip's licence badge. |
| 1.16 | Mixkit "Abstract Background in Grayscale" | https://mixkit.co/free-stock-video/abstract-background-in-grayscale-101010/ | Mixkit (check badge) | unconfirmed | no | Monochrome theme base: grey moves neutral against white parts. |
| 1.17 | Mixkit visualizers category | https://mixkit.co/free-stock-video/visualizers/ | Mixkit (per clip) | unconfirmed | no | Includes "Pastel Lights Over Acrylic" (pink to purple, pearlescent) and "Purple Blue Gradient": soft-aurora fits. |
| 1.18 | Coverr licence | https://coverr.co/license | Coverr Licence | yes, if not shipped as a standalone file | no (site downloads) | Allows recolour, crop, remix, and use in apps. Brands visible in footage are not licensed. No bulk downloading. |
| 1.19 | Videvo | https://www.videvo.net/ (now redirects into Freepik) | Videvo Attribution Licence / Royalty-Free / CC BY 3.0 / Editorial, per clip | avoid (attribution + editorial-only clips + raw redistribution banned) | yes on free clips | Listed for completeness. Not recommended. |
| 1.20 | Wikimedia Commons video search | https://commons.wikimedia.org/w/index.php?search=clouds+timelapse&title=Special:MediaSearch&type=video | per file (CC0, PD, CC BY, CC BY-SA) | per file: CC0/PD yes; CC BY yes with credit; CC BY-SA yes with credit and share-alike on the clip | per file | Commons does not accept NC licences, so everything there is commercially usable, but most need attribution. Filter for CC0/PD for zero-friction use. |
| 1.21 | OpenGameArt "Fog Animation" | https://opengameart.org/content/fog-animation | CC0 | yes | no | Tileable animated fog/clouds, 640x480, made in G'MIC. Ideal for soft-mist overlay on 480x480 and 800x480. Truly free to ship. |
| 1.22 | OpenGameArt "Smoke Aura" | https://opengameart.org/content/smoke-aura | CC0 | yes | no | Seamless swirling smoke loop. Tint white or cyan for a "frost breath" ring on round panels. |
| 1.23 | OpenGameArt "Particle Pack (80+ sprites)" by Kenney | https://opengameart.org/content/particle-pack-80-sprites | CC0 | yes | no | Sprites, not video: feed your own particle engine (snow, sparkle, petals) at runtime. Best long-term route: no file redistribution issue at all. |
| 1.24 | itch.io "Seamless Sky Backgrounds" (Screaming Brain Studios) | https://screamingbrainstudios.itch.io/seamless-sky-backgrounds | CC0 | yes | no | 192 seamless static skies (gradient, puffy, wispy). Scroll them horizontally in-engine for a CC0 cloud theme. |
| 1.25 | The Library of Shaders | https://the-library-of-shaders.github.io | CC0-1.0 | yes | no | Shadertoy-style GLSL effects released CC0. Render live or bake to video in-house. Contrast with Shadertoy itself (NC). |
| 1.26 | Shadertoy | https://www.shadertoy.com/ | default CC BY-NC-SA 3.0 unless author states otherwise (secondary sources; terms page 403) | **no** by default | yes | Very popular for "aurora" and "liquid" screens. Only use a shader whose header states MIT/CC0/public domain. |

Recommendation: for the hero themes, render backgrounds procedurally in your own engine (gradient
fields, noise clouds, particle snow, petals from CC0 sprites). You own the output, file size is
tiny, and the same renderer can match any panel resolution exactly. Use stock video for nature
themes (sky, sakura) after modification.

## 2. Sensor-panel / LCD theme collections and tools (24 entries)

| # | Name | URL | Licence | Commercial OK | Attr | Fit notes |
|---|------|-----|---------|---------------|------|-----------|
| 2.1 | turing-smart-screen-python (mathoudebine) | https://github.com/mathoudebine/turing-smart-screen-python | GPL-3.0 | yes, with GPL obligations if you ship its code or themes | licence notice | Reference implementation for Turing/TURZX 2.1" to 12.3", XuanFang, UsbPCMonitor, Kipye, WeAct. Its theme.yaml layout model (static images + text/bar/radial/graph widgets at x,y) is a good pattern for your overlay format. |
| 2.2 | turing-smart-screen theme list | https://github.com/mathoudebine/turing-smart-screen-python/blob/main/res/themes/themes.md | GPL-3.0 (repo); per-theme authorship not listed | generic ones yes (GPL); brand/IP ones **no** | licence notice | ~60 themes. White-build relevant: SimpleBlue/Gauge, ColoredFlat, Gradient, BigClock, LandscapeMagicBlue. Not shippable: NZXT_*, AMD, NVIDIA, Cyberpunk 2077, DragonBall5inch (trademarks/IP). No theme is white-first: a gap you can fill. |
| 2.3 | turing-smart-screen GitHub Discussions (community themes) | https://github.com/mathoudebine/turing-smart-screen-python/discussions | per author, mostly unstated | unconfirmed | n/a | Inspiration only unless the author states a licence. |
| 2.4 | AIDA64 SensorPanels (official gallery) | https://www.aida64.com/sensorpanels | free downloads, not openly licensed | **no** | n/a | Layout ideas only (SensorPanel Core 1024x600). AIDA64 itself is commercial software. |
| 2.5 | AIDA64 forum "Share your SensorPanels" | https://forums.aida64.com/topic/13296-share-your-sensorpanels/ | per creator; free does not mean open; some say "private use only", one asks for PM for commercial use | **no** unless written permission | n/a | Contains "WHITE MOD 1280x400", "Simple White", "Clean White RGB 1024x600" ideas. Study the visual language; build your own. |
| 2.6 | NZXT Web Integrations docs | https://developer.nzxt.com/docs/about/ | NZXT developer docs (SDK on npm: @nzxt/web-integrations) | your own integration: yes | n/a | Kraken Elite / Z / 2023 LCDs render an HTML/CSS/JS page with monitoring data each second. Your theme format could export to this as a target. |
| 2.7 | NZXT web-integrations-types | https://github.com/NZXTCorp/web-integrations-types | unconfirmed | unconfirmed | n/a | Type definitions for the SDK. Check LICENSE before depending on it. |
| 2.8 | shadertoy-on-kraken (RobbiePlata) | https://github.com/RobbiePlata/shadertoy-on-kraken | unconfirmed; content is Shadertoy (NC default) | **no** for the shaders | n/a | Shows the pattern "shader background + temp overlay" that you want, with the wrong content licence. |
| 2.9 | NZXT Elite Screen Customizer (NZXT-ESC, mrgogo7) | https://www.builtatlightspeed.com/theme/mrgogo7-nzxt-esc | unconfirmed | unconfirmed | n/a | Layout builder for Kraken Elite. Reference for editor UX. |
| 2.10 | OpenKraken (davidboulay) | https://github.com/davidboulay/openkraken | MIT per ecosyste.ms listing (repo not read) | unconfirmed (likely yes) | licence notice | Linux, Kraken 2024 Elite RGB LCD + lighting via reverse-engineered protocol. Driver reference. |
| 2.11 | Kraken Z Playground (ProtozeFOSS) | https://github.com/ProtozeFOSS/KrakenZPlayground | unconfirmed | unconfirmed | n/a | Beta LCD content builder for Kraken Z. |
| 2.12 | GKraken (leinardi) | https://github.com/leinardi/gkraken | GPL-3.0 | yes (GPL) | licence notice | Unmaintained; author says no further development. LCD support not confirmed. Low value. |
| 2.13 | liquidctl | https://github.com/liquidctl/liquidctl | GPL-3.0 | yes (GPL) | licence notice | Driver layer for Kraken Z3 and partial Elite support; LCD image support not confirmed from the README. No themes. |
| 2.14 | thermalright-trcc-linux (Lexonight1) | https://github.com/Lexonight1/thermalright-trcc-linux | GPL-3.0-or-later (code) | code yes; **cloud themes no** | licence notice | Unofficial TRCC port; reads .tr theme files, "5 starters + 120 masks per resolution", cloud themes fetched from vendor-side servers. Useful for the .tr format and Thermalright resolutions. The themes themselves are Thermalright's, not licensed. |
| 2.15 | Thermalright TRCC (official) | https://www.thermalright.com/support/download/ | proprietary | **no** | n/a | Vendor app; themes export/import. Not a content source. |
| 2.16 | Thermalright LCD Control (openSUSE build) | https://build.opensuse.org/project/show/home:rbenrejeb:thermalright-lcd-control | unconfirmed | unconfirmed | n/a | Bundled presets with per-resolution backgrounds/foregrounds. Check asset licences before reuse. |
| 2.17 | zefirs-flashy-cooler (brunostjohn) | https://github.com/brunostjohn/zefirs-flashy-cooler | AGPLv3 | code yes with AGPL terms; theme-store items unconfirmed | licence notice | Corsair Capellix LCD focus, NZXT on roadmap. AGPL is strong copyleft: do not link it into closed code. |
| 2.18 | Lian Li L-Connect 3 | https://lian-li.com/l-connect3/ | proprietary; community content terms unconfirmed | **no** | n/a | Vendor software for Lian Li LCD fans/coolers. Not a content source. |
| 2.19 | Rainmeter "monochrome" (nikolay-borzov) | https://github.com/nikolay-borzov/rainmeter-monochrome | CC BY-SA 4.0 (per listing) | yes, with credit and share-alike on the derived skin | yes | Minimal monochrome CPU/GPU/RAM/uptime meters. Good visual reference for a monochrome overlay; any derived artwork must stay CC BY-SA. |
| 2.20 | Rainmeter "Elementary 3.0" (FlyingHyrax) | https://www.deviantart.com/flyinghyrax/art/Elementary-3-0-426588102 | CC BY-NC-SA 3.0 | **no (NC)** | yes | Clean typographic clock. Inspiration only. |
| 2.21 | Rainmeter "CPU_meter" (Chocobo1) | https://github.com/Chocobo1/CPU_meter | CC BY-NC-SA 3.0 | **no (NC)** | yes | Minimal CPU/RAM. Inspiration only. |
| 2.22 | Rainmeter "Gadgets" (Dudebaker) | https://www.deviantart.com/dudebaker/art/Gadgets-Additions-4-5-1-734942129 | CC BY-NC-SA 3.0 | **no (NC)** | yes | Full system-monitor suite. Inspiration only. |
| 2.23 | Rainmeter "SysDash" (marcopixel) | https://github.com/marcopixel/SysDash | unconfirmed | unconfirmed | n/a | Clean dashboard style. Check LICENSE. |
| 2.24 | Wallpaper Engine Workshop | https://steamcommunity.com/app/431960/workshop/ | not openly licensed; items often contain third-party IP | **no** | n/a | Very popular source of anime/game loops. Not shippable. Many items are fan art of copyrighted characters. |

## 3. ARGB effect and palette sources (11 entries)

| # | Name | URL | Licence | Commercial OK | Attr | Fit notes |
|---|------|-----|---------|---------------|------|-----------|
| 3.1 | OpenRGB | https://gitlab.com/CalcProgrammer1/OpenRGB | GPL-2.0 | yes (GPL; driving it as a separate process via its SDK protocol avoids linking) | licence notice | Device control layer for most ARGB controllers. |
| 3.2 | OpenRGB Effects Plugin | https://gitlab.com/OpenRGBDevelopers/OpenRGBEffectsPlugin | GPL-2.0-or-later | yes (GPL) | licence notice | Large effect set (rainbow wave, breathing, spectrum, gradient wave, star/sparkle types). Re-implement the behaviour; effect ideas are not copyrightable, the code is GPL. |
| 3.3 | SignalRGB | https://signalrgb.com/terms | proprietary; platform and content licensed for personal, non-commercial use | **no** for its stock effects | n/a | Note only. Its HTML/canvas "lightscript" model is a good design reference. |
| 3.4 | lightscript-workshop (hyperb1iss) | https://github.com/hyperb1iss/lightscript-workshop | MIT | yes | licence notice | Community SignalRGB-style effects in MIT code. Port ideas freely. |
| 3.5 | Artemis RGB | https://github.com/Artemis-RGB/Artemis | PolyForm Noncommercial 1.0.0 | **no** | n/a | Excellent layer-based effect model; licence forbids commercial use. Do not copy code. |
| 3.6 | WLED | https://github.com/wled/WLED | EUPL-1.2 | yes, with EUPL copyleft on derived code | licence notice | 100+ effects; good catalogue of names and behaviours to re-implement (Breathe, Colorwaves, Pride, Twinkle, Aurora, Chase). |
| 3.7 | WLED palette list | https://kno.wled.ge/features/palettes/ | palettes from cpt-city, per-gradient | per gradient (unconfirmed per item) | per gradient | White-friendly names: Pastel, Cyane, Sherbet (white/pink/mint), Lite Light, Light Pink, Rivendell, Cloud, Sakura, Pink Candy, Magenta, Hult, Departure. Use as mood references; define your own hex stops. |
| 3.8 | FastLED | https://github.com/FastLED/FastLED | MIT | yes | licence notice | Built-in CloudColors, OceanColors, PartyColors, ForestColors, Lava, Heat, Rainbow palettes are FastLED's own (MIT). The DEFINE_GRADIENT_PALETTE examples credit cpt-city: see trap 4. |
| 3.9 | cpt-city archive | https://phillips.shef.ac.uk/pub/cpt-city/ | per gradient (PD, GPL, BSD-like, CC BY, "free to use", or none) | per gradient; none = no | per gradient | Read each folder's COPYING file. Only ship gradients marked PD, CC0, MIT, BSD, Apache or CC BY (with credit). |
| 3.10 | cpt-city copyright notes | https://phillips.shef.ac.uk/pub/cpt-city/notes/copyright | policy page | n/a | n/a | "Free use does not include further distribution." Key page to cite in your provenance log. |
| 3.11 | Own palettes (this project) | white-build-palettes.json (same folder) | original curation | yes | no | 24 palettes tuned for LEDs against white plastic. Colours are not copyrightable. |

LED practice notes for white builds:
- Pure #FFFFFF on cheap WS2812-class LEDs looks blue-white. Use a warm or neutral white such as
  #FFF1E0 or #F2F4FF, and calibrate per fan model.
- Pastels wash out to white on diffused fans. Push LED values more saturated than the screen
  pastel (e.g. screen #F8C8DC, LED #FF7FB0) so the hue survives the diffuser.
- White plastic reflects light: keep brightness around 60 to 75 percent to avoid glare, and keep
  breathing minimums above 15 percent so the case never goes "dead grey".

## 4. Overlay fonts, SIL Open Font Licence 1.1 (8 entries)

OFL allows commercial use, embedding and bundling with software. You may not sell the font file
on its own; keep the OFL text alongside the font files you ship.

| # | Font | URL | Licence | Commercial OK | Attr | Fit notes |
|---|------|-----|---------|---------------|------|-----------|
| 4.1 | Inter | https://fonts.google.com/specimen/Inter | SIL OFL 1.1 | yes | licence file shipped | Neutral, very legible at 12 to 16 px on 320x240. Tabular figures stop numbers jittering. Default body face. |
| 4.2 | Manrope | https://fonts.google.com/specimen/Manrope | SIL OFL 1.1 | yes | licence file | Soft geometric; clean-minimal and white-and-gold themes. |
| 4.3 | Space Grotesk | https://fonts.google.com/specimen/Space+Grotesk | SIL OFL 1.1 | yes | licence file | Techy but light; monochrome and white-and-cyan themes. |
| 4.4 | JetBrains Mono | https://fonts.google.com/specimen/JetBrains+Mono | SIL OFL 1.1 | yes | licence file | Monospace for fixed-width readouts (clock, MHz). Terminal-style dark theme. |
| 4.5 | Rajdhani | https://fonts.google.com/specimen/Rajdhani | SIL OFL 1.1 | yes | licence file | Condensed squared numerals: big temperature digits on 1920x480 bars. |
| 4.6 | Orbitron | https://fonts.google.com/specimen/Orbitron | SIL OFL 1.1 | yes | licence file | Sci-fi display face for headline numbers only (poor for small labels). Frost and dark-pop themes. |
| 4.7 | Quicksand | https://fonts.google.com/specimen/Quicksand | SIL OFL 1.1 | yes | licence file | Rounded, friendly: pastel, sakura, cloud themes. |
| 4.8 | M PLUS Rounded 1c | https://fonts.google.com/specimen/M+PLUS+Rounded+1c | SIL OFL 1.1 | yes | licence file | Rounded with Japanese glyphs: anime-adjacent pastel look without any IP. |

Entry counts: backgrounds 26, sensor panels/tools 24, ARGB 11, fonts 8. Total 69.

---

## Top 12 starter themes (implementable recipes)

Colours are hex. "Overlay" assumes your widget model (text, bar, ring gauge, sparkline). Fan
effect speed is 0 to 1. Palette names match white-build-palettes.json where marked.

### 1. Snowfield Minimal (light screen)
- Background: procedural, in-house. Off-white #F7F8FA field, very slow drifting grey-white noise
  (or OpenGameArt Fog Animation 1.21, CC0, tinted #E9EDF2), plus sparse snow from Kenney particles 1.23.
- Overlay: Inter; CPU and GPU temp as large numerals #1E2329, labels #8A93A0, thin 3 px ring gauges
  in #2B6CFF. Clock top-right.
- ARGB: palette "Porcelain": #FFF1E0, #F2F4FF, #DDE6F5. Effect: breathing, speed 0.15, min 40%.

### 2. Glacier Frost
- Background: Pexels Frost collection 1.7 still (macro ice), slow 30 s pan-zoom, graded to cyan-white;
  CC0 sparkle particles on top.
- Overlay: Space Grotesk; white #FFFFFF numerals with 1 px #0A2A3A shadow; bars #7FE3FF.
- ARGB: palette "Glacier": #E8FBFF, #9FEAFF, #3FC8F0, #1A7FD0. Effect: gradient, speed 0.25.

### 3. Sakura Drift
- Background: Pixabay sakura seamless loop (1.10), colour-graded to soft pink, cropped per panel.
- Overlay: Quicksand; numerals #5A2A3C on a translucent white card (#FFFFFF at 70%), ring gauge #FF7FB0.
- ARGB: palette "Sakura Petal": #FFE3EC, #FF9EC0, #FF6FA3, #FFF1E0. Effect: wave, speed 0.3.

### 4. Cloud Nine (sky)
- Background: Pexels 6770670 (1.2), blues desaturated to #CFE6FF, 20 s crossfade loop; for
  1920x480 use 13516810 (1.5) horizontal crop.
- Overlay: Manrope; white numerals with soft shadow; sparkline for CPU load in #FFFFFF at 80%.
- ARGB: palette "Cloud Nine": #F2F8FF, #BFDDFF, #8CC4FF, #FFFFFF. Effect: breathing, speed 0.2.

### 5. White and Gold Atelier
- Background: procedural. Ivory #FBF8F2 with slow diagonal light sweep and gold dust particles
  (#D4AF37 at 40%).
- Overlay: Manrope; numerals #2A2418, gauges and dividers in gold #C9A24B, hairline 1 px rules.
- ARGB: palette "Champagne": #FFF4DC, #F6D38A, #D4AF37, #FFF1E0. Effect: static warm white on fans,
  gold gradient on strips; speed 0.1.

### 6. Midnight Pop (dark screen in a white case)
- Background: Pixabay white-particles-on-black loop (1.11 / 1.12) or procedural starfield, pure
  #05070A background for maximum contrast against white plastic.
- Overlay: Rajdhani; huge white temp digits, accent #00E5FF, warn #FF4D6D above 80 C.
- ARGB: palette "Midnight Pop": #00E5FF, #FFFFFF, #7A5CFF. Effect: static white fans, cyan chase on
  strips; speed 0.5.

### 7. Soft Aurora
- Background: procedural or a CC0 shader from The Library of Shaders (1.25) baked to video: slow
  aurora ribbons in mint, lilac, sky on #0B1020 (dark) or on #F4F6FB (light variant).
- Overlay: Space Grotesk; white numerals; ring gauges that sample the aurora gradient.
- ARGB: palette "Soft Aurora": #7CFFCB, #6FD3FF, #B69CFF, #FF9EE6. Effect: wave, speed 0.25.

### 8. Pastel Candy
- Background: procedural mesh gradient cycling #FFD6E8, #D6F0FF, #E8DDFF, #DFFFEF over 40 s.
- Overlay: Quicksand or M PLUS Rounded 1c; numerals #3B3355; pill-shaped bars in each pastel.
- ARGB: palette "Sherbet Stack": #FF8FC7, #7FD4FF, #B99CFF, #7FFFC4. Effect: gradient, speed 0.35.

### 9. Monochrome Studio
- Background: Mixkit "Abstract Background in Grayscale" (1.16, confirm Free badge) or procedural
  grey noise; for a strict light look, #EDEEF0 flat with a subtle grain.
- Overlay: JetBrains Mono; all neutrals (#111111 text, #9A9A9A labels, #D0D0D0 tracks).
- ARGB: palette "Mono Studio": #FFFFFF, #CFCFD4, #8E8E96. Effect: breathing, speed 0.1 (or LEDs
  static neutral white for a "no RGB" look).

### 10. White and Cyan Lab
- Background: procedural clean grid (#F5FAFC lines #DCEFF5) with a cyan scan line sweeping every 6 s.
- Overlay: Space Grotesk; data-dense: CPU/GPU temp, load, clock, sparkline graphs in #00B8D9.
- ARGB: palette "Lab Cyan": #E6FCFF, #5FE3FF, #00B8D9, #FFFFFF. Effect: chase on strips, static
  cyan-white fans; speed 0.4.

### 11. Ice Crystal Night (dark frost)
- Background: OpenGameArt Smoke Aura (1.22, CC0) tinted ice-blue over #050B14, with sparkle particles;
  round 480x480 panels get a circular vignette.
- Overlay: Orbitron numerals in #DFF6FF, labels Inter #6FA8C8; ring gauge #9FEAFF.
- ARGB: palette "Frost Night": #DFF6FF, #6FD3FF, #2E6BFF, #FFFFFF. Effect: sparkle, speed 0.3, on a
  dim blue base.

### 12. Blush and Pearl (white and pink)
- Background: procedural pearlescent gradient (#FFF6F8 to #F3E9FF) with slow sheen sweep; or Mixkit
  "Pastel Lights Over Acrylic" (1.17, confirm Free badge).
- Overlay: M PLUS Rounded 1c; numerals #4A2F3F; ring gauges #FF8DB5; heart-free, logo-free.
- ARGB: palette "Blush Pearl": #FFE4EC, #FFB3CB, #E6C9FF, #FFF1E0. Effect: breathing, speed 0.2.

Resolution handling for all twelve: author backgrounds at the largest target (1920x480 bars and
800x480 / 480x480 squares as separate crops), keep safe zones (round panels: inscribed circle;
bars: 40 px margin), and place overlay widgets by anchor (centre, top-left) instead of absolute
pixels so one theme scales to 320x240 through 1920x462.

"""The local web server behind both apps.

It listens on 127.0.0.1 only and serves one of two front ends:

  studio   the builder's tool: edit themes, set up a build, ship it
  home     the PC owner's app: pick a theme, set brightness

In home mode the editing, library and shipping routes do not exist, so the
customer app cannot reach them however it is poked. Previews are drawn by
the same renderer that drives the real LCD.

The owner can add a theme of their own in either mode: one video (or picture)
plus a light colour (`UiApp.make_theme`). It is made from a fixed recipe, so
the owner never edits a theme file, and only themes made this way (tag
"custom") can be removed from the owner's app.

An update arrives as a file the builder sent (update.py). The owner's app checks it, shows what it is, and
hands it to Windows to install; the app itself never looks anywhere for one.

The owner can also change any theme (`UiApp.save_edit`): its name, its video
or picture and how that sits on the screen, and the two readout colours. The
first change to a theme the PC came with keeps that theme's file as
theme.orig.json beside it, so the owner can always go back.

Two guards stop a web page in the owner's browser from driving this server:
every change needs a token that only our own page is given, and requests
must be addressed to 127.0.0.1 (which defeats DNS-rebinding tricks).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image

from .. import __version__, devices, layouts, looks, paths
from .. import hardware, location, places
from .. import update as updates
from ..lighting import (ALIKE, ALONG, BOARD, CHOICES, DEVICE_PACE, PART, WALK_MODES, board_plan, device_choice, own_part_style, film_seconds,
                        group_spec, lane_colors, like_effect, look_colors, part_style, parts_map, read_walk, render_effect,
                        with_choice, with_own_parts, zone_parts, zone_spec)
from ..render import Compositor, frost, make_background, render_overlay, screen_colors
from ..sensors import Sensors, demo_values
from . import film
from ..theme import ID_RE, Theme, ThemeError, bundle, list_themes, load_theme, sha256, validate

STATIC = Path(__file__).resolve().parent / "static"
REPO = Path(__file__).resolve().parent.parent.parent
REPO_THEMES = REPO / "themes"
# What a theme's own video or picture can be made from: anything ffmpeg reads as moving (an animated GIF too) is
# turned into a looping MP4 for the screen, anything else a picture becomes a JPEG.
MEDIA_EXT = {".mp4": "video", ".webm": "video", ".mov": "video", ".mkv": "video", ".gif": "video", ".avi": "video",
             ".m4v": "video", ".wmv": "video", ".mpg": "video", ".mpeg": "video", ".flv": "video",
             ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image", ".bmp": "image",
             ".tif": "image", ".tiff": "image"}
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}
HOME_FILES = {"app.css", "common.js", "home.js", "icon.svg"}
MAX_STREAMS = 8
# The theme tiles kept on disk (UiApp.still, sample=True). 2026-12-21 performance review: kept only in memory, all 57
# tiles were drawn again on every window open (3 s, and far longer while the gauge colors were unknown). A tile is
# 10-40 KB, so the cap keeps the folder to a few MB however often the window size or the themes change.
TILE_CAP = 600
CUSTOM = "custom"                        # the tag on a theme the owner made on this PC
ORIGINAL = "theme.orig.json"             # a theme the PC came with, as it was before the owner changed it
OWN_MEDIA = re.compile(r"assets/own-[0-9a-f]{8}\.(mp4|jpg)")   # a video or picture the owner put into a theme
REMOVED = ".removed"                     # marks a removed theme's folder that could not move yet (a file was open)
MAX_UPLOAD = 2 * 1024 * 1024 * 1024      # the owner's own video: phone clips run to hundreds of MB
MAX_CLIP_SECONDS = 60                    # a longer video is cut to its first minute, then loops
MAX_CLIP_SIDE = 1920                     # the longer side of the stored video (the widest screen is 1920 across)
# A phone's HDR video (HLG or PQ) looks grey and washed out if it is only converted; this maps it to normal video first.
HDR_FILTER = "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"
# What the owner reads when Windows refuses to let the app change a file. The commonest cause: a theme folder that
# was moved into place by an administrator instead of copied, so it kept the permissions of where it came from
# (the Trofeo, 2026-12-21: the owner could read skull-emblem-red but not change it). The whole reason goes to the log.
NO_WRITE_THEME = "can't save. Windows won't let RigTheme save changes"
NO_WRITE = "can't save. Windows won't let RigTheme change its files"


def note(text: str) -> None:
    """One line in rigtheme.log, the log in RigTheme's data folder, for what went wrong in the app: the page says it
    short, this says it whole. The file is opened for each line, so the agent's own writing to it goes on as before."""
    try:
        with open(paths.home() / "rigtheme.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} app: {' '.join(str(text).split())}\n")
    except OSError:
        pass


@contextmanager
def theme_files(what: str, folder: Path):
    """Windows refusing to let the app change a theme's files is said plainly to the owner and in full in the log:
    which theme, which file, and Windows' own words."""
    try:
        yield
    except PermissionError as e:
        note(f"{what} {folder.name}: {type(e).__name__}: {e}")
        raise ThemeError(NO_WRITE_THEME) from None


def _hex(c) -> str:
    return "#%02X%02X%02X" % tuple(c)


# ---- the lights this PC has, for the lights preview --------------------------------------------------------
# The preview draws one picture for every lit thing: each fan, each light strip, each strimer, and each part
# with lights of its own (a graphics card, memory). What is plugged into a light header cannot be asked of the
# hardware (hardware.py says why), so the fans, strips and cables come from the build's light map (build.json
# "lighting" "zones"), the one made on the bench. A PC with no map gets an example, and says so.
#
# A board that only runs its own effects has no header RigTheme drives, and nothing on it can be lit alone, so
# nothing can be found out there. Such a PC has a list instead (state.json "own_parts", rows with no header):
# the builder fills it in before the PC ships, the owner changes it in the app. The picture draws that list and
# never the example once it has a row.
#
# A map names runs of lights, not things: a hub that repeats one signal on every fan is one run. So the map may
# carry "picture", a list that says what the eye sees, each entry a window onto one header's lights:
#   {"kind": "fan" | "cooler" | "gpu_strimer" | "board_strimer" | "strip", "zone": the header's name, "start": 0, "leds": 8, "lanes": 1,
#    "count": 4 (this many of them show these same lights), "name": "Rear fan", "reverse": false}
# Without "picture" every part of the map is drawn once: a fan run of several lanes as that many fans, a strip
# of several lanes as a strimer, any other strip as a light strip.
#
# What a part is, in the owner's words, and the picture it gets. The owner on 2026-12-15: "id like to have a
# cooler as a standalone part. so should strimer be a standalone part from case strip or rgb strip. strimers can
# be GPU and Motherboard". "cable" is a strimer nobody said the sort of: side-by-side light guides in a map with
# no "picture", or an older map's picture row.
PART_WORDS = {"fan": "Fan", "cooler": "Cooler", "gpu_strimer": "GPU strimer", "board_strimer": "Motherboard strimer",
              "cable": "Strimer", "strip": "Light strip"}
PART_DRAWN = {"fan": "fan", "cooler": "ring", "gpu_strimer": "cable", "board_strimer": "cable", "cable": "cable", "strip": "strip"}
RINGS = ("fan", "cooler")         # one ring of lights; every other kind is a run, a strimer one of several guides
# The example a PC with no light map shows (and says it is one): three fans and a light strip, the commonest build.
# No strimer: one in the example was taken for a part of the Trofeo test PC, which has none (the owner, 2026-12-21:
# "it doesnt have a strimer").
EXAMPLE_RIG = [{"zone": "", "leds": 36, "parts": [{"role": "fans", "leds": 36, "lanes": 3}]},
               {"zone": "", "leds": 40, "parts": [{"role": "strip", "leds": 40}]}]
RIG_MOST = 48                     # pictures in one preview, at most
SHOWN_MOST = {"fan": 48, "cable": 40, "strip": 80, "card": 24, "stick": 24, "ring": 48, "bar": 24}   # lights sent for one picture (per lane)
PART_PICTURES = {"graphics card": "card", "memory": "stick", "cooler": "ring"}                         # any other part: a short bar


WALK_KEEP = 12.0      # seconds the wizard's lights stay up after the page last said it is still there
FILM_LEAD = 1.5       # seconds from Start to the first flash of the filmed test


def _int(v, least: int, most: int, default: int) -> int:
    try:
        return max(least, min(most, int(v)))
    except (TypeError, ValueError):
        return default


def set_weather(body: dict) -> dict:
    """Saves where the weather is for: {"lat", "lon", "place", "from": "windows" | "typed"}, or {"off": true} for
    No weather (nothing is fetched, and the screen's weather panel stays away). Rounded to two decimals (about a
    kilometer: a forecast covers 2.5 km squares); a place Windows found is followed by the agent (weather.py)."""
    with paths.changing_state() as st:
        old = st.get("weather") if isinstance(st.get("weather"), dict) else {}
        unit = "C" if str(body.get("unit") or old.get("unit") or "F").upper() == "C" else "F"
        if body.get("off"):
            st["weather"] = {"off": True, "unit": unit}
            return st["weather"]
        try:
            lat, lon = round(float(body["lat"]), 2), round(float(body["lon"]), 2)
        except (KeyError, TypeError, ValueError):
            raise ThemeError("pick a place first")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ThemeError("that place is not on the map")
        st["weather"] = {"lat": lat, "lon": lon, "place": str(body.get("place") or "")[:60], "unit": unit,
                         "from": "windows" if body.get("from") == "windows" else "typed"}
        return st["weather"]


def _split(n: int, lanes: int) -> list[int]:
    """How lane_colors shares n lights among side-by-side lanes."""
    lanes = max(1, min(lanes, n)) if n > 0 else 1
    per, extra = divmod(n, lanes)
    return [per + (1 if k < extra else 0) for k in range(lanes)]


def _thin(colors: list, most: int) -> list:
    """At most `most` of them, evenly picked: a header given 120 lights is not drawn as 120 dots."""
    n = len(colors)
    return colors if n <= most else [colors[i * n // most] for i in range(most)]


def _rings(one: dict, fans: int, per: int = 0) -> list[dict]:
    """A part of several fans in one place as that many pictures, one ring each, its lights shared evenly in light
    order. Named ones are numbered: "Bottom fans 1", "Bottom fans 2". per, the lights in one ring where the builder
    counted them (looks._part "ring"), lays the rings as lighting.own_run does: fan k shows ring k, and where the
    part has fewer rings than fans (a hub that copies one signal to every fan) the rings repeat, as on the PC."""
    if fans <= 1:
        return [one]
    if 0 < per <= one["leds"]:
        rings = max(1, one["leds"] // per)
        return [{**one, "start": one["start"] + (k % rings) * per, "leds": per, "lanes": 1, "serpentine": False,
                 "name": f"{one['name'][:37]} {k + 1}" if one["name"] else ""} for k in range(fans)]
    out, at = [], one["start"]
    for k, n in enumerate(_split(one["leds"], fans)):
        out.append({**one, "start": at, "leds": n, "lanes": 1, "serpentine": False,
                    "name": f"{one['name'][:37]} {k + 1}" if one["name"] else ""})
        at += n
    return out


def _fans_of(p: dict | None) -> int:
    return _int((p or {}).get("fans"), 1, 12, 1) if (p or {}).get("kind") in RINGS else 1


def _ring_of(p: dict | None) -> int:
    return _int((p or {}).get("ring"), 0, 600, 0) if (p or {}).get("kind") in RINGS else 0


def _and(names: list[str]) -> str:
    names = [str(n) for n in names]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def light_rig(lit: dict, parts: list | None = None, found: dict | None = None, own: list | None = None,
              loose_too: bool = False) -> dict:
    """What the lights preview draws on this PC. lit is build.json "lighting" (with the owner's parts merged in:
    lighting.with_own_parts); parts are the light devices with effects of their own (status.json "devices");
    found gives {(device, zone): lights} for headers the map leaves without a count; own are the parts the
    owner added (looks.own_parts), drawn under the names the owner gave them; a part of several fans ("fans")
    is drawn as that many rings. loose_too: parts on no header are drawn after the headers' (a board that runs its
    own effects with parts on its headers, see UiApp.rig), not only those with a controller of their own.

    {"example": bool, "zones": [{"zone", "device", "leds", "parts": [as lighting.zone_parts gives them]}],
     "shown": [{"kind": its picture, "what": what it is (PART_WORDS), "name", "note", "zone": index, "start", "leds", "lanes", "reverse", "serpentine",
                "own": the id of a part the owner added, else "",
                "self": True for a part lit by a controller of its own (looks._part "self_lit"): drawn gray, not in the theme's color}
               or {"kind", "name", "note", "device": the part's row}]}
    """
    added = {p["id"]: p for p in own or []}
    tied = looks.shared(list(own or []))
    loose = [p for p in own or [] if not p["zone"]]              # listed by hand: on no header, at no light position
    zones, example = [], False
    mapped = lit.get("zones") if isinstance(lit.get("zones"), list) and not lit.get("board_effects") else []
    for z in mapped:
        if not isinstance(z, dict) or z.get("role") == "skip":
            continue
        leds = _int(z.get("leds") or (found or {}).get((z.get("device"), z.get("zone"))), 0, 2000, 0)
        if leds <= 0:
            continue
        zones.append({"zone": str(z.get("zone") or ""), "device": str(z.get("device") or ""), "leds": leds,
                      "parts": zone_parts(z, leds)})
    if not zones and loose:
        # Each listed part is a run of lights of its own, showing what the board shows.
        for p in loose:
            run = {"role": "fans" if p["kind"] in RINGS else "strip", "start": 0, "leds": p["leds"], "lanes": p["lanes"],
                   "serpentine": False, "reverse": False, "own": p["id"]}
            zones.append({"zone": "", "device": "", "leds": p["leds"], "parts": [run]})
    elif not zones:
        example = True
        zones = [{"zone": "", "device": "", "leds": z["leds"], "parts": zone_parts(z, z["leds"])} for z in EXAMPLE_RIG]
    by_hand = bool(zones) and not zones[0]["device"] and not example
    shown = []
    where = {(z["device"], z["zone"]): i for i, z in reversed(list(enumerate(zones)))}
    picture = lit.get("picture") if not example and not by_hand and isinstance(lit.get("picture"), list) else None
    if picture:
        index = {z["zone"]: i for i, z in reversed(list(enumerate(zones)))}
        for row in picture:
            if not isinstance(row, dict) or row.get("zone") not in index or row.get("kind") not in PART_WORDS:
                continue
            i = where.get((row.get("device"), row["zone"]), index[row["zone"]])
            start = _int(row.get("start"), 0, zones[i]["leds"] - 1, 0)
            leds = _int(row.get("leds"), 1, zones[i]["leds"] - start, zones[i]["leds"] - start)
            # "cable" is the word from before strimers were told apart: with a name it is read by it ("24-pin cable")
            kind = (looks.part_kind("cable", row.get("name")) or "cable") if row["kind"] == "cable" and row.get("name") else row["kind"]
            one = {"kind": kind, "zone": i, "start": start, "leds": leds, "lanes": _int(row.get("lanes"), 1, 12, 1),
                   "reverse": bool(row.get("reverse")), "serpentine": bool(row.get("serpentine")),
                   "name": str(row.get("name") or "")[:40], "own": row["id"] if row.get("id") in added else ""}
            if row["kind"] in RINGS and _int(row.get("fans"), 1, 12, 1) > 1:
                shown += _rings(one, _int(row.get("fans"), 1, 12, 1), _int(row.get("ring"), 0, 600, 0))
                continue
            shown += [dict(one) for _ in range(_int(row.get("count"), 1, 24, 1))]
    else:
        for i, z in enumerate(zones):
            for p in z["parts"]:
                mine = added.get(p.get("own"))
                base = {"zone": i, "reverse": p["reverse"], "name": mine["name"] if mine else "", "own": mine["id"] if mine else "",
                        **({"also": mine["also"]} if mine and mine.get("also") else {})}   # lights it repeats (looks._part)
                if mine and mine["kind"] in RINGS:                # a fan or a cooler: a ring for each of its fans
                    shown += _rings({**base, "kind": mine["kind"], "start": p["start"], "leds": p["leds"], "lanes": 1,
                                     "serpentine": False}, _fans_of(mine), _ring_of(mine))
                    continue
                if mine:                                          # the owner said what it is: drawn as that, whole
                    shown.append({**base, "kind": mine["kind"], "start": p["start"], "leds": p["leds"], "lanes": p["lanes"],
                                  "serpentine": p["serpentine"] and p["lanes"] > 1})
                    continue
                if p["role"] == "strip":
                    shown.append({**base, "kind": "cable" if p["lanes"] > 1 else "strip", "start": p["start"], "leds": p["leds"],
                                  "lanes": p["lanes"], "serpentine": p["serpentine"] and p["lanes"] > 1})
                else:
                    at = p["start"]
                    for n in _split(p["leds"], p["lanes"]):          # each lane of a fan run is one fan
                        shown.append({**base, "kind": "fan", "start": at, "leds": n, "lanes": 1, "serpentine": False})
                        at += n
    # A part the owner added to lights the map already drives (a hub repeats one signal on several plugs) is in
    # the picture too: it shows what those lights show.
    drawn = {w["own"] for w in shown}
    for mine in added.values() if not example and not by_hand else ():
        i = where.get((mine["device"], mine["zone"]))
        if mine["id"] in drawn or i is None or mine["start"] >= zones[i]["leds"]:
            continue
        shown += _rings({"kind": mine["kind"], "zone": i, "start": mine["start"], "leds": min(mine["leds"], zones[i]["leds"] - mine["start"]),
                         "lanes": mine["lanes"], "reverse": mine["reverse"], "serpentine": mine["serpentine"],
                         "name": mine["name"], "own": mine["id"]}, _fans_of(mine), _ring_of(mine))
    # A part with a controller of its own hangs on no header, yet belongs in the picture of any PC, also one with
    # a light map: it gets a run of its own after the headers (and is drawn gray, see "self" below).
    for p in loose if not example and not by_hand else ():
        if p.get("self_lit") or loose_too:
            run = {"role": "fans" if p["kind"] in RINGS else "strip", "start": 0, "leds": p["leds"], "lanes": p["lanes"],
                   "serpentine": False, "reverse": False, "own": p["id"]}
            zones.append({"zone": "", "device": "", "leds": p["leds"], "parts": [run]})
            shown += _rings({"kind": p["kind"], "zone": len(zones) - 1, "start": 0, "leds": p["leds"], "lanes": p["lanes"],
                             "reverse": False, "serpentine": False, "name": p["name"], "own": p["id"]}, _fans_of(p), _ring_of(p))
    # Each kind is counted, so every picture can say which one it is: "Fan 2 of 5". One that has a name of its
    # own is not counted: "Fan 1, Rear fan, Fan 2".
    words = PART_WORDS
    total = {k: sum(1 for w in shown if w["kind"] == k and not w["name"]) for k in words}
    seen = dict.fromkeys(words, 0)
    for w in shown:
        what = w["what"] = w["kind"] if w["kind"] in words else "strip"
        seen[what] += not w["name"]
        z = zones[w["zone"]]
        # The few words under the picture: the name the builder gave it, or "Fan 2".
        w["label"] = w["name"] or words[what] + (f" {seen[what]}" if total[what] > 1 else "")
        if not w["name"]:
            w["name"] = words[what] + (f" {seen[what]} of {total[what]}" if total[what] > 1 else "")
        w["kind"] = PART_DRAWN[what]                              # from here on: the picture it gets
        per = _split(w["leds"], w["lanes"])[0]
        rings = w["lanes"] if what == "cooler" else 1             # a cooler's rings in one chain: two fans and a pump head are 3
        header = f"\nLight header: {z['zone']}" if z["zone"] else ""
        w["self"] = bool((added.get(w.get("own")) or {}).get("self_lit"))
        w["note"] = ("An example. RigTheme cannot see what is plugged into this PC's light headers" if example
                     else "Lit by its own controller, not by RigTheme\nChange its lights with the case's light button or its remote" if w["self"]
                     else "On this PC's list of parts\nAdd a part changes the list" if by_hand
                     else f"{w['lanes']} light guides of {per} lights each{header}" if w["kind"] == "cable" and w["lanes"] > 1
                     else f"{w['leds']} lights in {rings} rings{header}" if rings > 1
                     else f"{w['leds']} light{'s' if w['leds'] != 1 else ''}{header}") + ("\nAdded by you" if w.get("own") and not by_hand else "")
        if w.get("own") in tied:                                  # see looks.shared: not offered a style of its own
            w["note"] += "\nShares its lights with " + _and(tied[w["own"]]) + ", so it can't be changed on its own"
            w["quiet"] = True                                     # drawn, but not named under the picture (common.js)
        if rings > 1:                                             # one picture for the cooler: its first ring, and every ring runs alike
            w["leds"], w["lanes"], w["serpentine"] = per, 1, False
    # Parts with lights of their own. One the light map already covers is drawn there, unless it runs a style
    # of its own: then the agent takes it out of the map's hands, and so does the picture.
    covered = {z["device"] for z in zones if z["device"]}
    mine = [d for d in parts or [] if isinstance(d, dict) and d.get("key") and str(d.get("name") or "") not in covered]
    kinds = [str(d.get("kind") or "light device") for d in mine]
    for i, (d, word) in enumerate(zip(mine, kinds)):
        # Under the picture: what it is, numbered where the PC has several ("Memory 2"), as the app's own rows are.
        label = word.capitalize() + (f" {kinds[:i + 1].count(word)}" if kinds.count(word) > 1 else "")
        shown.append({"kind": PART_PICTURES.get(word, "bar"), "name": str(d.get("name") or d["key"])[:60], "label": label,
                      "note": word, "device": d})
    return {"example": example, "zones": zones, "shown": shown[:RIG_MOST]}


def rig_frame(rig: dict, lighting: dict, styles: dict, t: float, screen=None) -> list[list[str]]:
    """The colours of every picture in the rig at time t, in the rig's order: for a strimer its guides one
    after another. Each header's lights are worked out as the agent works them out, then every picture takes
    its own stretch of them."""
    board_runs = str(lighting.get("effect", "")).startswith(BOARD)
    frames = []
    for i, z in enumerate(rig["zones"]):
        colors = [(0, 0, 0)] * z["leds"]
        for k, p in enumerate(z["parts"]):
            spec = zone_spec(lighting, p["role"])
            spec.setdefault("seed", i + 31 * k)
            if board_runs and p["role"] == "strip":
                spec["sweep"] = False                         # the board runs this one: a cable has no movement of its own
            mine = own_part_style(styles, p, lighting) if p.get("own") else None
            if mine:                                          # a part the owner added, in the style the owner gave it
                spec = group_spec(lighting, mine, spec) or spec
            part = lane_colors(spec, p["leds"], p["lanes"], t, screen, p["serpentine"])
            colors[p["start"]:p["start"] + p["leds"]] = part[::-1] if p["reverse"] else part
        frames.append(colors)
    out = []
    for w in rig["shown"]:
        if "device" in w:
            run = [part_colors(w["device"], lighting, styles.get(w["device"]["key"]), t, screen)]
        else:
            seg = frames[w["zone"]][w["start"]:w["start"] + w["leds"]]
            if w["reverse"]:
                seg = seg[::-1]
            # the lights it repeats from other parts (a splitter) come first, as on the part: the Trofeo's bars
            # show the fans' and frames' colors on their top, so the picture does too
            seg = [c for a, n in w.get("also") or [] for c in frames[w["zone"]][a:a + n]] + seg
            run, at = [], 0
            for k, n in enumerate(_split(len(seg), w["lanes"])):
                lane = seg[at:at + n]
                run.append(lane[::-1] if w["serpentine"] and k % 2 else lane)      # folded guides, laid out straight
                at += n
        out.append([_hex(c) for lane in run for c in _thin(lane, SHOWN_MOST[w["kind"]])])
    return out


def part_style_of(device: dict, lighting: dict, own: dict | None) -> dict:
    """The style one part runs on this look: what the look asks of it, with the owner's own choice on top."""
    kinds = {word: t for t, word in {**hardware.INSIDE, **hardware.DESK}.items()}
    wish = part_style(lighting, {**device, "type": kinds.get(str(device.get("kind")), "")}) or {}
    return {**wish, **{k: v for k, v in (own or {}).items() if v not in (None, "", [])}}


def part_note(device: dict, lighting: dict, own: dict | None) -> str:
    """One line about a part for its tooltip: what it is, how many lights, and what it runs on this look."""
    n = _int(device.get("lights"), 0, 9999, 0)
    choice = device_choice(part_style_of(device, lighting, own), device)
    runs = ("It does what the other lights do" if choice is None
            else f"It runs its own effect, {choice[1]}" if choice[0] == "own"
            else "RigTheme draws its effect light by light")
    what = str(device.get("kind") or "light device").capitalize()
    return f"{what}, {n} light{'s' if n != 1 else ''}. {runs}" if n else f"{what}. {runs}"


def part_colors(device: dict, lighting: dict, own: dict | None, t: float, screen=None) -> list:
    """A part's lights at time t: one of its own effects (a likeness: the part runs it, not RigTheme), one of
    RigTheme's drawn on it, or with no style what the other lights do."""
    n = _int(device.get("lights"), 1, 240, 1)
    style = part_style_of(device, lighting, own)
    choice = device_choice(style, device)
    chosen = [str(c) for c in (style.get("colors") or []) if c]
    try:
        speed = max(0.0, min(1.0, float(style["speed"]) / 100)) if style.get("speed") is not None else None
    except (TypeError, ValueError):
        speed = None
    if choice is None:
        spec = zone_spec(lighting, "fans")
    elif choice[0] == "draw":
        spec = zone_spec(with_choice(lighting, choice[1], speed, chosen[0] if chosen else None), "fans")
    else:
        colors = look_colors(lighting, chosen)
        known = like_effect(choice[1], ["Breathing", "Flashing", "Color Cycle", "Wave", "Sparkle"]) or choice[1]
        spec = {"effect": BOARD + known, "colors": [_hex(c) for c in colors], "brightness": lighting.get("brightness", 1.0),
                "speed": DEVICE_PACE if speed is None else speed, "_role": "fans"}
        if (chosen and chosen[0].lower() == "rainbow") or (not chosen and lighting.get("hue_cycle")):
            spec["hue_cycle"] = 6.0
    spec["sweep"] = False
    try:
        return render_effect(spec, n, t, screen)
    except ValueError:                                        # an effect name nobody can draw: it holds its colour
        return render_effect({**spec, "effect": "static"}, n, t, screen)


APPEARANCES = ("dark", "light")          # the app's own look when the owner has chosen one (state.json "appearance")


def appearance(state: dict) -> str:
    """ "dark" or "light" when the owner chose one for the app, "" to follow Windows."""
    own = state.get("appearance")
    return own if own in APPEARANCES else ""


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    return s if len(s) >= 2 else "theme"


class UiApp:
    def __init__(self, mode: str = "home"):
        assert mode in ("studio", "home")
        self.mode = mode
        self.token = secrets.token_urlsafe(18)
        self.t0 = time.monotonic()
        self.cfg = paths.load_config()
        self.ffmpeg = paths.find_ffmpeg(self.cfg)
        self.walked = 0.0                                # when the wizard last had the lights
        self.draft: Theme | None = None
        self.draft_rev = 0
        self._sizes: dict = {}
        self.stills: dict = {}
        self._build: tuple | None = None                 # program version and build serial, for the tile cache
        self._tiles_kept = 0
        self.jobs: dict[str, dict] = {}
        self.streams = 0
        self.lock = threading.Lock()
        self.update_open = False                 # started by opening an update file: the page shows it at once
        self.update_info: dict | None = None     # the update that is checked and waiting to be installed
        self.update_error = ""
        self.update_before = None                # when the last install was tried, as of choosing the file
        try:
            self.sweep()
            for own in paths.themes_dir().glob("*/assets/own-*"):      # a video tried in the editor and never saved
                self.tidy_media(own.parent.parent)
        except OSError:
            pass
        self.closing = threading.Event()
        self._wx, self._wx_stamp = {}, None                 # the agent's weather readings (agent_weather)
        self.sensors = Sensors(self.cfg.get("lhm_url", ""))
        if mode == "home":
            self.sensors.start()
        paths.ensure_home()

    # ---- themes -----------------------------------------------------------
    def values(self) -> dict:
        t = time.monotonic() - self.t0
        if self.mode == "home":
            v = dict(self.sensors.values)
            if v.get("cpu_load") is not None:
                return {**v, **self.agent_weather()}
            return {**demo_values(t), **self.agent_weather()}
        return demo_values(t)

    def agent_weather(self) -> dict:
        """The weather readings the agent draws the screen with (status.json "weather" "values"): the preview uses
        the same ones, so it shows the strip the screen shows. The app fetches no weather of its own (one outside
        connection, the agent's). Read again only when the file changes."""
        f = paths.home() / "status.json"
        try:
            stamp = f.stat().st_mtime_ns
        except OSError:
            return {}
        if stamp != self._wx_stamp:
            told = paths.read_json(f, {}).get("weather")
            got = told.get("values") if isinstance(told, dict) else None
            self._wx = {k: v for k, v in got.items() if str(k).startswith("weather_")} if isinstance(got, dict) else {}
            self._wx_stamp = stamp
        return dict(self._wx)

    def find(self, theme_id: str) -> Theme:
        if theme_id == "~draft":
            if self.draft is None:
                raise ThemeError("nothing to save")
            return self.draft
        roots = [paths.themes_dir()] + ([REPO_THEMES] if self.mode == "studio" else [])
        for root in roots:
            if (root / theme_id / "theme.json").is_file():
                return self._as_shown(load_theme(root / theme_id))
        raise ThemeError("theme not found")

    def _as_shown(self, theme: Theme) -> Theme:
        """The owner's app shows the screen as the owner set it up: with their choice of readouts, and with the
        clock and dials set against the light colour they chose for this theme (as the agent does on the PC)."""
        if self.mode == "home":
            st = paths.get_state()
            shown = layouts.chosen(st.get("readouts"))
            if shown is not None:
                theme.data["readouts"] = shown
            if layouts.opacity(st.get("panel_opacity")) is not None:
                theme.data["panel_opacity"] = layouts.opacity(st.get("panel_opacity"))
            if layouts.text_size(st.get("text_size")) is not None:
                theme.data["text_size"] = layouts.text_size(st.get("text_size"))
            own = (looks.styles(st).get(theme.id) or {}).get("color")
            if own:
                theme.data["key_color"] = own
        return theme

    def theme_rows(self) -> list[dict]:
        rows, seen = [], set()
        # The owner's app leaves out the themes too heavy for this PC's screen (weight.py), save the one showing.
        if self.mode == "home":
            from ..weight import too_heavy
            seen = too_heavy() - {paths.get_state().get("active_theme", "")}
        sources = [("installed", paths.themes_dir())] + ([("starter", REPO_THEMES)] if self.mode == "studio" else [])
        for source, root in sources:
            for t in list_themes(root):
                if t.id in seen:
                    continue
                seen.add(t.id)
                overlay = t.screen.get("overlay") or {}
                tags = t.data.get("tags", [])
                bg = t.screen.get("background") or {}
                rows.append({"id": t.id, "name": t.name, "version": t.version, "tags": tags, "source": source,
                             "custom": CUSTOM in tags,
                             "edited": (t.root / ORIGINAL).is_file(),
                             "edit": {"text": (overlay.get("text") or "")[:7].upper(), "dials": (overlay.get("accent") or "")[:7].upper(),
                                      "match": str(overlay.get("contrast") or ("auto" if overlay.get("layout") == "gpu" else "off")) == "auto",
                                      "media": bg.get("type") in ("video", "image"),
                                      "focus": list(bg.get("focus") or [0.5, 0.5]), "zoom": bg.get("zoom") or 1},
                             "tone": "dark" if "dark" in tags else "light",
                             "accent": (overlay.get("accent") or (t.lighting.get("colors") or ["#888888"])[0])[:7],
                             "light": {"effect": t.lighting.get("effect", "static"),
                                       "speed": round(100 * float(t.lighting.get("speed", 0.3))),
                                       "color": "rainbow" if t.lighting.get("hue_cycle")
                                       else (t.lighting.get("colors") or ["#FFFFFF"])[0][:7].upper(),
                                       # a theme's own second colour, for the two-colour effects
                                       "color2": str(((t.lighting.get("colors") or [])[1:2] or [""])[0])[:7].upper()},
                             "stamp": (t.root / "theme.json").stat().st_mtime_ns // 1_000_000, "_lighting": t.lighting})
        return sorted(rows, key=lambda r: r["name"].lower())

    def screen_size(self) -> list[int]:
        status = paths.read_json(paths.home() / "status.json", {})
        for s in status.get("screens") or []:
            if s.get("logical"):
                return [int(s["logical"][0]), int(s["logical"][1])]
        return [480, 960]

    def state(self) -> dict:
        st = paths.get_state()
        rows = self.theme_rows()
        active = st.get("active_theme", "")
        if self.mode == "home" and rows and active not in {r["id"] for r in rows}:
            active = rows[0]["id"]
        # A board that only runs its own effects (build.json lighting.board_effects): the app offers those effects,
        # and each theme's style is shown as the board effect it turns into.
        # Unless the board takes a color per light and its lights are mapped (a light map, or parts the owner added):
        # RigTheme then draws every effect on it itself, the Stream family too, so the app offers all of its own,
        # and after them the board's effects RigTheme has no likeness of (Flashing, Random...). 2026-12-21, the Trofeo
        # PC's B550M: the owner did not see Stream "as a choice under effects", though the lights ran it.
        prof = paths.read_json(paths.home() / "build.json", {})
        lit = prof.get("lighting") or {}
        modes = []
        now = paths.read_json(paths.home() / "status.json", {})
        # No light map and a board with no colour per light: the agent runs it as one that runs its own effects
        # (status "own_fx", an ASRock B450M/ac R2.0, 2026-12-23), and the app shows it so.
        fx = bool(lit.get("board_effects") or (now.get("own_fx") and not lit.get("zones")))
        told = now if fx else {}
        # Since 2026-12-22 a board that takes a colour per light draws every effect itself, with or without a light
        # map or parts (lighting.ALONG): the owner saw only the board's effects on a lights-only B550M DS3H.
        drawn_here = bool(fx and told.get("board_direct"))
        board_only = fx and not drawn_here
        if drawn_here:
            # the board's own names for what RigTheme has (Breathing, Color Cycle...), and its steady and direct modes
            mine = {x for family in ALIKE if {"breathing", "color cycle"} & set(family) for x in family} | \
                {"static", "direct", "off"}
            modes = [m for m in told.get("board_modes") or [] if isinstance(m, dict)
                     and str(m.get("name", "")).lower() not in mine]
        if board_only:
            modes = told.get("board_modes") or []
            for r in rows:
                t = r.pop("_lighting", None)
                if t is not None and not str(r["light"]["effect"]).startswith(BOARD):
                    # Under the board's own name for it (Breathing is "Pulse" on some boards), so its button lights up.
                    name = board_plan(t, board_map=lit.get("board_map"))[0]
                    r["light"]["effect"] = BOARD + (like_effect(name, [m.get("name") for m in modes if isinstance(m, dict)]) or name)
        for r in rows:
            r.pop("_lighting", None)
        # The readouts on the screen (time, weather, GPU, CPU): the owner's choice, or until they make one, what
        # the theme in use shows by itself. A choice changes every picture, so it is part of each theme's stamp.
        shown = layouts.chosen(st.get("readouts")) if self.mode == "home" else None
        if shown is not None:
            for r in rows:
                r["stamp"] = f"{r['stamp']}.{''.join(p[0] for p in shown)}"
        strength = layouts.opacity(st.get("panel_opacity")) if self.mode == "home" else None
        if strength is not None:                     # how solid the panels are: also in every picture
            for r in rows:
                r["stamp"] = f"{r['stamp']}.o{strength}"
        size = layouts.text_size(st.get("text_size")) if self.mode == "home" else None
        if size is not None:                         # how large the CPU and GPU boxes are: likewise
            for r in rows:
                r["stamp"] = f"{r['stamp']}.t{size}"
        theirs = []
        if shown is None and active:
            try:
                theirs = layouts.own_parts(self.find(active).screen.get("overlay"), tuple(self.screen_size()))
            except ThemeError:
                pass
        # Brightness is kept per theme (looks.levels): "settings" carries the levels of the theme showing, and
        # "levels" every theme's own plus the PC's starting level, for a theme the page shows before the PC does.
        level = looks.levels(st, active)
        own = st.get("theme_levels")
        wx = st.get("weather") if isinstance(st.get("weather"), dict) else {}
        # The agent fetches the weather; it says in status.json what it has. Studio and a PC without an agent
        # running show the sample values.
        told_all = paths.read_json(paths.home() / "status.json", {}) if self.mode == "home" else {}
        told = told_all.get("weather") if self.mode == "home" else None
        wx_now = ({"ready": bool(told.get("ready")), "place": str(told.get("place") or "")} if isinstance(told, dict)
                  else {"ready": self.values().get("weather_temp") is not None,
                        "place": self.values().get("weather_place") or ""})
        return {"mode": self.mode, "readouts": {"shown": theirs if shown is None else shown, "own": shown is not None},
                # how solid the panels under the readouts are, in the steps the owner can pick (layouts.OPACITY);
                # None on a screen whose readouts sit on no panels (a strip, a pump screen)
                "panel_opacity": {"value": layouts.OPACITY_DEFAULT if strength is None else strength,
                                  "steps": list(layouts.OPACITY), "own": strength is not None}
                if self.mode == "home" and layouts.panels_on(*self.screen_size()) else None,
                # how large the CPU and GPU boxes are drawn, text and all (layouts.TEXT_SIZES); on the same screens
                "text_size": {"value": layouts.TEXT_SIZE_DEFAULT if size is None else size,
                              "steps": list(layouts.TEXT_SIZES), "own": size is not None}
                if self.mode == "home" and layouts.panels_on(*self.screen_size()) else None,
                # the weather readout draws nothing until a first report has arrived: the page says so on its switch
                "weather_ready": wx_now["ready"], "weather_place": wx_now["place"],
                # where the weather is for, as the owner chose it; "ask": no choice yet, the page offers its card
                "weather": {"place": str(wx.get("place") or ""), "from": wx.get("from") or ("typed" if "lat" in wx else ""),
                            "off": bool(wx.get("off")), "set": "lat" in wx, "lookup": places.ready(),
                            "ask": self.mode == "home" and "lat" not in wx and not wx.get("off")
                            and not hardware.lights_only(prof)},
                "version": __version__, "active": active, "themes": rows,
                "lights_only": hardware.lights_only(prof), "board_modes": modes,
                "choices": list(CHOICES),            # the styles the lights can run on any theme: the app offers exactly these
                "board_only": board_only,            # ...or, on a board RigTheme cannot draw on, only the board's (board_modes)
                # the effects that move along the lights: on such a board still listed, grayed, with the reason
                "along": [c for c in CHOICES if c in ALONG],
                "devices": ([d for d in (told_all.get("devices") or []) if isinstance(d, dict) and d.get("key")]
                            + self.part_rows(st, told_all)) if self.mode == "home" else [],
                # a part whose lights its header no longer has (see LightingRunner._group_plan), for the app to say
                "parts_warning": str(told_all.get("parts_warning") or "")[:400] if self.mode == "home" else "",
                "device_styles": looks.device_styles(st),
                "screen": self.screen_size(),
                "looks": looks.looks({r["id"] for r in rows if r["source"] == "installed"}, st),
                "palette": self.palette(), "can_make": bool(self.ffmpeg), "update": self.update_state(),
                "rotate": looks.rotation(st),
                "settings": {"screen_brightness": level["screen"],              # what the screen is given
                             "light_brightness": level["light"],
                             "lights_on": st.get("lights_on", True), "appearance": appearance(st)},
                "levels": {"screen": looks.pc_screen(st), "light": st.get("light_brightness", 100),
                           "themes": {str(k): dict(v) for k, v in own.items() if isinstance(v, dict)} if isinstance(own, dict) else {}},
                "lit": self.lit(st) if self.mode == "home" else {"headers": [], "parts": [], "news": [], "film": False, "map": False, "stamp": ""},
                "styles": looks.styles(st),
                # the owner's own looks and the one last used (cleared by picking another look)
                "own_looks": looks.own_looks(st), "own_look": st.get("own_look") or ""}

    def part_rows(self, st: dict, status: dict) -> list[dict]:
        """The parts the owner added on a light header RigTheme can light, offered for a style of their own the way
        a graphics card is: {"key": "part:<id>", "label": its name, "name": what it is and where, "kind", "direct":
        True, "lights", "modes": [] (a header has no effects of its own), "group": True}. Their style also takes a
        brightness (looks.set_device_style)."""
        heads = {(h["device"], h["zone"]) for h in self.headers(status)}
        out = []
        parts = looks.own_parts(st)
        tied = looks.shared(parts)        # parts that change with another part: not offered (the owner, 2026-12-21)
        for p in parts:
            if (p["device"], p["zone"]) not in heads or not p["zone"] or p["id"] in tied:
                continue
            fans = p.get("fans", 1) if p["kind"] in RINGS else 1
            word = PART_WORDS.get(p["kind"], "Light strip")
            what = f"{fans} {word.lower()}s" if fans > 1 else word
            out.append({"key": PART + p["id"], "label": p["name"] or what, "group": True,
                        "name": f"{what}, {p['leds']} lights on {p['zone']}", "kind": what.lower(),
                        "direct": True, "lights": p["leds"], "modes": []})
        return out

    def rig(self) -> dict:
        """The lit things this PC has, for the lights preview (see light_rig): from the build's light map and
        the parts the lighting server found. Studio, on the builder's own PC, shows the example."""
        if self.mode != "home":
            return light_rig({})
        lit = paths.read_json(paths.home() / "build.json", {}).get("lighting")
        status = paths.read_json(paths.home() / "status.json", {})
        found = {}
        for d in ((hardware.note().get("lights") or {}).get("devices") or []):
            for z in (d.get("zones") or []) if isinstance(d, dict) else []:
                if isinstance(z, dict):
                    found[(d.get("device"), z.get("zone"))] = z.get("leds")
        own = looks.own_parts()
        heads = self.headers(status)
        if isinstance(lit, dict) and lit.get("board_effects") and any(p["zone"] for p in own):
            # A board that runs or steps its lights whole has no light map; the parts the builder found on its headers
            # ("Exhaust fan", "Bottom fans") are what the picture shows, each where it is, any listed by hand after them.
            return light_rig(parts_map(own), status.get("devices"), found, own, loose_too=True)
        # The same call the agent makes; the headers' lengths (which the agent reads off the hardware) come from
        # what it last reported, so a part laid over a header with no map is drawn on a header of the true length.
        lit = with_own_parts(lit if isinstance(lit, dict) else {}, own, {(h["device"], h["zone"]): h["leds"] for h in heads})
        if lit.get("unmapped"):                      # no light map: every header is driven whole, and drawn so
            listed = {(z.get("device"), z.get("zone")) for z in lit["zones"]}
            lit["zones"] += [{"device": h["device"], "zone": h["zone"], "leds": h["leds"], "role": lit["unmapped"]}
                             for h in heads if (h["device"], h["zone"]) not in listed and h["leds"] > 1]
        return light_rig(lit, status.get("devices"), found, own)

    # -- parts the owner adds to a light header ("Add a lit part") --
    def headers(self, status: dict | None = None) -> list[dict]:
        """The light headers a part can hang on, as the agent reports them (status.json "headers"):
        [{"device", "zone", "leds": its length now, "max": the longest it can be, "mapped": lights in use}]."""
        if self.mode != "home":
            return []
        status = paths.read_json(paths.home() / "status.json", {}) if status is None else status
        out = []
        for h in status.get("headers") or []:
            if isinstance(h, dict) and h.get("device") and h.get("zone"):
                leds = _int(h.get("leds"), 0, 2000, 0)
                out.append({"device": str(h["device"]), "zone": str(h["zone"]), "leds": leds,
                            "max": max(leds, _int(h.get("max"), 0, 2000, leds)), "mapped": _int(h.get("mapped"), 0, 2000, 0)})
        return out

    def lit(self, st: dict) -> dict:
        """What the page needs for "Add a lit part": the headers, the parts the owner added, what turned up
        since the owner last looked, and whether a film of the light test can be read here."""
        heads = self.headers()
        parts = looks.own_parts(st)
        lit = paths.read_json(paths.home() / "build.json", {}).get("lighting")
        return {"headers": heads, "parts": parts, "news": self.news(st, heads), "film": bool(self.ffmpeg),
                # with no light map a header's lights "in use" are only its length, not parts anyone listed
                "map": bool(isinstance(lit, dict) and lit.get("zones")),
                # the board runs its lights itself: no header to light, the parts are listed by hand. Unless its board
                # takes a colour per light: then the agent reports its headers and a part is found on them.
                "hand": bool(isinstance(lit, dict) and lit.get("board_effects")) and not heads,
                "most": looks.MOST_PARTS,
                "stamp": hashlib.sha1(json.dumps([[p["id"], p["name"], p["self_lit"]] for p in parts]).encode()).hexdigest()[:12] if parts else ""}

    @staticmethod
    def _seen_now(heads: list, devices: list) -> dict:
        return {"devices": sorted({str(d["key"]) for d in devices if isinstance(d, dict) and d.get("key")}),
                "headers": {h["device"] + "\n" + h["zone"]: h["leds"] for h in heads}}

    def news(self, st: dict, heads: list) -> list[dict]:
        """Lit things that turned up since the owner last looked (state.json "seen_lit"): a part with lights of
        its own that was never there before, a light header that was never there before, or a header that now
        has lights nothing uses. A motherboard cannot tell what is plugged into a header, so that much is all a
        PC can notice by itself. Nothing is new the first time, and nothing while the wizard has the lights."""
        if self.mode != "home":
            return []
        devices = paths.read_json(paths.home() / "status.json", {}).get("devices") or []
        seen = st.get("seen_lit")
        if not isinstance(seen, dict):
            if heads or devices:                         # the first look at this PC: this is what it has
                with paths.changing_state() as state:
                    state.setdefault("seen_lit", self._seen_now(heads, devices))
            return []
        known = set(seen.get("devices") or [])
        out = [{"what": "part", "key": d["key"], "name": str(d.get("name") or d["key"])[:60], "kind": str(d.get("kind") or "light device")}
               for d in devices if isinstance(d, dict) and d.get("key") and str(d["key"]) not in known]
        walk = read_walk(st.get("light_walk"))
        busy = time.time() - self.walked < 30 or (walk is not None and walk["until"] > time.time())
        was = seen.get("headers") if isinstance(seen.get("headers"), dict) else {}
        for h in heads if not busy else ():
            key = h["device"] + "\n" + h["zone"]
            # A header never seen before is news only when nothing on it is in use: one the builder mapped is set
            # up. (A PC first looked at while its board ran its own effects kept no headers at all, so the Trofeo's
            # two mapped headers each showed "Set up D_LED1" after an update, 2026-12-21.) A header seen before is
            # news when its length changed and some of it is unused.
            if h["max"] > 1 and ((key not in was and h["mapped"] == 0) or
                                 (key in was and h["leds"] > h["mapped"] and was[key] != h["leds"])):
                out.append({"what": "header", "device": h["device"], "zone": h["zone"], "leds": h["leds"]})
        return out[:6]

    def seen(self) -> dict:
        """The owner has looked at what is new."""
        status = paths.read_json(paths.home() / "status.json", {})
        with paths.changing_state() as st:
            st["seen_lit"] = self._seen_now(self.headers(status), status.get("devices") or [])
        return {"ok": True}

    def walk(self, body: dict) -> dict:
        """The wizard's lights (state.json "light_walk", shown by the agent): one header white, a part's lights
        with the last one red, a dot running the way an effect would, or the filmed test. With "keep" only its
        time is pushed on, so the lights go back to the theme by themselves when the window is gone."""
        now = self.walked = time.time()
        if body.get("keep"):
            with paths.changing_state() as st:
                walk = read_walk(st.get("light_walk"))
                if walk is not None and walk["until"] > now:
                    st["light_walk"] = {**walk, "until": max(walk["until"], now + WALK_KEEP)}
                    return {"ok": True, "live": True}
            return {"ok": True, "live": False}
        h = next((h for h in self.headers() if (h["device"], h["zone"]) == (body.get("device"), body.get("zone"))), None)
        if h is None:
            raise ValueError("light header not found")
        if body.get("mode") not in WALK_MODES:
            raise ValueError("unknown test")
        start = _int(body.get("start"), 0, max(0, h["max"] - 1), 0)
        walk = {"device": h["device"], "zone": h["zone"], "mode": body["mode"], "start": start,
                "leds": _int(body.get("leds"), 1, max(1, h["max"] - start), 1), "lanes": _int(body.get("lanes"), 1, 12, 1),
                "reverse": bool(body.get("reverse")), "serpentine": bool(body.get("serpentine")), "at": now, "until": now + WALK_KEEP}
        seconds = 0.0
        if walk["mode"] == "film":                       # it starts a moment from now, when the agent has the header ready
            seconds = film_seconds(walk["leds"])
            walk["at"] = now + FILM_LEAD
            walk["until"] = walk["at"] + seconds + 2
        with paths.changing_state() as st:
            st["light_walk"] = walk
        return {"ok": True, "leds": walk["leds"], "start": start, "lead": FILM_LEAD if seconds else 0, "seconds": seconds}

    def walk_end(self) -> dict:
        self.walked = time.time()
        with paths.changing_state() as st:
            st.pop("light_walk", None)
        return {"ok": True}

    def add_part(self, body: dict) -> dict:
        """The owner's new part is kept; from then on it is in the picture and in every effect. On a board that
        runs its own effects the part is only listed: what it is, how many of them, and a name, unless it names a
        header the agent reports (a board that takes a colour per light: its headers are offered, see lit). So is, on
        any PC, a part lit by a controller of its own ("self_lit": a case hub with a button): it hangs on no header.
        A fan or cooler part may be several fans in one place ("fans"): one part, one style, a ring for each."""
        lit = paths.read_json(paths.home() / "build.json", {}).get("lighting")
        own = bool(body.get("self_lit"))
        if own or (isinstance(lit, dict) and lit.get("board_effects") and not body.get("zone")):
            count = _int(body.get("count"), 1, 8, 1)
            if len(looks.own_parts()) + count > looks.MOST_PARTS:
                raise ValueError(f"Up to {looks.MOST_PARTS} parts. Remove one first.")
            name = " ".join(str(body.get("name") or "").split())[:40]
            made = [looks.add_part({"kind": body.get("kind"), "name": f"{name[:37]} {i + 1}" if name and count > 1 else name, "self_lit": own})
                    for i in range(count)]
            return {"ok": True, "part": made[0], "parts": made}
        h = next((h for h in self.headers() if (h["device"], h["zone"]) == (body.get("device"), body.get("zone"))), None)
        if h is None:
            raise ValueError("light header not found")
        start = _int(body.get("start"), 0, max(0, h["max"] - 1), 0)
        part = looks.add_part({**body, "start": start, "leds": _int(body.get("leds"), 1, max(1, h["max"] - start), 1)})
        self.walk_end()
        # Lights another part already has: the new part is kept for the picture, but it is not offered a style of
        # its own (looks.shared), and the wizard says so rather than offering it.
        return {"ok": True, "part": part, "shares": looks.shared().get(part["id"], [])}

    def read_film(self, path: Path, leds: int) -> dict:
        """What a film of the light test shows, worked out by rigtheme.ui.film: arithmetic on the pictures."""
        try:
            return film.read(self.ffmpeg, str(path), leds)
        except film.FilmError as e:
            raise ValueError(str(e)) from None
        except (OSError, subprocess.SubprocessError):
            raise ValueError("Couldn't read the video. Film the test again.") from None

    def palette(self) -> list[dict]:
        """Every light colour this PC's looks use, installed or not, for the owner's own themes: name and colour."""
        out, seen = [], set()
        for r in self.cfg.get("looks") or looks.DEFAULT_LOOKS:
            c = str(r.get("color", "")) if isinstance(r, dict) else ""
            c = "rainbow" if c.lower() == "rainbow" else c.upper()
            if (c == "rainbow" or re.fullmatch(r"#[0-9A-F]{6}", c)) and c not in seen:
                seen.add(c)
                out.append({"name": str(r.get("name") or c), "color": c})
        return out

    # ---- updates -----------------------------------------------------------
    def open_update(self, path: str) -> None:
        """The owner opened an update file (double-click): check it now, so the app starts with it ready."""
        self.update_open = True
        try:
            self.take_update(Path(path))
        except ThemeError:
            pass                                          # the page says why (update_state "error")

    def take_update(self, path: Path | None) -> dict:
        """Check an update and leave it ready to install: the file at `path`, or with no path the one the
        builder's website names. Both go through the same checks."""
        self.update_info, self.update_error = None, ""
        self.update_before = (updates.status()["last"] or {}).get("when")
        try:
            self.update_info = updates.stage(path) if path else updates.download()
        except (updates.UpdateError, OSError) as e:
            self.update_error = str(e)
            raise ThemeError(str(e)) from None
        return self.update_info

    def look_for_update(self) -> dict:
        try:
            return {"available": updates.check_online()}
        except (updates.UpdateError, OSError) as e:
            raise ThemeError(str(e)) from None

    def update_state(self) -> dict:
        st = updates.status()
        if st["last"]:                                    # told to the owner once, the first time the app is open after it
            st["last"]["new"] = st["last"].get("when") != paths.get_state().get("update_seen")
        if self.update_info and (st["last"] or {}).get("when") != self.update_before:
            # Installed, or tried: the waiting file is used up. Cleared away here, as the owner; the installing
            # task runs as Windows itself and never deletes anything in a folder the owner can write.
            self.update_info = None
            updates.pending_path().unlink(missing_ok=True)
        # "online": does this program have an address to ask ("on"), has the owner left the daily look switched
        # on ("look"), and what the last look found.
        online = {"on": bool(updates.feed_url()) and st["can"], "look": paths.get_state().get("update_check", True) is not False,
                  **updates.online()}
        return {**st, "open": self.update_open, "pending": self.update_info, "error": self.update_error, "online": online}

    # ---- the owner's own themes ------------------------------------------
    def incoming(self) -> Path:
        """An empty work folder for one upload, outside the themes folder so a half-made theme is never listed."""
        root = paths.home() / "incoming"
        root.mkdir(parents=True, exist_ok=True)
        for old in root.iterdir():                       # what a crash or a closed window left behind
            if time.time() - old.stat().st_mtime > 6 * 3600:
                shutil.rmtree(old, ignore_errors=True)
        work = root / secrets.token_hex(6)
        work.mkdir()
        return work

    @staticmethod
    def discard(folder: Path) -> None:
        """Remove an upload's work folder. A file written a moment ago can be held briefly (a virus scan), so try again."""
        for _ in range(10):
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                return
            time.sleep(0.15)

    def _run(self, args: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run(args, capture_output=True, text=True, errors="replace",
                              creationflags=0x08000000 if os.name == "nt" else 0)

    def _prepare_video(self, src: Path, dest: Path) -> float:
        """The owner's video as the screen wants it: no sound, a sane size, normal (not HDR) colour. Returns seconds."""
        from ..render import _media_seconds
        info = self._run([self.ffmpeg, "-hide_banner", "-i", str(src)]).stderr
        if "Video:" not in info:
            raise ThemeError("no video in that file. Pick another file")
        hdr = HDR_FILTER if ("arib-std-b67" in info or "smpte2084" in info) else ""
        # Fewer frames and a smaller picture first: the HDR mapping is the slow part, and it then has a quarter of the work.
        size = (f"fps=24,scale=w='if(gte(iw,ih),2*trunc(min({MAX_CLIP_SIDE},iw)/2),-2)':"
                f"h='if(gte(iw,ih),-2,2*trunc(min({MAX_CLIP_SIDE},ih)/2))':flags=lanczos,")
        for chain in ([size + hdr, size] if hdr else [size]):    # an HDR clip this ffmpeg cannot map is still converted
            chain += "format=yuv420p"
            p = self._run([self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-t", str(MAX_CLIP_SECONDS),
                           "-an", "-sn", "-vf", chain, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                           "-movflags", "+faststart", str(dest)])
            if p.returncode == 0 and dest.is_file() and dest.stat().st_size > 1000:
                return round(_media_seconds(self.ffmpeg, dest) or 20.0, 2)
        raise ThemeError("couldn't read that video. Pick another file")

    def _media(self, filename: str, upload: Path, folder: Path, video: str, picture: str) -> dict:
        """The owner's video or picture made ready in `folder`/assets; returns the theme's background entry for it."""
        kind = MEDIA_EXT.get(Path(filename).suffix.lower())
        if not kind:
            raise ThemeError(f"can't use {Path(filename).suffix.lower() or 'this file type'} files. Pick a video or picture")
        if kind == "video" and not self.ffmpeg:
            raise ThemeError("this PC can't use videos. Pick a picture")
        (folder / "assets").mkdir(exist_ok=True)
        if kind == "video":
            file = f"assets/{video}.mp4"
            seconds = self._prepare_video(upload, folder / file)
            background = {"type": "video", "file": file, "params": {"loop_seconds": seconds}}
        else:
            file = f"assets/{picture}.jpg"
            try:
                with Image.open(upload) as im:
                    im = im.convert("RGB")
                    im.thumbnail((2 * MAX_CLIP_SIDE, 2 * MAX_CLIP_SIDE))
                    im.save(folder / file, "JPEG", quality=92)
            except Exception:
                raise ThemeError("couldn't read that picture. Pick another file") from None
            background = {"type": "image", "file": file}
        upload.unlink(missing_ok=True)
        return background

    @staticmethod
    def _light(color) -> str:
        """The light colour of a new theme: one colour as #RRGGBB, or "rainbow" for the colour cycle."""
        color = str(color or "").strip()
        color = "rainbow" if color.lower() == "rainbow" else color.upper()
        if color != "rainbow" and not re.fullmatch(r"#[0-9A-F]{6}", color):
            raise ThemeError("pick a light color")
        return color

    def make_theme(self, name: str, filename: str, upload: Path, color: str) -> dict:
        """A new theme from the owner's own video or picture and one light colour. Runs as a job: returns {"id"}.

        The recipe is fixed: the video fills the screen and loops, the readouts are the ones this PC's themes use,
        and the lights hold the chosen colour (the owner can still change effect and speed from the app's bar).
        """
        ext = Path(filename).suffix.lower()
        kind = MEDIA_EXT.get(ext)
        if not kind:
            raise ThemeError(f"can't use {ext or 'this file type'} files. Pick a video or picture")
        if kind == "video" and not self.ffmpeg:
            raise ThemeError("this PC can't use videos. Pick a picture")
        color = self._light(color)
        name = re.sub(r"\s+", " ", str(name or "")).strip()[:40] or Path(filename).stem[:40] or "My theme"
        work = upload.parent
        background = self._media(filename, upload, work, "video", "picture")
        return self._new_theme(name, background, color, work)

    def make_theme_from(self, name: str, from_id: str, color: str) -> dict:
        """A new theme from a video or picture already on this PC: another theme's, copied into the new theme so it
        stays when that theme is changed or removed. Otherwise made as `make_theme` makes one. Runs as a job.
        The owner, 2026-12-21: "creating a new theme should let me choose between existing videos"."""
        color = self._light(color)
        source = load_theme(self._installed(from_id))
        work = self.incoming()
        try:
            bg = source.screen.get("background") or {}
            # A drawn background has no file to copy: the new theme draws the same (New theme with no screen keeps
            # the picture of the theme showing, which may be a drawn one).
            background = (dict(bg) if bg.get("type") not in ("video", "image")
                          else self._copy_media(source, work, "video", "picture"))
            name = re.sub(r"\s+", " ", str(name or "")).strip()[:40] or source.name[:40] or "My theme"
            return self._new_theme(name, background, color, work)
        finally:
            self.discard(work)                            # gone already when the theme was made

    def _new_theme(self, name: str, background: dict, color: str, work: Path) -> dict:
        """The owner's new theme around a background made ready in `work`, moved into the themes folder whole.
        `work` is in RigTheme's data folder too, so the theme keeps the permissions the themes folder gives."""
        # Readouts as this PC's own themes draw them (the layout suits its screen); white with a dark edge reads on any video.
        like = {}
        try:
            like = self.find(paths.get_state().get("active_theme", "")).screen.get("overlay") or {}
        except ThemeError:
            pass
        accent = "#FFFFFF" if color == "rainbow" else color
        overlay = {"layout": like.get("layout", "gpu"), "text": "#FFFFFF", "label": "#FFFFFFEB", "accent": accent,
                   "track": accent + "66", "font": like.get("font", "sans"), "warn": "#FF5A5A",
                   "clock": like.get("clock", "12h"), "outline": "#000000D0"}
        lighting = {"effect": "static", "colors": ["#FFFFFF" if color == "rainbow" else color], "speed": 0.4}
        if color == "rainbow":
            lighting["hue_cycle"] = 12
        with self.lock:                                   # two windows making "My theme" at once get two names
            rows = self.theme_rows()
            names, first, n = {str(r["name"]).lower() for r in rows}, name, 2
            while name.lower() in names:                  # a second "Beach" is "Beach 2": two tiles never share a name
                name, n = f"{first[:37]} {n}", n + 1
            taken = {r["id"] for r in rows} | {d.name for d in REPO_THEMES.glob("*") if d.is_dir()}
            base = new_id = slug(name)
            n = 2
            while new_id in taken or (paths.themes_dir() / new_id).exists():
                new_id, n = f"{base[:36]}-{n}", n + 1
            data = {"schema": 1, "id": new_id, "name": name, "version": 1, "author": "", "license": "",
                    "tags": [CUSTOM], "screen": {"fps": 24, "brightness": 100, "background": background, "overlay": overlay},
                    "lighting": lighting}
            errs = validate(data)
            if errs:
                raise ThemeError("; ".join(errs))
            paths.write_json(work / "theme.json", data)
            shutil.move(str(work), str(paths.themes_dir() / new_id))
        return {"id": new_id}

    def showing_style(self, theme_id: str) -> dict:
        """A theme's light style as it shows: the theme's own, with the owner's changes over it (looks.set_style)."""
        light = self.find(theme_id).lighting
        base = {"effect": light.get("effect", "static"), "speed": round(100 * float(light.get("speed", 0.3))),
                "color": "rainbow" if light.get("hue_cycle") else (light.get("colors") or ["#FFFFFF"])[0][:7].upper()}
        two = str(((light.get("colors") or [])[1:2] or [""])[0])[:7].upper()
        if two:
            base["color2"] = two
        return {**base, **looks.styles().get(theme_id, {})}

    @staticmethod
    def forget_speed(theme_id: str) -> dict:
        """The owner's own speed for a theme is dropped: the theme runs at the speed it came with again."""
        with paths.changing_state() as state:
            rows = state.get("light_styles")
            row = rows.get(theme_id) if isinstance(rows, dict) else None
            if isinstance(row, dict):
                row.pop("speed", None)
                if not row:
                    rows.pop(theme_id, None)
            return dict(row) if isinstance(row, dict) else {}

    def remove_custom(self, theme_id: str) -> dict:
        """The owner's app removes only what the owner made; the themes the PC came with stay."""
        folder = paths.themes_dir() / theme_id
        if not (folder / "theme.json").is_file() or CUSTOM not in (load_theme(folder).data.get("tags") or []):
            return {"ok": False, "errors": ["only your own themes can be deleted"]}
        return self.delete(theme_id)

    # ---- the owner changes a theme ----------------------------------------
    def _installed(self, theme_id: str) -> Path:
        folder = paths.themes_dir() / str(theme_id)
        if not ID_RE.match(str(theme_id)) or not (folder / "theme.json").is_file():
            raise ThemeError("theme not found")
        return folder

    def edit_media(self, theme_id: str, filename: str, upload: Path) -> dict:
        """A new video or picture for a theme, made ready inside the theme's folder. Runs as a job: returns the
        background entry to send back with the change. Nothing shows it until the change is saved."""
        folder = self._installed(theme_id)
        own = "own-" + secrets.token_hex(4)
        made = self._media(filename, upload, upload.parent, own, own)       # in the work folder first: a failure leaves nothing
        with theme_files("new video or picture for", folder):
            (folder / "assets").mkdir(exist_ok=True)
            shutil.move(str(upload.parent / made["file"]), str(folder / made["file"]))
        return {"background": made}

    def _too_heavy(self) -> set[str]:
        """The themes too heavy for this PC's screen (weight.py). The owner's app does not offer their videos, to
        a new theme or a changed one, as it does not list the themes themselves."""
        if self.mode != "home":
            return set()
        from ..weight import too_heavy
        return too_heavy()

    def backgrounds(self) -> dict:
        """The videos and pictures this PC's themes play, to choose from when making or changing a theme. One row
        for a video two themes share, also when one is a copy under another name (a theme made from another's)."""
        rows, seen, heavy = [], set(), self._too_heavy()
        for t in list_themes(paths.themes_dir()):
            if t.id in heavy:
                continue
            bg = t.screen.get("background") or {}
            if bg.get("type") not in ("video", "image") or not bg.get("file"):
                continue
            f = t.asset(bg["file"])
            if not f.is_file():
                continue
            with open(f, "rb") as fh:                     # the same length and the same start: the same file
                same = (f.stat().st_size, hashlib.sha256(fh.read(1 << 18)).hexdigest())
            if same in seen:
                continue
            seen.add(same)
            rows.append({"from": t.id, "name": t.name, "type": bg["type"]})
        rows.sort(key=lambda r: (r["type"] != "video", str(r["name"]).lower()))
        return {"ok": True, "backgrounds": rows}

    def background_still(self, theme_id: str, w: int, h: int) -> bytes:
        """A theme's video or picture alone, without its readouts: a tile to choose a background from."""
        folder = self._installed(theme_id)
        key = ("bg", theme_id, (folder / "theme.json").stat().st_mtime_ns, w, h)
        if key in self.stills:
            return self.stills[key]
        bg = make_background(load_theme(folder), w, h, self.ffmpeg)
        try:
            img = bg.frame(2.0).convert("RGB")
        finally:
            bg.close()
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=88)
        with self.lock:
            self.stills[key] = buf.getvalue()
        return buf.getvalue()

    def _copy_media(self, source: Theme, folder: Path, video: str, picture: str) -> dict:
        """A theme's video or picture copied into `folder`/assets as its own (so removing or changing that theme
        later never takes it away). Returns the background entry for it."""
        if source.id in self._too_heavy():
            raise ThemeError("that video doesn't play well on this screen. Pick another")
        bg = source.screen.get("background") or {}
        kind, own = bg.get("type"), str(bg.get("file") or "")
        src = source.asset(own) if kind in ("video", "image") and own else None      # a drawn background has no file
        if src is None or not src.is_file():
            raise ThemeError("that theme has no video or picture")
        (folder / "assets").mkdir(exist_ok=True)
        if kind == "video":
            file = f"assets/{video}.mp4"
            if src.suffix.lower() == ".mp4":
                shutil.copyfile(src, folder / file)
                seconds = float((bg.get("params") or {}).get("loop_seconds") or 0)
                if not seconds and self.ffmpeg:
                    from ..render import _media_seconds
                    seconds = _media_seconds(self.ffmpeg, folder / file) or 20.0
            else:
                if not self.ffmpeg:
                    raise ThemeError("this PC can't use videos. Pick a picture")
                seconds = self._prepare_video(src, folder / file)
            return {"type": "video", "file": file, "params": {"loop_seconds": round(seconds or 20.0, 2)}}
        file = f"assets/{picture}.jpg"
        with Image.open(src) as im:
            im.convert("RGB").save(folder / file, "JPEG", quality=92)
        return {"type": "image", "file": file}

    def borrow_media(self, theme_id: str, from_id: str) -> dict:
        """Another theme's video or picture, copied into this theme's folder as its own. Returns the background
        entry to send back with the change."""
        folder = self._installed(theme_id)
        source = load_theme(self._installed(from_id))
        own = "own-" + secrets.token_hex(4)
        with theme_files("borrow into", folder):
            return {"ok": True, "background": self._copy_media(source, folder, own, own)}

    def edited(self, theme_id: str, change: dict) -> tuple[Path, dict]:
        """A theme's data with the owner's change applied: name, video or picture, where it sits, readout colours."""
        folder = self._installed(theme_id)
        data = json.loads((folder / "theme.json").read_text(encoding="utf-8"))
        if not isinstance(change, dict):
            raise ThemeError("no changes")
        if "name" in change:
            name = re.sub(r"\s+", " ", str(change["name"] or "")).strip()[:40]
            if not name:
                raise ThemeError("name the theme")
            data["name"] = name
        screen = data.setdefault("screen", {})
        if change.get("background") is not None:           # a video or picture `edit_media` put in this theme's folder
            new = change["background"] if isinstance(change["background"], dict) else {}
            file, kind = str(new.get("file", "")), new.get("type")
            if not OWN_MEDIA.fullmatch(file) or kind not in ("video", "image") or not (folder / file).is_file():
                raise ThemeError("video or picture not found")
            screen["background"] = {"type": kind, "file": file}
            if kind == "video":
                seconds = float((new.get("params") or {}).get("loop_seconds") or 20)
                screen["background"]["params"] = {"loop_seconds": round(max(0.5, min(MAX_CLIP_SECONDS + 1, seconds)), 2)}
        bg = screen.get("background") or {}
        if bg.get("type") in ("video", "image"):
            if "focus" in change:
                x, y = (max(0.0, min(1.0, float(v))) for v in change["focus"])
                bg["focus"] = [round(x, 3), round(y, 3)]
            if "zoom" in change:
                bg["zoom"] = round(max(1.0, min(4.0, float(change["zoom"]))), 2)
        overlay = screen.get("overlay")
        if "match" in change and isinstance(overlay, dict):
            # The clock and the dials either take their tones from the light colour (layouts.tones, the rule the
            # themes ship with) or wear the two colours the owner picks here.
            overlay["contrast"] = "auto" if change["match"] else "off"
        for key, also, alpha in (("text", "label", "EB"), ("dials", "track", "66")):
            if key not in change:
                continue
            c = str(change[key]).upper()
            if not re.fullmatch(r"#[0-9A-F]{6}", c):
                raise ThemeError("pick a color")
            if not isinstance(overlay, dict):
                raise ThemeError("These colors can't be changed")
            overlay["text" if key == "text" else "accent"] = c
            overlay[also] = c + (str(overlay.get(also) or "")[7:9] or alpha)      # the faint partner keeps its own see-through
        errs = validate(data)
        if errs:
            raise ThemeError("; ".join(errs))
        return folder, data

    def media_size(self, path: Path) -> tuple[int, int] | None:
        """Width and height of a theme's picture or video, or None when it cannot be told."""
        try:
            key = (str(path), path.stat().st_mtime_ns)
        except OSError:
            return None
        if key not in self._sizes:
            size = None
            try:
                if path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                    with Image.open(path) as im:
                        size = im.size
                elif self.ffmpeg:                        # ffmpeg's own description of the file names its size
                    m = re.search(r"Video:.*?\b(\d{2,5})x(\d{2,5})\b", self._run([self.ffmpeg, "-hide_banner", "-i", str(path)]).stderr)
                    size = (int(m.group(1)), int(m.group(2))) if m else None
            except Exception:
                size = None
            self._sizes = {key: size}                    # the one being edited is the one asked about
        return self._sizes[key]

    def room(self, theme: Theme) -> list[bool]:
        """Whether the picture can slide sideways, and up or down: it can only where it is larger than the
        screen. A picture that fills the width exactly has nowhere to go sideways until it is zoomed in."""
        bg = theme.screen.get("background") or {}
        if bg.get("type") not in ("video", "image") or not theme.root:
            return [False, False]
        if float(bg.get("zoom") or 1) > 1.001:
            return [True, True]
        size = self.media_size(Path(theme.root) / str(bg.get("file", "")))
        if not size or not size[0] or not size[1]:
            return [True, True]                          # not known: leave both levers free
        w, h = self.screen_size()
        k = (size[0] / size[1]) / (w / h)                # over 1: wider than the screen, so it is cut at the sides
        return [k > 1.004, k < 0.996]

    def preview_edit(self, theme_id: str, change: dict, color: str = "") -> dict:
        """Show a change before it is saved: the picture comes back as theme "~draft". `color` is the light
        colour being tried with it, which the clock and dials of a matching theme follow."""
        folder, data = self.edited(theme_id, change)
        self.draft = self._as_shown(Theme(data, folder))
        color = str(color or "")
        if color.lower() == "rainbow" or re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            self.draft.data["key_color"] = "rainbow" if color.lower() == "rainbow" else color.upper()
        self.draft_rev += 1
        return {"ok": True, "rev": self.draft_rev, "room": self.room(self.draft)}

    def save_edit(self, theme_id: str, change: dict) -> dict:
        with self.lock:
            folder, data = self.edited(theme_id, change)
            current = json.loads((folder / "theme.json").read_text(encoding="utf-8"))
            if data != current:
                kept = False
                try:
                    with theme_files("save", folder):
                        if CUSTOM not in (current.get("tags") or []) and not (folder / ORIGINAL).exists():
                            shutil.copyfile(folder / "theme.json", folder / ORIGINAL)       # as the PC came, to go back to
                            kept = True
                        data["version"] = int(current.get("version", 1)) + 1
                        paths.write_json(folder / "theme.json", data)
                except ThemeError:
                    if kept:                              # not changed after all: no "back to original" for it
                        (folder / ORIGINAL).unlink(missing_ok=True)
                    raise
            self.tidy_media(folder)
        return {"ok": True, "changed": data != current}

    def restore(self, theme_id: str) -> dict:
        """Back to the theme as the PC came with it."""
        with self.lock:
            folder = self._installed(theme_id)
            if not (folder / ORIGINAL).is_file():
                return {"ok": False, "errors": ["nothing to reset"]}
            data = json.loads((folder / ORIGINAL).read_text(encoding="utf-8"))
            errs = validate(data)
            if errs or data.get("id") != theme_id:
                return {"ok": False, "errors": ["can't find the original theme"]}
            with theme_files("reset", folder):
                paths.write_json(folder / "theme.json", data)      # written afresh, so the screen and every picture notice
                (folder / ORIGINAL).unlink()
            self.tidy_media(folder)
        return {"ok": True}

    @staticmethod
    def tidy_media(folder: Path) -> None:
        """Remove the owner's videos and pictures a theme no longer uses (replaced, or tried and not saved)."""
        used = set()
        for name in ("theme.json", ORIGINAL):
            data = paths.read_json(folder / name, {})
            used.add(str(((data.get("screen") or {}).get("background") or {}).get("file", "")))
        all_own = CUSTOM in (paths.read_json(folder / "theme.json", {}).get("tags") or [])
        for f in (folder / "assets").glob("*"):
            rel = f"assets/{f.name}"
            if f.is_file() and rel not in used and (all_own or OWN_MEDIA.fullmatch(rel)):
                try:
                    f.unlink()
                except OSError:
                    pass                                  # the preview still has it open: next time

    # ---- pictures ---------------------------------------------------------
    @staticmethod
    def clamp(w: int, h: int) -> tuple[int, int]:
        w, h = max(16, min(2400, w)), max(16, min(2400, h))
        while w * h > 2_400_000:
            w, h = w * 9 // 10, h * 9 // 10
        return w, h

    # What a theme's small picture in the owner's ribbon shows: a set time and sample readings. Such a picture is
    # drawn once and kept, so no theme is drawn again for a clock nobody reads at that size. Only the preview is live.
    SAMPLE_TIME = time.mktime((2026, 1, 1, 10, 10, 0, 0, 0, -1))

    def sample_values(self) -> dict:
        v = demo_values(0.0)
        if self.mode != "home":
            return v
        now = self.values()
        if now.get("weather_temp") is None:                       # no weather on the screen yet: none on its small pictures
            v = {k: x for k, x in v.items() if not k.startswith("weather_")}
        else:                                                     # sample readings, but this PC's own town and unit
            v = {**v, **{k: now[k] for k in ("weather_place", "weather_town", "weather_unit") if now.get(k)}}
        name = self.sensors.values.get("gpu_name")
        return {**v, "gpu_name": name} if name else v            # this PC's own card where it is known

    def still(self, theme: Theme, w: int, h: int, t: float, sample: bool = False) -> bytes:
        stamp = (theme.root / "theme.json").stat().st_mtime_ns if theme.root and theme is not self.draft else self.draft_rev
        # The owner's preview carries the clock, so its picture is kept for the minute it shows, not for good.
        minute = int(time.time() // 60) if self.mode == "home" and not sample else 0
        values = self.sample_values() if sample else None
        key = (theme.id, stamp, w, h, round(t, 1), theme is self.draft, str(theme.data.get("readouts")), theme.data.get("key_color"), minute,
               theme.data.get("panel_opacity"), theme.data.get("text_size"), values and (values["gpu_name"], "weather_temp" in values,
                                                            values.get("weather_town"), values.get("weather_unit")))
        if key in self.stills:
            return self.stills[key]
        disk = self._tile_path(theme, key) if sample else None
        if disk:
            try:
                data = disk.read_bytes()
                os.utime(disk)                           # in use: the trimming takes the oldest unused ones first
                with self.lock:
                    self.stills[key] = data
                return data
            except OSError:
                pass                                     # not kept yet, or unreadable: drawn below
        comp = Compositor(theme, w, h, self.ffmpeg)
        try:
            if sample:
                img = comp.bg.frame(t)
                if theme.widgets(w, h):
                    ov = render_overlay(theme, w, h, values, now=self.SAMPLE_TIME)
                    img = frost(img, ov).convert("RGBA")      # see-through panels: glass, as on the screen
                    img.alpha_composite(ov)
                    img = img.convert("RGB")
            else:
                img = comp.frame(t, demo_values(t) if self.mode == "studio" else self.values())
        finally:
            comp.close()
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=92, subsampling=0)
        with self.lock:
            if len(self.stills) > 300:                   # the minute-by-minute ones go; the samples are for keeps
                self.stills = {k: v for k, v in self.stills.items() if k[-1]}
                if len(self.stills) > 300:
                    self.stills.clear()
            self.stills[key] = buf.getvalue()
        if disk:
            self._keep_tile(disk, buf.getvalue())
        return buf.getvalue()

    def _tile_path(self, theme: Theme, key: tuple) -> Path | None:
        """Where a theme tile is kept on disk, or None when it is not kept (the editor's draft, a theme without a
        folder, any problem). The name covers everything the picture depends on: the memory key, the background
        file's size and time, and the program's version and build, so an edit or an update draws it afresh."""
        if theme is self.draft or not theme.root:
            return None
        try:
            if self._build is None:
                self._build = (__version__, updates.installed().get("serial", 0))
            bg = theme.screen.get("background") or {}
            media = None
            if bg.get("file"):
                st = theme.asset(bg["file"]).stat()
                media = (st.st_size, st.st_mtime_ns)
            name = hashlib.sha256(repr((self.mode, key, media, self._build)).encode()).hexdigest()[:32]
            return paths.home() / "cache" / "tiles" / (name + ".jpg")
        except Exception:                                # never let the cache stand in the way of a tile
            return None

    def _keep_tile(self, path: Path, data: bytes) -> None:
        """Writes a tile whole or not at all, and keeps the folder under TILE_CAP files, oldest first."""
        tmp = path.with_name(f"{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(data)
            os.replace(tmp, path)
            self._tiles_kept += 1
            if self._tiles_kept % 25 == 1:               # the first one in a run, then now and then
                files = sorted(path.parent.glob("*.jpg"), key=lambda f: f.stat().st_mtime)
                for old in files[:max(0, len(files) - TILE_CAP)]:
                    old.unlink(missing_ok=True)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    # ---- studio: editing --------------------------------------------------
    def set_draft(self, data: dict) -> dict:
        errs = validate(data)
        if errs:
            return {"ok": False, "errors": errs}
        root = None
        for base in (paths.themes_dir(), REPO_THEMES):
            if (base / data["id"] / "theme.json").is_file():
                root = base / data["id"]
                break
        self.draft = Theme(data, root)
        self.draft_rev += 1
        return {"ok": True, "rev": self.draft_rev}

    def ensure_installed(self, theme_id: str) -> Path:
        dest = paths.themes_dir() / theme_id
        if not (dest / "theme.json").is_file():
            src = REPO_THEMES / theme_id
            if not (src / "theme.json").is_file():
                raise ThemeError("theme not found")
            shutil.copytree(src, dest, dirs_exist_ok=True)
        return dest

    def save_theme(self, data: dict) -> dict:
        errs = validate(data)
        if errs:
            return {"ok": False, "errors": errs}
        dest = paths.themes_dir() / data["id"]
        if (dest / "theme.json").is_file() or (REPO_THEMES / data["id"] / "theme.json").is_file():
            current = load_theme(self.ensure_installed(data["id"]))
            same = {**current.data, "version": 0} == {**data, "version": 0}
            data = {**data, "version": current.version if same else current.version + 1}
        else:
            dest.mkdir(parents=True)
        paths.write_json(dest / "theme.json", data)
        return {"ok": True, "version": data["version"]}

    def duplicate(self, theme_id: str, name: str) -> dict:
        src = self.find(theme_id)
        base, new_id, n = slug(name), slug(name), 2
        taken = {r["id"] for r in self.theme_rows()}
        while new_id in taken:
            new_id, n = f"{base}-{n}", n + 1
        dest = paths.themes_dir() / new_id
        shutil.copytree(src.root, dest)
        data = {**src.data, "id": new_id, "name": name.strip() or new_id, "version": 1, "author": "", "license": ""}
        paths.write_json(dest / "theme.json", data)
        return {"ok": True, "id": new_id}

    def delete(self, theme_id: str) -> dict:
        folder = paths.themes_dir() / theme_id
        if not (folder / "theme.json").is_file():
            return {"ok": False, "errors": ["can't delete. It's already gone"]}
        if paths.get_state().get("active_theme") == theme_id:
            return {"ok": False, "errors": ["theme in use. Switch themes first"]}
        trash = paths.home() / "trash"
        trash.mkdir(exist_ok=True)
        self.sweep()
        dest = trash / f"{theme_id}-{int(time.time())}"                           # recoverable, not erased
        # Windows will not move a folder while a file in it is open, and the preview or the screen itself may
        # still be playing this theme's video for a moment after another theme was chosen. Wait for that.
        for _ in range(20):
            try:
                os.rename(folder, dest)
                return {"ok": True}
            except PermissionError:
                time.sleep(0.2)
            except OSError:                               # the trash is on another drive: copy, then remove
                shutil.move(str(folder), str(dest))
                return {"ok": True}
        # Still open somewhere. Its theme file can move on its own, and without it this is no longer a theme:
        # it leaves every list now, and the rest of the folder follows once it is free (`sweep`).
        dest.mkdir()
        os.replace(folder / "theme.json", dest / "theme.json")
        (folder / REMOVED).write_text(dest.name, encoding="utf-8")
        return {"ok": True}

    def sweep(self) -> None:
        """Finish removing themes whose video was still open when they were removed."""
        for mark in paths.themes_dir().glob(f"*/{REMOVED}"):
            folder, trash = mark.parent, paths.home() / "trash"
            if (folder / "theme.json").exists():          # a theme again (reinstalled): not ours to take
                mark.unlink(missing_ok=True)
                continue
            dest = trash / mark.read_text(encoding="utf-8").strip() / "rest"
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.rename(folder, dest if not dest.exists() else trash / f"{folder.name}-rest-{int(time.time())}")
            except OSError:
                pass                                      # still open: next time

    def add_asset(self, theme_id: str, name: str, blob: bytes) -> dict:
        ext = Path(name).suffix.lower()
        if ext not in MEDIA_EXT:
            return {"ok": False, "errors": [f"can't use {ext or 'this file type'} files. Pick a video or picture"]}
        folder = self.ensure_installed(theme_id) / "assets"
        folder.mkdir(exist_ok=True)
        safe = slug(Path(name).stem) + ext
        (folder / safe).write_bytes(blob)
        return {"ok": True, "file": f"assets/{safe}", "type": MEDIA_EXT[ext]}

    # ---- studio: this build ----------------------------------------------
    def build_info(self) -> dict:
        status = paths.read_json(paths.home() / "status.json", {})
        opened = {s.get("address"): s for s in status.get("screens") or []}
        screens = []
        for c in devices.detect():
            addr = c["address"].decode("ascii", "replace") if isinstance(c["address"], bytes) else str(c["address"])
            live = opened.get(addr) or {}
            screens.append({"name": c["name"], "usb": f"{c['vid']:04X}:{c['pid']:04X}", "address": addr,
                            "driver": c["driver"], "quirks": c.get("quirks") or {},
                            "key": live.get("serial") or c["driver"],      # what build.json files this screen under
                            "width": live.get("width"), "height": live.get("height"), "running": bool(live)})
        lighting = {"reachable": False, "zones": []}
        result: dict = {}

        def probe_lights():
            from ..lighting import OpenRGBLighting
            b = OpenRGBLighting(self.cfg["openrgb_host"], int(self.cfg["openrgb_port"]))
            try:
                b.connect()
                result["zones"] = b.zones()
            except Exception:
                pass
            finally:
                b.close()
        th = threading.Thread(target=probe_lights, daemon=True)
        th.start()
        th.join(3.0)
        if "zones" in result:
            lighting = {"reachable": True, "zones": result["zones"]}
        return {"screens": screens, "lighting": lighting, "agent": bool(status),
                "profile": paths.read_json(paths.home() / "build.json", {})}

    def test_card(self, address: str, quirks: dict, seconds: float = 4.0) -> dict:
        from ..cli import _test_card
        for c in devices.detect():
            addr = c["address"].decode("ascii", "replace") if isinstance(c["address"], bytes) else str(c["address"])
            if addr != address:
                continue
            try:
                dev = devices.open_device({**c, "quirks": {**(c.get("quirks") or {}), **quirks}})
            except Exception as e:
                return {"ok": False, "errors": [str(e)]}
            try:
                info = dev.info
                card = _test_card(info.width, info.height, "TEST")
                if dev.mode == "stream":
                    end = time.monotonic() + seconds
                    while time.monotonic() < end:
                        dev.send_frame(card)
                        time.sleep(0.1)
                else:
                    tmp = paths.home() / "probe.png"
                    card.save(tmp)
                    dev.set_background(tmp, "image")
                    time.sleep(seconds)
                return {"ok": True, "info": info.as_dict()}
            except Exception as e:
                return {"ok": False, "errors": [str(e)]}
            finally:
                dev.close()
        return {"ok": False, "errors": ["screen not connected. Check its cable"]}

    def save_quirks(self, usb: str, driver: str, name: str, quirks: dict) -> dict:
        vid, pid = usb.split(":")
        devices.remember(int(vid, 16), int(pid, 16), driver, name, quirks)
        return {"ok": True}

    # ---- studio: library and shipping ------------------------------------
    def library(self) -> dict:
        from ..hubclient import Hub, HubError
        self.cfg = paths.load_config()
        out = {"url": self.cfg.get("hub_url", ""), "has_token": bool(self.cfg.get("hub_token")), "reachable": False,
               "themes": {}}
        try:
            remote = {t["id"]: t for t in Hub().themes(timeout=2.5)}
        except HubError:
            return out
        out["reachable"] = True
        local = {r["id"]: r for r in self.theme_rows()}
        for tid in set(remote) | set(local):
            r, l = remote.get(tid), local.get(tid)
            if r and not l:
                sync = "library-only"
            elif l and not r:
                sync = "local-only"
            elif l["version"] > r["version"]:
                sync = "ahead"
            elif l["version"] < r["version"]:
                sync = "behind"
            else:
                sync = "same"
            out["themes"][tid] = {"sync": sync, "name": (r or l)["name"], "version": (r or l)["version"]}
        return out

    def start_job(self, kind: str, fn) -> dict:
        job_id = secrets.token_hex(6)
        job = {"id": job_id, "kind": kind, "state": "running", "log": "", "result": None}
        self.jobs[job_id] = job

        def run():
            try:
                job["result"] = fn(job)
                job["state"] = "done"
            except PermissionError as e:              # said plainly on the page, in full in the log
                note(f"{kind}: {type(e).__name__}: {e}")
                job["state"], job["log"] = "error", (job["log"] + f"\n{NO_WRITE}").strip()
            except Exception as e:
                if not isinstance(e, ThemeError):     # a ThemeError is already the owner's own words
                    note(f"{kind}: {type(e).__name__}: {e}")
                job["state"], job["log"] = "error", (job["log"] + f"\n{e}").strip()
        threading.Thread(target=run, daemon=True).start()
        return {"ok": True, "job": job_id}

    def make_payload(self, theme_id: str, extras: list[str], all_themes: bool) -> dict:
        script = REPO / "phase2" / "build_payload.ps1"
        if not script.is_file():
            return {"ok": False, "errors": ["the installer builder is only available from the project folder"]}
        self.ensure_installed(theme_id)
        args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Theme", theme_id]
        if all_themes:
            args.append("-AllThemes")
        elif extras:
            args += ["-ExtraThemes", ",".join(extras)]
        if (paths.home() / "build.json").is_file():
            args += ["-BuildProfile", str(paths.home() / "build.json")]
        if (REPO / "dist" / "RigThemeApp" / "rigthemew.exe").is_file():
            args.append("-SkipCompile")

        def run(job):
            p = subprocess.run(args, capture_output=True, text=True, cwd=REPO,
                               creationflags=0x08000000 if os.name == "nt" else 0)
            job["log"] = (p.stdout + p.stderr).strip()[-1500:]
            if p.returncode != 0:
                raise RuntimeError(f"builder exited with code {p.returncode}")
            return {"path": str(REPO / "dist" / "payload")}
        return self.start_job("payload", run)


def make_handler(app: UiApp):
    studio = app.mode == "studio"

    class Handler(BaseHTTPRequestHandler):
        server_version = f"RigThemeUI/{__version__}"

        def log_message(self, fmt, *args):
            pass

        # -- plumbing --
        def _send(self, code: int, body, ctype: str = "application/json", keep: int = 0):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", f"private, max-age={keep}" if keep else "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _local(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in ("127.0.0.1", "localhost"):
                self._send(403, {"errors": ["only works on this PC"]})
                return False
            return True

        def _q(self) -> dict:
            return {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}

        def _size(self, q: dict) -> tuple[int, int]:
            return app.clamp(int(q.get("w", 240)), int(q.get("h", 480)))

        # -- reads --
        def do_GET(self):
            if not self._local():
                return
            parts = [p for p in urlparse(self.path).path.split("/") if p]
            try:
                if not parts:
                    # The page is drawn dark or light from its first moment: the owner's choice goes into it here
                    # (empty: follow Windows), so the window never opens in one and jumps to the other.
                    page = (STATIC / f"{app.mode}.html").read_text(encoding="utf-8").replace("__TOKEN__", app.token)
                    page = page.replace("__THEME__", appearance(paths.get_state()))
                    return self._send(200, page.encode(), TYPES[".html"])
                if parts[0] == "static" and len(parts) == 2:
                    f = STATIC / parts[1]
                    allowed = studio or parts[1] in HOME_FILES      # the owner's app never serves Studio's files
                    if allowed and f.is_file() and f.suffix in TYPES and f.parent == STATIC:
                        return self._send(200, f.read_bytes(), TYPES[f.suffix])
                    return self._send(404, {"errors": ["not found"]})
                if parts[0] != "api":
                    return self._send(404, {"errors": ["not found"]})
                q = self._q()
                if parts[1:] == ["state"]:
                    return self._send(200, app.state())
                if len(parts) == 3 and parts[1] == "frame":
                    theme = app.find(parts[2])
                    w, h = self._size(q)
                    sample = q.get("p") == "1"                 # a ribbon picture: sample clock and readings, kept
                    return self._send(200, app.still(theme, w, h, float(q.get("t", 2.0)), sample), "image/jpeg", 300 if sample else 0)
                if len(parts) == 3 and parts[1] == "stream":
                    return self._stream(app.find(parts[2]), *self._size(q), min(30.0, float(q.get("fps", 15))))
                if len(parts) == 3 and parts[1] == "lights":
                    return self._lights(app.find(parts[2]), q)
                if parts[1:] == ["backgrounds"]:
                    return self._send(200, app.backgrounds())
                if len(parts) == 3 and parts[1] == "bgstill":
                    w, h = self._size(q)
                    return self._send(200, app.background_still(parts[2], w, h), "image/jpeg", 300)
                if len(parts) == 3 and parts[1] == "job":
                    job = app.jobs.get(parts[2])
                    return self._send(200 if job else 404, job or {"errors": ["task not found"]})
                if studio:
                    if len(parts) == 3 and parts[1] == "theme":
                        t = app.find(parts[2])
                        return self._send(200, {"theme": t.data, "installed": (paths.themes_dir() / t.id).is_dir()})
                    if parts[1:] == ["build"]:
                        return self._send(200, app.build_info())
                    if parts[1:] == ["library"]:
                        return self._send(200, app.library())
                self._send(404, {"errors": ["not found"]})
            except ThemeError as e:
                self._send(404, {"errors": [str(e)]})
            except ValueError:                                # a size or a time that is not a number
                self._send(400, {"errors": ["bad address"]})
            except (BrokenPipeError, ConnectionError):
                pass

        def _stream(self, theme: Theme, w: int, h: int, fps: float):
            if app.streams >= MAX_STREAMS:
                return self._send(503, {"errors": ["too many live previews"]})
            app.streams += 1
            comp = None
            try:
                # 2026-12-21 performance review: decoded at the stream's own rate (ffmpeg ran at the theme's 24 fps
                # for a 20 fps stream), and live, so the readouts are drawn on their own thread: drawn in the frame
                # loop they held a picture back 32 ms twice a second, a visible hitch.
                # fitted="use": a screen-sized copy of the video (fitted.py), when one is ready, is scaled down
                # instead of the full video being decoded.
                comp = Compositor(theme, w, h, app.ffmpeg, fps=fps, live=True, fitted="use")
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                nxt = time.monotonic()
                while not app.closing.is_set():
                    img = comp.frame(time.monotonic() - app.t0, app.values())
                    buf = io.BytesIO()
                    img.save(buf, "JPEG", quality=88, subsampling=0)
                    data = buf.getvalue()
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(data)
                                     + data + b"\r\n")
                    nxt += 1.0 / fps
                    delay = nxt - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
                    else:
                        nxt = time.monotonic()
            except (BrokenPipeError, ConnectionError, OSError, RuntimeError):
                pass                                   # the page moved on; that is how a stream ends
            finally:
                app.streams -= 1
                if comp:
                    comp.close()

        def _lights(self, theme: Theme, q: dict):
            """Server-sent events: the colours every lit thing on this PC would show right now.

            The first message says what there is to draw, {"rig": [{"kind", "what", "name", "label", "note", "lanes", "quiet"}],
            "example": bool}: one row for each fan, cooler, strimer, light strip and part with lights of its own (see
            light_rig). Every message after it is {"c": [[colours]]}, one list for each row, drawn by the same
            code that drives the real lights, so the owner sees what each effect does on each of them.
            """
            loop = float(((theme.screen.get("background") or {}).get("params") or {}).get("loop_seconds", 20))
            lighting = {"loop_seconds": loop, **theme.lighting}      # a copy: the lights loop with the video
            if "e" in q or "s" in q or "c" in q or "c2" in q:        # the owner's own effect, speed and colours on top
                lighting = with_choice(lighting, q.get("e") or None, float(q["s"]) / 100 if q.get("s") else None,
                                       q.get("c") or None, q.get("c2") or None)
            rig, styles = app.rig(), (looks.device_styles(theme_id=theme.id) if app.mode == "home" else {})
            comp = None
            try:
                if "screen" in json.dumps(lighting):
                    w, h = app.screen_size()
                    scale = 96 / max(w, h)
                    comp = Compositor(theme, max(16, int(w * scale)), max(16, int(h * scale)), app.ffmpeg)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                first = {"example": rig["example"],
                         "rig": [{"kind": w["kind"], "what": w.get("what", ""), "name": w["name"], "label": w["label"], "lanes": w.get("lanes", 1), "own": w.get("own", ""),
                                  "self": bool(w.get("self")), "quiet": bool(w.get("quiet")),
                                  "note": part_note(w["device"], lighting, styles.get(w["device"]["key"])) if "device" in w else w["note"]}
                                 for w in rig["shown"]]}
                self.wfile.write(b"data: " + json.dumps(first).encode() + b"\n\n")
                while not app.closing.is_set():
                    t = time.monotonic() - app.t0
                    screen = screen_colors(comp.frame(t, app.values()), 24) if comp else None
                    msg = {"c": rig_frame(rig, lighting, styles, t, screen)}
                    self.wfile.write(b"data: " + json.dumps(msg, separators=(",", ":")).encode() + b"\n\n")
                    self.wfile.flush()
                    time.sleep(0.06)
            except (BrokenPipeError, ConnectionError, OSError, RuntimeError):
                pass
            finally:
                if comp:
                    comp.close()

        # -- changes --
        def _drain(self, most=2 * 1024 * 1024):
            """Reads and throws away the body of a request that is refused, up to a size, so the answer
            arrives: Windows cuts a connection that is closed with unread data, answer and all."""
            try:
                left = min(int(self.headers.get("Content-Length") or 0), most)
                while left > 0:
                    chunk = self.rfile.read(min(65536, left))
                    if not chunk:
                        break
                    left -= len(chunk)
            except (OSError, ValueError):
                pass

        def do_POST(self):
            if not self._local():
                return
            if not secrets.compare_digest(self.headers.get("X-RigTheme-UI", ""), app.token):
                self._drain()
                return self._send(401, {"errors": ["please use the RigTheme window"]})
            parts = [p for p in urlparse(self.path).path.split("/") if p]
            length = int(self.headers.get("Content-Length") or 0)
            is_asset = studio and parts == ["api", "theme", "asset"]
            if parts == ["api", "theme", "make"]:
                return self._make(length)
            if parts == ["api", "theme", "media"]:
                return self._edit_media(length)
            if parts == ["api", "update", "file"]:
                return self._update_file(length)
            if parts == ["api", "lit", "film"] and not studio:
                return self._film(length)
            if length > (400 * 1024 * 1024 if is_asset else 2 * 1024 * 1024):
                return self._send(413, {"errors": ["file too large"]})
            raw = self.rfile.read(length) if length else b""
            try:
                if is_asset:
                    q = self._q()
                    return self._send(200, app.add_asset(q.get("id", ""), q.get("name", ""), raw))
                body = json.loads(raw or b"{}")
                route = "/".join(parts[1:]) if parts and parts[0] == "api" else ""
                if route == "active":
                    theme = app.find(str(body.get("id", "")))
                    if studio:
                        app.ensure_installed(theme.id)
                    paths.set_active_theme(theme.id)
                    looks.leave_own_look()                    # another look picked: no own look is in use now
                    return self._send(200, {"ok": True})
                if route == "rotate":
                    return self._send(200, {"ok": True, "rotate": looks.set_rotation(
                        body.get("on"), body.get("seconds") if "seconds" in body else None)})
                if route == "rotating":                       # screens into or out of the rotation
                    # One ("theme") or several at once ("themes": a colour's All and None): kept as one change.
                    ids = body.get("themes") if isinstance(body.get("themes"), list) else [body.get("theme", "")]
                    ids = [app.find(str(i)).id for i in ids[:200]]
                    on = bool(body.get("on"))
                    return self._send(200, {"ok": True, "skip": looks.change_rotation([] if on else ids, ids if on else [])})
                if route == "style":                          # the owner's light style for one theme
                    theme = app.find(str(body.get("theme", "")))
                    back = body.get("speed") == ""             # "" hands the speed back to the theme, as for effect and colour
                    style = looks.set_style(theme.id, body.get("effect"), None if back else body.get("speed"), body.get("color"),
                                            body.get("color2"))
                    if back:
                        style = app.forget_speed(theme.id)
                    return self._send(200, {"ok": True, "style": style})
                if route.startswith("look/"):                 # the owner's own looks, on a PC with a screen or without
                    tid = app.find(str(body.get("theme") or paths.get_state().get("active_theme", ""))).id
                    try:
                        if route == "look/save":              # what the lights show now, under a name
                            st = paths.get_state()
                            row = looks.save_own_look(body.get("name", ""), app.showing_style(tid),
                                                      looks.levels(st, tid)["light"], body.get("id") or None)
                            return self._send(200, {"ok": True, "look": row})
                        if route == "look/use":
                            row = looks.use_own_look(str(body.get("id", "")), tid)
                            return self._send(200 if row else 404, {"ok": bool(row), "look": row})
                        if route == "look/delete":
                            return self._send(200, {"ok": looks.delete_own_look(str(body.get("id", "")))})
                    except looks.LookError as e:
                        return self._send(400, {"errors": [str(e)]})
                    return self._send(404, {"errors": ["no such route"]})
                if route == "device":                         # the owner's style for one part's own lights
                    return self._send(200, {"ok": True, "style": looks.set_device_style(
                        str(body.get("device", "")), body.get("effect"), body.get("speed"), body.get("colors"),
                        brightness=body.get("brightness"))})
                if route == "readouts":                       # what the screen shows: time, weather, GPU, CPU
                    shown = layouts.chosen(body.get("shown"))
                    with paths.changing_state() as st:
                        if shown is None:                     # back to what each theme shows by itself
                            st.pop("readouts", None)
                        else:
                            st["readouts"] = shown
                    return self._send(200, {"ok": True, "shown": shown})
                if route == "weather/here":                   # where Windows puts this PC (takes a few seconds)
                    return self._send(200, {"ok": True, "here": location.here()})
                if route == "weather/find":                   # the places a typed town or ZIP could mean
                    return self._send(200, {"ok": True, "places": places.find(str(body.get("text", ""))[:80]),
                                            "lookup": places.ready()})
                if route == "weather/set":                    # the owner's choice: a place, or No weather
                    return self._send(200, {"ok": True, "weather": set_weather(body)})
                if route == "text_size":                      # how large the CPU and GPU boxes are drawn
                    size = layouts.text_size(body.get("value"))
                    with paths.changing_state() as st:
                        if size is None or size == layouts.TEXT_SIZE_DEFAULT:
                            st.pop("text_size", None)
                        else:
                            st["text_size"] = size
                    return self._send(200, {"ok": True, "value": size})
                if route == "panel_opacity":                  # how solid the panels under the readouts are
                    strength = layouts.opacity(body.get("value"))
                    with paths.changing_state() as st:
                        if strength is None:                  # back to the standard strength
                            st.pop("panel_opacity", None)
                        else:
                            st["panel_opacity"] = strength
                    return self._send(200, {"ok": True, "value": strength})
                if route == "settings":
                    # Brightness belongs to one theme: the one named, else the one showing. "" hands a level back
                    # to the PC's starting one. Only with no theme at all is the starting level itself set.
                    # While the themes rotate, a number sets the PC's level instead: every theme uses that one
                    # then (looks.levels), so a rotation never changes the brightness.
                    level = {key: body[key] if body[key] == "" else max(0, min(100, int(body[key])))
                             for key in ("screen_brightness", "light_brightness") if key in body}
                    if level:
                        tid = app.find(str(body["theme"])).id if body.get("theme") else paths.get_state().get("active_theme", "")
                        rotating = looks.rotation()["on"]
                        own = {key: value for key, value in level.items() if value == "" or not rotating}
                        if tid and own:
                            looks.set_levels(tid, screen=own.get("screen_brightness"), light=own.get("light_brightness"))
                    with paths.changing_state() as st:
                        for key, value in level.items():
                            if (not tid or rotating) and value != "":
                                st[key] = value
                        if "lights_on" in body:
                            st["lights_on"] = bool(body["lights_on"])
                        if "appearance" in body:              # the app dark or light; anything else: as Windows is
                            if body["appearance"] in APPEARANCES:
                                st["appearance"] = body["appearance"]
                            else:
                                st.pop("appearance", None)
                    return self._send(200, {"ok": True})
                if route.startswith("lit/") and not studio:   # "Add a lit part": the wizard's lights and the owner's parts
                    try:
                        if route == "lit/walk":
                            return self._send(200, app.walk(body))
                        if route == "lit/stop":
                            return self._send(200, app.walk_end())
                        if route == "lit/add":
                            return self._send(200, app.add_part(body))
                        if route == "lit/remove":
                            return self._send(200, {"ok": looks.remove_part(str(body.get("id", "")))})
                        if route == "lit/rename":
                            return self._send(200, {"ok": looks.rename_part(str(body.get("id", "")), str(body.get("name") or ""))})
                        if route == "lit/outside":          # lights on the outside of the case (Stream, outside steady)
                            return self._send(200, {"ok": looks.set_outside(str(body.get("id", "")), bool(body.get("on")))})
                        if route == "lit/self":             # lit by a controller of its own, or back on the board's list
                            return self._send(200, {"ok": looks.set_self_lit(str(body.get("id", "")), bool(body.get("on")))})
                        if route == "lit/seen":
                            return self._send(200, app.seen())
                    except ValueError as e:
                        return self._send(400, {"ok": False, "errors": [str(e)]})
                if route == "theme/remove":                   # the owner's own theme, to the recoverable trash
                    return self._send(200, app.remove_custom(str(body.get("id", ""))))
                if route == "theme/edit":                     # the owner changes a theme: try it first, then save it
                    change = body.get("change") or {}
                    if body.get("preview"):
                        return self._send(200, app.preview_edit(str(body.get("id", "")), change, str(body.get("color") or "")))
                    return self._send(200, app.save_edit(str(body.get("id", "")), change))
                if route == "theme/restore":
                    return self._send(200, app.restore(str(body.get("id", ""))))
                if route == "theme/borrow":                   # another theme's video or picture for this one
                    return self._send(200, app.borrow_media(str(body.get("id", "")), str(body.get("from", ""))))
                if route == "theme/make_from":                # a new theme from a video or picture already on this PC
                    name, source, color = str(body.get("name", "")), str(body.get("from", "")), str(body.get("color", ""))
                    return self._send(200, app.start_job("make", lambda job: app.make_theme_from(name, source, color)))
                if route == "update/install":                 # Windows installs the update that was checked
                    if not app.update_info:
                        return self._send(200, {"ok": False, "errors": ["pick the update file first"]})
                    return self._send(200, {"ok": True, "how": updates.start()})
                if route == "update/look":                    # ask the builder's website now
                    return self._send(200, app.start_job("update", lambda job: app.look_for_update()))
                if route == "update/fetch":                   # fetch what it names; checked like a chosen file
                    return self._send(200, app.start_job("update", lambda job: app.take_update(None)))
                if route == "update/online":                  # the owner's switch for the daily look
                    with paths.changing_state() as st:
                        st["update_check"] = bool(body.get("on"))
                    return self._send(200, {"ok": True})
                if route == "update/seen":
                    if body.get("opened"):                    # the page has shown the file the app was opened with
                        app.update_open = False
                    else:                                     # the owner has been told how the last update went
                        with paths.changing_state() as st:
                            st["update_seen"] = (updates.status()["last"] or {}).get("when")
                    return self._send(200, {"ok": True})
                if studio:
                    out = self._studio_post(route, body)
                    if out is not None:
                        return self._send(200, out)
                self._send(404, {"errors": ["not found"]})
            except ThemeError as e:
                self._send(200, {"ok": False, "errors": [str(e)]})
            except (ValueError, KeyError, TypeError) as e:
                self._send(400, {"ok": False, "errors": [f"bad request: {e}"]})
            except PermissionError as e:         # Windows refused a file: said plainly, in full in the log
                note(f"{urlparse(self.path).path}: {type(e).__name__}: {e}")
                self._send(200, {"ok": False, "errors": [NO_WRITE]})
            except Exception as e:               # hub errors and the like: show them, do not crash the window
                note(f"{urlparse(self.path).path}: {type(e).__name__}: {e}")
                self._send(200, {"ok": False, "errors": [str(e)]})

        def _receive(self, length: int, filename: str) -> Path | None:
            """A file sent as the request body, saved in pieces (it can be large) in a work folder of its own.
            Returns where it is, or None when it did not arrive (the answer is then already sent)."""
            if length <= 0 or length > MAX_UPLOAD:
                self._send(413, {"ok": False, "errors": ["file too large" if length else "no file was sent"]})
                return None
            work = app.incoming()
            upload = work / ("upload" + (Path(filename).suffix.lower() if Path(filename).suffix.lower() in MEDIA_EXT else ".bin"))
            try:
                left = length
                with open(upload, "wb") as f:
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 20, left))
                        if not chunk:
                            raise ConnectionError("it stopped partway. Try again")
                        f.write(chunk)
                        left -= len(chunk)
            except (OSError, ConnectionError) as e:
                app.discard(work)
                self._send(200, {"ok": False, "errors": [f"file didn't load: {e}"]})
                return None
            return upload

        def _make(self, length: int):
            """The owner's video arrives as the request body and is made into a theme."""
            q = self._q()
            name, filename, color = q.get("name", ""), q.get("file", ""), q.get("color", "")
            upload = self._receive(length, filename)
            if upload is None:
                return

            def run(job):
                try:
                    return app.make_theme(name, filename, upload, color)
                finally:
                    app.discard(upload.parent)                   # gone already when the theme was made
            self._send(200, app.start_job("make", run))

        def _film(self, length: int):
            """The owner's film of the light test arrives as the request body and is read by plain code."""
            q = self._q()
            upload = self._receive(length, q.get("file", ""))
            if upload is None:
                return

            def run(job):
                try:
                    return app.read_film(upload, _int(q.get("leds"), 1, 2000, 1))
                finally:
                    app.discard(upload.parent)
            self._send(200, app.start_job("film", run))

        def _update_file(self, length: int):
            """An update file the owner chose: checked in full, then left where Windows' installing task looks."""
            upload = self._receive(length, "update.bin")
            if upload is None:
                return

            def run(job):
                try:
                    return app.take_update(upload)
                finally:
                    app.discard(upload.parent)
            self._send(200, app.start_job("update", run))

        def _edit_media(self, length: int):
            """A new video or picture for a theme the owner is changing."""
            q = self._q()
            theme_id, filename = q.get("id", ""), q.get("file", "")
            upload = self._receive(length, filename)
            if upload is None:
                return

            def run(job):
                try:
                    return app.edit_media(theme_id, filename, upload)
                finally:
                    app.discard(upload.parent)
            self._send(200, app.start_job("media", run))

        def _studio_post(self, route: str, body: dict):
            from ..hubclient import Hub
            if route == "draft":
                return app.set_draft(body["theme"])
            if route == "theme/save":
                return app.save_theme(body["theme"])
            if route == "theme/duplicate":
                return app.duplicate(body["id"], body.get("name", ""))
            if route == "theme/delete":
                return app.delete(body["id"])
            if route == "build/profile":
                prof = paths.read_json(paths.home() / "build.json", {})
                prof.update({k: body[k] for k in ("lighting", "screens") if k in body})
                paths.write_json(paths.home() / "build.json", prof)
                return {"ok": True}
            if route == "build/test":
                return app.test_card(body["address"], body.get("quirks") or {})
            if route == "build/quirks":
                return app.save_quirks(body["usb"], body["driver"], body.get("name", "LCD"), body.get("quirks") or {})
            if route == "config":
                cfg = paths.read_json(paths.home() / "config.json", {})
                cfg["hub_url"] = str(body.get("hub_url", "")).strip().rstrip("/")
                if body.get("hub_token") is not None:
                    cfg["hub_token"] = str(body["hub_token"]).strip()
                paths.write_json(paths.home() / "config.json", cfg)
                return {"ok": True}
            if route == "library/push":
                got = Hub().push(app.ensure_installed(body["id"]))
                return {"ok": True, "version": got["version"]}
            if route == "library/pull":
                Hub().pull(body["id"])
                return {"ok": True}
            if route == "library/record":
                serial = str(body.get("serial", "")).strip()
                if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", serial):
                    return {"ok": False, "errors": ["use letters, digits, dot, dash or underscore"]}
                rec = {"theme": body.get("theme") or paths.get_state().get("active_theme", ""),
                       "extras": body.get("extras") or [],
                       "profile": paths.read_json(paths.home() / "build.json", {}),
                       "screens": [{k: v for k, v in s.items() if k != "address"} for s in app.build_info()["screens"]]}
                Hub().record_build(serial, rec)
                return {"ok": True}
            if route == "payload":
                return app.make_payload(body["theme"], body.get("extras") or [], bool(body.get("all")))
            if route == "open":
                target = {"payload": REPO / "dist" / "payload", "themes": paths.themes_dir()}.get(body.get("what"))
                if target and target.is_dir() and os.name == "nt":
                    os.startfile(target)     # noqa: S606 - fixed, whitelisted folders only
                    return {"ok": True}
                return {"ok": False, "errors": ["that folder does not exist yet"]}
            return None

    return Handler


def serve(mode: str = "home", port: int = 0) -> tuple[ThreadingHTTPServer, UiApp]:
    app = UiApp(mode)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    server.daemon_threads = True
    return server, app

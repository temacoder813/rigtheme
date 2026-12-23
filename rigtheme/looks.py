"""Colour looks and the timed rotation between them.

A look is a one-press choice: a colour name tied to a theme (screen and lights together). The rotation steps
through the looks on a timer: a new colour at every step, one screen per colour per visit. Both live in state.json, so the always-on agent does the switching and it keeps
going with the app closed.
"""
from __future__ import annotations

import re
import secrets

from . import paths

# Every screen here has the colour of its lights as its primary hue (review of 2026-12-16, owner: "make sure the
# primary hue of the screen matches the led color"). A screen that did not was taken out; the greens and the
# light pink show a re-coloured copy of their footage. Keep it that way when adding one.
# Fish School (2026-12-21) is in three looks but only for fast screens: its theme.json says fast_screens_only,
# so a slow-link screen like the Trofeo leaves it out of the app and the rotation (weight.heavy).
DEFAULT_LOOKS = [
    {"id": "green", "name": "Light green", "color": "#19E62E", "themes": ["ufo-city", "moon-cave", "turquoise-coast", "storm-coast-green",
                                                             "kelp-school-green", "fish-school-green", "aurora-ribbons-green",
                                                             "aurora-peak-green", "particle-orb-green"]},
    # The same videos with a deep, saturated green on the lights (the owner asked for both, 2026-12-12).
    # "Emerald green" on his word (2026-12-21: "#009E10 rich green", then "call it emerald green"); the id stays
    # rich-green, and the themes' folders too: installed PCs keep them in their saved state.
    {"id": "rich-green", "name": "Emerald green", "color": "#009E10",
     "themes": ["ufo-city-rich-green", "moon-cave-rich-green", "evergreen-sun", "synthwave-green",
              "kelp-school-rich-green", "fish-school-rich-green", "aurora-ribbons-rich-green", "aurora-peak-rich-green",
              "particle-orb-rich-green"]},   # Evergreen Sun: his pick, 2026-12-20
    {"id": "white", "name": "White", "color": "#FFFFFF", "themes": ["dragon-oath", "dragon-summit", "ink-dragons", "snowfall-forest", "hidden-cove", "storm-coast-white", "ice-dragon-white",
                                                          "k2-summit-white", "crochet-lace"]},
    {"id": "cyan", "name": "Light blue", "color": "#0B9DFF", "themes": ["prism-eye", "rain-gaze", "ghost-isle-cyan", "ocean-worlds", "storm-coast-cyan", "ice-dragon-cyan",
                                                            "kelp-school-cyan", "fish-school-cyan", "k2-summit-cyan"]},
    # Hidden Cove came back and Ocean Worlds joined a colour on his word (2026-12-20): "we are also missing at
    # least one theme ... an overflight of the water by a craft ... the beach with a ship".
    {"id": "blue", "name": "Blue", "color": "#0004FF", "themes": ["hyperspace", "moon-tide", "blade-gaze", "blossom-falls", "ghost-isle-blue", "synthwave-blue", "skull-emblem-blue"]},
    # Orange and Purple came with his new themes (2026-12-20): "put sunset under orange"; amethyst and synthwave "for purple".
    # A colour he names that has no look gets one, in its deepest shade unless he asks for a light one (2026-12-20):
    # "yes auto add any missing color. always use the deepest unless i askd for alight color".
    # Red and Blue are LED values picked by the owner's eye on the Trofeo's fans (2026-12-21): #FF0000 ("now its a good
    # red"; the researched #FF000F read as "deep pink") and #0004FF ("the rich blue I wanted"). Purple and Gold likewise
    # (2026-12-21): "#FF09FC is the color when i say purple" (later "update purple to this #DD00FF"), "#FFC200 this is yellow", gold first "#F55F00 is gold", then "this is gold #FF4500"; then
    # "#F00061 rich pink", "#FF2B84 light pink", "light blue should be #0B9DFF" ("regular blue good as is"),
    # "#009E10 rich green" (named emerald green) and "light green #19E62E". Every theme in a look has its look's color
    # on the lights ("make all the color updates for all the pre built themes"); the screens keep their own colors.
    # Orange last: "this is orange #FF8200". That completes his set; White and the RGB cycle are no picked colors.
    {"id": "red", "name": "Red", "color": "#FF0000", "themes": ["skull-emblem-red"]},
    {"id": "orange", "name": "Orange", "color": "#FF8200", "themes": ["sunset-shore"]},
    {"id": "purple", "name": "Purple", "color": "#DD00FF", "themes": ["amethyst-glow", "synthwave-purple", "astro-skull"]},
    {"id": "gold", "name": "Gold", "color": "#FF4500", "themes": ["gold-vortex", "event-horizon", "amber-gems-gold"]},
    # Added on his rule (2026-12-21, Amber Gems "for gold and yellow"): first a lemon yellow (#FFF000), now his #FFC200, so it is
    # clearly not Gold (then #FFC61A, an amber yellow; now his #FF4500) on the fans.
    {"id": "yellow", "name": "Yellow", "color": "#FFC200", "themes": ["amber-gems-yellow"]},
    # Pink came from a lighting fault the owner liked on the white build (2026-12-12): "look very nice with the pc".
    {"id": "pink", "name": "Light pink", "color": "#FF2B84", "themes": ["pink-bokeh", "anime-fest-light"]},
    {"id": "rich-pink", "name": "Rich pink", "color": "#F00061", "themes": ["pink-nebula", "anime-fest-rich"]},
    {"id": "rgb", "name": "RGB color cycle", "color": "rainbow", "themes": ["glow-bloom", "aurora-trees", "kaleidoscope", "kaleido-bloom"]},
]
# His earlier picks, replaced by his later ones (2026-12-21): a style saved on a PC with an old pick, a look's color
# or its second color, shows the new one ("update purple to this #DD00FF", "this is gold #FF4500", "this is orange
# #FF8200"). Read through styles() and device_styles(); what is saved stays as it is until the owner changes it.
RETIRED = {"#FF09FC": "#DD00FF", "#F55F00": "#FF4500", "#FF7A1A": "#FF8200"}


def _current(color):
    return RETIRED.get(color.upper(), color) if isinstance(color, str) else color


MIN_SECONDS, MAX_SECONDS = 10, 24 * 3600


def looks(installed=None, state: dict | None = None) -> list[dict]:
    """The looks this PC offers: config.json "looks" if the builder set any, else the four defaults.

    A colour can hold several themes ("themes", in order; the old single "theme" still works). Each row comes
    back with "themes" cut down to the installed ones and "theme" set to the first; a colour with none is left out.
    "rotating" is the part of "themes" the owner has left in the rotation (all of them until they say otherwise).
    """
    if installed is None:
        from .weight import too_heavy
        root = paths.themes_dir()
        # A theme too heavy for this PC's screen is not offered (weight.py): not in a colour, not in the rotation.
        installed = ({p.parent.name for p in root.glob("*/theme.json")} if root.is_dir() else set()) - too_heavy()
    rows = list(paths.load_config().get("looks") or DEFAULT_LOOKS)
    # Looks made for this kind of build (build.json "looks"), e.g. ones that pair a board with a graphics card.
    extra = paths.read_json(paths.home() / "build.json", {}).get("looks")
    rows += [r for r in extra if isinstance(r, dict)] if isinstance(extra, list) else []
    out_of = skipped(state)
    out, seen = [], set()
    for r in rows:
        if not isinstance(r, dict) or not r.get("id") or r["id"] in seen:
            continue
        seen.add(r["id"])
        listed = r.get("themes") if isinstance(r.get("themes"), list) else [r.get("theme")]
        have = [t for t in listed if t in installed]
        if have:
            out.append({**r, "themes": have, "theme": have[0], "rotating": [t for t in have if t not in out_of]})
    return out


def skipped(state: dict | None = None) -> set[str]:
    """The screens the owner took out of the rotation (state.json "rotation_skip")."""
    raw = (paths.get_state() if state is None else state).get("rotation_skip")
    return {str(t) for t in raw} if isinstance(raw, list) else set()


def set_in_rotation(theme_id: str, on: bool) -> list[str]:
    """Put one screen into the rotation or take it out. Returns what is out now."""
    return change_rotation([] if on else [theme_id], [theme_id] if on else [])


def change_rotation(out=(), back=()) -> list[str]:
    """Take screens out of the rotation and put others back, as one saved change. Returns what is out now."""
    with paths.changing_state() as state:
        state["rotation_skip"] = sorted((skipped(state) | set(out)) - set(back))
    return state["rotation_skip"]


def _chosen(row: dict) -> list[str]:
    """A colour's screens for stepping through: the ones left in the rotation."""
    return row["rotating"] if "rotating" in row else (row.get("themes") or [row["theme"]])


def pick(row: dict, active: str) -> str:
    """The theme a press on this colour puts on: its first, or the one after `active` when that colour is on already.

    It steps through the screens the owner left in the rotation; a colour with none left still shows its first.
    """
    have = _chosen(row) or row["themes"]
    if active in have:
        return have[(have.index(active) + 1) % len(have)]
    every = row["themes"]                          # on a screen of this colour that was taken out: the next one in
    if active in every:
        later = [t for t in every[every.index(active) + 1:] if t in have]
        return later[0] if later else have[0]
    return have[0]


def rotation(state: dict | None = None) -> dict:
    """{"on": bool, "seconds": int} as stored, with safe limits."""
    raw = (paths.get_state() if state is None else state).get("rotate") or {}
    try:
        seconds = int(raw.get("seconds", 60))
    except (TypeError, ValueError):
        seconds = 60
    return {"on": bool(raw.get("on")), "seconds": max(MIN_SECONDS, min(MAX_SECONDS, seconds))}


def set_rotation(on: bool | None = None, seconds: int | None = None) -> dict:
    with paths.changing_state() as state:
        rot = rotation(state)
        if on is not None:
            if bool(on) and not rot["on"]:
                # Switching rotation on changes nothing the owner sees: the brightness of the look showing
                # becomes the PC-wide one, which every look uses while they rotate (see levels).
                now = levels(state)
                state["light_brightness"] = now["light"]
                state["screen_brightness"] = now["screen"]
            rot["on"] = bool(on)
        if seconds is not None:
            rot["seconds"] = max(MIN_SECONDS, min(MAX_SECONDS, int(seconds)))
        state["rotate"] = rot
    return rot


def styles(state: dict | None = None) -> dict:
    """The owner's light style per theme: {theme id: {"effect": name, "speed": 0..100}}, either key optional."""
    raw = (paths.get_state() if state is None else state).get("light_styles")
    rows = {k: dict(v) for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}
    for row in rows.values():                    # an old pick of his reads as his new one (RETIRED)
        for key in ("color", "color2"):
            if key in row:
                row[key] = _current(row[key])
    return rows


def set_style(theme_id: str, effect: str | None = None, speed: int | None = None, color: str | None = None,
              color2: str | None = None) -> dict:
    """Set one theme's style. effect "" hands the effect back to the theme; None leaves it as it is.
    color is "#RRGGBB" or "rainbow" (the RGB colour cycle); "" hands the colour back to the theme.
    color2 is the look's second colour, "#RRGGBB", for the effects that take two ("" hands it back)."""
    from .lighting import BOARD, CHOICES
    with paths.changing_state() as state:
        all_ = styles(state)
        row = all_.get(theme_id, {})
        if effect is not None:
            # "board:<name>" is one of the board's own effects (lights-only PCs); the name is the board's, kept plain.
            if effect in CHOICES or re.fullmatch(re.escape(BOARD) + r"[A-Za-z0-9 ._+-]{1,40}", str(effect)):
                row["effect"] = effect
            else:
                row.pop("effect", None)
        if speed is not None:
            row["speed"] = max(0, min(100, int(speed)))
        if color is not None:
            c = str(color).strip()
            if c.lower() == "rainbow":
                row["color"] = "rainbow"
            elif re.fullmatch(r"#[0-9a-fA-F]{6}", c):
                row["color"] = c.upper()
            else:
                row.pop("color", None)
        if color2 is not None:
            c = str(color2).strip()
            if re.fullmatch(r"#[0-9a-fA-F]{6}", c):
                row["color2"] = c.upper()
            else:
                row.pop("color2", None)
        if row:
            all_[theme_id] = row
        else:
            all_.pop(theme_id, None)
        state["light_styles"] = all_
    return row


# ---- The owner's own looks (2026-12-22): "make, name, edit, save and delete your own light themes", on a PC with a
# screen or without one. A look is a light style with a name: effect, colours, speed and light brightness, saved as
# they were showing. Using one puts its style on the theme showing (set_style, set_levels); the screen is untouched.
OWN_LOOKS_MAX = 24
OWN_NAME_MAX = 24


class LookError(ValueError):
    """A look that cannot be saved; the message is for the owner."""


def _look_row(row) -> dict | None:
    """A saved look as it may be used, or None when it is not one."""
    from .lighting import BOARD, CHOICES
    if not isinstance(row, dict) or not re.fullmatch(r"own-[0-9a-f]{8}", str(row.get("id", ""))):
        return None
    name = " ".join(str(row.get("name", "")).split())[:OWN_NAME_MAX]
    if not name:
        return None
    out = {"id": row["id"], "name": name}
    effect = str(row.get("effect", ""))
    if effect in CHOICES or re.fullmatch(re.escape(BOARD) + r"[A-Za-z0-9 ._+-]{1,40}", effect):
        out["effect"] = effect
    c = str(row.get("color", "")).strip()
    if c.lower() == "rainbow":
        out["color"] = "rainbow"
    elif re.fullmatch(r"#[0-9a-fA-F]{6}", c):
        out["color"] = c.upper()
    c2 = str(row.get("color2", "")).strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", c2):
        out["color2"] = c2.upper()
    for key in ("speed", "light"):
        v = _level(row.get(key))
        if v is not None:
            out[key] = v
    return out


def own_looks(state: dict | None = None) -> list[dict]:
    """The owner's saved looks, oldest first."""
    state = paths.get_state() if state is None else state
    rows = state.get("own_looks")
    return [r for r in (_look_row(x) for x in (rows if isinstance(rows, list) else [])) if r][:OWN_LOOKS_MAX]


def save_own_look(name: str, style: dict, light=None, look_id: str | None = None) -> dict:
    """Save a look: a new one (look_id None) or a saved one again, under its name and with the style given.
    Raises LookError with a plain message when the name is empty or taken, or there is no room for a new one."""
    name = " ".join(str(name or "").split())
    if not name:
        raise LookError("Type a name first")
    if len(name) > OWN_NAME_MAX:
        raise LookError(f"Use {OWN_NAME_MAX} characters or fewer")
    with paths.changing_state() as state:
        rows = own_looks(state)
        if look_id is not None and not any(r["id"] == look_id for r in rows):
            raise LookError("That look was deleted")
        if any(r["name"].lower() == name.lower() and r["id"] != look_id for r in rows):
            raise LookError("That name is taken")
        if look_id is None and len(rows) >= OWN_LOOKS_MAX:
            raise LookError(f"You can save up to {OWN_LOOKS_MAX} looks. Delete one first.")
        row = _look_row({**{k: v for k, v in (style or {}).items() if k in ("effect", "color", "color2", "speed")},
                         "light": light, "name": name, "id": look_id or "own-" + secrets.token_hex(4)})
        rows = [row if r["id"] == row["id"] else r for r in rows] + ([] if look_id else [row])
        state["own_looks"] = rows
        state["own_look"] = row["id"]
    return row


def leave_own_look() -> None:
    """No look of the owner's own is in use now. RigTheme 0.3.2 kept, on a PC with no screen, the lights of the
    colour theme under an own look ("own_under"); one it left in state.json is put back here, once."""
    with paths.changing_state() as state:
        state.pop("own_look", None)
        under = state.pop("own_under", None)
        if not (isinstance(under, dict) and under.get("theme")):
            return
        tid = under["theme"]
        styles_ = state.get("light_styles") if isinstance(state.get("light_styles"), dict) else {}
        if isinstance(under.get("style"), dict) and under["style"]:
            styles_[tid] = dict(under["style"])
        else:
            styles_.pop(tid, None)
        state["light_styles"] = styles_
        all_ = _own_levels(state)
        lv = dict(all_.get(tid, {}))
        if _level(under.get("light")) is None:
            lv.pop("light", None)
        else:
            lv["light"] = _level(under["light"])
        if lv:
            all_[tid] = lv
        else:
            all_.pop(tid, None)
        state["theme_levels"] = all_


def delete_own_look(look_id: str) -> bool:
    """Delete a saved look; False when there is none by that id."""
    with paths.changing_state() as state:
        rows = own_looks(state)
        keep = [r for r in rows if r["id"] != look_id]
        state["own_looks"] = keep
        gone = state.get("own_look") == look_id
    if gone:                               # the one in use: as when another is picked
        leave_own_look()
    return len(keep) != len(rows)


def use_own_look(look_id: str, theme_id: str) -> dict | None:
    """Put a saved look's style and light brightness on a theme (the one showing). None when there is no such look.
    The same on every PC (the owner, 2026-12-22: "its one flow")."""
    row = next((r for r in own_looks() if r["id"] == look_id), None)
    if row is None:
        return None
    set_style(theme_id, row.get("effect", ""), None, row.get("color", ""), row.get("color2", ""))
    with paths.changing_state() as state:
        styles_ = state.get("light_styles") if isinstance(state.get("light_styles"), dict) else {}
        mine = styles_.get(theme_id)
        if isinstance(mine, dict):
            if "speed" in row:
                mine["speed"] = row["speed"]
            else:
                mine.pop("speed", None)
            if mine:
                styles_[theme_id] = mine
            else:
                styles_.pop(theme_id, None)
        elif "speed" in row:
            styles_[theme_id] = {"speed": row["speed"]}
        state["light_styles"] = styles_
        state["own_look"] = look_id
    if "light" in row:                     # as the settings route does: while the themes rotate, the PC's level
        if rotation()["on"]:
            with paths.changing_state() as state:
                state["light_brightness"] = row["light"]
        else:
            set_levels(theme_id, light=row["light"])
    return row


def _level(value) -> int | None:
    """A brightness as 0..100, or None when it is no number."""
    if isinstance(value, bool):
        return None
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError, OverflowError):
        return None


def _own_levels(state: dict) -> dict:
    """{theme id: {"screen": 0..100, "light": 0..100}} as stored, only what is sound."""
    raw = state.get("theme_levels")
    out = {}
    for tid, row in (raw.items() if isinstance(raw, dict) else ()):
        row = {k: _level(row.get(k)) for k in ("screen", "light")} if isinstance(row, dict) else {}
        row = {k: v for k, v in row.items() if v is not None}
        if row:
            out[tid] = row
    return out


# The screen's brightness when the owner never set one: the panel at full (the owner, 2026-12-21: "lets make sure
# the default is 100 and the screen runs at 100 when that is the setting"). Until then the app showed 85 while the
# screen ran at the theme's own 100: two sources. levels() is now the one both the app and the screen read.
SCREEN_DEFAULT = 100


def pc_screen(state: dict) -> int:
    """The PC-wide screen brightness: the owner's, or SCREEN_DEFAULT when never set."""
    v = _level(state.get("screen_brightness"))
    return SCREEN_DEFAULT if v is None else v


def levels(state: dict | None = None, theme_id: str | None = None) -> dict:
    """{"screen": 0..100, "light": 0..100} for ONE look (the one showing unless theme_id names another): its own
    when the owner set one, else the PC-wide screen_brightness / light_brightness (100 when never set). What the app
    shows on its sliders and what the screen and the lights are given, both.

    While the looks rotate, every look uses the PC-wide levels and a look's own are left alone: a rotation never
    changes the brightness. (Owner, 2026-12-16: "each time it rotates the brightness is reset back to 72 ... so
    that rotation doesn't set the brightness".) A look's own levels count again once rotation is off."""
    state = paths.get_state() if state is None else state
    own = {} if rotation(state)["on"] else _own_levels(state).get(theme_id or state.get("active_theme", ""), {})
    light = _level(state.get("light_brightness"))
    return {"screen": own.get("screen", pc_screen(state)),
            "light": own.get("light", 100 if light is None else light)}


def set_levels(theme_id: str, screen=None, light=None) -> dict:
    """Set one look's own brightness. None leaves a value as it is; "" hands it back to the PC-wide one; a number
    is clamped to 0..100. An empty row is removed from "theme_levels". Returns the look's own row ({} when it has
    none)."""
    if not theme_id:
        return {}
    with paths.changing_state() as state:
        all_ = _own_levels(state)
        row = all_.get(theme_id, {})
        for key, value in (("screen", screen), ("light", light)):
            if value is None:
                continue
            if value == "":
                row.pop(key, None)
            elif _level(value) is not None:
                row[key] = _level(value)
        if row:
            all_[theme_id] = row
        else:
            all_.pop(theme_id, None)
        state["theme_levels"] = all_
    return row


# ---- parts the owner plugged into a light header after the PC was built ("Add a lit part" in the app) ----
# What a lit part can be. A cooler is a part of its own; a strimer (a power cable with light guides side by
# side) is not a strip, and comes in two sorts: the graphics card's and the motherboard's 24-pin one. A strip is
# a case strip or an RGB strip. (Owner, 2026-12-15: "id like to have a cooler as a standalone part. so should
# strimer be a standalone part from case strip or rgb strip. strimers can be GPU and Motherboard".)
PART_KINDS = ("fan", "cooler", "gpu_strimer", "board_strimer", "strip")
RING_KINDS = ("fan", "cooler")                    # rings of lights: driven as fans are; the others as strips
STRIMER_KINDS = ("gpu_strimer", "board_strimer")
MOST_PARTS = 24
MOST_LEDS = 2000          # on one header
MOST_LANES = 12
# A fan or cooler part may be several fans in one place sharing a run of lights, evenly and in light order: the
# owner thinks of the fans by where they sit (2026-12-21: "instead of 1-10, we should have exhaust fan as a unit,
# the 3 bottom fans as a unit, the 3 side fans as a unit and the 3 aio fans as a unit"). One part, one style.
MOST_FANS = 12
# A loose part hangs on no header RigTheme can count lights on (a board that runs its own effects): it is there
# for the picture and its name. When no light count is given the picture draws it with these.
LOOSE_LEDS = {"fan": 12, "cooler": 16, "gpu_strimer": 108, "board_strimer": 120, "strip": 20}
LOOSE_LANES = {"gpu_strimer": 4, "board_strimer": 6}      # light guides side by side, when no count is given either


def part_kind(kind, name: str = "") -> str | None:
    """One of PART_KINDS for what a row calls its kind, or None. "cable" is the word used before strimers were
    told apart (2026-12-15): it is read as the motherboard's strimer when its name says so (24-pin, board, ATX),
    else as the graphics card's."""
    kind = str(kind or "")
    if kind == "cable":
        return "board_strimer" if re.search(r"24|board|atx", str(name or ""), re.I) else "gpu_strimer"
    return kind if kind in PART_KINDS else None


def _name(value) -> str:
    """A part's name as it is kept: spaces squeezed, 40 letters at most."""
    return " ".join(str(value or "").split())[:40]


def _whole(value, low: int, high: int, default: int | None = None) -> int:
    """A whole number held to low..high; the default (or ValueError when there is none) for what is no number."""
    try:
        if isinstance(value, bool):
            raise TypeError
        return max(low, min(high, int(round(float(value)))))
    except (TypeError, ValueError, OverflowError):
        if default is None:
            raise ValueError("a number is missing") from None
        return default


def _part(row) -> dict:
    """One own part, checked and held to its limits (without an id). ValueError when it cannot be one.

    A part hangs on a light header of a device, or on none at all (a loose part: device and zone both empty,
    start 0). One of the two alone is no part.

    A loose part may be "self_lit": its lights are run by a controller of its own (a case hub with a button, a
    remote), not by RigTheme and not by the board. It is on the list so the picture shows the whole PC, and shows
    it honestly: such a part is drawn gray, never in the theme's color. (Owner, 2026-12-20, on a case whose hub
    takes no signal from the board: "lets just adjust to this case/motherboard situation and make sure rigtheme
    is flexible in that regard going forward".) A part on a header is run by RigTheme and cannot be marked."""
    if not isinstance(row, dict):
        raise ValueError("not a part")
    kind = part_kind(row.get("kind"), row.get("name"))
    if kind is None:
        raise ValueError("a part is a fan, a cooler, a strimer (graphics card or motherboard) or a strip")
    device, zone = (str(row.get(k) or "").strip()[:120] for k in ("device", "zone"))
    if bool(device) != bool(zone):
        raise ValueError("a part hangs on a light header of a device, or on none")
    loose = not device
    self_lit = bool(row.get("self_lit"))
    if self_lit and not loose:
        raise ValueError("a part on a light header is run by RigTheme: only a part on no header can have a controller of its own")
    start = 0 if loose else _whole(row.get("start"), 0, MOST_LEDS - 1, 0)
    leds, lanes = row.get("leds"), row.get("lanes")
    if loose and leds in (None, ""):                     # only the picture needs a count: a usual one for its kind
        leds = LOOSE_LEDS[kind]
        if lanes in (None, ""):
            lanes = LOOSE_LANES.get(kind)
    # A fan and a cooler are one ring each (a cooler's own fans are fans of their own in the list). Several fans in
    # one place are one part with "fans": that many rings sharing its lights (MOST_FANS).
    lanes = 1 if kind in RING_KINDS else _whole(lanes, 1, MOST_LANES, 1)
    fans = _whole(row.get("fans"), 1, MOST_FANS, 1) if kind in RING_KINDS else 1
    # The lights in one ring, where the builder counted them: fans on a hub that copies one signal to each fan
    # share lights 0..ring-1, so the part's lights are that many rings in turn (0: the lights split evenly by fans).
    ring = _whole(row.get("ring"), 0, MOST_LEDS, 0) if kind in RING_KINDS else 0
    if loose and row.get("leds") in (None, "") and fans > 1:
        leds = LOOSE_LEDS[kind] * fans                   # the usual count for each of its fans
    snake = row.get("serpentine")
    # A part on the outside of the case (the Trofeo's light bars). On "Stream, outside steady" it holds the look's
    # second colour while the parts inside stream. The owner (2026-12-21): "the fans and aio and ram (internal
    # components) are streaming while the 3 4 bar strips are steady blue", then "stream while outside is fixe".
    outside = bool(row.get("outside"))
    # Lights of other parts this one shows too, as [first light, how many] on its header: a hub or splitter that
    # sends one signal on to two parts (the Trofeo's bars repeat the fans' and frames' lights 0-19). Its own lights
    # are start..start+leds; these are shared, so only the part's own lights can be styled (see shared).
    also = []
    for run in row.get("also") or [] if not loose else []:
        try:
            a, n = int(run[0]), int(run[1])
        except (TypeError, ValueError, IndexError, KeyError):
            raise ValueError("a part's shared lights are [first light, how many]") from None
        if a < 0 or n < 1 or a + n > MOST_LEDS:
            raise ValueError("a part's shared lights are off its header")
        also.append([a, n])
    return {"kind": kind, "device": device, "zone": zone, "start": start,
            "leds": _whole(leds, 1, MOST_LEDS - start),
            "lanes": lanes, "fans": fans, "ring": ring, "reverse": bool(row.get("reverse")),
            # side-by-side light guides wired as one chain fold back and forth unless the owner says otherwise
            "serpentine": kind not in RING_KINDS and lanes > 1 and (True if snake is None else bool(snake)),
            "name": _name(row.get("name")), "self_lit": self_lit, "outside": outside,
            **({"also": also[:MOST_ALSO]} if also else {})}


MOST_ALSO = 4


def _runs(p: dict, own_only: bool) -> list[tuple[int, int]]:
    runs = [(p["start"], p["start"] + p["leds"])]
    return runs if own_only else runs + [(a, a + n) for a, n in p.get("also") or []]


def shared(parts: list[dict] | None = None) -> dict[str, list[str]]:
    """The parts that cannot be set on their own, each with the names of the parts whose lights change with it.

    The owner (2026-12-21): "we should disable parts that we cannot control seperately in the part list menu, only
    show parts you can control by themselves". A part's own lights (start..start+leds on its header) can be set
    alone only if no other part lights any of them: not another part on the same lights (two parts kept on one
    run of lights: copies of one signal), not a part that shows them too through a hub or splitter (its "also").
    Fans copying one signal kept as ONE part ("fans": 7, the lights of one ring) are one part, set as one.
    A part with no header is run by no one here and is never offered. So, the Trofeo: "Case fans" (0-11) and
    "Case fan frames" (12-19) also light the bars' top (the bars' "also" 0-19), so both are shared; "Case bars"
    (20-119), "AIO strip" and "AIO fans" are each alone."""
    rows = own_parts() if parts is None else parts
    out: dict[str, list[str]] = {}
    for p in rows:
        if not p.get("zone"):
            continue
        mine = _runs(p, True)
        with_ = [q.get("name") or q["kind"] for q in rows if q is not p and q.get("zone") and
                 (q["device"], q["zone"]) == (p["device"], p["zone"]) and
                 any(a < d and c < b for a, b in mine for c, d in _runs(q, False))]
        if with_:
            out[p["id"]] = with_
    return out


def set_also(part_id: str, runs: list) -> bool:
    """Say which lights of other parts one part also shows (see _part "also"); [] for none. False when there is
    no part with that id; ValueError for runs off its header."""
    with paths.changing_state() as state:
        rows = own_parts(state)
        row = next((r for r in rows if r["id"] == part_id), None)
        if row is None:
            return False
        fixed = _part({**row, "also": runs})
        row.pop("also", None)
        row.update({k: v for k, v in fixed.items() if k == "also"})
        state["own_parts"] = rows
    return True


def own_parts(state: dict | None = None) -> list[dict]:
    """The lit parts of this PC, in the order they were added: [{"id", "kind", "device", "zone", "start",
    "leds", "lanes", "fans", "reverse", "serpentine", "name", "self_lit"}]. Read strictly: a row that is not sound is
    left out. A part on a header is kept by its device's name, the header's name, its first light and its count,
    never by where the lighting server lists the header, so it stays put across restarts and updates."""
    raw = (paths.get_state() if state is None else state).get("own_parts")
    out, seen = [], set()
    for row in raw if isinstance(raw, list) else ():
        try:
            part = _part(row)
        except ValueError:
            continue
        pid = row.get("id")
        if isinstance(pid, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,24}", pid) and pid not in seen:
            seen.add(pid)
            out.append({"id": pid, **part})
    return out[:MOST_PARTS]


def add_part(row: dict) -> dict:
    """Keep one more part. The row is checked and held to its limits and gets a new short "id"; the stored row
    comes back. ValueError for an unknown kind, no device or header, no light count, or more than MOST_PARTS."""
    part = _part(row)
    with paths.changing_state() as state:
        rows = own_parts(state)
        if len(rows) >= MOST_PARTS:
            raise ValueError(f"no more than {MOST_PARTS} added parts")
        taken = {r["id"] for r in rows}
        pid = secrets.token_hex(3)
        while pid in taken:
            pid = secrets.token_hex(3)
        part = {"id": pid, **part}
        state["own_parts"] = rows + [part]
    return part


def rename_part(part_id: str, name: str) -> bool:
    """Give one added part another name (kept as add_part keeps it). Its id and its place in the list stay.
    False when there is none with that id."""
    with paths.changing_state() as state:
        rows = own_parts(state)
        row = next((r for r in rows if r["id"] == part_id), None)
        if row is None:
            return False
        row["name"] = _name(name)
        state["own_parts"] = rows
    return True


def set_outside(part_id: str, on: bool) -> bool:
    """Say whether one part's lights are on the outside of the case (see _part "outside"). False when there is
    none with that id."""
    with paths.changing_state() as state:
        rows = own_parts(state)
        row = next((r for r in rows if r["id"] == part_id), None)
        if row is None:
            return False
        row["outside"] = bool(on)
        state["own_parts"] = rows
    return True


def set_self_lit(part_id: str, on: bool) -> bool:
    """Say whether one loose part is lit by a controller of its own (see _part). False when there is none with
    that id; ValueError for a part on a light header."""
    with paths.changing_state() as state:
        rows = own_parts(state)
        row = next((r for r in rows if r["id"] == part_id), None)
        if row is None:
            return False
        if on and row["zone"]:
            raise ValueError("a part on a light header is run by RigTheme: only a part on no header can have a controller of its own")
        row["self_lit"] = bool(on)
        state["own_parts"] = rows
    return True


def remove_part(part_id: str) -> bool:
    """Take one added part away. False when there is none with that id."""
    with paths.changing_state() as state:
        rows = own_parts(state)
        kept = [r for r in rows if r["id"] != part_id]
        if len(kept) == len(rows):
            return False
        state["own_parts"] = kept
    return True


def device_styles(state: dict | None = None, theme_id: str | None = None) -> dict:
    """The owner's style for each light device that has effects of its own (a graphics card, memory...) on ONE
    look: the one showing (state "active_theme") unless theme_id names another.
    {device key: {"effect": "own:<its effect>" or "draw:<RigTheme's>", "speed": 0..100, "colors": [...]}}.

    Kept per look (state.json "part_styles": {theme id: {device key: style}}), like a look's own style. For a
    few hours on 2026-12-14 it was one style for every look ("device_styles"): the owner set his card for the
    RGB look and it then spoiled every other look, so that key is no longer read."""
    st = paths.get_state() if state is None else state
    every = st.get("part_styles")
    raw = every.get(str(theme_id or st.get("active_theme") or "")) if isinstance(every, dict) else None
    out = {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}
    for row in out.values():                     # an old pick of his reads as his new one (RETIRED)
        if isinstance(row.get("colors"), list):
            row["colors"] = [_current(c) for c in row["colors"]]
    # A part that cannot be set on its own (see shared) keeps no style of its own: it shows what the look shows,
    # so a style kept from before can neither linger on its lights nor be offered in the app.
    for pid in shared(own_parts(st)):
        out.pop("part:" + pid, None)
    return out


def set_device_style(key: str, effect: str | None = None, speed: int | None = None, colors: list | None = None,
                     theme_id: str | None = None, brightness: int | str | None = None) -> dict:
    """Set one device's style on one look (the one showing unless theme_id names another). effect "" hands it
    back to what the look asks of it, or to what the other lights do; None leaves it as it is.
    colors is a list of "#RRGGBB" (as many as the effect takes), ["rainbow"], or [] for the look's own.

    A part the owner added on a light header ("Bottom fans") is styled the same way under the key "part:<its id>"
    (lighting.PART). A header has no effects of its own, so such a part takes RigTheme's patterns only
    ("draw:<name>"), and it alone takes a brightness, 0..100, which dims that part and nothing else ("" or None:
    as the look; None leaves it as it is)."""
    from .lighting import CHOICES, DRAW, MANY, OWN, PART
    key = str(key)
    if not re.fullmatch(r"[^\x00-\x1f]{1,120}", key):
        raise ValueError("no such light device")
    group = key.startswith(PART)
    with paths.changing_state() as state:
        look = str(theme_id or state.get("active_theme") or "")
        all_ = device_styles(state, look)
        row = all_.get(key, {})
        if effect is not None:
            e = str(effect)
            # The name after "own:" is the device's own word for its effect; it is only ever compared with the
            # names the device reports, never shown as markup or run.
            if (re.fullmatch(re.escape(OWN) + r"[A-Za-z0-9 ._+()/&'-]{1,40}", e) and not group) or (e.startswith(DRAW) and e[len(DRAW):] in CHOICES):
                row["effect"] = e
            else:
                row.pop("effect", None)
        if speed is not None:
            row["speed"] = max(0, min(100, int(speed)))
        if group and brightness is not None:
            if brightness == "":
                row.pop("brightness", None)
            else:
                row["brightness"] = _whole(brightness, 0, 100)
        if colors is not None:
            kept = []
            for c in colors if isinstance(colors, list) else []:
                c = str(c).strip()
                if c.lower() == "rainbow":
                    kept = ["rainbow"]
                    break
                if re.fullmatch(r"#[0-9a-fA-F]{6}", c):
                    kept.append(c.upper())
            if kept:
                row["colors"] = kept[:MANY]
            else:
                row.pop("colors", None)
        if row:
            all_[key] = row
        else:
            all_.pop(key, None)
        every = state.get("part_styles") if isinstance(state.get("part_styles"), dict) else {}
        if all_:
            every[look] = all_
        else:
            every.pop(look, None)
        state["part_styles"] = every
        state.pop("device_styles", None)                     # the one-for-every-look style of 2026-12-14
    return row


def rotation_at(state: dict | None = None) -> dict:
    """{look id: theme id}: the screen each colour showed on the rotation's last visit (state.json "rotation_at")."""
    raw = (paths.get_state() if state is None else state).get("rotation_at")
    return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}


def played(state: dict | None = None) -> dict:
    """{theme id: stamp}: when the rotation last had each screen on, as a rising count (state.json "played")."""
    raw = (paths.get_state() if state is None else state).get("played")
    return {str(k): int(v) for k, v in raw.items() if isinstance(v, (int, float))} if isinstance(raw, dict) else {}


def _longest_unplayed(row: dict, last: dict, stamps: dict) -> str:
    """A colour's screen that has gone longest without playing: one never played first, then the oldest stamp;
    a tie goes to the colour's own order. (Owner, 2026-12-20: "each time picking a video for that theme [that]
    hasnt been played the longest ... if you run out of videos to play, start again at the first one.")
    Before any stamps exist (a PC that just took this update) the screen each colour showed last still counts as
    played, so the colours go on from where they were instead of all starting over."""
    have = _chosen(row) or row["themes"]
    if not any(t in stamps for t in have):
        return pick(row, last.get(row["id"], ""))
    seen = {**{t: 0 for t in last.values()}, **stamps}
    return min(have, key=lambda t: (seen.get(t, -1), have.index(t)))


def _look_of(theme_id: str, rows: list[dict]) -> int | None:
    """Where in `rows` the colour is that holds this screen; None when no colour does."""
    return next((i for i, r in enumerate(rows) if theme_id in (r.get("themes") or [r["theme"]])), None)


def next_theme(active: str, rows: list[dict], last: dict | None = None, stamps: dict | None = None) -> str | None:
    """The rotation's next screen: every step goes to the next COLOUR, and a colour shows ONE screen per visit.

    (Owner, 2026-12-16: "each color can play up to a minute since it might have many themes. we need the color
    switching every 12 seconds, so play just one theme per color.") A colour with several screens left in the
    rotation shows the one that has gone longest without playing (`stamps`: {theme id: count}; see
    _longest_unplayed), so all of them get their turn, one new one each time round. A colour with no screen left in the rotation is passed over. With one colour only,
    the rotation steps through that colour's screens. The first colour when `active` is in no look.
    """
    last = last if isinstance(last, dict) else {}
    stamps = stamps if isinstance(stamps, dict) else {}
    ring = [r for r in rows if _chosen(r)]              # the colours that have a screen in the rotation
    if not ring:
        return None
    at = _look_of(active, rows)
    later = [] if at is None else [r for r in rows[at + 1:] if _chosen(r)]
    row = later[0] if later else ring[0]
    here = at is not None and row is rows[at]           # the only colour left is the one showing: step inside it
    nxt = pick(row, active) if here else _longest_unplayed(row, last, stamps)
    return None if nxt == active else nxt


def step_rotation(nxt: str, rows: list[dict] | None = None) -> None:
    """Put the rotation's next screen on, and note for both colours the screen each showed last: the one that
    was on (also when the owner picked it by hand) and the one coming on."""
    rows = looks() if rows is None else rows
    with paths.changing_state() as state:
        at = rotation_at(state)
        for tid in (state.get("active_theme", ""), nxt):
            i = _look_of(tid, rows)
            if i is not None:
                at[rows[i]["id"]] = tid
        state["rotation_at"] = {r["id"]: at[r["id"]] for r in rows if r["id"] in at}
        # Stamp the screen going off and the one coming on, so the next visit to each colour can pick the screen
        # that has gone longest without playing. Screens no colour holds any more drop out of the list.
        stamps, now = played(state), max(played(state).values(), default=0)
        for tid in (state.get("active_theme", ""), nxt):
            if _look_of(tid, rows) is not None:
                now += 1
                stamps[tid] = now
        keep = {t for r in rows for t in r.get("themes") or [r["theme"]]}
        state["played"] = {t: n for t, n in stamps.items() if t in keep}
        state["active_theme"] = nxt


class Rotator:
    """Decides when the agent should move to the next look. tick() is cheap; call it every loop."""

    def __init__(self):
        self._key = None        # (rotation on, active theme) the timer was started for
        self._since = 0.0

    def tick(self, now: float, state: dict | None = None, rows: list[dict] | None = None) -> str | None:
        state = paths.get_state() if state is None else state
        rot, active = rotation(state), state.get("active_theme", "")
        key = (rot["on"], active)
        if key != self._key:                    # switched on, or the look changed (by anyone): start counting again
            self._key, self._since = key, now
            return None
        if not rot["on"] or now - self._since < rot["seconds"]:
            return None
        self._since = now
        return next_theme(active, looks(state=state) if rows is None else rows, rotation_at(state), played(state))

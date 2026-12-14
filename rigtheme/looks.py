"""Colour looks and the timed rotation between them.

A look is a one-press choice: a colour name tied to a theme (screen and lights together). The rotation steps
through the looks on a timer. Both live in state.json, so the always-on agent does the switching and it keeps
going with the app closed.
"""
from __future__ import annotations

import re

from . import paths

DEFAULT_LOOKS = [
    {"id": "green", "name": "Light green", "color": "#62E66C", "themes": ["ufo-city", "moon-cave", "atlantis-green"]},
    # The same three videos with a deep, saturated green on the lights (the owner asked for both, 2026-12-12).
    {"id": "rich-green", "name": "Rich green", "color": "#0B9E26",
     "themes": ["ufo-city-rich-green", "moon-cave-rich-green", "atlantis-rich-green"]},
    {"id": "white", "name": "White", "color": "#FFFFFF", "themes": ["dragon-oath", "dragon-summit", "ink-dragons", "snowfall-forest", "hidden-cove", "ghost-isle-white"]},
    {"id": "cyan", "name": "Light blue", "color": "#45C4FF", "themes": ["prism-eye", "rain-gaze", "ghost-isle-cyan", "atlantis-cyan"]},
    {"id": "blue", "name": "Blue", "color": "#1438FF", "themes": ["hyperspace", "moon-tide", "blade-gaze", "blossom-falls", "ghost-isle-blue"]},
    {"id": "gold", "name": "Gold", "color": "#FFC61A", "themes": ["amber-nebula", "gold-vortex", "event-horizon"]},
    # Pink came from a lighting fault the owner liked on the white build (2026-12-12): "look very nice with the pc".
    {"id": "pink", "name": "Light pink", "color": "#FF9CCB", "themes": ["pink-bokeh"]},
    {"id": "rich-pink", "name": "Rich pink", "color": "#F0288C", "themes": ["pink-nebula"]},
    {"id": "rgb", "name": "RGB colour cycle", "color": "rainbow", "themes": ["glow-bloom", "aurora-trees"]},
]
MIN_SECONDS, MAX_SECONDS = 10, 24 * 3600


def looks(installed=None, state: dict | None = None) -> list[dict]:
    """The looks this PC offers: config.json "looks" if the builder set any, else the four defaults.

    A colour can hold several themes ("themes", in order; the old single "theme" still works). Each row comes
    back with "themes" cut down to the installed ones and "theme" set to the first; a colour with none is left out.
    "rotating" is the part of "themes" the owner has left in the rotation (all of them until they say otherwise).
    """
    if installed is None:
        root = paths.themes_dir()
        installed = {p.parent.name for p in root.glob("*/theme.json")} if root.is_dir() else set()
    rows = paths.load_config().get("looks") or DEFAULT_LOOKS
    out_of = skipped(state)
    out = []
    for r in rows:
        if not isinstance(r, dict) or not r.get("id"):
            continue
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
            rot["on"] = bool(on)
        if seconds is not None:
            rot["seconds"] = max(MIN_SECONDS, min(MAX_SECONDS, int(seconds)))
        state["rotate"] = rot
    return rot


def styles(state: dict | None = None) -> dict:
    """The owner's light style per theme: {theme id: {"effect": name, "speed": 0..100}}, either key optional."""
    raw = (paths.get_state() if state is None else state).get("light_styles")
    return {k: dict(v) for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}


def set_style(theme_id: str, effect: str | None = None, speed: int | None = None, color: str | None = None) -> dict:
    """Set one theme's style. effect "" hands the effect back to the theme; None leaves it as it is.
    color is "#RRGGBB" or "rainbow" (the RGB colour cycle); "" hands the colour back to the theme."""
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
        if row:
            all_[theme_id] = row
        else:
            all_.pop(theme_id, None)
        state["light_styles"] = all_
    return row


def next_theme(active: str, rows: list[dict]) -> str | None:
    """The theme after `active` across every colour's chosen screens, wrapping; the first when `active` is in no look.

    A screen the owner took out of the rotation is passed over; from such a screen the rotation moves on to the
    next one that is in.
    """
    every = [t for r in rows for t in (r.get("themes") or [r["theme"]])]
    order = [t for r in rows for t in _chosen(r)]
    if not order:
        return None
    if active in order:
        nxt = order[(order.index(active) + 1) % len(order)]
    elif active in every:
        later = [t for t in every[every.index(active) + 1:] if t in order]
        nxt = later[0] if later else order[0]
    else:
        nxt = order[0]
    return None if nxt == active else nxt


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
        return next_theme(active, looks() if rows is None else rows)

"""The way from 0.3.x's state.json, which has no format number, to format 1.

It drops what is dead and fills in what 0.3.2 let be missing. A value of the wrong kind stays as it is, so the reader
names it, and a null counts as missing.
"""
from __future__ import annotations

import re
from typing import Final, cast, get_args

from rigtheme.core.document import DocumentError, Fields, JsonObject, Problem
from rigtheme.core.parts import MOST_FANS, PartKind, usual_lanes, usual_lights

MOST_PLACE_NAME: Final = 60                    # where 0.3.2's app cut a name; its command line did not

_DEAD: Final = ("note", "device_styles", "identify", "light_test", "light_walk", "lights_hold")
_BOARD_EFFECT: Final = "board:"                # how a motherboard's own effect was kept
_KINDS: Final = get_args(PartKind)
_RING_KINDS: Final = ("fan", "cooler")
_BOARD_STRIMER_NAME: Final = "24|board|atx"    # a "cable" with such a name is the motherboard's


def from_0_to_1(document: JsonObject) -> tuple[JsonObject, tuple[Problem, ...]]:
    """A 0.3.x state.json as format 1 has it, with no problems; the document given is not changed."""
    upgraded = document
    for step in (_drop_dead, _put_back_own_under, _stamp_visited, _drop_board_effects, _fill_parts, _fill_weather,
                 _fill_sections):
        upgraded = step(upgraded)
    return upgraded, ()


def _drop_dead(document: JsonObject) -> JsonObject:
    kept = _without(document, *_DEAD)
    walk = kept.get("lit_walk")
    if isinstance(walk, dict):
        kept["lit_walk"] = _without(walk, "this_time")
    return kept


def _put_back_own_under(document: JsonObject) -> JsonObject:
    """The style and light level 0.3.2 kept aside under an own look become the theme's again."""
    kept = _without(document, "own_under")
    under = document.get("own_under")
    theme = under.get("theme") if isinstance(under, dict) else None
    if not isinstance(under, dict) or not isinstance(theme, str) or not theme:
        return kept
    style = under.get("style")
    kept = _with_entry(_without(kept, "own_look"), "light_styles", theme, None if style == {} else style)
    return _with_light(kept, theme, under.get("light"))


def _stamp_visited(document: JsonObject) -> JsonObject:
    """A theme the rotation had shown, by the older record of it, counts as played before every stamped one."""
    kept = _without(document, "rotation_at")
    visited = document.get("rotation_at")
    played = document.get("played")
    if not isinstance(visited, dict) or (played is not None and not isinstance(played, dict)):
        return kept
    stamps = {theme: 0 for theme in visited.values() if isinstance(theme, str) and theme}
    if stamps:
        kept["played"] = {**stamps, **(played or {})}
    return kept


def _drop_board_effects(document: JsonObject) -> JsonObject:
    kept = dict(document)
    styles = document.get("light_styles")
    if isinstance(styles, dict):
        kept["light_styles"] = {theme: _without_board_effect(style) for theme, style in styles.items()}
    looks = document.get("own_looks")
    if isinstance(looks, list):
        kept["own_looks"] = [_without_board_effect(look) for look in looks]
    return kept


def _fill_parts(document: JsonObject) -> JsonObject:
    parts = document.get("own_parts")
    if not isinstance(parts, list):
        return document
    return {**document, "own_parts": [_filled_part(part) if isinstance(part, dict) else part for part in parts]}


def _fill_weather(document: JsonObject) -> JsonObject:
    weather = document.get("weather")
    if not isinstance(weather, dict):
        return document
    filled = _filled(weather, {"unit": "F"})
    place = filled.get("place")
    if isinstance(place, str):
        filled["place"] = place[:MOST_PLACE_NAME]
    if filled.get("lat") is not None and filled.get("off") is not True:    # no weather has no place to complete
        filled = _filled(filled, {"place": ""})
        if filled.get("from") != "windows":
            filled["from"] = "typed"
    return {**document, "weather": filled}


def _fill_sections(document: JsonObject) -> JsonObject:
    kept = dict(document)
    for key, unset in (("rotate", {"on": False, "seconds": 60}), ("seen_lit", {"devices": [], "headers": {}})):
        section = document.get(key)
        if isinstance(section, dict):
            kept[key] = _filled(section, unset)
    walk = document.get("lit_walk")
    if isinstance(walk, dict) and walk.get("done") is None:    # it says nothing of any device: never asked
        del kept["lit_walk"]
    return kept


def _filled_part(part: JsonObject) -> JsonObject:
    counted = _with_usual_lights(_renamed(part))
    filled = _filled(counted, {
        "name": "", "device": "", "zone": "", "start": 0, "lanes": 1, "fans": 1, "ring": 0,
        "reverse": False, "outside": False, "self_lit": False, "also": [],
    })
    folds = filled.get("kind") not in _RING_KINDS and _whole(filled["lanes"], 2) is not None
    return _without_big_ring(_filled(filled, {"serpentine": folds}))


def _renamed(part: JsonObject) -> JsonObject:
    """The part with its name's spaces squeezed, and a "cable" told apart as one of the two strimers."""
    changed = dict(part)
    name = part.get("name")
    if isinstance(name, str):
        changed["name"] = " ".join(name.split())
    if part.get("kind") == "cable":
        board = isinstance(name, str) and re.search(_BOARD_STRIMER_NAME, name, re.IGNORECASE)
        changed["kind"] = "board_strimer" if board else "gpu_strimer"
    return changed


def _with_usual_lights(part: JsonObject) -> JsonObject:
    """A part on no header that nobody counted gets the usual count for its kind."""
    kind = part.get("kind")
    fans = _whole(_filled(part, {"fans": 1})["fans"], 1, MOST_FANS)
    uncounted = part.get("device") in (None, "") and part.get("leds") is None
    if not uncounted or kind not in _KINDS or fans is None:
        return part
    known = cast(PartKind, kind)
    return _filled(part, {"leds": usual_lights(known, fans), "lanes": usual_lanes(known)})


def _without_big_ring(part: JsonObject) -> JsonObject:
    ring, leds = _whole(part.get("ring"), 0), _whole(part.get("leds"), 0)
    if ring is not None and leds is not None and ring > leds:
        return {**part, "ring": 0}
    return part


def _without_board_effect(style: object) -> object:
    if isinstance(style, dict):
        effect = style.get("effect")
        if isinstance(effect, str) and effect.startswith(_BOARD_EFFECT):
            return _without(style, "effect")
    return style


def _with_light(document: JsonObject, theme: str, light: object) -> JsonObject:
    """`document` with `light` as the theme's light level, or without one when it is None."""
    levels = document.get("theme_levels")
    entry = levels.get(theme) if isinstance(levels, dict) else None
    if entry is not None and not isinstance(entry, dict):
        return document
    own = entry or {}
    changed = _without(own, "light") if light is None else {**own, "light": light}
    return _with_entry(document, "theme_levels", theme, changed or None)


def _with_entry(document: JsonObject, key: str, name: str, value: object) -> JsonObject:
    """`document` with `value` at `name` in the mapping under `key`; None takes the entry away."""
    held = document.get(key)
    if held is not None and not isinstance(held, dict):
        return document
    changed = _without(held or {}, name) if value is None else {**(held or {}), name: value}
    if not changed and key not in document:
        return document
    return {**document, key: changed}


def _filled(values: JsonObject, unset: JsonObject) -> JsonObject:
    """`values` with each of `unset` that it has no value for."""
    return {**values, **{key: value for key, value in unset.items() if values.get(key) is None}}


def _without(values: JsonObject, *keys: str) -> JsonObject:
    return {key: value for key, value in values.items() if key not in keys}


def _whole(value: object, low: int, high: int | None = None) -> int | None:
    """The whole number `value` is, when it is one from `low` to `high`, else None."""
    try:
        return Fields({"it": value}).whole("it", low, high)
    except DocumentError:                      # the value stays as it is, and the reader names it
        return None

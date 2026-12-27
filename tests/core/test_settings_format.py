"""state.json format 1: what is written reads back, and a bad value costs that value only (S8-AC-002, 003, 006)."""
import copy
import json
from typing import Any, get_args

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from rigtheme.core.color import RAINBOW, Color
from rigtheme.core.document import (
    DocumentError,
    NewerFormatError,
    names_nothing,
    over_limit,
    twice,
    unknown_key,
    unusable,
)
from rigtheme.core.parts import Header, Part, PartKind, Run
from rigtheme.core.rotation import RotationSettings
from rigtheme.core.settings import (
    PANEL_OPACITIES,
    READOUTS,
    TEXT_SIZES,
    Place,
    SeenLights,
    Settings,
    Weather,
)
from rigtheme.core.settings_format import read_settings, settings_document
from rigtheme.core.styles import (
    ChosenEffect,
    DeviceEffect,
    DrawnEffect,
    Levels,
    LightStyle,
    OwnLook,
    PartStyle,
    looks_name,
)


def _part(part_id, **changes):
    part = {"id": part_id, "kind": "strip", "name": "Bars", "device": "Board", "zone": "ARGB 1", "start": 0,
            "leds": 20, "lanes": 1, "fans": 1, "ring": 0, "reverse": False, "serpentine": False, "outside": False,
            "self_lit": False, "also": []}
    return {**part, **changes}


def _look(number, name, **changes):
    return {"id": f"own-{number:08x}", "name": name, **changes}


# Every key of format 1, the town made up.
BASE: dict[str, object] = {
    "schema": 1,
    "active_theme": "moon-cave",
    "appearance": "light",
    "screen_brightness": 80,
    "light_brightness": 60,
    "theme_levels": {"moon-cave": {"screen": 40, "light": 50}, "ufo-city": {"light": 30}},
    "light_styles": {"moon-cave": {"effect": "static", "color": "#19E62E", "color2": "#DD00FF", "speed": 70},
                     "ufo-city": {"color": "rainbow"}},
    "own_looks": [_look(1, "Warm", effect="pulse", color="#000000", speed=1, light=2), _look(2, "Cold", speed=3)],
    "own_look": "own-00000002",
    "own_parts": [_part("p1"), _part("p2", device="", zone="")],
    "part_styles": {"moon-cave": {"GPU 0": {"effect": "own:Wave", "speed": 30, "colors": ["#FF0000"]},
                                  "part:p1": {"effect": "draw:pulse", "brightness": 40}}},
    "rotate": {"on": True, "seconds": 90},
    "rotation_skip": ["a-theme", "b-theme"],
    "played": {"moon-cave": 3, "ufo-city": 1},
    "readouts": ["time", "gpu"],
    "panel_opacity": 55,
    "text_size": 110,
    "weather": {"unit": "C", "lat": 40.5, "lon": -75.25, "place": "Alderbrook", "from": "windows"},
    "lights_on": False,
    "lights_delay": 2.5,
    "seen_lit": {"devices": ["GPU 0", "Mouse"], "headers": {"Board\nARGB 1": 24, "Board\nARGB 2": 8}},
    "left_alone": ["Keyboard", "Mouse"],
    "lit_walk": {"done": ["GPU 0", "Mouse"]},
    "tray_told": True,
    "update_check": False,
    "update_seen": "1765000000.5",
}
GONE = object()                                # a change that takes the key away


def _holder(document: Any, place):
    for key in place[:-1]:
        document = document[key]
    return document, place[-1]


def _changed(place, value):
    """BASE with `value` at `place`, or with nothing there when `value` is GONE."""
    document = copy.deepcopy(BASE)
    holder, key = _holder(document, place)
    if value is GONE:
        if isinstance(holder, list) or key in holder:
            del holder[key]
    else:
        holder[key] = copy.deepcopy(value)
    return document


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=5),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=5), inner, max_size=3),
    max_leaves=8,
)
NAMES = st.text(min_size=1, max_size=120)      # a theme's id, a device's key
REPLACED = (Color(0xFF, 0x09, 0xFC), Color(0xF5, 0x5F, 0), Color(0xFF, 0x7A, 0x1A))    # read as their successors
COLORS = st.builds(Color, st.integers(0, 255), st.integers(0, 255), st.integers(0, 255)).filter(
    lambda color: color not in REPLACED)
LEVEL = st.none() | st.integers(0, 100)
EFFECTS = st.sampled_from(get_args(ChosenEffect))
STYLES = st.builds(LightStyle, effect=st.none() | EFFECTS, color=st.none() | COLORS | st.just(RAINBOW),
                   color2=st.none() | COLORS, speed=LEVEL)
DRAWN = st.builds(DrawnEffect, EFFECTS)
OWN = st.builds(DeviceEffect, st.from_regex(r"[A-Za-z0-9 ._+()/&'-]{1,40}", fullmatch=True))
PART_COLORS = st.just(RAINBOW) | st.lists(COLORS, max_size=7).map(tuple)
DEVICE_STYLES = st.dictionaries(
    NAMES.filter(lambda key: not key.startswith("part:")),
    st.builds(PartStyle, effect=st.none() | DRAWN | OWN, speed=LEVEL, colors=PART_COLORS), max_size=2)
OWN_PART_STYLES = st.dictionaries(
    st.text(max_size=8).map("part:{}".format),
    st.builds(PartStyle, effect=st.none() | DRAWN, speed=LEVEL, colors=PART_COLORS, brightness=LEVEL), max_size=2)
PART_STYLES = st.builds(lambda devices, parts: {**devices, **parts}, DEVICE_STYLES, OWN_PART_STYLES)
OWN_LOOKS = st.lists(
    st.builds(OwnLook, id=st.from_regex(r"own-[0-9a-f]{8}", fullmatch=True),
              name=st.text(min_size=1, max_size=24).map(looks_name).filter(bool), style=STYLES, light=LEVEL),
    max_size=3, unique_by=(lambda look: look.id, lambda look: look.name.casefold()),
).map(tuple)
LINE = st.text(st.characters(exclude_categories=("Cc", "Cs", "Zl", "Zp")), min_size=1, max_size=120)


@st.composite
def _parts(draw):
    kind = draw(st.sampled_from(get_args(PartKind)))
    rings = kind in ("fan", "cooler")
    header = draw(st.none() | st.builds(Header, LINE, LINE))
    leds = draw(st.integers(1, 2000))
    lanes = 1 if rings else draw(st.integers(1, 12))
    runs = st.integers(0, 1999).flatmap(lambda first: st.builds(Run, st.just(first), st.integers(1, 2000 - first)))
    return Part(
        id=draw(st.from_regex(r"[A-Za-z0-9_-]{1,24}", fullmatch=True)), kind=kind,
        name=" ".join(draw(st.text(max_size=40)).split()), header=header,
        start=0 if header is None else draw(st.integers(0, 2000 - leds)), leds=leds, lanes=lanes,
        fans=draw(st.integers(1, 12)) if rings else 1, ring=draw(st.integers(0, leds)) if rings else 0,
        reverse=draw(st.booleans()), serpentine=lanes >= 2 and draw(st.booleans()), outside=draw(st.booleans()),
        self_lit=header is None and draw(st.booleans()),
        also=() if header is None else tuple(draw(st.lists(runs, max_size=4))),
    )


PLACES_ON_EARTH = st.builds(Place, name=st.text(max_size=60), latitude=st.floats(-90, 90),
                            longitude=st.floats(-180, 180), found_by=st.sampled_from(["windows", "typed"]))
SEEN = st.builds(
    SeenLights, devices=st.frozensets(NAMES, max_size=3),
    headers=st.dictionaries(
        st.builds(Header, *[st.text(st.characters(exclude_characters="\n"), max_size=8)] * 2),
        st.integers(0, 2000), max_size=3),
)


@st.composite
def _settings(draw):
    """Settings that keep the rules the reader puts a file right by."""
    looks = draw(OWN_LOOKS)
    return Settings(
        active_theme=draw(st.none() | NAMES),
        appearance=draw(st.sampled_from([None, "dark", "light"])),
        everywhere=draw(st.builds(Levels, LEVEL, LEVEL)),
        theme_levels=draw(st.dictionaries(NAMES, st.builds(Levels, LEVEL, LEVEL), max_size=2)),
        light_styles=draw(st.dictionaries(NAMES, STYLES, max_size=2)),
        own_looks=looks,
        own_look=draw(st.sampled_from([None, *(look.id for look in looks)])),
        parts=tuple(draw(st.lists(_parts(), max_size=3, unique_by=lambda part: part.id))),
        part_styles=draw(st.dictionaries(NAMES, PART_STYLES, max_size=2)),
        rotation=draw(st.builds(RotationSettings, st.booleans(), st.integers(10, 86_400))),
        taken_out=draw(st.frozensets(NAMES, max_size=3)),
        played=draw(st.dictionaries(NAMES, st.integers(0), max_size=3)),
        readouts=draw(st.none() | st.sets(st.sampled_from(READOUTS)).map(
            lambda chosen: tuple(readout for readout in READOUTS if readout in chosen))),
        panel_opacity=draw(st.none() | st.sampled_from(PANEL_OPACITIES)),
        text_size=draw(st.none() | st.sampled_from(TEXT_SIZES)),
        weather=draw(st.builds(Weather, st.sampled_from(["F", "C"]),
                               st.none() | st.just("off") | PLACES_ON_EARTH)),
        lights_on=draw(st.booleans()),
        lights_delay=draw(st.floats(0, 5)),
        seen_lights=draw(st.none() | SEEN),
        left_alone=draw(st.frozensets(NAMES, max_size=3)),
        asked_devices=draw(st.none() | st.frozensets(NAMES, max_size=3)),
        tray_told=draw(st.booleans()),
        update_check=draw(st.booleans()),
        update_seen=draw(st.none() | st.text(max_size=8)),
    )


@example(Settings())
@example(Settings(readouts=(), asked_devices=frozenset(), seen_lights=SeenLights(frozenset(), {})))
@given(_settings())
def test_settings_round_trip(settings):
    written = settings_document(settings)
    assert written["schema"] == 1
    for document in (written, json.loads(json.dumps(written))):
        read = read_settings(document)
        assert (read.settings, read.problems) == (settings, ())


DEFAULTED = "the default is used"
LEFT = "left out"
UNKNOWN = "not known; left out"
LONG = "k" * 121
CUT = "k" * 60 + "..."                         # as a path shows a long key
HEADER = ("seen_lit", "headers", "Board\nARGB 1")
HEADER_PATH = "seen_lit.headers.Board ARGB 1"
GPU = ("part_styles", "moon-cave", "GPU 0")
OWN_PART = ("part_styles", "moon-cave", "part:p1")
STYLE = ("light_styles", "moon-cave")
STYLE_PATH = "light_styles.moon-cave"


def _bad(place, value, path, without, ending):
    return place, value, (path,), without, ending


def _top(key, value):
    """A top-level key with a bad value: the default is used."""
    return _bad((key,), value, key, (key,), DEFAULTED)


def _field(place, value, path):
    """A field or an entry with a bad value, left out by itself."""
    return _bad(place, value, path, place, LEFT)


def _section(place, value, path):
    """A bad value that costs the whole section it is in."""
    return _bad(place, value, path, place[:1], DEFAULTED)


def _fine(place, value):
    return place, value, (), None, ""


# (the place changed, its value, the paths of the problems, what the file then reads as without, how the text ends)
VALUES = {
    "theme-long": _top("active_theme", "7319" * 31),
    "theme-empty": _top("active_theme", ""),
    "theme-longest": _fine(("active_theme",), "m" * 120),
    "theme-past": _top("active_theme", "m" * 121),
    "theme-null": _fine(("active_theme",), None),
    "appearance": _top("appearance", "7319"),
    "screen-brightness": _top("screen_brightness", 7319),
    "screen-brightness-yes": _top("screen_brightness", True),
    "screen-brightness-none": _fine(("screen_brightness",), 0),
    "light-brightness": _top("light_brightness", -7319),
    "light-brightness-full": _fine(("light_brightness",), 100),
    "levels-text": _top("theme_levels", "7319"),
    "levels-entry": _field(("theme_levels", "moon-cave"), "7319", "theme_levels.moon-cave"),
    "levels-field": _field(("theme_levels", "moon-cave", "screen"), 7319, "theme_levels.moon-cave.screen"),
    "levels-light": _field(("theme_levels", "moon-cave", "light"), "7319", "theme_levels.moon-cave.light"),
    "levels-unknown": _bad(("theme_levels", "moon-cave", "glow"), 7319, "theme_levels.moon-cave.glow",
                           ("theme_levels", "moon-cave", "glow"), UNKNOWN),
    "levels-long-theme": _field(("theme_levels", LONG), {"light": 1}, f"theme_levels.{CUT}"),
    "levels-longest-theme": _fine(("theme_levels", "k" * 120), {"light": 1}),
    "styles-list": _top("light_styles", ["7319"]),
    "style-entry": _field(STYLE, "7319", STYLE_PATH),
    "style-effect": _field((*STYLE, "effect"), "7319", f"{STYLE_PATH}.effect"),
    "style-board-effect": _field((*STYLE, "effect"), "board:7319", f"{STYLE_PATH}.effect"),
    "style-color": _field((*STYLE, "color"), "7319", f"{STYLE_PATH}.color"),
    "style-color2": _field((*STYLE, "color2"), "rainbow", f"{STYLE_PATH}.color2"),
    "style-speed": _field((*STYLE, "speed"), 7319, f"{STYLE_PATH}.speed"),
    "style-unknown": _bad((*STYLE, "glow"), "7319", f"{STYLE_PATH}.glow", (*STYLE, "glow"), UNKNOWN),
    "looks-text": ((("own_looks",)), "7319", ("own_looks", "own_look"), ("own_looks",), LEFT),
    "look-entry": _field(("own_looks", 0), "7319", "own_looks[0]"),
    "look-id": _bad(("own_looks", 0, "id"), "7319", "own_looks[0].id", ("own_looks", 0), LEFT),
    "look-name": _bad(("own_looks", 0, "name"), "7319" * 7, "own_looks[0].name", ("own_looks", 0), LEFT),
    "look-effect": _field(("own_looks", 0, "effect"), "7319", "own_looks[0].effect"),
    "look-color": _field(("own_looks", 0, "color"), "7319", "own_looks[0].color"),
    "look-light": _field(("own_looks", 0, "light"), 7319, "own_looks[0].light"),
    "look-unknown": _bad(("own_looks", 0, "glow"), "7319", "own_looks[0].glow", ("own_looks", 0, "glow"), UNKNOWN),
    "own-look-number": _top("own_look", 7319),
    "own-look-gone": _bad(("own_look",), "own-7319aaaa", "own_look", ("own_look",), LEFT),
    "parts-object": _top("own_parts", {"a": "7319"}),
    "part-entry": _field(("own_parts", 0), "7319", "own_parts[0]"),
    "part-field": _bad(("own_parts", 0, "start"), "7319", "own_parts[0].start", ("own_parts", 0), LEFT),
    "part-rule": _bad(("own_parts", 0, "leds"), 7319, "own_parts[0]", ("own_parts", 0), LEFT),
    "part-unknown": _bad(("own_parts", 0, "glow"), "7319", "own_parts[0].glow", ("own_parts", 0, "glow"), UNKNOWN),
    "part-styles-text": _top("part_styles", "7319"),
    "part-styles-theme": _field(("part_styles", "moon-cave"), "7319", "part_styles.moon-cave"),
    "part-styles-long-theme": _field(("part_styles", LONG), {}, f"part_styles.{CUT}"),
    "part-style-entry": _field(GPU, "7319", "part_styles.moon-cave.GPU 0"),
    "part-style-long-key": _field(("part_styles", "moon-cave", LONG), {}, f"part_styles.moon-cave.{CUT}"),
    "part-style-effect": _field((*GPU, "effect"), "7319", "part_styles.moon-cave.GPU 0.effect"),
    "part-style-speed": _field((*GPU, "speed"), 7319, "part_styles.moon-cave.GPU 0.speed"),
    "part-style-colors": _field((*GPU, "colors"), ["7319"], "part_styles.moon-cave.GPU 0.colors"),
    "part-style-unknown": _bad((*GPU, "glow"), "7319", "part_styles.moon-cave.GPU 0.glow", (*GPU, "glow"), UNKNOWN),
    "device-brightness": _field((*GPU, "brightness"), 73, "part_styles.moon-cave.GPU 0.brightness"),
    "device-brightness-none": _field((*GPU, "brightness"), 0, "part_styles.moon-cave.GPU 0.brightness"),
    "played-no-theme": _field(("played", ""), 1, "played."),
    "own-part-own-effect": _field((*OWN_PART, "effect"), "own:7319", "part_styles.moon-cave.part:p1.effect"),
    "rotate-text": _top("rotate", "7319"),
    "rotate-on": _section(("rotate", "on"), 1, "rotate.on"),
    "rotate-on-gone": _section(("rotate", "on"), GONE, "rotate.on"),
    "rotate-seconds": _section(("rotate", "seconds"), "7319", "rotate.seconds"),
    "rotate-seconds-yes": _section(("rotate", "seconds"), True, "rotate.seconds"),
    "rotate-unknown": _bad(("rotate", "glow"), "7319", "rotate.glow", ("rotate", "glow"), UNKNOWN),
    "skip-text": _top("rotation_skip", "7319"),
    "skip-entry": _field(("rotation_skip", 0), 7319, "rotation_skip[0]"),
    "played-list": _top("played", ["7319"]),
    "played-entry": _field(("played", "moon-cave"), "7319", "played.moon-cave"),
    "played-under": _field(("played", "moon-cave"), -1, "played.moon-cave"),
    "played-yes": _field(("played", "moon-cave"), True, "played.moon-cave"),
    "played-never": _fine(("played", "moon-cave"), 0),
    "readouts-text": _top("readouts", "7319"),
    "readout-entry": _field(("readouts", 0), "7319", "readouts[0]"),
    "opacity": _top("panel_opacity", "7319"),
    "opacity-yes": _top("panel_opacity", True),
    "text-size": _top("text_size", "7319"),
    "text-size-no": _top("text_size", False),
    "weather-text": _top("weather", "7319"),
    "unit": _section(("weather", "unit"), "7319", "weather.unit"),
    "unit-gone": _section(("weather", "unit"), GONE, "weather.unit"),
    "latitude-most": _fine(("weather", "lat"), 90),
    "latitude-least": _fine(("weather", "lat"), -90),
    "latitude-over": _section(("weather", "lat"), 90.1, "weather.lat"),
    "latitude-under": _section(("weather", "lat"), -90.1, "weather.lat"),
    "latitude-no": _section(("weather", "lat"), False, "weather.lat"),
    "latitude-gone": _section(("weather", "lat"), GONE, "weather.lat"),
    "longitude-most": _fine(("weather", "lon"), 180),
    "longitude-least": _fine(("weather", "lon"), -180),
    "longitude-over": _section(("weather", "lon"), 180.1, "weather.lon"),
    "longitude-under": _section(("weather", "lon"), -180.1, "weather.lon"),
    "longitude-gone": _section(("weather", "lon"), GONE, "weather.lon"),
    "place-longest": _fine(("weather", "place"), "p" * 60),
    "place-empty": _fine(("weather", "place"), ""),
    "place-past": _section(("weather", "place"), "p" * 57 + "7319", "weather.place"),
    "place-gone": _section(("weather", "place"), GONE, "weather.place"),
    "from": _section(("weather", "from"), "7319", "weather.from"),
    "off-number": _section(("weather", "off"), 7319, "weather.off"),
    "weather-unknown": _bad(("weather", "glow"), "7319", "weather.glow", ("weather", "glow"), UNKNOWN),
    "lights-on": _top("lights_on", 0),
    "lights-on-null": _fine(("lights_on",), None),
    "delay-none": _fine(("lights_delay",), 0),
    "delay-most": _fine(("lights_delay",), 5),
    "delay-over": _top("lights_delay", 5.1),
    "delay-under": _top("lights_delay", -0.1),
    "delay-no": _top("lights_delay", False),
    "seen-text": _top("seen_lit", "7319"),
    "seen-devices": _section(("seen_lit", "devices"), "7319", "seen_lit.devices"),
    "seen-device": _section(("seen_lit", "devices", 0), 7319, "seen_lit.devices[0]"),
    "seen-headers": _section(("seen_lit", "headers"), ["7319"], "seen_lit.headers"),
    "count-none": _fine(HEADER, 0),
    "count-most": _fine(HEADER, 2000.0),
    "count-past": _section(HEADER, 2001, HEADER_PATH),
    "count-under": _section(HEADER, -1, HEADER_PATH),
    "count-fraction": _section(HEADER, 1.5, HEADER_PATH),
    "count-yes": _section(HEADER, True, HEADER_PATH),
    "header-one-line": _section(("seen_lit", "headers", "Board"), 1, "seen_lit.headers.Board"),
    "header-three-lines": _section(("seen_lit", "headers", "a\nb\nc"), 1, "seen_lit.headers.a b c"),
    "seen-unknown": _bad(("seen_lit", "glow"), "7319", "seen_lit.glow", ("seen_lit", "glow"), UNKNOWN),
    "left-alone-text": _top("left_alone", "7319"),
    "left-alone-entry": _field(("left_alone", 1), "", "left_alone[1]"),
    "walk-text": _top("lit_walk", "7319"),
    "walk-done-text": _section(("lit_walk", "done"), "7319", "lit_walk.done"),
    "walk-done-gone": _section(("lit_walk", "done"), GONE, "lit_walk.done"),
    "walk-done-entry": _field(("lit_walk", "done", 0), 7319, "lit_walk.done[0]"),
    "walk-unknown": _bad(("lit_walk", "this_time"), ["7319"], "lit_walk.this_time", ("lit_walk", "this_time"),
                         UNKNOWN),
    "tray-told": _top("tray_told", 1),
    "update-check": _top("update_check", 0),
    "update-seen-list": _top("update_seen", ["7319"]),
    "update-seen-yes": _top("update_seen", True),
    "update-seen-endless": _top("update_seen", float("inf")),
    "update-seen-empty": _fine(("update_seen",), ""),
    "unknown": _bad(("sparkles",), "7319", "sparkles", ("sparkles",), UNKNOWN),
    "unknown-null": _bad(("sparkles",), None, "sparkles", ("sparkles",), UNKNOWN),
}


@pytest.mark.parametrize(("place", "value", "paths", "without", "ending"), VALUES.values(), ids=VALUES)
def test_one_bad_value_costs_one_value(place, value, paths, without, ending):
    document = _changed(place, value)
    before = copy.deepcopy(document)
    read = read_settings(document)
    assert tuple(problem.path for problem in read.problems) == paths
    assert document == before
    if paths:
        assert read.problems[-1].text.endswith(ending)
        assert not any("7319" in problem.text for problem in read.problems)
        assert read.settings == read_settings(_changed(without, GONE)).settings


PART_IDS = [f"p{number}" for number in range(25)]
LOOKS = [_look(number, f"Look {number}") for number in range(25)]


def _ids(records):
    return [record.id for record in records]


def _weather_with(**changes):
    return {"weather": {"unit": "C", "lat": 1, "lon": 2, "place": "Alderbrook", "from": "typed", **changes}}


def _seconds(seconds):
    return {"rotate": {"on": False, "seconds": seconds}}


# (what the file holds, what is looked at, what it is, the problems)
LIMITS = {
    "parts-25": ({"own_parts": [_part(name) for name in PART_IDS]}, lambda s: _ids(s.parts), PART_IDS[:24],
                 (over_limit("own_parts[24]", 24),)),
    "part-id-twice": ({"own_parts": [_part("a"), _part("a", leds=3), _part("b")]},
                      lambda s: [(part.id, part.leds) for part in s.parts], [("a", 20), ("b", 20)],
                      (twice("own_parts[1]"),)),
    "looks-25": ({"own_looks": LOOKS}, lambda s: _ids(s.own_looks), [look["id"] for look in LOOKS[:24]],
                 (over_limit("own_looks[24]", 24),)),
    "look-past-limit-in-use": ({"own_looks": LOOKS, "own_look": LOOKS[24]["id"]}, lambda s: s.own_look, None,
                               (over_limit("own_looks[24]", 24), names_nothing("own_look"))),
    "look-id-twice": ({"own_looks": [_look(1, "One"), _look(1, "Two")]},
                      lambda s: [look.name for look in s.own_looks], ["One"], (twice("own_looks[1]"),)),
    "look-name-twice": ({"own_looks": [_look(1, "Warm night"), _look(2, " warm  NIGHT")]},
                        lambda s: _ids(s.own_looks), ["own-00000001"], (twice("own_looks[1]"),)),
    "own-look-not-there": ({"own_looks": [_look(1, "One")], "own_look": "own-00000002"}, lambda s: s.own_look, None,
                           (names_nothing("own_look"),)),
    "readouts-out-of-order": ({"readouts": ["cpu", "time", "cpu"]}, lambda s: s.readouts, ("time", "cpu"), ()),
    "readouts-none": ({"readouts": []}, lambda s: s.readouts, (), ()),
    "opacity-tie": ({"panel_opacity": 72.5}, lambda s: s.panel_opacity, 75, ()),
    "opacity-nearer": ({"panel_opacity": 72.4}, lambda s: s.panel_opacity, 70, ()),
    "opacity-far-over": ({"panel_opacity": 1e300}, lambda s: s.panel_opacity, 100, ()),
    "opacity-far-under": ({"panel_opacity": -1e300}, lambda s: s.panel_opacity, 0, ()),
    "text-tie": ({"text_size": 85}, lambda s: s.text_size, 80, ()),
    "text-nearer": ({"text_size": 86}, lambda s: s.text_size, 90, ()),
    "text-far-over": ({"text_size": 1e300}, lambda s: s.text_size, 120, ()),
    "text-under": ({"text_size": -5}, lambda s: s.text_size, 80, ()),
    "seconds-short": (_seconds(9), lambda s: s.rotation.seconds, 10, ()),
    "seconds-below-nothing": (_seconds(-40), lambda s: s.rotation.seconds, 10, ()),
    "seconds-long": (_seconds(86_401), lambda s: s.rotation.seconds, 86_400, ()),
    "update-seen-fraction": ({"update_seen": 1765000000.5}, lambda s: s.update_seen, "1765000000.5", ()),
    "update-seen-whole": ({"update_seen": 12}, lambda s: s.update_seen, "12", ()),
    "weather-off-with-place": (
        _weather_with(off=True), lambda s: s.weather, Weather("C", "off"),
        tuple(unknown_key(f"weather.{key}") for key in ("lat", "lon", "place", "from"))),
    "weather-not-off": (_weather_with(off=False), lambda s: s.weather.place,
                        Place(name="Alderbrook", latitude=1, longitude=2, found_by="typed"), ()),
    "weather-off-false": ({"weather": {"unit": "F", "off": False}}, lambda s: s.weather, Weather(), ()),
    "weather-name-alone": ({"weather": {"unit": "F", "place": "Alderbrook"}}, lambda s: s.weather, Weather(),
                           (unknown_key("weather.place"),)),
    "nothing-held": ({}, lambda s: s, Settings(), ()),
    "double-past-limit": ({"own_parts": [_part(name) for name in (*PART_IDS[:24], "p0")]}, lambda s: _ids(s.parts),
                          PART_IDS[:24], (twice("own_parts[24]"),)),
    "null-in-an-entry": ({"theme_levels": {"t": {"screen": None, "light": 5}}}, lambda s: s.theme_levels,
                         {"t": Levels(light=5)}, ()),
    "part-inside-a-key": (
        {"part_styles": {"t": {"a part:x": {"effect": "own:Wave", "brightness": 5}}}},
        lambda s: s.part_styles["t"]["a part:x"], PartStyle(effect=DeviceEffect("Wave")),
        (unusable("part_styles.t.a part:x.brightness", "no brightness for a whole device", entry=True),)),
}


@pytest.mark.parametrize(("held", "look_at", "expected", "problems"), LIMITS.values(), ids=LIMITS)
def test_limits_and_doubles(held, look_at, expected, problems):
    read = read_settings({"schema": 1, **held})
    assert look_at(read.settings) == expected
    assert read.problems == problems


def test_bad_parts_do_not_count_to_the_limit():
    read = read_settings({"schema": 1, "own_parts": ["x", *(_part(name) for name in PART_IDS[:24])]})
    assert _ids(read.settings.parts) == PART_IDS[:24]
    assert [problem.path for problem in read.problems] == ["own_parts[0]"]


PLACES = sorted({row[0] for row in VALUES.values()}, key=str)
DOCUMENTS = (
    JSON
    | st.dictionaries(st.sampled_from(list(BASE)), JSON, max_size=5)
    | st.builds(_changed, st.sampled_from(PLACES), JSON)
)


@given(DOCUMENTS)
def test_any_json_gives_settings_or_a_named_error(document):
    before = repr(document)                    # repr, because a NaN is not equal to itself
    try:
        read = read_settings(document)
    except DocumentError:
        pass
    else:                                      # whatever was read can be written and read again
        again = read_settings(settings_document(read.settings))
        assert (again.settings, again.problems) == (read.settings, ())
    assert repr(document) == before
    holder = document if isinstance(document, dict) else {}
    with pytest.raises(NewerFormatError):
        read_settings({**holder, "schema": 2})
    for number in (None, 1.5, -1):
        with pytest.raises(DocumentError):
            read_settings({**holder, "schema": number})

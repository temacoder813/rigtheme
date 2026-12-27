"""A 0.3.x state.json becomes format 1 with what the user set kept (S8-AC-001, 004, 005, 007)."""
import copy

import pytest

from rigtheme.core.color import RAINBOW, Color
from rigtheme.core.parts import Header, Part, Run
from rigtheme.core.rotation import RotationSettings
from rigtheme.core.settings import Place, SeenLights, Settings, Weather
from rigtheme.core.settings_format import ReadSettings, read_settings, settings_document
from rigtheme.core.settings_migration import from_0_to_1
from rigtheme.core.styles import DeviceEffect, DrawnEffect, Levels, LightStyle, OwnLook, PartStyle

# Made up, the town too: every key a 0.3.x file could have.
OLD: dict[str, object] = {
    "active_theme": "moon-cave",
    "appearance": "dark",
    "screen_brightness": 80.0,
    "light_brightness": 60,
    "theme_levels": {"moon-cave": {"screen": 40, "light": 5}, "ufo-city": {"light": 30}},
    "light_styles": {
        "ufo-city": {"effect": "stream2", "color": "#19e62e", "color2": "#ff09fc", "speed": 70.0},
        "gone-theme": {"color": "rainbow"},
    },
    "own_looks": [{"id": "own-0a1b2c3d", "name": "Warm  night", "effect": "breathing", "color": "#FF7A1A",
                   "speed": 20, "light": 55}],
    "own_look": "own-0a1b2c3d",
    "own_under": {"theme": "moon-cave", "style": {"effect": "pulse", "color": "#F55F00"}, "light": 90},
    "own_parts": [
        {"id": "a1", "kind": "cable", "name": "24-pin  cable", "device": "Board", "zone": "ARGB 1", "start": 0.0,
         "leds": 24},
        {"id": "b2", "kind": "fan", "fans": 3},
        {"id": "c3", "kind": "gpu_strimer", "name": "GPU"},
        {"id": "d4", "kind": "strip", "name": "Bars", "device": "Board", "zone": "ARGB 2", "start": 20, "leds": 100,
         "lanes": 1, "fans": 1, "ring": 0, "reverse": True, "serpentine": False, "outside": True, "self_lit": False,
         "also": [[0, 20]]},
    ],
    "part_styles": {"ufo-city": {
        "GPU 0": {"effect": "own:Color Shift", "speed": 30, "colors": ["#ff0000", "#00ff00"]},
        "part:d4": {"effect": "draw:stream", "brightness": 40, "colors": ["rainbow"]},
    }},
    "rotate": {"on": True, "seconds": 5},
    "rotation_skip": ["synthwave-green"],
    "rotation_at": {"green": "ufo-city", "red": "lava-lamp"},
    "played": {"ufo-city": 4.0},
    "readouts": ["gpu", "time"],
    "panel_opacity": 71.0,
    "text_size": 90,
    "weather": {"lat": 40.5, "lon": -75, "place": "Alderbrook"},
    "lights_on": False,
    "lights_delay": 2,
    "seen_lit": {"devices": ["GPU 0"], "headers": {"Board\nARGB 1": 24.0}},
    "left_alone": ["Keyboard", "Mouse"],
    "lit_walk": {"done": ["GPU 0"], "this_time": ["Mouse"]},
    "tray_told": True,
    "update_check": False,
    "update_seen": 1765000000.5,
    "note": "bench",
    "device_styles": {"GPU 0": {"effect": "own:Wave"}},
    "identify": {"at": 1.5},
    "light_test": True,
    "light_walk": {"mode": "film"},
    "lights_hold": 12,
}


def _part(part_id, kind, leds, **changes):
    unset = {"name": "", "header": None, "start": 0, "lanes": 1, "fans": 1, "ring": 0, "reverse": False,
             "serpentine": False, "outside": False, "self_lit": False, "also": ()}
    return Part(id=part_id, kind=kind, leds=leds, **{**unset, **changes})


READ = Settings(
    active_theme="moon-cave",
    appearance="dark",
    everywhere=Levels(80, 60),
    theme_levels={"moon-cave": Levels(40, 90), "ufo-city": Levels(light=30)},
    light_styles={
        "ufo-city": LightStyle(effect="stream2", color=Color(0x19, 0xE6, 0x2E), color2=Color(0xDD, 0, 0xFF),
                               speed=70),
        "gone-theme": LightStyle(color=RAINBOW),
        "moon-cave": LightStyle(effect="pulse", color=Color(0xFF, 0x45, 0)),
    },
    own_looks=(OwnLook(id="own-0a1b2c3d", name="Warm night", light=55,
                       style=LightStyle(effect="breathing", color=Color(0xFF, 0x82, 0), speed=20)),),
    own_look=None,                             # the look kept aside under it is back, so it is not in use
    parts=(
        _part("a1", "board_strimer", 24, name="24-pin cable", header=Header("Board", "ARGB 1")),
        _part("b2", "fan", 36, fans=3),
        _part("c3", "gpu_strimer", 108, name="GPU", lanes=4, serpentine=True),
        _part("d4", "strip", 100, name="Bars", header=Header("Board", "ARGB 2"), start=20, reverse=True,
              outside=True, also=(Run(0, 20),)),
    ),
    part_styles={"ufo-city": {
        "GPU 0": PartStyle(effect=DeviceEffect("Color Shift"), speed=30,
                           colors=(Color(255, 0, 0), Color(0, 255, 0))),
        "part:d4": PartStyle(effect=DrawnEffect("stream"), brightness=40, colors=RAINBOW),
    }},
    rotation=RotationSettings(on=True, seconds=10),
    taken_out=frozenset({"synthwave-green"}),
    played={"ufo-city": 4, "lava-lamp": 0},
    readouts=("time", "gpu"),
    panel_opacity=70,
    text_size=90,
    weather=Weather("F", Place(name="Alderbrook", latitude=40.5, longitude=-75.0, found_by="typed")),
    lights_on=False,
    lights_delay=2.0,
    seen_lights=SeenLights(frozenset({"GPU 0"}), {Header("Board", "ARGB 1"): 24}),
    left_alone=frozenset({"Keyboard", "Mouse"}),
    asked_devices=frozenset({"GPU 0"}),
    tray_told=True,
    update_check=False,
    update_seen="1765000000.5",
)


def _written_part(part_id, kind, leds, **changes):
    unset = {"name": "", "device": "", "zone": "", "start": 0, "lanes": 1, "fans": 1, "ring": 0, "reverse": False,
             "serpentine": False, "outside": False, "self_lit": False, "also": []}
    return {"id": part_id, "kind": kind, "leds": leds, **unset, **changes}


WRITTEN = {
    "schema": 1,
    "active_theme": "moon-cave",
    "appearance": "dark",
    "screen_brightness": 80,
    "light_brightness": 60,
    "theme_levels": {"moon-cave": {"screen": 40, "light": 90}, "ufo-city": {"light": 30}},
    "light_styles": {
        "ufo-city": {"effect": "stream2", "color": "#19E62E", "color2": "#DD00FF", "speed": 70},
        "gone-theme": {"color": "rainbow"},
        "moon-cave": {"effect": "pulse", "color": "#FF4500"},
    },
    "own_looks": [{"id": "own-0a1b2c3d", "name": "Warm night", "effect": "breathing", "color": "#FF8200",
                   "speed": 20, "light": 55}],
    "own_parts": [
        _written_part("a1", "board_strimer", 24, name="24-pin cable", device="Board", zone="ARGB 1"),
        _written_part("b2", "fan", 36, fans=3),
        _written_part("c3", "gpu_strimer", 108, name="GPU", lanes=4, serpentine=True),
        _written_part("d4", "strip", 100, name="Bars", device="Board", zone="ARGB 2", start=20, reverse=True,
                      outside=True, also=[[0, 20]]),
    ],
    "part_styles": {"ufo-city": {
        "GPU 0": {"effect": "own:Color Shift", "speed": 30, "colors": ["#FF0000", "#00FF00"]},
        "part:d4": {"effect": "draw:stream", "brightness": 40, "colors": ["rainbow"]},
    }},
    "rotate": {"on": True, "seconds": 10},
    "rotation_skip": ["synthwave-green"],
    "played": {"ufo-city": 4, "lava-lamp": 0},
    "readouts": ["time", "gpu"],
    "panel_opacity": 70,
    "text_size": 90,
    "weather": {"unit": "F", "lat": 40.5, "lon": -75.0, "place": "Alderbrook", "from": "typed"},
    "lights_on": False,
    "lights_delay": 2.0,
    "seen_lit": {"devices": ["GPU 0"], "headers": {"Board\nARGB 1": 24}},
    "left_alone": ["Keyboard", "Mouse"],
    "lit_walk": {"done": ["GPU 0"]},
    "tray_told": True,
    "update_check": False,
    "update_seen": "1765000000.5",
}
UNSET = {"schema": 1, "rotate": {"on": False, "seconds": 60}, "weather": {"unit": "F"}, "lights_on": True,
         "lights_delay": 0.0, "tray_told": False, "update_check": True}


def test_whole_old_file():
    read = read_settings(copy.deepcopy(OLD))
    assert read.problems == ()
    assert read.settings == READ
    assert settings_document(read.settings) == WRITTEN
    # What is never set is left out, but "none chosen" and "asked about nothing" stay apart from "never".
    assert settings_document(Settings()) == UNSET
    assert read_settings({}) == ReadSettings(Settings(), ())       # an old file that says nothing
    emptied = Settings(readouts=(), asked_devices=frozenset(), seen_lights=SeenLights(frozenset(), {}),
                       weather=Weather("C", "off"))
    assert settings_document(emptied) == {
        **UNSET, "weather": {"unit": "C", "off": True}, "readouts": [], "lit_walk": {"done": []},
        "seen_lit": {"devices": [], "headers": {}},
    }
    names, ordered = frozenset("hgfedcba"), list("abcdefgh")    # a set has no order of its own to write
    written = settings_document(Settings(taken_out=names, left_alone=names, asked_devices=names,
                                         seen_lights=SeenLights(names, {})))
    assert (written["rotation_skip"], written["left_alone"]) == (ordered, ordered)
    assert (written["lit_walk"], written["seen_lit"]) == ({"done": ordered}, {"devices": ordered, "headers": {}})


# (the 0.3.x file, what from_0_to_1 makes of it)
STEPS: dict[str, tuple[dict[str, object], dict[str, object]]] = {
    "empty": ({}, {}),
    "dead-keys": (
        {"note": "n", "device_styles": {}, "identify": 1, "light_test": 1, "light_walk": {}, "lights_hold": 1,
         "lit_walk": {"done": ["a"], "this_time": ["b"]}, "active_theme": "t"},
        {"lit_walk": {"done": ["a"]}, "active_theme": "t"},
    ),
    "walk-wrong-kind": ({"lit_walk": ["a"]}, {"lit_walk": ["a"]}),
    "under-put-back": (
        {"light_styles": {"t": {"effect": "static"}, "u": {"speed": 1}},
         "theme_levels": {"t": {"screen": 40, "light": 5}}, "own_look": "own-1",
         "own_under": {"theme": "t", "style": {"speed": 2}, "light": 70}},
        {"light_styles": {"t": {"speed": 2}, "u": {"speed": 1}}, "theme_levels": {"t": {"screen": 40, "light": 70}}},
    ),
    "under-empty-takes-away": (
        {"light_styles": {"t": {"speed": 1}, "u": {"speed": 1}},
         "theme_levels": {"t": {"light": 5}, "u": {"light": 6}}, "own_under": {"theme": "t", "style": {}}},
        {"light_styles": {"u": {"speed": 1}}, "theme_levels": {"u": {"light": 6}}},
    ),
    "under-no-light-keeps-screen": (
        {"theme_levels": {"t": {"screen": 4, "light": 5}}, "own_under": {"theme": "t"}},
        {"theme_levels": {"t": {"screen": 4}}},
    ),
    "under-makes-entries": (
        {"own_under": {"theme": "t", "style": {"speed": 3}, "light": 9}},
        {"light_styles": {"t": {"speed": 3}}, "theme_levels": {"t": {"light": 9}}},
    ),
    "under-with-nothing": ({"own_under": {"theme": "t"}, "own_look": "own-1"}, {}),
    "under-board-effect": (
        {"own_under": {"theme": "t", "style": {"effect": "board:Scan", "speed": 2}}},
        {"light_styles": {"t": {"speed": 2}}},
    ),
    "under-takes-the-only-entries": (
        {"light_styles": {"t": {"speed": 1}}, "theme_levels": {"t": {"light": 5}}, "own_under": {"theme": "t"}},
        {"light_styles": {}, "theme_levels": {}},
    ),
    "under-light-of-none": ({"own_under": {"theme": "t", "light": 0}}, {"theme_levels": {"t": {"light": 0}}}),
    "no-under-keeps-look": ({"own_look": "own-1"}, {"own_look": "own-1"}),
    "under-no-theme": ({"own_under": {"style": {"speed": 3}}, "own_look": "own-1"}, {"own_look": "own-1"}),
    "under-theme-blank": ({"own_under": {"theme": ""}, "own_look": "own-1"}, {"own_look": "own-1"}),
    "under-theme-number": ({"own_under": {"theme": 5}, "own_look": "own-1"}, {"own_look": "own-1"}),
    "under-text": ({"own_under": "t", "own_look": "own-1"}, {"own_look": "own-1"}),
    "under-wrong-mappings": (
        {"light_styles": [1], "theme_levels": "x", "own_under": {"theme": "t", "style": {"speed": 1}, "light": 1}},
        {"light_styles": [1], "theme_levels": "x"},
    ),
    "under-wrong-entry-and-style": (
        {"theme_levels": {"t": 5}, "own_under": {"theme": "t", "style": "red", "light": 1}},
        {"theme_levels": {"t": 5}, "light_styles": {"t": "red"}},
    ),
    "visited": (
        {"rotation_at": {"green": "a", "red": "b"}, "played": {"a": 7}},
        {"played": {"a": 7, "b": 0}},
    ),
    "visited-nothing-played": ({"rotation_at": {"green": "a"}}, {"played": {"a": 0}}),
    "visited-wrong-names": ({"rotation_at": {"green": 5, "red": ""}}, {}),
    "visited-list": ({"rotation_at": ["a"]}, {}),
    "visited-played-wrong": ({"rotation_at": {"green": "a"}, "played": ["b"]}, {"played": ["b"]}),
    "board-effects": (
        {"light_styles": {"t": {"effect": "board:Breathing", "speed": 1}, "u": {"effect": "static"}, "v": 5,
                          "w": {"effect": 5}},
         "own_looks": [{"effect": "board:Scan", "color": "#000000"}, {"effect": "pulse"}, "x"]},
        {"light_styles": {"t": {"speed": 1}, "u": {"effect": "static"}, "v": 5, "w": {"effect": 5}},
         "own_looks": [{"color": "#000000"}, {"effect": "pulse"}, "x"]},
    ),
    "board-wrong-kinds": ({"light_styles": [1], "own_looks": {"a": 1}}, {"light_styles": [1], "own_looks": {"a": 1}}),
    "parts-not-a-list": ({"own_parts": {"a": 1}}, {"own_parts": {"a": 1}}),
    "part-not-an-object": ({"own_parts": ["x"]}, {"own_parts": ["x"]}),
    "weather-unit": ({"weather": {"off": True}}, {"weather": {"off": True, "unit": "F"}}),
    "weather-place": (
        {"weather": {"lat": 1, "lon": 2, "unit": "C"}},
        {"weather": {"lat": 1, "lon": 2, "unit": "C", "place": "", "from": "typed"}},
    ),
    "weather-from-other": (
        {"weather": {"lat": 1, "lon": 2, "unit": "F", "place": "Alderbrook", "from": "gps"}},
        {"weather": {"lat": 1, "lon": 2, "unit": "F", "place": "Alderbrook", "from": "typed"}},
    ),
    "weather-from-windows": (
        {"weather": {"lat": 1, "lon": 2, "unit": "F", "place": None, "from": "windows"}},
        {"weather": {"lat": 1, "lon": 2, "unit": "F", "place": "", "from": "windows"}},
    ),
    "weather-name-longest": (
        {"weather": {"lat": 1, "lon": 2, "unit": "F", "place": "p" * 60, "from": "typed"}},
        {"weather": {"lat": 1, "lon": 2, "unit": "F", "place": "p" * 60, "from": "typed"}},
    ),
    "weather-name-past": (
        {"weather": {"lat": 1, "lon": 2, "unit": "F", "place": "p" * 60 + "q", "from": "typed"}},
        {"weather": {"lat": 1, "lon": 2, "unit": "F", "place": "p" * 60, "from": "typed"}},
    ),
    "weather-name-not-text": (
        {"weather": {"lat": 1, "lon": 2, "unit": "F", "place": ["p"] * 61, "from": "typed"}},
        {"weather": {"lat": 1, "lon": 2, "unit": "F", "place": ["p"] * 61, "from": "typed"}},
    ),
    "weather-no-place": ({"weather": {"unit": "F"}}, {"weather": {"unit": "F"}}),
    "weather-off-with-place": (
        {"weather": {"off": True, "lat": 1, "unit": "F"}},
        {"weather": {"off": True, "lat": 1, "unit": "F"}},
    ),
    "weather-text": ({"weather": "x"}, {"weather": "x"}),
    "rotate-empty": ({"rotate": {}}, {"rotate": {"on": False, "seconds": 60}}),
    "rotate-no-seconds": ({"rotate": {"on": True}}, {"rotate": {"on": True, "seconds": 60}}),
    "rotate-no-on": ({"rotate": {"seconds": 10, "on": None}}, {"rotate": {"seconds": 10, "on": False}}),
    "rotate-text": ({"rotate": "x"}, {"rotate": "x"}),
    "seen-empty": ({"seen_lit": {}}, {"seen_lit": {"devices": [], "headers": {}}}),
    "seen-no-headers": ({"seen_lit": {"devices": ["a"]}}, {"seen_lit": {"devices": ["a"], "headers": {}}}),
    "seen-no-devices": (
        {"seen_lit": {"headers": {"a\nb": 1}}},
        {"seen_lit": {"devices": [], "headers": {"a\nb": 1}}},
    ),
    "seen-text": ({"seen_lit": "x"}, {"seen_lit": "x"}),
    "walk-empty": ({"lit_walk": {}}, {}),
    "walk-this-time-only": ({"lit_walk": {"this_time": ["a"]}}, {}),
    "walk-asked-nothing": ({"lit_walk": {"done": []}}, {"lit_walk": {"done": []}}),
}

# What a part with nothing said of it is given.
PART_UNSET = {"name": "", "device": "", "zone": "", "start": 0, "lanes": 1, "fans": 1, "ring": 0, "reverse": False,
              "serpentine": False, "outside": False, "self_lit": False, "also": []}
# (a 0.3.x part, what differs in it afterwards from the part laid over PART_UNSET)
PARTS: dict[str, tuple[dict[str, object], dict[str, object]]] = {
    "cable-24": ({"kind": "cable", "name": "24-pin", "leds": 1}, {"kind": "board_strimer"}),
    "cable-board": ({"kind": "cable", "name": "  motherBOARD   lead ", "leds": 1},
                    {"kind": "board_strimer", "name": "motherBOARD lead"}),
    "cable-atx": ({"kind": "cable", "name": "Atx power", "leds": 1}, {"kind": "board_strimer"}),
    "cable-card": ({"kind": "cable", "name": "graphics card", "leds": 1}, {"kind": "gpu_strimer"}),
    "cable-no-name": ({"kind": "cable", "leds": 1}, {"kind": "gpu_strimer"}),
    "cable-name-number": ({"kind": "cable", "name": 24, "leds": 1}, {"kind": "gpu_strimer"}),
    "strip-named-board": ({"kind": "strip", "name": "board", "leds": 1}, {}),
    "loose-fans": ({"kind": "fan", "fans": 3}, {"leds": 36}),
    "loose-most-fans": ({"kind": "fan", "fans": 12}, {"leds": 144}),
    "loose-whole-float": ({"kind": "fan", "fans": 2.0}, {"leds": 24}),
    "loose-cooler": ({"kind": "cooler"}, {"leds": 16}),
    "loose-gpu-strimer": ({"kind": "gpu_strimer"}, {"leds": 108, "lanes": 4, "serpentine": True}),
    "loose-lanes-said": ({"kind": "board_strimer", "lanes": 2}, {"leds": 120, "serpentine": True}),
    "loose-strip": ({"kind": "strip", "device": ""}, {"leds": 20}),
    "loose-counted": ({"kind": "gpu_strimer", "leds": 50}, {}),
    "loose-counted-none": ({"kind": "gpu_strimer", "leds": 0}, {}),    # a count, though one the reader refuses
    "on-a-header": ({"kind": "fan", "device": "D", "zone": "Z"}, {}),
    "unknown-kind": ({"kind": "pipe"}, {}),
    "fans-past": ({"kind": "fan", "fans": 13}, {}),
    "fans-none": ({"kind": "fan", "fans": 0}, {}),
    "fans-fraction": ({"kind": "fan", "fans": 1.5}, {}),
    "fans-yes": ({"kind": "fan", "fans": True}, {}),
    "ring-past": ({"kind": "fan", "leds": 10, "ring": 11}, {"ring": 0}),
    "ring-all": ({"kind": "fan", "leds": 10, "ring": 10}, {}),
    "ring-past-usual": ({"kind": "fan", "ring": 13}, {"leds": 12, "ring": 0}),
    "ring-text": ({"kind": "fan", "leds": 10, "ring": "11"}, {}),
    "guides-fold": ({"kind": "strip", "leds": 4, "lanes": 2}, {"serpentine": True}),
    "one-guide": ({"kind": "strip", "leds": 4, "lanes": 1}, {}),
    "ring-never-folds": ({"kind": "cooler", "leds": 4, "lanes": 2}, {}),
    "kept-flat": ({"kind": "strip", "leds": 4, "lanes": 2, "serpentine": False}, {}),
    "lanes-text": ({"kind": "strip", "leds": 4, "lanes": "2"}, {}),
    "nulls": ({"kind": "strip", "leds": 4, "name": None, "also": None}, {"name": "", "also": []}),
}
ROWS = {**STEPS, **{f"part-{name}": ({"own_parts": [part]}, {"own_parts": [{**PART_UNSET, **part, **changes}]})
                    for name, (part, changes) in PARTS.items()}}


@pytest.mark.parametrize(("old", "new"), ROWS.values(), ids=ROWS)
def test_migration_steps(old, new):
    given = copy.deepcopy(old)
    assert from_0_to_1(given) == (new, ())
    assert given == old


def test_board_effects_are_gone():
    style = {"effect": "board:Breathing", "color": "#19E62E", "speed": 5}
    read = read_settings({"light_styles": {"t": style},
                          "own_looks": [{**style, "id": "own-00000001", "name": "Calm", "light": 30}]})
    kept = LightStyle(color=Color(0x19, 0xE6, 0x2E), speed=5)
    assert read.problems == ()
    assert read.settings.light_styles == {"t": kept}
    assert read.settings.own_looks == (OwnLook(id="own-00000001", name="Calm", style=kept, light=30),)

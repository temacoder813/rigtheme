"""theme.json is read in format 1 and format 2, and written in format 2 (S3-AC-001 to 005)."""
import copy
import json
from functools import reduce
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from rigtheme.core.color import RAINBOW, Color, Tint, parse_color, parse_tint
from rigtheme.core.document import (
    DocumentError,
    NewerFormatError,
    Problem,
    no_longer_used,
    unknown_key,
    unusable,
)
from rigtheme.core.theme import (
    BoardLook,
    Focus,
    GeneratedBackground,
    ImageBackground,
    Overlay,
    PartLook,
    Theme,
    ThemeLighting,
    ThemeScreen,
    VideoBackground,
    is_own,
    light_color,
)
from rigtheme.core.theme_format import read_theme, theme_document

REFERENCE = Path(__file__).resolve().parents[2] / "reference"
SHIPPED = json.loads((REFERENCE / "themes.json").read_text(encoding="utf-8"))

# Every field of format 2 is written out, so the same object is a good format 1 theme too.
BASE: dict[str, object] = {
    "id": "base", "name": "Base", "version": 2, "author": "RigTheme", "license": "CC0", "tags": ["dark"],
    "screen": {
        "fps": 24, "brightness": 90, "fast_screens_only": False,
        "background": {"type": "video", "file": "assets/a.mp4", "focus": [0.5, 0.4], "zoom": 1.25,
                       "params": {"loop_seconds": 16, "pulse_seconds": 4}},
        "overlay": {"layout": "gpu", "text": "#FFFFFF", "label": "#FFFFFFEB", "accent": "#7DFFB5",
                    "track": "#7DFFB566", "warn": "#FF5A5A", "font": "sans", "clock": "12h", "outline": "#000000D0",
                    "shadow": "#1A0600", "card": "#00000080", "scrim": "#00000040", "contrast": "auto",
                    "key": "#19E62E"},
    },
    "lighting": {
        "effect": "wave", "colors": ["#19E62E", "#009E10"], "speed": 0.4, "brightness": 0.75, "hue_cycle": 12,
        "min": 0.25, "rest": 0.5, "pulse_seconds": 4,
        "board": {"color": "#FF3C00", "effect": "Breathing", "speed": 0.5},
        "parts": {"gpu": {"colors": ["#FF0000"], "effect": ["Wave", "Rainbow"], "speed": 0.45}},
    },
}
GENERATED = {"type": "generated", "generator": "aurora", "params": {"base": "#101018", "widgets": None}}
IMAGE = {"type": "image", "file": "a.png", "zoom": 1}
GONE = object()                                # a change that takes the key away


def _changed(place, value, schema=2):
    """BASE in format `schema`, with `value` at the dotted `place`, or with no key there when `value` is GONE."""
    document = copy.deepcopy({**BASE, "schema": schema})
    *way, last = place.split(".")
    holder = document
    for key in way:
        holder = holder[key]
    if value is GONE:
        del holder[last]
    else:
        holder[last] = copy.deepcopy(value)
    return document


def _assert_kept(original, written):
    """Every key of `original` is in `written` with an equal value; colors are compared as colors."""
    if isinstance(original, dict):
        for key, value in original.items():
            assert key in written
            _assert_kept(value, written[key])
    elif isinstance(original, str) and isinstance(written, list):
        _assert_kept([original], written)      # a part's single effect
    elif isinstance(original, list):
        assert len(written) == len(original)
        for value, got in zip(original, written, strict=True):
            _assert_kept(value, got)
    elif isinstance(original, str) and original.startswith("#"):
        assert parse_tint(written) == parse_tint(original)
    else:
        assert written == original


@pytest.mark.parametrize("original", SHIPPED.values(), ids=SHIPPED)
def test_every_shipped_theme_reads(original):
    read = read_theme(original)
    assert read.problems == ()
    written = theme_document(read.theme)
    assert written["schema"] == 2
    _assert_kept({key: value for key, value in original.items() if key != "schema"}, written)


def test_recorded_themes_are_complete():
    assert len(SHIPPED) == 65
    assert [theme["id"] for theme in SHIPPED.values()] == list(SHIPPED)


def _maybe(strategy):
    return st.none() | strategy


SHARES = st.floats(0, 1)
SECONDS = st.floats(0, exclude_min=True, allow_infinity=False)
COLORS = st.builds(Color, st.integers(0, 255), st.integers(0, 255), st.integers(0, 255))
TINTS = st.builds(Tint, COLORS, st.integers(0, 255))
EFFECT_NAMES = st.text(max_size=40)
FILES = st.lists(st.sampled_from(["assets", "a.mp4", "..a", ".a", "b c"]), min_size=1, max_size=3).map("/".join)
FOCUS = st.builds(Focus, across=SHARES, down=SHARES)
ZOOMS = st.floats(1, 4)
JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False, allow_infinity=False) | st.text(max_size=5),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=5), inner, max_size=3),
    max_leaves=8,
)
BACKGROUNDS = st.one_of(
    st.builds(VideoBackground, file=FILES, loop_seconds=_maybe(SECONDS), pulse_seconds=_maybe(SECONDS),
              focus=_maybe(FOCUS), zoom=ZOOMS),
    st.builds(ImageBackground, file=FILES, focus=_maybe(FOCUS), zoom=ZOOMS),
    st.builds(GeneratedBackground, generator=st.sampled_from(["solid", "aurora"]),
              params=st.dictionaries(st.text(max_size=5), JSON, max_size=3)),
)
OVERLAYS = st.builds(
    Overlay, layout=st.sampled_from(["gauges", "minimal", "clock", "gpu", "none"]), text=TINTS, label=TINTS,
    accent=TINTS, track=TINTS, warn=TINTS, font=st.sampled_from(["sans", "light"]),
    clock=st.sampled_from(["12h", "24h"]), outline=_maybe(TINTS), shadow=_maybe(TINTS), card=_maybe(TINTS),
    scrim=_maybe(TINTS), contrast=_maybe(st.sampled_from(["auto", "off"])),
    key=_maybe(COLORS | st.sampled_from(["rainbow", "neutral"])),
)
PART_LOOKS = st.builds(
    PartLook, colors=st.lists(COLORS, max_size=3).map(tuple), effects=st.lists(EFFECT_NAMES, max_size=3).map(tuple),
    speed=_maybe(SHARES),
)
LIGHTING = st.builds(
    ThemeLighting, effect=st.sampled_from(["static", "stream2", "off"]),
    colors=st.lists(COLORS, min_size=1, max_size=3).map(tuple), speed=SHARES, brightness=SHARES,
    hue_cycle=_maybe(SECONDS), min=_maybe(SHARES), rest=_maybe(SHARES), pulse_seconds=_maybe(SECONDS),
    board=_maybe(st.builds(BoardLook, color=_maybe(COLORS), effect=_maybe(EFFECT_NAMES), speed=_maybe(SHARES))),
    parts=st.dictionaries(st.text(max_size=8), PART_LOOKS, max_size=3),
)
SCREENS = st.builds(
    ThemeScreen, fps=st.floats(0, 60, exclude_min=True), brightness=st.integers(0, 100),
    fast_screens_only=st.booleans(), background=BACKGROUNDS, overlay=_maybe(OVERLAYS),
)
THEMES = st.builds(
    Theme, id=st.from_regex(r"[a-z0-9][a-z0-9-]{1,48}", fullmatch=True),
    name=st.text(min_size=1, max_size=20).filter(str.strip), version=st.integers(1, 10**6),
    author=st.text(max_size=10), license=st.text(max_size=10),
    tags=st.lists(st.text(max_size=8), max_size=4).map(tuple), screen=SCREENS, lighting=LIGHTING,
)


def _with_the_shipped(test):
    """The property `test`, with the 65 shipped themes as examples."""
    return reduce(lambda run, document: example(read_theme(document).theme)(run), SHIPPED.values(), test)


@_with_the_shipped
@given(THEMES)
def test_themes_round_trip(theme):
    read = read_theme(theme_document(theme))
    assert (read.theme, read.problems) == (theme, ())


BOTH = (1, 2)
# (the place changed, its new value, the path in the error or None when the theme is read, the formats)
VALUES: dict[str, tuple[str, object, str | None, tuple[int, ...]]] = {
    "id-shortest": ("id", "ab", None, BOTH),
    "id-longest": ("id", "a" + "-" * 48, None, BOTH),
    "id-one": ("id", "a", "id", BOTH),
    "id-too-long": ("id", "a" * 50, "id", BOTH),
    "id-dash-first": ("id", "-ab", "id", BOTH),
    "id-capital": ("id", "Ab", "id", BOTH),
    "id-line-end": ("id", "ab\n", "id", BOTH),
    "name-blank": ("name", " ", "name", BOTH),
    "name-gone": ("name", GONE, "name", BOTH),
    "version-least": ("version", 1, None, BOTH),
    "version-none": ("version", 0, "version", BOTH),
    "version-fraction": ("version", 1.5, "version", BOTH),
    "tag-number": ("tags", [1], "tags[0]", BOTH),
    "screen-text": ("screen", "tall", "screen", BOTH),
    "screen-gone": ("screen", GONE, "screen", BOTH),
    "fps-most": ("screen.fps", 60, None, BOTH),
    "fps-over": ("screen.fps", 60.1, "screen.fps", BOTH),
    "fps-zero": ("screen.fps", 0, "screen.fps", BOTH),
    "screen-dark": ("screen.brightness", 0, None, BOTH),
    "screen-full": ("screen.brightness", 100, None, BOTH),
    "screen-over": ("screen.brightness", 101, "screen.brightness", BOTH),
    "screen-under": ("screen.brightness", -1, "screen.brightness", BOTH),
    "fast-number": ("screen.fast_screens_only", 0, "screen.fast_screens_only", BOTH),
    "background-gone": ("screen.background", GONE, "screen.background", BOTH),
    "type-gone": ("screen.background.type", GONE, "screen.background.type", BOTH),
    "type-unknown": ("screen.background.type", "gif", "screen.background.type", BOTH),
    "file-empty": ("screen.background.file", "", "screen.background.file", BOTH),
    "file-gone": ("screen.background.file", GONE, "screen.background.file", BOTH),
    "file-rooted": ("screen.background.file", "/a.mp4", "screen.background.file", BOTH),
    "file-rooted-back": ("screen.background.file", "\\a.mp4", "screen.background.file", BOTH),
    "file-back-way-up": ("screen.background.file", "a\\..\\..\\b", "screen.background.file", BOTH),
    "file-up": ("screen.background.file", "../a.mp4", "screen.background.file", BOTH),
    "file-up-inside": ("screen.background.file", "a/../b", "screen.background.file", BOTH),
    "file-drive": ("screen.background.file", "C:a.mp4", "screen.background.file", BOTH),
    "file-up-last": ("screen.background.file", "a/..", "screen.background.file", BOTH),
    "file-empty-part": ("screen.background.file", "a//b", "screen.background.file", BOTH),
    "file-here-first": ("screen.background.file", "./a.png", "screen.background.file", BOTH),
    "file-here-alone": ("screen.background.file", ".", "screen.background.file", BOTH),
    "file-two-dots-in-name": ("screen.background.file", "a/..b", None, BOTH),
    "picture": ("screen.background", IMAGE, None, BOTH),
    "picture-outside": ("screen.background", {**IMAGE, "file": "../a.png"}, "screen.background.file", BOTH),
    "focus-corners": ("screen.background.focus", [0, 1], None, BOTH),
    "focus-across-over": ("screen.background.focus", [1.01, 0], "screen.background.focus[0]", BOTH),
    "focus-down-under": ("screen.background.focus", [0, -0.01], "screen.background.focus[1]", BOTH),
    "focus-one": ("screen.background.focus", [0.5], "screen.background.focus[1]", BOTH),
    "focus-three": ("screen.background.focus", [0, 0, 0], "screen.background.focus[2]", BOTH),
    "focus-text": ("screen.background.focus", "top", "screen.background.focus", BOTH),
    "zoom-least": ("screen.background.zoom", 1, None, BOTH),
    "zoom-most": ("screen.background.zoom", 4, None, BOTH),
    "zoom-under": ("screen.background.zoom", 0.99, "screen.background.zoom", BOTH),
    "zoom-over": ("screen.background.zoom", 4.01, "screen.background.zoom", BOTH),
    "zoom-empty-text": ("screen.background.zoom", "", "screen.background.zoom", BOTH),
    "zoom-empty-list": ("screen.background.zoom", [], "screen.background.zoom", BOTH),
    "video-params-text": ("screen.background.params", "slow", "screen.background.params", BOTH),
    "loop-zero": ("screen.background.params.loop_seconds", 0, "screen.background.params.loop_seconds", BOTH),
    "beat-zero": ("screen.background.params.pulse_seconds", 0, "screen.background.params.pulse_seconds", BOTH),
    "generated": ("screen.background", GENERATED, None, BOTH),
    "generator-number": ("screen.background", {**GENERATED, "generator": 1}, "screen.background.generator", BOTH),
    "generated-params-list": ("screen.background", {**GENERATED, "params": [1]}, "screen.background.params", BOTH),
    "no-readouts": ("screen.overlay", None, None, BOTH),
    "overlay-text": ("screen.overlay", "gauges", "screen.overlay", BOTH),
    "overlay-empty-text": ("screen.overlay", "", "screen.overlay", BOTH),
    "overlay-empty-list": ("screen.overlay", [], "screen.overlay", BOTH),
    "layout-unknown": ("screen.overlay.layout", "grid", "screen.overlay.layout", BOTH),
    "layout-empty": ("screen.overlay.layout", "", "screen.overlay.layout", BOTH),
    "layout-null": ("screen.overlay.layout", None, "screen.overlay.layout", BOTH),
    **{f"{name}-not-a-color": (f"screen.overlay.{name}", "red", f"screen.overlay.{name}", BOTH)
       for name in ("text", "label", "accent", "track", "warn", "outline", "shadow", "card", "scrim")},
    "key-short": ("screen.overlay.key", "#12345", "screen.overlay.key", BOTH),
    "key-with-opacity": ("screen.overlay.key", "#000000FF", "screen.overlay.key", BOTH),
    "key-rainbow": ("screen.overlay.key", "rainbow", None, BOTH),
    "lighting-text": ("lighting", "off", "lighting", BOTH),
    "effect-unknown": ("lighting.effect", "blink", "lighting.effect", BOTH),
    "effect-null": ("lighting.effect", None, "lighting.effect", BOTH),
    "light-not-a-color": ("lighting.colors", ["#000000", "red"], "lighting.colors[1]", BOTH),
    "lights-one-text": ("lighting.colors", "#000000", "lighting.colors", BOTH),
    "speed-still": ("lighting.speed", 0, None, BOTH),
    "speed-most": ("lighting.speed", 1, None, BOTH),
    "speed-under": ("lighting.speed", -0.1, "lighting.speed", BOTH),
    "speed-over": ("lighting.speed", 1.1, "lighting.speed", BOTH),
    "light-full": ("lighting.brightness", 1, None, BOTH),
    "light-over": ("lighting.brightness", 1.1, "lighting.brightness", BOTH),
    "cycle-least": ("lighting.hue_cycle", 0.1, None, BOTH),
    "cycle-zero": ("lighting.hue_cycle", 0, "lighting.hue_cycle", BOTH),
    "min-edges": ("lighting.min", 0, None, BOTH),
    "min-over": ("lighting.min", 1.1, "lighting.min", BOTH),
    "rest-most": ("lighting.rest", 1, None, BOTH),
    "rest-over": ("lighting.rest", 1.1, "lighting.rest", BOTH),
    "pulse-zero": ("lighting.pulse_seconds", 0, "lighting.pulse_seconds", BOTH),
    "board-text": ("lighting.board", "off", "lighting.board", BOTH),
    "board-color": ("lighting.board.color", "rainbow", "lighting.board.color", BOTH),
    "board-effect-longest": ("lighting.board.effect", "e" * 40, None, BOTH),
    "board-effect-too-long": ("lighting.board.effect", "e" * 41, "lighting.board.effect", BOTH),
    "board-speed-over": ("lighting.board.speed", 1.1, "lighting.board.speed", BOTH),
    "parts-text": ("lighting.parts", "gpu", "lighting.parts", BOTH),
    "part-text": ("lighting.parts.gpu", "off", "lighting.parts.gpu", BOTH),
    "part-color": ("lighting.parts.gpu.colors", ["red"], "lighting.parts.gpu.colors[0]", BOTH),
    "part-effect-longest": ("lighting.parts.gpu.effect", ["e" * 40], None, BOTH),
    "part-effect-too-long": ("lighting.parts.gpu.effect", ["e" * 41], "lighting.parts.gpu.effect[0]", BOTH),
    "part-effect-number": ("lighting.parts.gpu.effect", 1, "lighting.parts.gpu.effect", BOTH),
    "part-speed-over": ("lighting.parts.gpu.speed", 1.1, "lighting.parts.gpu.speed", BOTH),
    # Format 2 writes every field out; format 1 has a default for these or takes another form.
    "author-gone": ("author", GONE, "author", (2,)),
    "tags-gone": ("tags", GONE, "tags", (2,)),
    "lighting-gone": ("lighting", GONE, "lighting", (2,)),
    "fps-gone": ("screen.fps", GONE, "screen.fps", (2,)),
    "overlay-gone": ("screen.overlay", GONE, "screen.overlay", (2,)),
    "overlay-empty": ("screen.overlay", {}, "screen.overlay.layout", (2,)),
    "zoom-gone": ("screen.background.zoom", GONE, "screen.background.zoom", (2,)),
    "generator-gone": ("screen.background", {"type": "generated", "params": {}}, "screen.background.generator", (2,)),
    "generated-params-gone": ("screen.background", {"type": "generated", "generator": "solid"},
                              "screen.background.params", (2,)),
    "font-unknown": ("screen.overlay.font", "serif", "screen.overlay.font", (2,)),
    "clock-unknown": ("screen.overlay.clock", "1h", "screen.overlay.clock", (2,)),
    "contrast-unknown": ("screen.overlay.contrast", "high", "screen.overlay.contrast", (2,)),
    "key-capitals": ("screen.overlay.key", "Rainbow", "screen.overlay.key", (2,)),
    "outline-empty": ("screen.overlay.outline", "", "screen.overlay.outline", (2,)),
    "no-light-color": ("lighting.colors", [], "lighting.colors", (2,)),
    "light-with-opacity": ("lighting.colors", ["#00000080"], "lighting.colors[0]", (2,)),
    "parts-gone": ("lighting.parts", GONE, "lighting.parts", (2,)),
    "part-effect-one-text": ("lighting.parts.gpu.effect", "Wave", "lighting.parts.gpu.effect", (2,)),
}
CASES = {f"{name}-format-{schema}": (place, value, path, schema)
         for name, (place, value, path, formats) in VALUES.items() for schema in formats}


@pytest.mark.parametrize(("place", "value", "path", "schema"), CASES.values(), ids=CASES)
def test_wrong_values_are_refused(place, value, path, schema):
    document = _changed(place, value, schema)
    if path is None:
        assert read_theme(document).problems == ()
        return
    with pytest.raises(DocumentError) as refused:
        read_theme(document)
    assert refused.value.path == path


# (the place of the added key, what it holds, the problem format 1 gives, or None for none)
UNKNOWN = {
    "top": ("sparkles", 3, unknown_key("sparkles")),
    "screen": ("screen.sparkles", 3, unknown_key("screen.sparkles")),
    "background": ("screen.background.sparkles", 3, unknown_key("screen.background.sparkles")),
    "video-params": ("screen.background.params.sparkles", 3, unknown_key("screen.background.params.sparkles")),
    "overlay": ("screen.overlay.sparkles", 3, unknown_key("screen.overlay.sparkles")),
    "lighting": ("lighting.sparkles", 3, unknown_key("lighting.sparkles")),
    "board": ("lighting.board.sparkles", 3, unknown_key("lighting.board.sparkles")),
    "part": ("lighting.parts.gpu.sparkles", 3, unknown_key("lighting.parts.gpu.sparkles")),
    "widgets": ("screen.widgets", [{"type": "text"}], no_longer_used("screen.widgets")),
    "layouts": ("screen.layouts", {"tall": []}, no_longer_used("screen.layouts")),
    "zones": ("lighting.zones", {"gpu": {"effect": "blink"}}, no_longer_used("lighting.zones")),
    "widgets-empty": ("screen.widgets", [], None),
    "zones-empty": ("lighting.zones", {}, None),
}


@pytest.mark.parametrize(("place", "value", "problem"), UNKNOWN.values(), ids=UNKNOWN)
def test_unknown_fields(place, value, problem):
    old = read_theme(_changed(place, value, schema=1))
    assert old.problems == (() if problem is None else (problem,))
    assert old.theme == read_theme({**BASE, "schema": 2}).theme
    with pytest.raises(DocumentError) as refused:
        read_theme(_changed(place, value, schema=2))
    assert refused.value.path == place


SMALLEST = {"id": "ab", "name": "n", "screen": {"background": {"type": "generated"}}}
DEFAULTS = {
    "schema": 2, "id": "ab", "name": "n", "version": 1, "author": "", "license": "", "tags": [],
    "screen": {"fps": 24, "brightness": 100, "fast_screens_only": False,
               "background": {"type": "generated", "generator": "solid", "params": {}}, "overlay": None},
    "lighting": {"effect": "static", "colors": ["#FFFFFF"], "speed": 0.3, "brightness": 1, "parts": {}},
}
DEFAULT_OVERLAY = {
    "layout": "gauges", "text": "#FFFFFF", "label": "#FFFFFFAA", "accent": "#FFFFFF", "track": "#FFFFFF33",
    "warn": "#FF4D6D", "font": "light", "clock": "12h",
}


def _with_overlay(overlay):
    return {**SMALLEST, "screen": {**SMALLEST["screen"], "overlay": overlay}}


def _with_nothing_said(nothing):
    """The smallest theme with every key that has a default holding `nothing`."""
    return {
        **SMALLEST, "version": nothing, "author": nothing, "license": nothing, "tags": nothing,
        "screen": {"fps": nothing, "brightness": nothing, "fast_screens_only": nothing,
                   "background": {"type": "generated", "generator": nothing, "params": nothing},
                   "overlay": {**dict.fromkeys(DEFAULT_OVERLAY, nothing), "layout": "gauges",
                               **dict.fromkeys(("outline", "shadow", "card", "scrim", "contrast", "key"), nothing)}},
        "lighting": {"colors": nothing, "speed": nothing, "brightness": nothing, "parts": nothing},
    }


def _with_video(**said):
    return {**SMALLEST, "screen": {"background": {"type": "video", "file": "a.mp4", **said}}}


# What a row's theme writes under `screen` beside the defaults above.
NOTHING: dict[str, object] = {}
READOUTS = {"overlay": DEFAULT_OVERLAY}
VIDEO = {"background": {"type": "video", "file": "a.mp4", "zoom": 1}}


@pytest.mark.parametrize(("document", "screen"), [
    (SMALLEST, NOTHING),
    ({**SMALLEST, "schema": 1}, NOTHING),
    ({**SMALLEST, "lighting": None}, NOTHING),
    ({**SMALLEST, "lighting": {}}, NOTHING),
    (_with_overlay(None), NOTHING),
    (_with_overlay({}), NOTHING),
    (_with_overlay({"clock": ""}), READOUTS),
    (_with_nothing_said(None), READOUTS),
    (_with_nothing_said(""), READOUTS),
    (_with_nothing_said([]), READOUTS),
    (_with_video(), VIDEO),
    (_with_video(zoom=None), VIDEO),
], ids=["no-format-number", "format-1", "lighting-null", "lighting-empty", "overlay-null", "overlay-empty",
        "only-clock", "all-null", "all-empty-text", "all-empty-list", "video-only-a-file", "video-null-zoom"])
def test_format_1_defaults(document, screen):
    before = copy.deepcopy(document)
    read = read_theme(document)
    assert read.problems == ()
    assert theme_document(read.theme) == {**DEFAULTS, "screen": {**DEFAULTS["screen"], **screen}}
    assert document == before


@pytest.mark.parametrize("effect", [
    "static", "breathing", "pulse", "rotate", "gradient", "wave", "chase", "sparkle", "snowfall", "meadow", "stream",
    "stream2", "streamout", "screen", "off",
])
def test_every_lighting_effect_reads(effect):
    assert read_theme(_changed("lighting.effect", effect)).theme.lighting.effect == effect


def _written(theme_json, place):
    for key in place.split("."):
        theme_json = theme_json[key]
    return theme_json


def _unknown_choice(name, allowed, *, entry=False):
    return (unusable(f"screen.overlay.{name}", f"one of: {allowed}", entry=entry),)


# (the place, what format 1 holds there, what format 2 writes there, the problems)
CARRIED: dict[str, tuple[str, object, object, tuple[Problem, ...]]] = {
    "font-unknown": ("screen.overlay.font", "serif", "light", _unknown_choice("font", "sans, light")),
    "clock-unknown": ("screen.overlay.clock", 24, "12h", _unknown_choice("clock", "12h, 24h")),
    "contrast-off": ("screen.overlay.contrast", "off", "off", ()),
    "contrast-unknown": ("screen.overlay.contrast", "high", GONE,
                         _unknown_choice("contrast", "auto, off", entry=True)),
    "key-rainbow": ("screen.overlay.key", "RainBow", "rainbow", ()),
    "key-neutral": ("screen.overlay.key", "NEUTRAL", "neutral", ()),
    "key-color": ("screen.overlay.key", "#abcdef", "#ABCDEF", ()),
    "outline-empty": ("screen.overlay.outline", "", GONE, ()),
    "lights-with-opacity": ("lighting.colors", ["#11223344"], ["#112233"], ()),
    "board-with-opacity": ("lighting.board.color", "#11223344", "#112233", ()),
    "part-with-opacity": ("lighting.parts.gpu.colors", ["#11223344"], ["#112233"], ()),
    "part-one-effect": ("lighting.parts.gpu.effect", "Wave", ["Wave"], ()),
    "part-null-effect": ("lighting.parts.gpu.effect", None, GONE, ()),
}


@pytest.mark.parametrize(("place", "old", "new", "problems"), CARRIED.values(), ids=CARRIED)
def test_format_1_values_are_carried_over(place, old, new, problems):
    read = read_theme(_changed(place, old, schema=1))
    assert read.problems == problems
    written = theme_document(read.theme)
    if new is GONE:
        holder, key = place.rsplit(".", 1)
        assert key not in _written(written, holder)
    else:
        assert _written(written, place) == new


@pytest.mark.parametrize("schema", [3, 4.0])
def test_newer_theme_is_refused(schema):
    with pytest.raises(NewerFormatError) as newer:
        read_theme({**BASE, "schema": schema})
    assert newer.value.found == schema


PLACES = sorted({place for place, _, _, _ in VALUES.values()} | {place for place, _, _ in UNKNOWN.values()})


@given(st.sampled_from(PLACES), JSON, st.sampled_from(BOTH))
def test_any_value_is_read_or_refused(place, value, schema):
    try:
        read = read_theme(_changed(place, value, schema))
    except DocumentError:
        return
    assert read_theme(theme_document(read.theme)).theme == read.theme


@given(JSON)
@example({"schema": 2})
def test_any_document_is_read_or_refused(document):
    with pytest.raises(DocumentError):         # nothing this small is a theme
        read_theme(document)


@pytest.mark.parametrize(("hue_cycle", "tags", "color", "own"), [
    (12, ["custom", "dark"], RAINBOW, True),
    (None, ["customised"], parse_color("#19E62E"), False),
], ids=["cycle-own", "first-color-shipped"])
def test_light_color_and_own(hue_cycle, tags, color, own):
    theme = read_theme({**_changed("lighting.hue_cycle", hue_cycle), "tags": tags}).theme
    assert (light_color(theme), is_own(theme)) == (color, own)

"""config.json reads with 0.3.2's defaults, and it and build.json cost one bad value only (S9-AC-001, 002, 005)."""
import copy

import pytest
from hypothesis import given
from hypothesis import strategies as st

from rigtheme.core.build_profile import BuildMatch, BuildProfile, build_document, read_build
from rigtheme.core.color import RAINBOW, Color
from rigtheme.core.config import Config, ReadConfig, config_document, read_config
from rigtheme.core.document import DocumentError, NewerFormatError
from rigtheme.core.looks import Look


def test_config_defaults():
    read = read_config({})
    assert read == ReadConfig(Config(), ())
    config = read.config
    assert (config.openrgb_host, config.openrgb_port, config.lhm_url, config.ffmpeg) == ("127.0.0.1", 6742, "", "")
    assert (config.lighting_fps, config.companions, config.looks) == (30, True, ())


NAMES = st.text(min_size=1, max_size=8).filter(str.strip)
COLORS = st.builds(Color, st.integers(0, 255), st.integers(0, 255), st.integers(0, 255))
LOOKS = st.lists(
    st.builds(Look, id=NAMES, name=NAMES, color=COLORS | st.just(RAINBOW),
              themes=st.lists(NAMES, min_size=1, max_size=3).map(tuple)),
    max_size=3,
).map(tuple)
JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False, allow_infinity=False) | st.text(max_size=5),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=5), inner, max_size=3),
    max_leaves=8,
)
ADDRESSES = st.just("") | st.builds("{}{}".format, st.sampled_from(["http://", "https://"]), st.text(max_size=8))
CONFIGS = st.builds(
    Config, openrgb_host=st.text(min_size=1, max_size=255).filter(str.strip), openrgb_port=st.integers(1, 65535),
    lhm_url=ADDRESSES, ffmpeg=st.text(max_size=8), lighting_fps=st.floats(1, 120), companions=st.booleans(),
    looks=LOOKS,
)
BUILDS = st.builds(
    BuildProfile, note=st.text(max_size=8),
    match=st.builds(BuildMatch, maker=st.none() | NAMES, board=st.none() | NAMES, screen=st.none() | NAMES),
    looks=LOOKS,
    screen_turns=st.dictionaries(st.text(max_size=8), st.sampled_from([0, 90, 180, 270]), max_size=3),
    lighting=st.dictionaries(st.text(max_size=5), JSON, max_size=3),
)


@given(CONFIGS, BUILDS)
def test_config_and_builds_round_trip(config, profile):
    read = read_config(config_document(config))
    assert (read.config, read.problems) == (config, ())
    built = read_build(build_document(profile))
    assert (built.profile, built.problems) == (profile, ())


LOOK = {"id": "one", "name": "One", "color": "#19E62E", "themes": ["a", "b"]}
OTHER = {"id": "two", "name": "Two", "color": "rainbow", "themes": ["c"]}
CONFIG = {
    "openrgb_host": "10.0.0.5", "openrgb_port": 7000, "lhm_url": "http://pc:8086/data.json", "ffmpeg": "ffmpeg.exe",
    "lighting_fps": 12, "companions": False, "looks": [LOOK, OTHER],
}
BUILD = {
    "note": "bench", "match": {"maker": "Gigabyte", "board": "B550M", "screen": "none"}, "looks": [LOOK, OTHER],
    "screens": {"A1": {"rotate": 90}, "B2": {"rotate": 180}}, "lighting": {"fps": 12, "fps_note": "kept"},
}
FILES = {"config": (read_config, CONFIG), "build": (read_build, BUILD)}


def _holder(document, place):
    for key in place[:-1]:
        document = document[key]
    return document, place[-1]


def _changed(base, place, value):
    document = copy.deepcopy(base)
    holder, key = _holder(document, place)
    holder[key] = copy.deepcopy(value)
    return document


def _without(base, place):
    document = copy.deepcopy(base)
    holder, key = _holder(document, place)
    del holder[key]
    return document


def _record(read):
    return read.config if isinstance(read, ReadConfig) else read.profile


# (the file, the place changed, its value, the path of the one problem, what the file then reads as if without)
# No problem path: the value is read without a word. Nothing to be without: the rest reads as if nothing was changed.
VALUES: dict[str, tuple[str, tuple[str | int, ...], object, str | None, tuple[str | int, ...] | None]] = {
    "host-number": ("config", ("openrgb_host",), 5, "openrgb_host", ("openrgb_host",)),
    "host-blank": ("config", ("openrgb_host",), " ", "openrgb_host", ("openrgb_host",)),
    "host-longest": ("config", ("openrgb_host",), "h" * 255, None, None),
    "host-too-long": ("config", ("openrgb_host",), "h" * 256, "openrgb_host", ("openrgb_host",)),
    "host-null": ("config", ("openrgb_host",), None, None, ("openrgb_host",)),
    "port-least": ("config", ("openrgb_port",), 1, None, None),
    "port-most": ("config", ("openrgb_port",), 65535, None, None),
    "port-zero": ("config", ("openrgb_port",), 0, "openrgb_port", ("openrgb_port",)),
    "port-over": ("config", ("openrgb_port",), 65536, "openrgb_port", ("openrgb_port",)),
    "address-secure": ("config", ("lhm_url",), "https://pc", None, None),
    "address-empty": ("config", ("lhm_url",), "", None, None),
    "address-other": ("config", ("lhm_url",), "ftp://pc", "lhm_url", ("lhm_url",)),
    "address-number": ("config", ("lhm_url",), 1, "lhm_url", ("lhm_url",)),
    "ffmpeg-number": ("config", ("ffmpeg",), 1, "ffmpeg", ("ffmpeg",)),
    "fps-least": ("config", ("lighting_fps",), 1, None, None),
    "fps-most": ("config", ("lighting_fps",), 120, None, None),
    "fps-under": ("config", ("lighting_fps",), 0.9, "lighting_fps", ("lighting_fps",)),
    "fps-over": ("config", ("lighting_fps",), 120.1, "lighting_fps", ("lighting_fps",)),
    "companions-text": ("config", ("companions",), "no", "companions", ("companions",)),
    "config-looks-text": ("config", ("looks",), "red", "looks", ("looks",)),
    "config-unknown": ("config", ("sparkles",), 3, "sparkles", None),
    "look-text": ("config", ("looks", 0), "red", "looks[0]", ("looks", 0)),
    "look-id-blank": ("config", ("looks", 0, "id"), " ", "looks[0].id", ("looks", 0)),
    "look-name-number": ("config", ("looks", 0, "name"), 1, "looks[0].name", ("looks", 0)),
    "look-color-word": ("config", ("looks", 0, "color"), "red", "looks[0].color", ("looks", 0)),
    "look-themes-text": ("config", ("looks", 0, "themes"), "a", "looks[0].themes", ("looks", 0)),
    "look-themes-none": ("config", ("looks", 0, "themes"), [], "looks[0].themes", ("looks", 0)),
    "look-theme-number": ("config", ("looks", 0, "themes"), ["a", 1], "looks[0].themes[1]", ("looks", 0)),
    "look-theme-blank": ("config", ("looks", 1, "themes"), [""], "looks[1].themes[0]", ("looks", 1)),
    "look-unknown": ("config", ("looks", 0, "sparkles"), 3, "looks[0].sparkles", None),
    "note-number": ("build", ("note",), 1, "note", ("note",)),
    "match-text": ("build", ("match",), "any", "match", ("match",)),
    "maker-number": ("build", ("match", "maker"), 1, "match.maker", ("match", "maker")),
    "board-blank": ("build", ("match", "board"), "", "match.board", ("match", "board")),
    "screen-list": ("build", ("match", "screen"), ["none"], "match.screen", ("match", "screen")),
    "match-unknown": ("build", ("match", "sparkles"), 3, "match.sparkles", None),
    "build-look-color": ("build", ("looks", 1, "color"), "red", "looks[1].color", ("looks", 1)),
    "build-look-unknown": ("build", ("looks", 1, "sparkles"), 3, "looks[1].sparkles", None),
    "screens-list": ("build", ("screens",), [], "screens", ("screens",)),
    "screen-entry-text": ("build", ("screens", "A1"), "left", "screens.A1", ("screens", "A1")),
    "rotate-text": ("build", ("screens", "A1", "rotate"), "90", "screens.A1.rotate", ("screens", "A1")),
    "rotate-slant": ("build", ("screens", "A1", "rotate"), 45, "screens.A1.rotate", ("screens", "A1")),
    "rotate-fraction": ("build", ("screens", "A1", "rotate"), 90.5, "screens.A1.rotate", ("screens", "A1")),
    "rotate-no": ("build", ("screens", "A1", "rotate"), False, "screens.A1.rotate", ("screens", "A1")),
    "rotate-endless": ("build", ("screens", "A1", "rotate"), float("inf"), "screens.A1.rotate", ("screens", "A1")),
    "screen-unknown": ("build", ("screens", "A1", "sparkles"), 3, "screens.A1.sparkles", None),
    "lighting-list": ("build", ("lighting",), [1], "lighting", ("lighting",)),
    "build-unknown": ("build", ("sparkles",), 3, "sparkles", None),
}


@pytest.mark.parametrize(("file", "place", "value", "path", "without"), VALUES.values(), ids=VALUES)
def test_bad_and_newer_files(file, place, value, path, without):
    read, base = FILES[file]
    document = _changed(base, place, value)
    before = copy.deepcopy(document)
    result = read(document)
    assert [problem.path for problem in result.problems] == ([] if path is None else [path])
    if path is not None or without is not None:
        assert _record(result) == _record(read(base if without is None else _without(base, without)))
    assert document == before
    with pytest.raises(NewerFormatError) as newer:
        read({**document, "schema": 2})
    assert newer.value.found == 2
    with pytest.raises(DocumentError):
        read([document])


PLACES = sorted({(file, place) for file, place, _, _, _ in VALUES.values()}, key=str)


@given(st.sampled_from(PLACES), JSON, st.sampled_from([0, 1]))
def test_any_value_is_read_or_defaulted(where, value, schema):
    file, place = where
    read, base = FILES[file]
    result = read({**_changed(base, place, value), "schema": schema})
    written = config_document(result.config) if isinstance(result, ReadConfig) else build_document(result.profile)
    assert _record(read(written)) == _record(result)

"""theme.json: format 2, which is read strictly, and the way to it from format 1 (0.3.2's)."""
from __future__ import annotations

import copy
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Final, assert_never, cast, get_args

from rigtheme.core.color import Color, parse_color, parse_tint
from rigtheme.core.document import (
    DocumentError,
    Fields,
    JsonObject,
    Problem,
    no_longer_used,
    or_default,
    unknown_key,
    upgrade,
)
from rigtheme.core.theme import (
    Background,
    BoardLook,
    ClockStyle,
    Focus,
    GeneratedBackground,
    ImageBackground,
    KeyWord,
    Overlay,
    OverlayContrast,
    OverlayFont,
    OverlayLayout,
    PartLook,
    Theme,
    ThemeEffect,
    ThemeLighting,
    ThemeScreen,
    VideoBackground,
)

THEME_FORMAT: Final = 2

_ID_FORM: Final = r"[a-z0-9][a-z0-9-]{1,48}"
_LONGEST_EFFECT: Final = 40                    # of a board's or a part's effect: epic E2 decides what it may name
_BACKGROUND_KINDS: Final = ("video", "image", "generated")

# The keys format 2 has, level by level; format 1 drops every other one.
_TOP_KEYS: Final = ("schema", "id", "name", "version", "author", "license", "tags", "screen", "lighting")
_SCREEN_KEYS: Final = ("fps", "brightness", "fast_screens_only", "background", "overlay")
_BACKGROUND_KEYS: Final = {
    "video": ("type", "file", "focus", "zoom", "params"),
    "image": ("type", "file", "focus", "zoom"),
    "generated": ("type", "generator", "params"),
}
_VIDEO_PARAM_KEYS: Final = ("loop_seconds", "pulse_seconds")
_OPTIONAL_OVERLAY_KEYS: Final = ("outline", "shadow", "card", "scrim", "contrast", "key")
_OVERLAY_KEYS: Final = (
    "layout", "text", "label", "accent", "track", "warn", "font", "clock", *_OPTIONAL_OVERLAY_KEYS,
)
_LIGHTING_KEYS: Final = (
    "effect", "colors", "speed", "brightness", "hue_cycle", "min", "rest", "pulse_seconds", "board", "parts",
)
_BOARD_KEYS: Final = ("color", "effect", "speed")
_PART_KEYS: Final = ("colors", "effect", "speed")

# What 0.3.2 used where format 1 says nothing.
_EMPTY: Final = (None, "", [])
_THEME_DEFAULTS: Final[JsonObject] = {"version": 1, "author": "", "license": "", "tags": []}
_SCREEN_DEFAULTS: Final[JsonObject] = {"fps": 24, "brightness": 100, "fast_screens_only": False}
_GENERATED_DEFAULTS: Final[JsonObject] = {"generator": "solid", "params": {}}
_OVERLAY_DEFAULTS: Final[JsonObject] = {
    "text": "#FFFFFF", "label": "#FFFFFFAA", "accent": "#FFFFFF", "track": "#FFFFFF33", "warn": "#FF4D6D",
    "font": "light", "clock": "12h",
}
_LIGHTING_DEFAULTS: Final[JsonObject] = {"colors": ["#FFFFFF"], "speed": 0.3, "brightness": 1, "parts": {}}


@dataclass(frozen=True, slots=True)
class ReadTheme:
    """A theme, and what was dropped or defaulted on the way to it."""

    theme: Theme
    problems: tuple[Problem, ...]


def read_theme(document: object) -> ReadTheme:
    """The theme of a parsed theme.json of either format; DocumentError names the first value that does not fit."""
    upgraded, problems = upgrade(document, first=1, steps=(from_1_to_2,))
    fields = Fields(upgraded)
    fields.skip("schema")
    theme = Theme(
        id=_read_id(fields),
        name=fields.text("name"),
        version=fields.whole("version", 1),
        author=fields.words("author"),
        license=fields.words("license"),
        tags=_read_texts(fields, "tags"),
        screen=_read_screen(fields.section("screen")),
        lighting=_read_lighting(fields.section("lighting")),
    )
    fields.finish()
    return ReadTheme(theme, problems)


def from_1_to_2(document: JsonObject) -> tuple[JsonObject, tuple[Problem, ...]]:
    """A format 1 theme as format 2 writes it, and what was dropped; a wrong value is left for the reader."""
    problems: list[Problem] = []
    new = _with_defaults(_keep(document, "", _TOP_KEYS, problems), _THEME_DEFAULTS)
    _convert(new, "screen", partial(_screen_1, problems=problems))
    if new.get("lighting") in _EMPTY:
        new["lighting"] = {}
    _convert(new, "lighting", partial(_lighting_1, problems=problems))
    return new, tuple(problems)


def theme_document(theme: Theme) -> JsonObject:
    """The theme as a format 2 theme.json, which read_theme reads back."""
    return {
        "schema": THEME_FORMAT, "id": theme.id, "name": theme.name, "version": theme.version,
        "author": theme.author, "license": theme.license, "tags": list(theme.tags),
        "screen": _screen_document(theme.screen), "lighting": _lighting_document(theme.lighting),
    }


# Format 1 to format 2


def _keep(old: JsonObject, path: str, known: tuple[str, ...], problems: list[Problem], *,
          unused: tuple[str, ...] = ()) -> JsonObject:
    """The `known` keys of `old`; a Problem for every other one, and for an `unused` one only when it holds a thing."""
    fields = Fields(old, path)
    problems.extend(no_longer_used(fields.at(key)) for key in unused if old.get(key))
    fields.skip(*known, *unused)
    problems.extend(unknown_key(unread) for unread in fields.unread())
    return {key: old[key] for key in known if key in old}


def _with_defaults(old: JsonObject, defaults: JsonObject) -> JsonObject:
    missing = {key: copy.deepcopy(default) for key, default in defaults.items() if old.get(key) in _EMPTY}
    return {**old, **missing}


def _convert(holder: JsonObject, key: str, convert: Callable[[JsonObject], JsonObject]) -> None:
    """Converts the object under `key` of a document being built; anything else is the reader's to refuse."""
    value = holder.get(key)
    if isinstance(value, dict):
        holder[key] = convert(value)


def _screen_1(screen: JsonObject, *, problems: list[Problem]) -> JsonObject:
    kept = _keep(screen, "screen", _SCREEN_KEYS, problems, unused=("widgets", "layouts"))
    new = _with_defaults(kept, _SCREEN_DEFAULTS)
    if new.get("overlay") in (None, {}):
        new["overlay"] = None                  # no readouts
    _convert(new, "overlay", partial(_overlay_1, problems=problems))
    _convert(new, "background", partial(_background_1, problems=problems))
    return new


def _background_1(background: JsonObject, *, problems: list[Problem]) -> JsonObject:
    kind = background.get("type")
    if kind not in _BACKGROUND_KINDS:
        return background                      # the reader refuses the type before it looks at anything else
    new = _keep(background, "screen.background", _BACKGROUND_KEYS[str(kind)], problems)
    if kind == "generated":
        return _with_defaults(new, _GENERATED_DEFAULTS)
    _convert(new, "params", partial(_keep, path="screen.background.params", known=_VIDEO_PARAM_KEYS,
                                    problems=problems))
    if new.get("zoom") is None:
        new["zoom"] = 1                        # only when missing or null: an empty text or list is refused
    return new


def _overlay_1(overlay: JsonObject, *, problems: list[Problem]) -> JsonObject:
    kept = _keep(overlay, "screen.overlay", _OVERLAY_KEYS, problems)
    kept.setdefault("layout", "gauges")        # only when missing: an empty layout is refused
    new = _with_defaults(kept, _OVERLAY_DEFAULTS)
    for key in _OPTIONAL_OVERLAY_KEYS:
        if new.get(key) in _EMPTY:
            new.pop(key, None)
    _default_choices(new, problems)
    word = new.get("key")
    if isinstance(word, str) and word.lower() in get_args(KeyWord):
        new["key"] = word.lower()
    return new


def _default_choices(overlay: JsonObject, problems: list[Problem]) -> None:
    """A font, clock or contrast that is not in its set takes the default, with a Problem."""
    fields = Fields(overlay, "screen.overlay")
    for key, allowed in (("font", get_args(OverlayFont)), ("clock", get_args(ClockStyle))):
        overlay[key] = or_default(partial(fields.choice, key, allowed), str(_OVERLAY_DEFAULTS[key]), problems)
    if "contrast" in overlay:
        read = partial(fields.choice, "contrast", get_args(OverlayContrast))
        if or_default(read, None, problems, entry=True) is None:
            del overlay["contrast"]


def _lighting_1(lighting: JsonObject, *, problems: list[Problem]) -> JsonObject:
    kept = _keep(lighting, "lighting", _LIGHTING_KEYS, problems, unused=("zones",))
    kept.setdefault("effect", "static")        # only when missing: a null effect is refused
    new = _with_defaults(kept, _LIGHTING_DEFAULTS)
    new["colors"] = _each_without_alpha(new["colors"])
    _convert(new, "board", partial(_board_1, problems=problems))
    _convert(new, "parts", partial(_parts_1, problems=problems))
    return new


def _board_1(board: JsonObject, *, problems: list[Problem]) -> JsonObject:
    new = _keep(board, "lighting.board", _BOARD_KEYS, problems)
    if "color" in new:
        new["color"] = _without_alpha(new["color"])
    return new


def _parts_1(parts: JsonObject, *, problems: list[Problem]) -> JsonObject:
    holder = Fields(parts, "lighting.parts")
    new = dict(parts)                          # the keys are the parts' names, all kept
    for name in parts:
        _convert(new, name, partial(_part_1, path=holder.at(name), problems=problems))
    return new


def _part_1(part: JsonObject, *, path: str, problems: list[Problem]) -> JsonObject:
    new = _keep(part, path, _PART_KEYS, problems)
    if "colors" in new:
        new["colors"] = _each_without_alpha(new["colors"])
    if isinstance(new.get("effect"), str):
        new["effect"] = [new["effect"]]
    return new


def _without_alpha(color: object) -> object:
    """A light color with the opacity of #RRGGBBAA cut off, which 0.3.2 never used; anything else as it is."""
    if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{8}", color):
        return color[:7]
    return color


def _each_without_alpha(colors: object) -> object:
    return [_without_alpha(color) for color in colors] if isinstance(colors, list) else colors


# Reading format 2


def _read_id(fields: Fields) -> str:
    value = fields.words("id")
    if not re.fullmatch(_ID_FORM, value):
        raise DocumentError(fields.at("id"), "2 to 49 small letters, digits and dashes, not starting with a dash")
    return value


def _read_texts(fields: Fields, key: str, *, most: int | None = None) -> tuple[str, ...]:
    entries = fields.entries(key)
    places = entries.keys()                    # Fields has keys() but cannot itself be iterated
    return tuple(entries.words(place, most=most) for place in places)


def _read_colors(fields: Fields) -> tuple[Color, ...]:
    entries = fields.entries("colors")
    places = entries.keys()
    return tuple(entries.parsed(place, parse_color) for place in places)


def _read_screen(fields: Fields) -> ThemeScreen:
    screen = ThemeScreen(
        fps=fields.number("fps", 0, 60, above=True),
        brightness=fields.whole("brightness", 0, 100),
        fast_screens_only=fields.flag("fast_screens_only"),
        background=_read_background(fields.section("background")),
        overlay=_read_overlay(fields),
    )
    fields.finish()
    return screen


def _read_background(fields: Fields) -> Background:
    kind = fields.choice("type", _BACKGROUND_KINDS)
    background: Background
    if kind == "generated":
        background = GeneratedBackground(generator=fields.text("generator"), params=_read_params(fields))
    elif kind == "image":
        background = ImageBackground(file=_read_file(fields), focus=_read_focus(fields),
                                     zoom=fields.number("zoom", 1, 4))
    else:
        background = _read_video(fields)
    fields.finish()
    return background


def _read_video(fields: Fields) -> VideoBackground:
    file, focus, zoom = _read_file(fields), _read_focus(fields), fields.number("zoom", 1, 4)
    loop_seconds = pulse_seconds = None
    if fields.has("params"):
        params = fields.section("params")
        loop_seconds = _read_seconds(params, "loop_seconds")
        pulse_seconds = _read_seconds(params, "pulse_seconds")
        params.finish()
    return VideoBackground(file=file, loop_seconds=loop_seconds, pulse_seconds=pulse_seconds, focus=focus, zoom=zoom)


def _read_params(fields: Fields) -> JsonObject:
    params = fields.value("params")
    if not isinstance(params, dict):
        raise DocumentError(fields.at("params"), "an object")
    return params


def _read_file(fields: Fields) -> str:
    """A path that stays inside the theme's folder, with forward slashes."""
    file = fields.words("file")
    # An empty part is also what a leading slash, a trailing one or an empty path gives.
    if "\\" in file or ":" in file or not {"", ".", ".."}.isdisjoint(file.split("/")):
        raise DocumentError(fields.at("file"), "a relative path inside the theme")
    return file


def _read_focus(fields: Fields) -> Focus | None:
    if not fields.has("focus"):
        return None
    pair = fields.entries("focus")
    focus = Focus(across=pair.number("0", 0, 1), down=pair.number("1", 0, 1))
    pair.finish()
    return focus


def _read_overlay(screen: Fields) -> Overlay | None:
    written = screen.keys()
    if "overlay" not in written:               # null says "no readouts"; it has to be said
        raise DocumentError(screen.at("overlay"), "an object or null")
    if not screen.has("overlay"):
        return None
    fields = screen.section("overlay")
    overlay = Overlay(
        layout=cast(OverlayLayout, fields.choice("layout", get_args(OverlayLayout))),
        text=fields.parsed("text", parse_tint),
        label=fields.parsed("label", parse_tint),
        accent=fields.parsed("accent", parse_tint),
        track=fields.parsed("track", parse_tint),
        warn=fields.parsed("warn", parse_tint),
        font=cast(OverlayFont, fields.choice("font", get_args(OverlayFont))),
        clock=cast(ClockStyle, fields.choice("clock", get_args(ClockStyle))),
        outline=fields.parsed("outline", parse_tint) if fields.has("outline") else None,
        shadow=fields.parsed("shadow", parse_tint) if fields.has("shadow") else None,
        card=fields.parsed("card", parse_tint) if fields.has("card") else None,
        scrim=fields.parsed("scrim", parse_tint) if fields.has("scrim") else None,
        contrast=(cast(OverlayContrast, fields.choice("contrast", get_args(OverlayContrast)))
                  if fields.has("contrast") else None),
        key=fields.parsed("key", _parse_key) if fields.has("key") else None,
    )
    fields.finish()
    return overlay


def _parse_key(text: str) -> Color | KeyWord:
    return cast(KeyWord, text) if text in get_args(KeyWord) else parse_color(text)


def _read_lighting(fields: Fields) -> ThemeLighting:
    colors = _read_colors(fields)
    if not colors:
        raise DocumentError(fields.at("colors"), "at least one color")
    lighting = ThemeLighting(
        effect=cast(ThemeEffect, fields.choice("effect", get_args(ThemeEffect))),
        colors=colors,
        speed=fields.number("speed", 0, 1),
        brightness=fields.number("brightness", 0, 1),
        hue_cycle=_read_seconds(fields, "hue_cycle"),
        min=_read_share(fields, "min"),
        rest=_read_share(fields, "rest"),
        pulse_seconds=_read_seconds(fields, "pulse_seconds"),
        board=_read_board(fields.section("board")) if fields.has("board") else None,
        parts=_read_parts(fields.section("parts")),
    )
    fields.finish()
    return lighting


def _read_seconds(fields: Fields, key: str) -> float | None:
    return fields.number(key, 0, above=True) if fields.has(key) else None


def _read_share(fields: Fields, key: str) -> float | None:
    return fields.number(key, 0, 1) if fields.has(key) else None


def _read_effect(fields: Fields) -> str | None:
    return fields.words("effect", most=_LONGEST_EFFECT) if fields.has("effect") else None


def _read_board(fields: Fields) -> BoardLook:
    board = BoardLook(
        color=fields.parsed("color", parse_color) if fields.has("color") else None,
        effect=_read_effect(fields),
        speed=_read_share(fields, "speed"),
    )
    fields.finish()
    return board


def _read_parts(fields: Fields) -> dict[str, PartLook]:
    names = fields.keys()
    return {name: _read_part_look(fields.section(name)) for name in names}


def _read_part_look(fields: Fields) -> PartLook:
    look = PartLook(
        colors=_read_colors(fields) if fields.has("colors") else (),
        effects=_read_texts(fields, "effect", most=_LONGEST_EFFECT) if fields.has("effect") else (),
        speed=_read_share(fields, "speed"),
    )
    fields.finish()
    return look


# Writing format 2


def _set_only(values: JsonObject) -> JsonObject:
    """`values` without what is not set."""
    return {key: value for key, value in values.items() if value is not None}


def _screen_document(screen: ThemeScreen) -> JsonObject:
    return {
        "fps": screen.fps, "brightness": screen.brightness, "fast_screens_only": screen.fast_screens_only,
        "background": _background_document(screen.background),
        "overlay": None if screen.overlay is None else _overlay_document(screen.overlay),
    }


def _background_document(background: Background) -> JsonObject:
    match background:
        case VideoBackground():
            params = _set_only({"loop_seconds": background.loop_seconds, "pulse_seconds": background.pulse_seconds})
            return _set_only({
                "type": "video", "file": background.file, "focus": _focus_document(background.focus),
                "zoom": background.zoom, "params": params or None,
            })
        case ImageBackground():
            return _set_only({
                "type": "image", "file": background.file, "focus": _focus_document(background.focus),
                "zoom": background.zoom,
            })
        case GeneratedBackground():
            return {"type": "generated", "generator": background.generator,
                    "params": copy.deepcopy(background.params)}
        case _ as unreachable:
            assert_never(unreachable)


def _focus_document(focus: Focus | None) -> list[float] | None:
    return None if focus is None else [focus.across, focus.down]


def _overlay_document(overlay: Overlay) -> JsonObject:
    optional = {"outline": overlay.outline, "shadow": overlay.shadow, "card": overlay.card, "scrim": overlay.scrim}
    key = overlay.key
    return {
        "layout": overlay.layout, "text": overlay.text.hex, "label": overlay.label.hex,
        "accent": overlay.accent.hex, "track": overlay.track.hex, "warn": overlay.warn.hex,
        "font": overlay.font, "clock": overlay.clock,
        **{name: tint.hex for name, tint in optional.items() if tint is not None},
        **_set_only({"contrast": overlay.contrast, "key": key.hex if isinstance(key, Color) else key}),
    }


def _lighting_document(lighting: ThemeLighting) -> JsonObject:
    board = lighting.board
    return _set_only({
        "effect": lighting.effect, "colors": [color.hex for color in lighting.colors], "speed": lighting.speed,
        "brightness": lighting.brightness, "hue_cycle": lighting.hue_cycle, "min": lighting.min,
        "rest": lighting.rest, "pulse_seconds": lighting.pulse_seconds,
        "board": None if board is None else _set_only({
            "color": None if board.color is None else board.color.hex, "effect": board.effect, "speed": board.speed,
        }),
        "parts": {name: _part_document(look) for name, look in lighting.parts.items()},
    })


def _part_document(look: PartLook) -> JsonObject:
    return _set_only({
        "colors": [color.hex for color in look.colors] or None,
        "effect": list(look.effects) or None,
        "speed": look.speed,
    })

"""Light styles, the style of one part, the user's own looks and brightness, as values and as documents.

A record checks itself when it is made, so a wrong one cannot exist. The documents have 0.3.2's names, and what is
not set is left out of them.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import Final, Literal, cast, get_args

from rigtheme.core.color import RAINBOW, Color, LightColor, light_color_text, parse_color, parse_light_color
from rigtheme.core.document import DocumentError, Fields, JsonObject
from rigtheme.core.errors import RigThemeError
from rigtheme.core.looks import current_color

ChosenEffect = Literal[
    "breathing", "pulse", "static", "rotate", "cycle", "rainbow", "stream", "stream2", "streamout"]

MOST_OWN_LOOKS: Final = 24
MOST_LOOK_NAME: Final = 24
MOST_PART_COLORS: Final = 7
PART_KEY: Final = "part:"                      # what the key of a part's style starts with

# The keys of each document, in the order written.
STYLE_FIELDS: Final[tuple[str, ...]] = ("effect", "color", "color2", "speed")
PART_STYLE_FIELDS: Final[tuple[str, ...]] = ("effect", "speed", "colors", "brightness")
OWN_LOOK_FIELDS: Final[tuple[str, ...]] = ("id", "name", *STYLE_FIELDS, "light")
LEVELS_FIELDS: Final[tuple[str, ...]] = ("screen", "light")

_EFFECTS: Final = get_args(ChosenEffect)
_DEVICE_EFFECT_FORM: Final = r"[A-Za-z0-9 ._+()/&'-]{1,40}"
_LOOK_ID_FORM: Final = r"own-[0-9a-f]{8}"
_DRAWN: Final = "draw"                         # before the colon of a part's effect: RigTheme draws it
_OWN: Final = "own"                            # or the device runs it itself
_MOST_LEVEL: Final = 100                       # of a brightness or a speed
_UNSET_BRIGHTNESS: Final = 100                 # shown when neither the theme nor the PC has one

_Colors = tuple[Color, ...] | Literal["rainbow"]


class StyleError(RigThemeError):
    """A light setting that breaks a rule: which `field` and what was `expected`, never the value."""

    def __init__(self, field: str, expected: str) -> None:
        super().__init__(f"{field}: expected {expected}")
        self.field = field
        self.expected = expected


class LookError(RigThemeError):
    """A change to the user's own looks that cannot be made; the message is a sentence for the user."""


@dataclass(frozen=True, slots=True, kw_only=True)
class LightStyle:
    """The light style of a theme or a look; None is what the user did not set."""

    effect: ChosenEffect | None = None
    color: LightColor | None = None
    color2: Color | None = None
    speed: int | None = None

    def __post_init__(self) -> None:
        _check_level("speed", self.speed)


@dataclass(frozen=True, slots=True)
class DrawnEffect:
    """An effect RigTheme draws."""

    name: ChosenEffect


@dataclass(frozen=True, slots=True)
class DeviceEffect:
    """An effect a graphics card or a memory stick runs itself."""

    name: str

    def __post_init__(self) -> None:
        if not re.fullmatch(_DEVICE_EFFECT_FORM, self.name):
            raise StyleError("name", "1 to 40 letters, digits, spaces or ._+()/&'-")


@dataclass(frozen=True, slots=True, kw_only=True)
class PartStyle:
    """The light style of one part; None and no colors are what the user did not set."""

    effect: DrawnEffect | DeviceEffect | None = None
    speed: int | None = None
    colors: tuple[Color, ...] | Literal["rainbow"] = ()
    brightness: int | None = None

    def __post_init__(self) -> None:
        _check_level("speed", self.speed)
        if self.colors != RAINBOW and len(self.colors) > MOST_PART_COLORS:
            raise StyleError("colors", f"at most {MOST_PART_COLORS} colors")
        _check_level("brightness", self.brightness)


@dataclass(frozen=True, slots=True, kw_only=True)
class OwnLook:
    """A look the user saved. Its name is checked by save_look and read_own_look, not here."""

    id: str
    name: str
    style: LightStyle
    light: int | None

    def __post_init__(self) -> None:
        if not re.fullmatch(_LOOK_ID_FORM, self.id):
            raise StyleError("id", "own- and 8 characters of 0-9 and a-f")
        _check_level("light", self.light)


@dataclass(frozen=True, slots=True)
class Levels:
    """The brightness of the screen and of the lights, where set."""

    screen: int | None = None
    light: int | None = None

    def __post_init__(self) -> None:
        _check_level("screen", self.screen)
        _check_level("light", self.light)


@dataclass(frozen=True, slots=True)
class ShownLevels:
    """The brightness of the screen and of the lights as shown."""

    screen: int
    light: int

    def __post_init__(self) -> None:
        _check_level("screen", self.screen)
        _check_level("light", self.light)


def shown_levels(own: Levels, everywhere: Levels, *, rotating: bool) -> ShownLevels:
    """The theme's `own` levels unless `rotating`, else the PC's (`everywhere`), else 100."""
    theme = Levels() if rotating else own
    return ShownLevels(_first_set(theme.screen, everywhere.screen), _first_set(theme.light, everywhere.light))


def looks_name(text: str) -> str:
    """A look's name as it is kept: single spaces between its words and none around them."""
    return " ".join(text.split())


def same_name(first: str, second: str) -> bool:
    """Whether two looks' names are the same: spaces squeezed and case folded."""
    return looks_name(first).casefold() == looks_name(second).casefold()


def find_look(looks: Sequence[OwnLook], look_id: str) -> OwnLook:
    """The look with `look_id`; LookError when there is none."""
    place = _place_of(looks, look_id)
    if place is None:
        raise LookError("That look was deleted")
    return looks[place]


def save_look(looks: Sequence[OwnLook], look: OwnLook, *, new: bool) -> tuple[OwnLook, ...]:
    """`looks` with `look` added at the end when `new`, else in the place of the one with its id.

    LookError when it cannot be saved; StyleError when a new look has an id that is there already.
    """
    name = looks_name(look.name)
    if not name:
        raise LookError("Type a name first")
    if len(name) > MOST_LOOK_NAME:
        raise LookError(f"Use {MOST_LOOK_NAME} characters or fewer")
    place = _place_of(looks, look.id)
    if new and place is not None:
        raise StyleError("id", "an id that no saved look has")
    if not new:
        find_look(looks, look.id)              # refuses one that is gone
    if _is_taken(name, looks, by_another_than=look.id):
        raise LookError("That name is taken")
    if new and len(looks) >= MOST_OWN_LOOKS:
        raise LookError(f"You can save up to {MOST_OWN_LOOKS} looks. Delete one first.")
    saved = replace(look, name=name)
    if place is None:
        return (*looks, saved)
    return (*looks[:place], saved, *looks[place + 1:])


def delete_look(looks: Sequence[OwnLook], look_id: str) -> tuple[OwnLook, ...]:
    """`looks` without the one with `look_id`; LookError when there is none."""
    place = looks.index(find_look(looks, look_id))
    return (*looks[:place], *looks[place + 1:])


def read_style(fields: Fields) -> LightStyle:
    """The style `fields` holds; DocumentError for a value or a key that does not fit."""
    style = _read_style_values(fields)
    fields.finish()
    return style


def read_part_style(fields: Fields) -> PartStyle:
    """The part's style `fields` holds; DocumentError for a value or a key that does not fit."""
    build = partial(
        PartStyle,
        effect=_read_part_effect(fields) if fields.has("effect") else None,
        speed=_read_level(fields, "speed"),
        colors=_read_colors(fields),
        brightness=_read_level(fields, "brightness"),
    )
    fields.finish()
    return _made_at(fields, build)


def read_own_look(fields: Fields) -> OwnLook:
    """The own look `fields` holds; DocumentError for a value, a name or a key that does not fit."""
    look_id = fields.words("id")
    name = looks_name(fields.words("name"))
    if not 1 <= len(name) <= MOST_LOOK_NAME:
        raise DocumentError(fields.at("name"), f"a name of 1 to {MOST_LOOK_NAME} characters")
    build = partial(OwnLook, id=look_id, name=name, style=_read_style_values(fields),
                    light=_read_level(fields, "light"))
    fields.finish()
    return _made_at(fields, build)


def read_levels(fields: Fields) -> Levels:
    """The levels `fields` holds; DocumentError for a value or a key that does not fit."""
    levels = Levels(_read_level(fields, "screen"), _read_level(fields, "light"))
    fields.finish()
    return levels


def style_document(style: LightStyle) -> JsonObject:
    """The style as state.json keeps it, which read_style reads back."""
    return _set_only({
        "effect": style.effect,
        "color": None if style.color is None else light_color_text(style.color),
        "color2": None if style.color2 is None else style.color2.hex,
        "speed": style.speed,
    })


def part_style_document(style: PartStyle) -> JsonObject:
    """The part's style as state.json keeps it, which read_part_style reads back."""
    return _set_only({
        "effect": None if style.effect is None else _part_effect_text(style.effect),
        "speed": style.speed,
        "colors": _color_texts(style.colors),
        "brightness": style.brightness,
    })


def own_look_document(look: OwnLook) -> JsonObject:
    """The own look as state.json keeps it, which read_own_look reads back."""
    light = _set_only({"light": look.light})
    return {"id": look.id, "name": look.name, **style_document(look.style), **light}


def levels_document(levels: Levels) -> JsonObject:
    """The levels as state.json keeps them, which read_levels reads back."""
    return _set_only({"screen": levels.screen, "light": levels.light})


def _check_level(field: str, value: int | None) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= _MOST_LEVEL:
        raise StyleError(field, f"a whole number from 0 to {_MOST_LEVEL}")


def _first_set(theme: int | None, pc: int | None) -> int:
    if theme is not None:
        return theme
    return _UNSET_BRIGHTNESS if pc is None else pc


def _place_of(looks: Sequence[OwnLook], look_id: str) -> int | None:
    return next((place for place, look in enumerate(looks) if look.id == look_id), None)


def _is_taken(name: str, looks: Sequence[OwnLook], *, by_another_than: str) -> bool:
    return any(look.id != by_another_than and same_name(look.name, name) for look in looks)


def _read_style_values(fields: Fields) -> LightStyle:
    """The style's four keys, without refusing others: an own look has more of them."""
    return LightStyle(
        effect=cast(ChosenEffect, fields.choice("effect", _EFFECTS)) if fields.has("effect") else None,
        color=current_color(fields.parsed("color", parse_light_color)) if fields.has("color") else None,
        color2=current_color(fields.parsed("color2", parse_color)) if fields.has("color2") else None,
        speed=_read_level(fields, "speed"),
    )


def _read_level(fields: Fields, key: str) -> int | None:
    return fields.whole(key, 0, _MOST_LEVEL) if fields.has(key) else None


def _read_part_effect(fields: Fields) -> DrawnEffect | DeviceEffect:
    kind, _, name = fields.text("effect").partition(":")
    if kind == _DRAWN and name in _EFFECTS:
        return DrawnEffect(cast(ChosenEffect, name))
    if kind == _OWN:
        try:
            return DeviceEffect(name)
        except StyleError as error:    # the record's field is `name`, the document's is `effect`
            raise DocumentError(fields.at("effect"), error.expected) from error
    raise DocumentError(fields.at("effect"), f"{_DRAWN}: and an effect, or {_OWN}: and a name")


def _read_colors(fields: Fields) -> _Colors:
    if not fields.has("colors"):
        return ()
    listed = fields.items("colors")
    if len(listed) == 1 and isinstance(listed[0], str) and listed[0].lower() == RAINBOW:
        return RAINBOW
    entries = fields.entries("colors")
    places = entries.keys()                    # Fields has keys() but cannot itself be iterated
    return tuple(current_color(entries.parsed(place, parse_color)) for place in places)


def _made_at[T](fields: Fields, build: Callable[[], T]) -> T:
    """build()'s record; its StyleError becomes a DocumentError at the value's own path."""
    try:
        return build()
    except StyleError as error:
        raise DocumentError(fields.at(error.field), error.expected) from error


def _part_effect_text(effect: DrawnEffect | DeviceEffect) -> str:
    prefix = _DRAWN if isinstance(effect, DrawnEffect) else _OWN
    return f"{prefix}:{effect.name}"


def _color_texts(colors: _Colors) -> list[str] | None:
    if colors == RAINBOW:
        return [RAINBOW]
    return [color.hex for color in colors] or None


def _set_only(values: dict[str, object]) -> JsonObject:
    return {key: value for key, value in values.items() if value is not None}

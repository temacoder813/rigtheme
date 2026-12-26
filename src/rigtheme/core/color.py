"""Colors as values, and how their texts are read and written."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, Literal

from rigtheme.core.errors import RigThemeError

RAINBOW: Final = "rainbow"

_OPAQUE: Final = 255
_COLOR_FORM = r"#[0-9a-fA-F]{6}"
_TINT_FORM = r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?"
_NOT_A_COLOR = "not a #RRGGBB color"
_NOT_A_TINT = "not a #RRGGBB or #RRGGBBAA color"


class ColorError(RigThemeError):
    """A text or a channel that is not a color; the message never holds what was given."""


@dataclass(frozen=True, slots=True, order=True)
class Color:
    """One color: three channels, each a whole number from 0 to 255."""

    red: int
    green: int
    blue: int

    def __post_init__(self) -> None:
        if not all(0 <= channel <= 255 for channel in (self.red, self.green, self.blue)):
            raise ColorError(_NOT_A_COLOR)

    @property
    def hex(self) -> str:
        """`#RRGGBB` in capitals."""
        return f"#{self.red:02X}{self.green:02X}{self.blue:02X}"


@dataclass(frozen=True, slots=True)
class Tint:
    """A color with an opacity from 0 to 255."""

    color: Color
    alpha: int

    def __post_init__(self) -> None:
        if not 0 <= self.alpha <= _OPAQUE:
            raise ColorError(_NOT_A_TINT)

    @property
    def hex(self) -> str:
        """`#RRGGBB` when opaque, else `#RRGGBBAA`, in capitals."""
        return self.color.hex if self.alpha == _OPAQUE else f"{self.color.hex}{self.alpha:02X}"


LightColor = Color | Literal["rainbow"]


def parse_color(text: str) -> Color:
    """The color of `#RRGGBB` in any case; ColorError for anything else."""
    if not re.fullmatch(_COLOR_FORM, text):
        raise ColorError(_NOT_A_COLOR)
    return _color_of(text)


def parse_tint(text: str) -> Tint:
    """The tint of `#RRGGBB` or `#RRGGBBAA` in any case; ColorError for anything else."""
    if not re.fullmatch(_TINT_FORM, text):
        raise ColorError(_NOT_A_TINT)
    return Tint(_color_of(text), int(text[7:] or "FF", 16))


def parse_light_color(text: str) -> LightColor:
    """A color as parse_color reads it, or rainbow in any case."""
    return RAINBOW if text.lower() == RAINBOW else parse_color(text)


def light_color_text(value: LightColor) -> str:
    """The text parse_light_color reads back as `value`."""
    return value.hex if isinstance(value, Color) else value


def _color_of(text: str) -> Color:
    return Color(int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16))

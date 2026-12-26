"""A theme: what a screen shows and how the lights behave, as immutable records.

theme_format checks every value when it reads a theme; the records check nothing again.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

from rigtheme.core.color import RAINBOW, Color, LightColor, Tint
from rigtheme.core.document import JsonObject

ThemeEffect = Literal[
    "static", "breathing", "pulse", "rotate", "gradient", "wave", "chase", "sparkle", "snowfall", "meadow",
    "stream", "stream2", "streamout", "screen", "off",
]
OverlayLayout = Literal["gauges", "minimal", "clock", "gpu", "none"]
OverlayFont = Literal["sans", "light"]
ClockStyle = Literal["12h", "24h"]
OverlayContrast = Literal["auto", "off"]
KeyWord = Literal["rainbow", "neutral"]

_OWN_TAG: Final = "custom"


@dataclass(frozen=True, slots=True, kw_only=True)
class Focus:
    """The point of a picture that stays on the screen, as shares of its width and height."""

    across: float
    down: float


@dataclass(frozen=True, slots=True, kw_only=True)
class VideoBackground:
    """A video in the theme's folder."""

    file: str
    loop_seconds: float | None
    pulse_seconds: float | None
    focus: Focus | None
    zoom: float


@dataclass(frozen=True, slots=True, kw_only=True)
class ImageBackground:
    """A picture in the theme's folder."""

    file: str
    focus: Focus | None
    zoom: float


@dataclass(frozen=True, slots=True, kw_only=True)
class GeneratedBackground:
    """A background that is drawn: which generator, and its settings as given."""

    generator: str
    params: JsonObject


Background = VideoBackground | ImageBackground | GeneratedBackground


@dataclass(frozen=True, slots=True, kw_only=True)
class Overlay:
    """The readouts over the background, and their colors."""

    layout: OverlayLayout
    text: Tint
    label: Tint
    accent: Tint
    track: Tint
    warn: Tint
    font: OverlayFont
    clock: ClockStyle
    outline: Tint | None
    shadow: Tint | None
    card: Tint | None
    scrim: Tint | None
    contrast: OverlayContrast | None
    key: Color | KeyWord | None                # the color the readouts are matched to


@dataclass(frozen=True, slots=True, kw_only=True)
class ThemeScreen:
    """What a screen shows; no overlay means no readouts."""

    fps: float
    brightness: int
    fast_screens_only: bool
    background: Background
    overlay: Overlay | None


@dataclass(frozen=True, slots=True, kw_only=True)
class BoardLook:
    """What the lights of the main board do differently."""

    color: Color | None
    effect: str | None
    speed: float | None


@dataclass(frozen=True, slots=True, kw_only=True)
class PartLook:
    """What one kind of part does differently; `effects` in the order of choice."""

    colors: tuple[Color, ...]
    effects: tuple[str, ...]
    speed: float | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ThemeLighting:
    """How the lights behave."""

    effect: ThemeEffect
    colors: tuple[Color, ...]
    speed: float
    brightness: float
    hue_cycle: float | None
    min: float | None
    rest: float | None
    pulse_seconds: float | None
    board: BoardLook | None
    parts: Mapping[str, PartLook]


@dataclass(frozen=True, slots=True, kw_only=True)
class Theme:
    """One theme."""

    id: str
    name: str
    version: int
    author: str
    license: str
    tags: tuple[str, ...]
    screen: ThemeScreen
    lighting: ThemeLighting


def light_color(theme: Theme) -> LightColor:
    """Rainbow when the theme cycles through the hues, else its first color."""
    return RAINBOW if theme.lighting.hue_cycle is not None else theme.lighting.colors[0]


def is_own(theme: Theme) -> bool:
    """Whether the user made the theme."""
    return _OWN_TAG in theme.tags

"""All of a PC's settings in one record, and what a user can change in it.

Every change returns a new Settings, and a mapping given in is never changed. Settings checks nothing across its
fields: the functions here keep those rules, and the reader of the saved file puts a wrong one right.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Final, Literal

from rigtheme.core.errors import RigThemeError
from rigtheme.core.looks import OfferedLook
from rigtheme.core.parts import Header, Part, shared_parts
from rigtheme.core.rotation import RotationSettings, next_theme, stamp_step
from rigtheme.core.styles import (
    PART_KEY,
    Levels,
    LightStyle,
    OwnLook,
    PartStyle,
    ShownLevels,
    delete_look,
    find_look,
    save_look,
    shown_levels,
)

Readout = Literal["time", "weather", "gpu", "cpu"]

READOUTS: Final[tuple[Readout, ...]] = ("time", "weather", "gpu", "cpu")    # shown always in this order
PANEL_OPACITIES: Final[tuple[int, ...]] = tuple(range(100, -1, -5))
TEXT_SIZES: Final[tuple[int, ...]] = (80, 90, 100, 110, 120)


class SettingsError(RigThemeError):
    """A change to the settings that cannot be made; the message is a sentence for the user."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Place:
    """Where the weather is for, and how the place was found."""

    name: str
    latitude: float
    longitude: float
    found_by: Literal["windows", "typed"]


@dataclass(frozen=True, slots=True)
class Weather:
    """The weather's unit and place: "off" is the user's choice of no weather, None is not chosen yet."""

    unit: Literal["F", "C"] = "F"
    place: Place | Literal["off"] | None = None


@dataclass(frozen=True, slots=True)
class SeenLights:
    """The light devices seen, and the light headers seen, each with its count of lights."""

    devices: frozenset[str]
    headers: Mapping[Header, int]


@dataclass(frozen=True, slots=True, kw_only=True)
class Settings:
    """Everything a PC keeps about what its user chose; a theme's entries are under its id."""

    active_theme: str | None = None
    appearance: Literal["dark", "light"] | None = None                  # None: as Windows is
    everywhere: Levels = field(default_factory=Levels)                  # the PC's own brightness
    theme_levels: Mapping[str, Levels] = field(default_factory=dict)
    light_styles: Mapping[str, LightStyle] = field(default_factory=dict)
    own_looks: tuple[OwnLook, ...] = ()
    own_look: str | None = None                                         # the id of the one in use
    parts: tuple[Part, ...] = ()
    part_styles: Mapping[str, Mapping[str, PartStyle]] = field(default_factory=dict)    # theme, then device or part
    rotation: RotationSettings = field(default_factory=RotationSettings)
    taken_out: frozenset[str] = frozenset()                             # themes left out of the rotation
    played: Mapping[str, int] = field(default_factory=dict)
    readouts: tuple[Readout, ...] | None = None                         # None: as the theme has them; empty: none
    panel_opacity: int | None = None
    text_size: int | None = None
    weather: Weather = field(default_factory=Weather)
    lights_on: bool = True
    lights_delay: float = 0.0
    seen_lights: SeenLights | None = None
    left_alone: frozenset[str] = frozenset()                            # devices the user chose not to set up
    asked_devices: frozenset[str] | None = None                         # devices decided about; None: never asked
    tray_told: bool = False
    update_check: bool = True
    update_seen: str | None = None


def show_theme(settings: Settings, theme_id: str | None) -> Settings:
    """The settings with `theme_id` showing; no look of the user's own is in use then."""
    return replace(settings, active_theme=theme_id, own_look=None)


def switch_rotation(settings: Settings, *, on: bool) -> Settings:
    """The settings with the rotation `on` or off; switching it on keeps the brightness that is showing."""
    rotation = replace(settings.rotation, on=on)
    if settings.rotation.on or not on:
        return replace(settings, rotation=rotation)
    shown = levels_of(settings, settings.active_theme)
    return replace(settings, rotation=rotation, everywhere=Levels(shown.screen, shown.light))


def set_level(settings: Settings, theme_id: str | None, *, screen: int | None = None,
              light: int | None = None) -> Settings:
    """The settings with the brightness given; None leaves one as it is. StyleError for one outside 0 to 100.

    It is the theme's own, or the PC's while the themes rotate or when no theme is showing.
    """
    if theme_id is None or settings.rotation.on:
        return replace(settings, everywhere=_with_levels(settings.everywhere, screen=screen, light=light))
    own = _with_levels(_own_levels(settings, theme_id), screen=screen, light=light)
    return replace(settings, theme_levels=_with_entry(settings.theme_levels, theme_id, own, empty=Levels()))


def clear_level(settings: Settings, theme_id: str | None, which: Literal["screen", "light"]) -> Settings:
    """The settings without the theme's own brightness of the screen or of the lights."""
    if theme_id is None:
        return settings
    own = _own_levels(settings, theme_id)
    cleared = replace(own, screen=None) if which == "screen" else replace(own, light=None)
    return replace(settings, theme_levels=_with_entry(settings.theme_levels, theme_id, cleared, empty=Levels()))


def set_style(settings: Settings, theme_id: str | None, style: LightStyle) -> Settings:
    """The settings with `style` as the theme's light style, an empty one taken away; SettingsError with no theme."""
    theme = _showing(theme_id)
    return replace(settings, light_styles=_with_entry(settings.light_styles, theme, style, empty=LightStyle()))


def set_part_style(settings: Settings, theme_id: str | None, key: str, style: PartStyle) -> Settings:
    """The settings with `style` for one device or part on a theme, an empty one taken away.

    `key` is the device's key, or PART_KEY and the part's id. SettingsError with no theme showing.
    """
    theme = _showing(theme_id)
    styles = _with_entry(settings.part_styles.get(theme, {}), key, style, empty=PartStyle())
    return replace(settings, part_styles=_with_entry(settings.part_styles, theme, styles, empty={}))


def keep_look(settings: Settings, look: OwnLook, *, new: bool) -> Settings:
    """The settings with `look` saved and in use; the lights are not changed. save_look's errors are passed on."""
    return replace(settings, own_looks=save_look(settings.own_looks, look, new=new), own_look=look.id)


def use_look(settings: Settings, look_id: str, theme_id: str | None) -> Settings:
    """The settings with an own look's style and light brightness on the theme showing.

    SettingsError with no theme showing, LookError when the look was deleted.
    """
    theme = _showing(theme_id)
    look = find_look(settings.own_looks, look_id)
    used = set_style(settings, theme, look.style)
    if look.light is not None:
        used = set_level(used, theme, light=look.light)
    return replace(used, own_look=look.id)


def drop_look(settings: Settings, look_id: str) -> Settings:
    """The settings without that own look, the lights left as they are; LookError when it was deleted."""
    in_use = None if settings.own_look == look_id else settings.own_look
    return replace(settings, own_looks=delete_look(settings.own_looks, look_id), own_look=in_use)


def leave_device(settings: Settings, key: str) -> Settings:
    """The settings with the light device `key` to be left alone."""
    return replace(settings, left_alone=settings.left_alone | {key}, asked_devices=_asked(settings, key))


def set_up_device(settings: Settings, key: str) -> Settings:
    """The settings with the light device `key` set up, so no longer left alone."""
    return replace(settings, left_alone=settings.left_alone - {key}, asked_devices=_asked(settings, key))


def rotate(settings: Settings, looks: Sequence[OfferedLook]) -> Settings:
    """One step of the rotation; the same object when there is nothing to step to."""
    chosen = next_theme(settings.active_theme, looks, settings.played)
    if chosen is None:
        return settings
    played = stamp_step(settings.active_theme, chosen, looks, settings.played)
    return replace(settings, active_theme=chosen, played=played)


def levels_of(settings: Settings, theme_id: str | None) -> ShownLevels:
    """The brightness of the screen and of the lights as shown for a theme."""
    return shown_levels(_own_levels(settings, theme_id), settings.everywhere, rotating=settings.rotation.on)


def part_styles_of(settings: Settings, theme_id: str | None) -> dict[str, PartStyle]:
    """The styles of devices and parts on a theme, without those of parts that share their lights."""
    if theme_id is None:
        return {}
    shared = {PART_KEY + part_id for part_id in shared_parts(settings.parts)}
    return {key: style for key, style in settings.part_styles.get(theme_id, {}).items() if key not in shared}


def _showing(theme_id: str | None) -> str:
    if theme_id is None:
        raise SettingsError("No theme is showing")
    return theme_id


def _own_levels(settings: Settings, theme_id: str | None) -> Levels:
    return Levels() if theme_id is None else settings.theme_levels.get(theme_id, Levels())


def _with_levels(levels: Levels, *, screen: int | None, light: int | None) -> Levels:
    return Levels(levels.screen if screen is None else screen, levels.light if light is None else light)


def _with_entry[T](entries: Mapping[str, T], key: str, value: T, *, empty: T) -> dict[str, T]:
    """A copy of `entries` with `value` at `key`; an empty value takes the entry away."""
    changed = {**entries, key: value}
    if value == empty:
        del changed[key]
    return changed


def _asked(settings: Settings, key: str) -> frozenset[str]:
    return (settings.asked_devices or frozenset()) | {key}

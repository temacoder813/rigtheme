"""state.json, the settings file: format 1, read value by value, and written with 0.3.2's names.

A bad value costs that value only, or the smallest thing that holds it, and no problem text ever holds it.
"""
from __future__ import annotations

import math
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import partial
from typing import Final, Literal, cast

from rigtheme.core.document import (
    DocumentError,
    Fields,
    JsonObject,
    Problem,
    names_nothing,
    or_default,
    over_limit,
    twice,
    unknown_key,
    unusable,
    upgrade,
)
from rigtheme.core.parts import MOST_LEDS, MOST_PARTS, PART_FIELDS, Header, Part, part_document, read_part
from rigtheme.core.rotation import RotationSettings
from rigtheme.core.settings import (
    PANEL_OPACITIES,
    READOUTS,
    TEXT_SIZES,
    Place,
    Readout,
    SeenLights,
    Settings,
    Weather,
)
from rigtheme.core.settings_migration import from_0_to_1
from rigtheme.core.styles import (
    LEVELS_FIELDS,
    MOST_OWN_LOOKS,
    OWN_LOOK_FIELDS,
    PART_KEY,
    PART_STYLE_FIELDS,
    STYLE_FIELDS,
    DeviceEffect,
    Levels,
    OwnLook,
    PartStyle,
    levels_document,
    own_look_document,
    part_style_document,
    read_levels,
    read_own_look,
    read_part_style,
    read_style,
    same_name,
    style_document,
)

SETTINGS_FORMAT: Final = 1

_APPEARANCES: Final = ("dark", "light")
_UNITS: Final = ("F", "C")
_FOUND_BY: Final = ("windows", "typed")
_NO_PLACE_KEYS: Final = ("unit", "off")
_PLACE_KEYS: Final = ("unit", "off", "lat", "lon", "place", "from")
_MOST_NAME: Final = 120                        # characters of a theme's id or a device's key
_NAME_WORDS: Final = f"text of 1 to {_MOST_NAME} characters"
_MOST_PLACE_NAME: Final = 60
_LONGEST_DELAY: Final = 5                      # seconds before the lights follow

# What each key of an entry or a section is checked with on its own; None: the whole entry's reader judges it.
_Checks = Mapping[str, Callable[[Fields], object] | None]

_LEVELS_CHECKS: Final[_Checks] = dict.fromkeys(LEVELS_FIELDS, read_levels)
_STYLE_CHECKS: Final[_Checks] = dict.fromkeys(STYLE_FIELDS, read_style)
_PART_STYLE_CHECKS: Final[_Checks] = dict.fromkeys(PART_STYLE_FIELDS, read_part_style)
_LOOK_CHECKS: Final[_Checks] = {**dict.fromkeys(OWN_LOOK_FIELDS), **_STYLE_CHECKS, "light": read_levels}
_PART_CHECKS: Final[_Checks] = dict.fromkeys(PART_FIELDS)


@dataclass(frozen=True, slots=True)
class ReadSettings:
    """A PC's settings, and what was dropped or defaulted on the way to them."""

    settings: Settings
    problems: tuple[Problem, ...]


def read_settings(document: object) -> ReadSettings:
    """The settings of a parsed state.json, of format 1 or of 0.3.x; a bad value is left out, with a Problem.

    DocumentError when it is no object or has no usable format number; NewerFormatError when it is newer.
    """
    upgraded, dropped = upgrade(document, first=0, steps=(from_0_to_1,))
    fields = Fields(upgraded)
    fields.skip("schema")
    problems = list(dropped)
    settings = _read_all(fields, problems)
    problems.extend(unknown_key(path) for path in fields.unread())
    return ReadSettings(settings, tuple(problems))


def settings_document(settings: Settings) -> JsonObject:
    """The settings as a format 1 state.json, which read_settings reads back."""
    seen, asked, readouts = settings.seen_lights, settings.asked_devices, settings.readouts
    values: dict[str, object] = {              # None is left out, so an empty list or mapping is made None
        "schema": SETTINGS_FORMAT,
        "active_theme": settings.active_theme,
        "appearance": settings.appearance,
        "screen_brightness": settings.everywhere.screen,
        "light_brightness": settings.everywhere.light,
        "theme_levels": {theme: levels_document(own) for theme, own in settings.theme_levels.items()} or None,
        "light_styles": {theme: style_document(style) for theme, style in settings.light_styles.items()} or None,
        "own_looks": [own_look_document(look) for look in settings.own_looks] or None,
        "own_look": settings.own_look,
        "own_parts": [part_document(part) for part in settings.parts] or None,
        "part_styles": _part_styles_document(settings.part_styles) or None,
        "rotate": {"on": settings.rotation.on, "seconds": settings.rotation.seconds},
        "rotation_skip": sorted(settings.taken_out) or None,
        "played": dict(settings.played) or None,
        "readouts": None if readouts is None else list(readouts),
        "panel_opacity": settings.panel_opacity,
        "text_size": settings.text_size,
        "weather": _weather_document(settings.weather),
        "lights_on": settings.lights_on,
        "lights_delay": settings.lights_delay,
        "seen_lit": None if seen is None else _seen_document(seen),
        "left_alone": sorted(settings.left_alone) or None,
        "lit_walk": None if asked is None else {"done": sorted(asked)},
        "tray_told": settings.tray_told,
        "update_check": settings.update_check,
        "update_seen": settings.update_seen,
    }
    return {key: value for key, value in values.items() if value is not None}


def _read_all(fields: Fields, problems: list[Problem]) -> Settings:
    looks = _read_looks(fields, problems)
    levels = partial(_read_entry, checks=_LEVELS_CHECKS, read=read_levels, problems=problems)
    styles = partial(_read_entry, checks=_STYLE_CHECKS, read=read_style, problems=problems)
    parts = partial(_read_theme_parts, problems=problems)
    return Settings(
        active_theme=_value(fields, "active_theme", _read_name, default=None, problems=problems),
        appearance=_value(fields, "appearance", _read_appearance, default=None, problems=problems),
        everywhere=Levels(
            _value(fields, "screen_brightness", _read_level, default=None, problems=problems),
            _value(fields, "light_brightness", _read_level, default=None, problems=problems),
        ),
        theme_levels=_named_entries(fields, "theme_levels", levels, problems),
        light_styles=_named_entries(fields, "light_styles", styles, problems),
        own_looks=looks,
        own_look=_read_own_look_id(fields, looks, problems),
        parts=_read_parts(fields, problems),
        part_styles=_named_entries(fields, "part_styles", parts, problems),
        rotation=_read_rotation(fields, problems),
        taken_out=_read_names(fields, "rotation_skip", problems),
        played=_named_entries(fields, "played", _read_stamp, problems),
        readouts=_read_readouts(fields, problems),
        panel_opacity=_value(fields, "panel_opacity", partial(_read_step, steps=PANEL_OPACITIES),
                             default=None, problems=problems),
        text_size=_value(fields, "text_size", partial(_read_step, steps=TEXT_SIZES), default=None, problems=problems),
        weather=_read_weather(fields, problems),
        lights_on=_value(fields, "lights_on", Fields.flag, default=True, problems=problems),
        lights_delay=_value(fields, "lights_delay", _read_delay, default=0.0, problems=problems),
        seen_lights=_read_seen_lights(fields, problems),
        left_alone=_read_names(fields, "left_alone", problems),
        asked_devices=_read_asked_devices(fields, problems),
        tray_told=_value(fields, "tray_told", Fields.flag, default=False, problems=problems),
        update_check=_value(fields, "update_check", Fields.flag, default=True, problems=problems),
        update_seen=_value(fields, "update_seen", _read_update_seen, default=None, problems=problems),
    )


def _value[T](fields: Fields, key: str, read: Callable[[Fields, str], T], *, default: T,
              problems: list[Problem]) -> T:
    """`default` without a word when `key` is not there, else read()'s value or `default` with a Problem."""
    return or_default(partial(read, fields, key), default, problems) if fields.has(key) else default


def _open(fields: Fields, key: str, problems: list[Problem]) -> Fields | None:
    """The object under `key`; None when it is not there or, with a Problem, when it is no object."""
    return _value(fields, key, Fields.section, default=None, problems=problems)


def _cleaned(section: Fields, checks: _Checks, problems: list[Problem]) -> Fields:
    """`section` without the keys that `checks` does not have and the values a check refuses, each with a Problem."""
    kept: JsonObject = {}
    keys = section.keys()                      # Fields has keys() but cannot itself be iterated
    for key in keys:
        if key not in checks:
            problems.append(unknown_key(section.at(key)))
        elif section.has(key):
            alone = {key: section.value(key)}
            check = checks[key]
            try:
                if check is not None:
                    check(Fields(alone, section.path))
            except DocumentError as error:
                problems.append(unusable(section.at(key), error.expected, entry=True))
            else:
                kept.update(alone)
    return Fields(kept, section.path)


def _mapping[T](section: Fields, read: Callable[[Fields, str], T], problems: list[Problem]) -> dict[str, T]:
    """Each entry of `section` read on its own; one with a bad name or value is left out, with a Problem."""
    kept: dict[str, T] = {}
    names = section.keys()
    for name in names:
        if not 1 <= len(name) <= _MOST_NAME:
            problems.append(unusable(section.at(name), _NAME_WORDS, entry=True))
            continue
        entry = or_default(partial(read, section, name), None, problems, entry=True)
        if entry is not None:
            kept[name] = entry
    return kept


def _named_entries[T](fields: Fields, key: str, read: Callable[[Fields, str], T],
                      problems: list[Problem]) -> dict[str, T]:
    section = _open(fields, key, problems)
    return {} if section is None else _mapping(section, read, problems)


def _each[T](entries: Fields, read: Callable[[Fields, str], T], problems: list[Problem]) -> list[tuple[str, T]]:
    """Each entry of a list read on its own, with its path; a bad one is left out, with a Problem."""
    kept: list[tuple[str, T]] = []
    places = entries.keys()
    for place in places:
        entry = or_default(partial(read, entries, place), None, problems, entry=True)
        if entry is not None:
            kept.append((entries.at(place), entry))
    return kept


def _listed[T](fields: Fields, key: str, read: Callable[[Fields, str], T],
               problems: list[Problem]) -> list[tuple[str, T]] | None:
    """The list under `key` as _each reads it; None when there is no list there."""
    entries = _value(fields, key, Fields.entries, default=None, problems=problems)
    return None if entries is None else _each(entries, read, problems)


def _first_of_each[T](listed: list[tuple[str, T]], same: Callable[[T, T], bool], most: int,
                      problems: list[Problem]) -> tuple[T, ...]:
    """The first `most` entries that are not there already; every other one is left out, with a Problem."""
    kept: list[T] = []
    for path, entry in listed:
        if any(same(entry, other) for other in kept):
            problems.append(twice(path))
        elif len(kept) == most:
            problems.append(over_limit(path, most))
        else:
            kept.append(entry)
    return tuple(kept)


def _read_entry[T](section: Fields, key: str, *, checks: _Checks, read: Callable[[Fields], T],
                   problems: list[Problem]) -> T:
    return read(_cleaned(section.section(key), checks, problems))


def _read_looks(fields: Fields, problems: list[Problem]) -> tuple[OwnLook, ...]:
    read = partial(_read_entry, checks=_LOOK_CHECKS, read=read_own_look, problems=problems)
    listed = _listed(fields, "own_looks", read, problems) or []
    return _first_of_each(listed, _same_look, MOST_OWN_LOOKS, problems)


def _same_look(first: OwnLook, second: OwnLook) -> bool:
    return first.id == second.id or same_name(first.name, second.name)


def _read_own_look_id(fields: Fields, looks: tuple[OwnLook, ...], problems: list[Problem]) -> str | None:
    look_id = _value(fields, "own_look", Fields.words, default=None, problems=problems)
    if look_id is None or any(look.id == look_id for look in looks):
        return look_id
    problems.append(names_nothing("own_look"))
    return None


def _read_parts(fields: Fields, problems: list[Problem]) -> tuple[Part, ...]:
    read = partial(_read_entry, checks=_PART_CHECKS, read=read_part, problems=problems)
    listed = _listed(fields, "own_parts", read, problems) or []
    return _first_of_each(listed, _same_part, MOST_PARTS, problems)


def _same_part(first: Part, second: Part) -> bool:
    return first.id == second.id


def _read_theme_parts(section: Fields, theme: str, *, problems: list[Problem]) -> dict[str, PartStyle]:
    return _mapping(section.section(theme), partial(_read_part_style, problems=problems), problems)


def _read_part_style(section: Fields, key: str, *, problems: list[Problem]) -> PartStyle:
    """A device's or a part's style: only a device runs an effect of its own, only a part has a brightness."""
    entry = section.section(key)
    style = read_part_style(_cleaned(entry, _PART_STYLE_CHECKS, problems))
    if key.startswith(PART_KEY):
        if isinstance(style.effect, DeviceEffect):
            problems.append(unusable(entry.at("effect"), "draw: and an effect", entry=True))
            return replace(style, effect=None)
    elif style.brightness is not None:
        problems.append(unusable(entry.at("brightness"), "no brightness for a whole device", entry=True))
        return replace(style, brightness=None)
    return style


def _read_rotation(fields: Fields, problems: list[Problem]) -> RotationSettings:
    section = _open(fields, "rotate", problems)
    if section is None:
        return RotationSettings()
    known = _cleaned(section, dict.fromkeys(("on", "seconds")), problems)
    return or_default(partial(_rotation_of, known), RotationSettings(), problems)


def _rotation_of(section: Fields) -> RotationSettings:
    on = section.flag("on")
    seconds = _reworded(partial(section.whole, "seconds", -sys.maxsize), "a whole number")
    return RotationSettings.held(on, seconds)


def _read_weather(fields: Fields, problems: list[Problem]) -> Weather:
    section = _open(fields, "weather", problems)
    if section is None:
        return Weather()
    known = _cleaned(section, dict.fromkeys(_weather_keys(section)), problems)
    return or_default(partial(_weather_of, known), Weather(), problems)


def _weather_keys(section: Fields) -> tuple[str, ...]:
    """The keys of the form the section has: only a chosen place has the place's keys."""
    off = section.has("off") and section.value("off") is True
    placed = section.has("lat") or section.has("lon")
    return _PLACE_KEYS if placed and not off else _NO_PLACE_KEYS


def _weather_of(section: Fields) -> Weather:
    unit = cast(Literal["F", "C"], section.choice("unit", _UNITS))
    if section.has("off") and section.flag("off"):
        return Weather(unit, "off")
    if not (section.has("lat") or section.has("lon")):
        return Weather(unit)
    place = Place(
        name=section.words("place", most=_MOST_PLACE_NAME),
        latitude=section.number("lat", -90, 90),
        longitude=section.number("lon", -180, 180),
        found_by=cast(Literal["windows", "typed"], section.choice("from", _FOUND_BY)),
    )
    return Weather(unit, place)


def _read_seen_lights(fields: Fields, problems: list[Problem]) -> SeenLights | None:
    section = _open(fields, "seen_lit", problems)
    if section is None:
        return None
    known = _cleaned(section, dict.fromkeys(("devices", "headers")), problems)
    return or_default(partial(_seen_lights_of, known), None, problems)


def _seen_lights_of(section: Fields) -> SeenLights:
    devices = section.entries("devices")
    headers = section.section("headers")
    places, names = devices.keys(), headers.keys()
    return SeenLights(
        frozenset(_read_name(devices, place) for place in places),
        {_header_of(headers, name): headers.whole(name, 0, MOST_LEDS) for name in names},
    )


def _header_of(headers: Fields, name: str) -> Header:
    lines = name.split("\n")
    if len(lines) != 2:
        raise DocumentError(headers.at(name), "a device and a zone, on two lines")
    return Header(lines[0], lines[1])


def _read_asked_devices(fields: Fields, problems: list[Problem]) -> frozenset[str] | None:
    section = _open(fields, "lit_walk", problems)
    if section is None:
        return None
    known = _cleaned(section, {"done": None}, problems)
    done = or_default(partial(known.entries, "done"), None, problems)
    if done is None:
        return None
    return frozenset(name for _, name in _each(done, _read_name, problems))


def _read_names(fields: Fields, key: str, problems: list[Problem]) -> frozenset[str]:
    return frozenset(name for _, name in _listed(fields, key, _read_name, problems) or [])


def _read_readouts(fields: Fields, problems: list[Problem]) -> tuple[Readout, ...] | None:
    listed = _listed(fields, "readouts", _read_readout, problems)
    if listed is None:
        return None
    chosen = {readout for _, readout in listed}
    return tuple(readout for readout in READOUTS if readout in chosen)


def _read_readout(entries: Fields, place: str) -> str:
    return entries.choice(place, READOUTS)


def _read_name(fields: Fields, key: str) -> str:
    """A theme's id or a device's key."""
    name = fields.words(key)
    if 1 <= len(name) <= _MOST_NAME:
        return name
    raise DocumentError(fields.at(key), _NAME_WORDS)


def _read_appearance(fields: Fields, key: str) -> Literal["dark", "light"]:
    return cast(Literal["dark", "light"], fields.choice(key, _APPEARANCES))


def _read_level(fields: Fields, key: str) -> int:
    return fields.whole(key, 0, 100)


def _read_stamp(fields: Fields, key: str) -> int:
    return fields.whole(key, 0)


def _read_delay(fields: Fields, key: str) -> float:
    return fields.number(key, 0, _LONGEST_DELAY)


def _read_step(fields: Fields, key: str, *, steps: tuple[int, ...]) -> int:
    """The step nearest to the number there; of two as near, the one that comes first in `steps`."""
    number = _reworded(partial(fields.number, key, -math.inf), "a number")
    held = min(max(number, min(steps)), max(steps))    # far outside them, every step looks as near as every other
    return min(steps, key=lambda step: abs(step - held))


def _read_update_seen(fields: Fields, key: str) -> str:
    """A text, or a number kept as its text."""
    value = fields.value(key)
    if isinstance(value, str):
        return value
    _reworded(partial(fields.number, key, -math.inf), "text or a number")
    return str(value)


def _reworded[T](read: Callable[[], T], expected: str) -> T:
    """read()'s value; its error says `expected`, where Fields would word a lower limit that nothing should read."""
    try:
        return read()
    except DocumentError as error:
        raise DocumentError(error.path, expected) from error


def _part_styles_document(styles: Mapping[str, Mapping[str, PartStyle]]) -> JsonObject:
    return {theme: {key: part_style_document(style) for key, style in own.items()} for theme, own in styles.items()}


def _weather_document(weather: Weather) -> JsonObject:
    place = weather.place
    if isinstance(place, Place):
        return {"unit": weather.unit, "lat": place.latitude, "lon": place.longitude, "place": place.name,
                "from": place.found_by}
    return {"unit": weather.unit, **({"off": True} if place == "off" else {})}


def _seen_document(seen: SeenLights) -> JsonObject:
    headers = {f"{header.device}\n{header.zone}": count for header, count in seen.headers.items()}
    return {"devices": sorted(seen.devices), "headers": headers}

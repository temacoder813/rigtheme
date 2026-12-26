"""build.json: what one kind of build needs, as format 1 and as 0.3.x wrote it, with no format number."""
from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from typing import Final, Literal, cast

from rigtheme.core.document import DocumentError, Fields, JsonObject, Problem, or_default, unknown_key, upgrade
from rigtheme.core.looks import Look
from rigtheme.core.looks_format import look_document, looks_from_0, read_looks

BUILD_FORMAT: Final = 1

# A mode, and a remark for the builder that no program reads.
_LEFT_BEHIND: Final = ("lights_only", "looks_note")
_QUARTER_TURN: Final = 90
_FULL_TURN: Final = 360

_Turn = Literal[0, 90, 180, 270]


@dataclass(frozen=True, slots=True)
class BuildMatch:
    """What a PC has for a build profile to be its own; None is what the profile does not ask about."""

    maker: str | None
    board: str | None
    screen: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class BuildProfile:
    """The build profile: its looks, how its screens are turned, and its light map as given."""

    note: str = ""
    match: BuildMatch
    looks: tuple[Look, ...] = ()
    screen_turns: Mapping[str, _Turn]          # by a screen's serial or driver
    lighting: JsonObject                       # epic E2, which drives the lights, gives it its types


@dataclass(frozen=True, slots=True)
class ReadBuild:
    """A build profile, and what was dropped or defaulted on the way to it."""

    profile: BuildProfile
    problems: tuple[Problem, ...]


def read_build(document: object) -> ReadBuild:
    """The profile of a parsed build.json; a bad value is defaulted or left out, with a Problem.

    DocumentError when it is no object or has no usable format number; NewerFormatError when it is newer.
    """
    upgraded, dropped = upgrade(document, first=0, steps=(_from_0_to_1,))
    fields = Fields(upgraded)
    fields.skip("schema")
    problems = list(dropped)
    profile = BuildProfile(
        note=_read_note(fields, problems),
        match=_read_match(fields, problems),
        looks=read_looks(fields, problems),
        screen_turns=_read_screen_turns(fields, problems),
        lighting=_read_lighting(fields, problems),
    )
    problems.extend(unknown_key(path) for path in fields.unread())
    return ReadBuild(profile, tuple(problems))


def build_document(profile: BuildProfile) -> JsonObject:
    """The profile as a format 1 build.json, which read_build reads back."""
    match = {"maker": profile.match.maker, "board": profile.match.board, "screen": profile.match.screen}
    values: JsonObject = {
        "note": profile.note,
        "match": {key: value for key, value in match.items() if value is not None},
        "looks": [look_document(look) for look in profile.looks],
        "screens": {name: {"rotate": turn} for name, turn in profile.screen_turns.items()},
        "lighting": copy.deepcopy(profile.lighting),
    }
    return {"schema": BUILD_FORMAT, **{key: value for key, value in values.items() if value}}


def _from_0_to_1(document: JsonObject) -> tuple[JsonObject, tuple[Problem, ...]]:
    kept = {key: value for key, value in document.items() if key not in _LEFT_BEHIND}
    return looks_from_0(kept), ()


def _read_note(fields: Fields, problems: list[Problem]) -> str:
    return or_default(partial(fields.words, "note"), "", problems) if fields.has("note") else ""


def _read_match(fields: Fields, problems: list[Problem]) -> BuildMatch:
    match = or_default(partial(fields.section, "match"), None, problems) if fields.has("match") else None
    if match is None:
        return BuildMatch(None, None, None)
    read = BuildMatch(
        maker=_read_name(match, "maker", problems),
        board=_read_name(match, "board", problems),
        screen=_read_name(match, "screen", problems),
    )
    problems.extend(unknown_key(path) for path in match.unread())
    return read


def _read_name(fields: Fields, key: str, problems: list[Problem]) -> str | None:
    return or_default(partial(fields.text, key), None, problems) if fields.has(key) else None


def _read_screen_turns(fields: Fields, problems: list[Problem]) -> dict[str, _Turn]:
    screens = or_default(partial(fields.section, "screens"), None, problems) if fields.has("screens") else None
    if screens is None:
        return {}
    turns: dict[str, _Turn] = {}
    names = screens.keys()                     # Fields has keys() but cannot itself be iterated
    for name in names:
        turn: _Turn | None = or_default(partial(_read_turn, screens, name, problems), None, problems, entry=True)
        if turn is not None:
            turns[name] = turn
    return turns


def _read_turn(screens: Fields, name: str, problems: list[Problem]) -> _Turn | None:
    """How the screen `name` is turned, or None when that is not said."""
    fields = screens.section(name)
    said = fields.has("rotate")
    problems.extend(unknown_key(path) for path in fields.unread())
    if not said:
        return None
    degrees = fields.value("rotate")
    # Not Fields.whole: any whole number of quarter turns fits, below nothing too, as 0.3.2 took it.
    if isinstance(degrees, bool) or not isinstance(degrees, int | float) or degrees % _QUARTER_TURN != 0:
        raise DocumentError(fields.at("rotate"), f"a whole number that is a multiple of {_QUARTER_TURN}")
    return cast(_Turn, int(degrees % _FULL_TURN))


def _read_lighting(fields: Fields, problems: list[Problem]) -> JsonObject:
    return or_default(partial(_read_object, fields, "lighting"), {}, problems) if fields.has("lighting") else {}


def _read_object(fields: Fields, key: str) -> JsonObject:
    value = fields.value(key)
    if not isinstance(value, dict):
        raise DocumentError(fields.at(key), "an object")
    return value

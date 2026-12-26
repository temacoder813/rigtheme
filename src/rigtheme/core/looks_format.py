"""The named colors as config.json and build.json hold them, and which of them a PC offers."""
from __future__ import annotations

from functools import partial
from typing import Final

from rigtheme.core.color import light_color_text, parse_light_color
from rigtheme.core.document import DocumentError, Fields, JsonObject, Problem, or_default, unknown_key
from rigtheme.core.looks import DEFAULT_LOOKS, Look

_LOOK_KEYS: Final = ("id", "name", "color", "themes")


def read_look(fields: Fields) -> Look:
    """The look `fields` holds; DocumentError for a value that does not fit. Other keys are the caller's."""
    look_id = fields.text("id")
    name = fields.text("name")
    color = fields.parsed("color", parse_light_color)
    return Look(id=look_id, name=name, color=color, themes=_read_themes(fields))


def read_looks(fields: Fields, problems: list[Problem]) -> tuple[Look, ...]:
    """The looks under `looks`, if any; a bad one and an unknown key are left out, each with a Problem."""
    if not fields.has("looks"):
        return ()
    entries = or_default(partial(fields.entries, "looks"), None, problems)
    if entries is None:
        return ()
    looks: list[Look] = []
    places = entries.keys()                    # Fields has keys() but cannot itself be iterated
    for place in places:
        look = or_default(partial(_read_entry, entries, place, problems), None, problems, entry=True)
        if look is not None:
            looks.append(look)
    return tuple(looks)


def looks_from_0(document: JsonObject) -> JsonObject:
    """`document` with the single `theme` of a 0.3.x look made a list of one; the rest is the reader's to check."""
    looks = document.get("looks")
    if not isinstance(looks, list):
        return document
    return {**document, "looks": [_with_theme_list(look) for look in looks]}


def look_document(look: Look) -> JsonObject:
    """The look as config.json and build.json keep it, which read_look reads back."""
    return {"id": look.id, "name": look.name, "color": light_color_text(look.color), "themes": list(look.themes)}


def pc_looks(config: tuple[Look, ...], build: tuple[Look, ...]) -> tuple[Look, ...]:
    """The config's looks, or the named ones when it has none, then the build's; the first of an id wins."""
    by_id: dict[str, Look] = {}
    for look in (*(config or DEFAULT_LOOKS), *build):
        by_id.setdefault(look.id, look)
    return tuple(by_id.values())


def _read_entry(entries: Fields, place: str, problems: list[Problem]) -> Look:
    fields = entries.section(place)
    fields.skip(*_LOOK_KEYS)                   # so an unknown key is told apart even when a value is refused
    problems.extend(unknown_key(path) for path in fields.unread())
    return read_look(fields)


def _read_themes(fields: Fields) -> tuple[str, ...]:
    entries = fields.entries("themes")
    places = entries.keys()
    if not places:
        raise DocumentError(fields.at("themes"), "at least one theme")
    return tuple(entries.text(place) for place in places)


def _with_theme_list(look: object) -> object:
    if not isinstance(look, dict) or "theme" not in look or look.get("themes") is not None:
        return look
    rest = {key: value for key, value in look.items() if key != "theme"}
    return {**rest, "themes": [look["theme"]]}

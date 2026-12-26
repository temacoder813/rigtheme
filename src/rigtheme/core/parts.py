"""Lit parts (fans, a cooler, strimers, light strips), and which of them share their lights.

A Part checks itself when it is made, so a wrong part cannot exist. Its document has 0.3.2's names.
"""
from __future__ import annotations

import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from typing import Final, Literal, cast, get_args

from rigtheme.core.document import DocumentError, Fields, JsonObject
from rigtheme.core.errors import RigThemeError

PartKind = Literal["fan", "cooler", "gpu_strimer", "board_strimer", "strip"]

MOST_PARTS: Final = 24
MOST_LEDS: Final = 2000                        # on one header
MOST_LANES: Final = 12
MOST_FANS: Final = 12
MOST_ALSO: Final = 4
MOST_NAME: Final = 40
PART_FIELDS: Final[tuple[str, ...]] = (        # the names in a part's document, in the order written
    "id", "kind", "name", "device", "zone", "start", "leds", "lanes", "fans", "ring",
    "reverse", "serpentine", "outside", "self_lit", "also",
)

_KINDS: Final = get_args(PartKind)
_RING_KINDS: Final = ("fan", "cooler")         # rings of lights: they have fans, the others have light guides
_USUAL_LIGHTS: Final[dict[PartKind, int]] = {
    "fan": 12, "cooler": 16, "gpu_strimer": 108, "board_strimer": 120, "strip": 20,
}
_USUAL_LANES: Final[dict[PartKind, int]] = {"gpu_strimer": 4, "board_strimer": 6}    # the others have 1
_ID_FORM: Final = r"[A-Za-z0-9_-]{1,24}"
_MOST_HEADER_NAME: Final = 120                 # characters of a device's or a zone's name
_ANY_WHOLE: Final = -sys.maxsize               # the reader takes every whole number: Part holds the limits
_NOT_ON_THE_HEADER: Final = "Those lights are not on this header"


class PartError(RigThemeError):
    """A part, or a change to the list of parts, that breaks a rule; the message is a sentence for the user."""


@dataclass(frozen=True, slots=True)
class Header:
    """A light header: the device it is on and the header's name."""

    device: str
    zone: str


@dataclass(frozen=True, slots=True)
class Run:
    """Lights in a row on a header: the first one and how many."""

    first: int
    count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class Part:
    """One lit part; PartError when it breaks a rule."""

    id: str
    kind: PartKind
    name: str
    header: Header | None                      # None: on no header
    start: int
    leds: int
    lanes: int
    fans: int
    ring: int                                  # lights in one ring; 0: shared evenly between the fans
    reverse: bool
    serpentine: bool
    outside: bool
    self_lit: bool
    also: tuple[Run, ...]                      # lights of other parts this one shows too

    def __post_init__(self) -> None:
        # The order of the checks is the order in which a part with several faults is refused.
        self._check_identity()
        self._check_header()
        self._check_lights()
        if self.kind in _RING_KINDS:
            self._check_rings()
        else:
            self._check_guides()
        self._check_also()

    def _check_identity(self) -> None:
        _require(re.fullmatch(_ID_FORM, self.id) is not None, "That part has a bad id")
        _require(self.kind in _KINDS, "Pick a fan, a cooler, a strimer or a strip")
        squeezed = " ".join(self.name.split())
        _require(len(self.name) <= MOST_NAME and self.name == squeezed, f"Use {MOST_NAME} characters or fewer")

    def _check_header(self) -> None:
        if self.header is None:
            return
        names = (self.header.device, self.header.zone)
        # state.json joins the two with a line break, so neither may hold one.
        kept = all(1 <= len(name) <= _MOST_HEADER_NAME and name.splitlines() == [name] for name in names)
        _require(kept, "Pick a light header")
        _require(not self.self_lit, "A part on a light header is run by RigTheme, so it has no controller of its own")

    def _check_lights(self) -> None:
        _require(1 <= self.leds <= MOST_LEDS, f"Use 1 to {MOST_LEDS:,} lights")
        _require(self.start >= 0 and self.start + self.leds <= MOST_LEDS, _NOT_ON_THE_HEADER)
        _require(self.header is not None or (self.start == 0 and not self.also), _NOT_ON_THE_HEADER)

    def _check_rings(self) -> None:
        _require(self.lanes == 1, "A fan or a cooler has no light guides")
        _require(not self.serpentine, "Only a part with light guides side by side can fold back")
        _require(1 <= self.fans <= MOST_FANS, f"Use 1 to {MOST_FANS} fans")
        _require(0 <= self.ring <= self.leds, "One ring cannot have more lights than the part")

    def _check_guides(self) -> None:
        _require(1 <= self.lanes <= MOST_LANES, f"Use 1 to {MOST_LANES} light guides")
        _require(not self.serpentine or self.lanes >= 2, "Only a part with light guides side by side can fold back")
        _require(self.fans == 1 and self.ring == 0, "Only a fan or a cooler has fans")

    def _check_also(self) -> None:
        _require(len(self.also) <= MOST_ALSO, f"A part can share up to {MOST_ALSO} runs of lights")
        for run in self.also:
            _require(run.first >= 0 and run.count >= 1 and run.first + run.count <= MOST_LEDS, _NOT_ON_THE_HEADER)


def usual_lights(kind: PartKind, fans: int = 1) -> int:
    """The lights of a part nobody counted; a fan or a cooler has that many for each of its `fans`."""
    return _USUAL_LIGHTS[kind] * (fans if kind in _RING_KINDS else 1)


def usual_lanes(kind: PartKind) -> int:
    """The light guides of a part nobody counted."""
    return _USUAL_LANES.get(kind, 1)


def shared_parts(parts: Sequence[Part]) -> dict[str, tuple[str, ...]]:
    """The parts that cannot be set alone: from each one's id to the names of the parts that change with it.

    A part with no name is named by its kind. The names are in list order.
    """
    tied: dict[str, tuple[str, ...]] = {}
    for part in parts:
        if part.header is None:
            continue
        changed = tuple(other.name or other.kind for other in parts
                        if other.id != part.id and _shows_lights_of(other, part))
        if changed:
            tied[part.id] = changed
    return tied


def add_part(parts: Sequence[Part], part: Part) -> tuple[Part, ...]:
    """`parts` with `part` at the end; PartError when the list is full or the id is taken."""
    _require(len(parts) < MOST_PARTS, f"You can add up to {MOST_PARTS} parts")
    _require(all(other.id != part.id for other in parts), "That part is there already")
    return (*parts, part)


def change_part(parts: Sequence[Part], part: Part) -> tuple[Part, ...]:
    """`parts` with `part` in the place of the one with its id; PartError when there is none."""
    place = _place_of(parts, part.id)
    return (*parts[:place], part, *parts[place + 1:])


def remove_part(parts: Sequence[Part], part_id: str) -> tuple[Part, ...]:
    """`parts` without the one with `part_id`; PartError when there is none."""
    place = _place_of(parts, part_id)
    return (*parts[:place], *parts[place + 1:])


def read_part(fields: Fields) -> Part:
    """The part `fields` holds; DocumentError for a value, a key or a part that does not fit."""
    build = partial(
        Part,
        id=fields.words("id"),
        kind=cast(PartKind, fields.words("kind")),    # Part refuses a kind it does not know
        name=fields.words("name"),
        header=_read_header(fields),
        start=_read_whole(fields, "start"),
        leds=_read_whole(fields, "leds"),
        lanes=_read_whole(fields, "lanes"),
        fans=_read_whole(fields, "fans"),
        ring=_read_whole(fields, "ring"),
        reverse=fields.flag("reverse"),
        serpentine=fields.flag("serpentine"),
        outside=fields.flag("outside"),
        self_lit=fields.flag("self_lit"),
        also=_read_also(fields),
    )
    fields.finish()
    try:
        return build()
    except PartError as error:
        raise DocumentError(fields.path or "the file", "a part that keeps the rules") from error


def part_document(part: Part) -> JsonObject:
    """The part as state.json keeps it, which read_part reads back."""
    device, zone = ("", "") if part.header is None else (part.header.device, part.header.zone)
    return {
        "id": part.id, "kind": part.kind, "name": part.name, "device": device, "zone": zone,
        "start": part.start, "leds": part.leds, "lanes": part.lanes, "fans": part.fans, "ring": part.ring,
        "reverse": part.reverse, "serpentine": part.serpentine, "outside": part.outside, "self_lit": part.self_lit,
        "also": [[run.first, run.count] for run in part.also],
    }


def _require(kept: bool, sentence: str) -> None:
    if not kept:
        raise PartError(sentence)


def _shows_lights_of(other: Part, part: Part) -> bool:
    """Whether `other` lights any of `part`'s own lights."""
    if other.header != part.header:
        return False
    end = part.start + part.leds
    runs = (Run(other.start, other.leds), *other.also)
    return any(run.first < end and part.start < run.first + run.count for run in runs)


def _place_of(parts: Sequence[Part], part_id: str) -> int:
    for place, part in enumerate(parts):
        if part.id == part_id:
            return place
    raise PartError("That part was removed")


def _read_header(fields: Fields) -> Header | None:
    device, zone = fields.words("device"), fields.words("zone")
    return Header(device, zone) if device or zone else None


def _read_also(fields: Fields) -> tuple[Run, ...]:
    runs = fields.entries("also")
    places = runs.keys()                       # Fields has keys() but cannot itself be iterated
    return tuple(_read_run(runs.entries(place)) for place in places)


def _read_run(pair: Fields) -> Run:
    run = Run(_read_whole(pair, "0"), _read_whole(pair, "1"))
    pair.finish()
    return run


def _read_whole(fields: Fields, key: str) -> int:
    try:
        return fields.whole(key, _ANY_WHOLE)
    except DocumentError as error:
        # Fields words its own lower limit, which here is none a person should read.
        raise DocumentError(error.path, "a whole number") from error

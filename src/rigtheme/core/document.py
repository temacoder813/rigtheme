"""Strict reading of versioned JSON documents. No error or problem text ever holds a value that was read."""
from __future__ import annotations

import copy
import sys
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass

from rigtheme.core.errors import RigThemeError

JsonObject = dict[str, object]

_THE_FILE = "the file"
_SCHEMA = "schema"
_LONGEST_KEY = 60                              # of a key in a path: keys come from the document


class DocumentError(RigThemeError):
    """A document holds something it must not: where (`path`) and what was expected there."""

    def __init__(self, path: str, expected: str) -> None:
        super().__init__(f"{path}: expected {expected}")
        self.path = path
        self.expected = expected


class NewerFormatError(DocumentError):
    """A document in a format newer than the newest this version reads."""

    def __init__(self, found: int, newest: int) -> None:
        super().__init__(_SCHEMA, f"format {newest} or older")
        self.found = found
        self.newest = newest

    def __str__(self) -> str:
        return f"made by a newer version (format {self.found}; this one reads up to {self.newest})"


@dataclass(frozen=True, slots=True)
class Problem:
    """A value that was dropped: where it was and why."""

    path: str
    text: str


Migration = Callable[[JsonObject], tuple[JsonObject, tuple[Problem, ...]]]


def unusable(path: str, expected: str, *, entry: bool) -> Problem:
    """A value that cannot be used: left out when it is an `entry` of a list or mapping, else defaulted."""
    outcome = "left out" if entry else "the default is used"
    return Problem(path, f"expected {expected}; {outcome}")


def unknown_key(path: str) -> Problem:
    """A key that is not known."""
    return Problem(path, "not known; left out")


def no_longer_used(path: str) -> Problem:
    """A theme's widgets, layouts or zones."""
    return Problem(path, "no longer used; left out")


def twice(path: str) -> Problem:
    """Something that is there a second time."""
    return Problem(path, "there twice; left out")


def over_limit(path: str, most: int) -> Problem:
    """Something past the `most` that are kept."""
    return Problem(path, f"more than {most}; left out")


def names_nothing(path: str) -> Problem:
    """A name of something that is not saved."""
    return Problem(path, "names nothing that is saved; left out")


class Fields:
    """Reads one object's keys strictly and remembers which were asked for."""

    def __init__(self, value: object, path: str = "") -> None:
        if not isinstance(value, dict):
            raise DocumentError(path or _THE_FILE, "an object")
        self.path = path
        self._object: JsonObject = value
        self._read_keys: set[str] = set()
        self._in_list = False

    def at(self, key: str) -> str:
        """The path of `key`, with what cannot be printed made a space and a long key cut."""
        shown = _shown(key)
        if self._in_list:
            return f"{self.path}[{shown}]"
        return f"{self.path}.{shown}" if self.path else shown

    def has(self, key: str) -> bool:
        """Whether `key` is there and not null; either way it counts as read."""
        return self._read(key) is not None

    def text(self, key: str, *, most: int | None = None) -> str:
        """A str that is not blank, of at most `most` characters."""
        value = self._read(key)
        if isinstance(value, str) and value.strip() and _fits(value, most):
            return value
        raise self._wrong(key, _text_words(most))

    def words(self, key: str, *, most: int | None = None) -> str:
        """A str that may be empty, of at most `most` characters."""
        value = self._read(key)
        if isinstance(value, str) and _fits(value, most):
            return value
        raise self._wrong(key, _text_words(most))

    def number(self, key: str, low: float, high: float | None = None, *, above: bool = False) -> float:
        """A finite number from `low` to `high`, or with no upper limit; `above` refuses `low` itself. No bool."""
        value = self._read(key)
        # A float's own limits also refuse the infinities and a whole number too large for float().
        floor = max(low, -sys.float_info.max)
        ceiling = sys.float_info.max if high is None else min(high, sys.float_info.max)
        if (isinstance(value, int | float) and not isinstance(value, bool)
                and floor <= value <= ceiling and (value > low or not above)):
            return float(value)
        raise self._wrong(key, _range_words("a number", low, high, above=above))

    def whole(self, key: str, low: int, high: int | None = None) -> int:
        """A whole number from `low` to `high`, or with no upper limit: an int, or a float with no fraction."""
        number = _whole_number(self._read(key))
        if number is not None and number >= low and (high is None or number <= high):
            return number
        raise self._wrong(key, _range_words("a whole number", low, high))

    def flag(self, key: str) -> bool:
        """True or false."""
        value = self._read(key)
        if isinstance(value, bool):
            return value
        raise self._wrong(key, "yes or no")

    def choice(self, key: str, allowed: Collection[str]) -> str:
        """One of the `allowed` texts."""
        value = self._read(key)
        if isinstance(value, str) and value in allowed:
            return value
        raise self._wrong(key, f"one of: {', '.join(allowed)}")

    def items(self, key: str) -> list[object]:
        """A list."""
        value = self._read(key)
        if isinstance(value, list):
            return value
        raise self._wrong(key, "a list")

    def entries(self, key: str) -> Fields:
        """The list under `key`, to be read in turn: its keys are `0`, `1`, ... and its paths `key[0]`."""
        entries = {str(place): value for place, value in enumerate(self.items(key))}
        fields = Fields(entries, self.at(key))
        fields._in_list = True
        return fields

    def section(self, key: str) -> Fields:
        """The object under `key`, to be read in turn."""
        return Fields(self._read(key), self.at(key))

    def value(self, key: str) -> object:
        """Whatever is there, when it is not null."""
        value = self._read(key)
        if value is not None:
            return value
        raise self._wrong(key, "a value")

    def parsed[T](self, key: str, parse: Callable[[str], T]) -> T:
        """What `parse` makes of the str under `key`; its RigThemeError becomes a DocumentError here."""
        value = self._read(key)
        if not isinstance(value, str):
            raise self._wrong(key, "text")
        try:
            return parse(value)
        except RigThemeError as error:
            raise self._wrong(key, str(error)) from error

    def keys(self) -> list[str]:
        """The object's keys."""
        return list(self._object)

    def skip(self, *keys: str) -> None:
        """Count `keys` as read."""
        self._read_keys.update(keys)

    def unread(self) -> list[str]:
        """The paths of the keys not read, in the object's order."""
        return [self.at(key) for key in self._object if key not in self._read_keys]

    def finish(self) -> None:
        """Refuse the first key that was not read."""
        for path in self.unread():
            raise DocumentError(path, "no such field")

    def _read(self, key: str) -> object:
        self._read_keys.add(key)
        return self._object.get(key)

    def _wrong(self, key: str, expected: str) -> DocumentError:
        return DocumentError(self.at(key), expected)


def or_default[T](read: Callable[[], T], default: T, problems: list[Problem], *, entry: bool = False) -> T:
    """read()'s value, or `default` with a Problem appended when the value cannot be used.

    `entry` says the value is an entry of a list or mapping, which is left out. NewerFormatError is not caught.
    """
    try:
        return read()
    except NewerFormatError:
        raise
    except DocumentError as error:
        problems.append(unusable(error.path, error.expected, entry=entry))
        return default


def upgrade(document: object, *, first: int, steps: Sequence[Migration]) -> tuple[JsonObject, tuple[Problem, ...]]:
    """A copy of `document` brought to the newest format, and what the steps dropped.

    steps[0] takes format `first` to `first + 1`, and so on. The document given is not changed.
    """
    current = _copy(document)
    if not isinstance(current, dict):
        raise DocumentError(_THE_FILE, "an object")
    found = _format_of(current, first=first)
    newest = first + len(steps)
    if found > newest:
        raise NewerFormatError(found, newest)
    problems: list[Problem] = []
    for number, step in enumerate(steps[found - first:], start=found + 1):
        upgraded, dropped = step({**_copy(current), _SCHEMA: number - 1})
        current = {**upgraded, _SCHEMA: number}
        problems.extend(dropped)
    return current, tuple(problems)


def _copy[T](value: T) -> T:
    try:
        return copy.deepcopy(value)
    except RecursionError as error:
        raise DocumentError(_THE_FILE, "less nesting") from error


def _format_of(document: JsonObject, *, first: int) -> int:
    if _SCHEMA not in document:
        return first
    number = _whole_number(document[_SCHEMA])
    if number is None or number < first:
        raise DocumentError(_SCHEMA, _range_words("a whole number", first, None))
    return number


def _whole_number(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) or (isinstance(value, float) and value.is_integer()):
        return int(value)
    return None


def _range_words(noun: str, low: float, high: float | None, *, above: bool = False) -> str:
    if above:
        return f"{noun} above {low}" if high is None else f"{noun} above {low}, up to {high}"
    return f"{noun} of at least {low}" if high is None else f"{noun} from {low} to {high}"


def _shown(key: str) -> str:
    printable = "".join(character if character.isprintable() else " " for character in key)
    return printable if len(printable) <= _LONGEST_KEY else f"{printable[:_LONGEST_KEY]}..."


def _fits(text: str, most: int | None) -> bool:
    return most is None or len(text) <= most


def _text_words(most: int | None) -> str:
    return "text" if most is None else f"text of at most {most} characters"

"""Theme bundles: a theme's files as one zip, the same bytes everywhere, and what is refused on the way in."""
from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import zipfile
import zlib
from bisect import bisect_left
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Final

from rigtheme.core.document import Fields
from rigtheme.core.errors import RigThemeError
from rigtheme.core.theme import ImageBackground, VideoBackground
from rigtheme.core.theme_format import ReadTheme, read_theme

MOST_BYTES: Final = 300 * 1024 * 1024          # of a bundle, and of everything in it unpacked
MOST_FILES: Final = 200
MOST_THEME_BYTES: Final = 1024 * 1024          # of theme.json: parsing takes many times a file's size in memory

_THEME_FILE: Final = "theme.json"
_DAMAGED: Final = "the bundle is damaged"
_UNSAFE_NAME: Final = "an unsafe name"
_ENCRYPTED: Final = 0x1                        # the bit of a zip entry's flags
_SHORT_NAME_END: Final = r"~[0-9]+\Z"          # of what Windows puts before the dot of a short (8.3) name
_LONGEST_NAME: Final = 240                     # in characters, which also keeps a name under a zip's own limit
# The control characters, and the surrogates: the only characters that do not encode to UTF-8.
_BAD_CHARACTERS: Final = frozenset('\\:<>"|?*') | frozenset(map(chr, (*range(32), *range(0xD800, 0xE000))))
_DEVICES: Final = frozenset(                   # Windows reads ¹, ² and ³ as port numbers too
    ("CON", "PRN", "AUX", "NUL", *(f"{port}{number}" for port in ("COM", "LPT") for number in "123456789¹²³"))
)
# What zipfile raises on bytes it cannot read, from a wrong checksum to a password it was not given.
_ZIP_ERRORS: Final = (
    zipfile.BadZipFile, zlib.error, struct.error, EOFError, NotImplementedError, UnicodeDecodeError, ValueError,
    OverflowError, OSError, RuntimeError,
)


class BundleError(RigThemeError):
    """A bundle that is not made or not opened; `reason` says why."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Bundle:
    """An opened bundle: its theme, and every file in it, in name order."""

    read: ReadTheme
    files: Mapping[str, bytes]


def pack(files: Mapping[str, bytes]) -> bytes:
    """The bundle of `files` (name: content); BundleError or DocumentError where open_bundle would refuse it."""
    _check_count_and_size(len(files), sum(len(content) for content in files.values()))
    _check_names(files)
    _check_theme_size(len(files.get(_THEME_FILE, b"")))
    _theme_of(files)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name in sorted(files):
            archive.writestr(_new_entry(name), files[name])
    blob = out.getvalue()
    _check_size(len(blob))
    return blob


def open_bundle(blob: bytes) -> Bundle:
    """The theme and files of a bundle; BundleError, or read_theme's DocumentError, when it is not to be used."""
    _check_size(len(blob))
    with _reading_the_zip():
        archive = zipfile.ZipFile(io.BytesIO(blob))
    with archive:
        entries = _file_entries(archive.infolist())
        with _reading_the_zip():
            files = {entry.filename: _content(archive, entry) for entry in entries}
    return Bundle(_theme_of(files), files)


def bundle_hash(blob: bytes) -> str:
    """The SHA-256 of a bundle, in small letters."""
    return hashlib.sha256(blob).hexdigest()


def _new_entry(name: str) -> zipfile.ZipInfo:
    # What zipfile would take from the system or the clock is fixed, and nothing is compressed (D-05).
    entry = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
    entry.compress_type = zipfile.ZIP_STORED
    entry.external_attr = 0o644 << 16
    entry.create_system = 3
    return entry


@contextmanager
def _reading_the_zip() -> Iterator[None]:
    try:
        yield
    except _ZIP_ERRORS as error:
        raise BundleError(_DAMAGED) from error


def _file_entries(entries: list[zipfile.ZipInfo]) -> list[zipfile.ZipInfo]:
    """The files of a zip in name order, after every check that needs no content."""
    for entry in entries:
        _check_entry(entry)
    # zipfile refuses other overlaps itself, but only warns of two entries that begin at one place.
    if len({entry.header_offset for entry in entries}) < len(entries):
        raise BundleError(_DAMAGED)
    files =[entry for entry in entries if not entry.is_dir()]
    _check_count_and_size(len(files), sum(entry.file_size for entry in files))
    for entry in files:
        sizes_differ = entry.compress_type == zipfile.ZIP_STORED and entry.compress_size != entry.file_size
        if entry.flag_bits & _ENCRYPTED or sizes_differ:
            raise BundleError(_DAMAGED)
    _check_names(entry.filename for entry in files)
    # By the declared size, which zipfile never goes beyond; no name is there twice, so the sum is one file's.
    _check_theme_size(sum(entry.file_size for entry in files if entry.filename == _THEME_FILE))
    return sorted(files, key=lambda entry: entry.filename)


def _check_entry(entry: zipfile.ZipInfo) -> None:
    # zipfile cuts a name at a null byte and, on Windows only, turns a backslash round.
    if entry.orig_filename != entry.filename:
        raise _entry_error(_UNSAFE_NAME, entry.orig_filename)
    if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise BundleError(_DAMAGED)
    if entry.is_dir():
        _check_safe(entry.filename.removesuffix("/"))


def _content(archive: zipfile.ZipFile, entry: zipfile.ZipInfo) -> bytes:
    with archive.open(entry) as handle:
        # zipfile never gives more than the declared size; asking 1 of an empty file has its checksum checked.
        content = handle.read(max(entry.file_size, 1))
    if len(content) < entry.file_size:
        raise BundleError(_DAMAGED)
    return content


def _check_size(size: int) -> None:
    if size > MOST_BYTES:
        raise BundleError(f"the bundle is over the limit of {MOST_BYTES} bytes")


def _check_count_and_size(count: int, size: int) -> None:
    if count > MOST_FILES:
        raise BundleError(f"the bundle is over the limit of {MOST_FILES} files")
    _check_size(size)


def _check_theme_size(size: int) -> None:
    if size > MOST_THEME_BYTES:
        raise BundleError(f"{_THEME_FILE} is over the limit of {MOST_THEME_BYTES} bytes")


def _check_names(names: Iterable[str]) -> None:
    """Every name safe, none there twice, and none that is also another one's folder."""
    by_folded: dict[str, str] = {}
    for name in names:
        _check_safe(name)
        folded = name.casefold()               # Windows takes "A" and "a" for one file
        if folded in by_folded:
            raise _entry_error("a name twice", name)
        by_folded[folded] = name
    ordered = sorted(by_folded)
    for folded in ordered:
        inside = f"{folded}/"
        at = bisect_left(ordered, inside)      # where the first name inside this one would be
        if at < len(ordered) and ordered[at].startswith(inside):
            raise _entry_error("a name that is also a folder", by_folded[folded])


def _check_safe(name: str) -> None:
    if len(name) > _LONGEST_NAME or not all(_is_safe_part(part) for part in name.split("/")):
        raise _entry_error(_UNSAFE_NAME, name)


def _is_safe_part(part: str) -> bool:
    # "." and ".." end in a dot. A device name is one on Windows with any ending, and with spaces before that.
    # A short name is refused because Windows takes it for another file: "theme~1.jso" would overwrite theme.json.
    stem = part.split(".")[0]
    return (part != "" and not part.endswith((".", " ")) and _BAD_CHARACTERS.isdisjoint(part)
            and stem.rstrip(" ").upper() not in _DEVICES and re.search(_SHORT_NAME_END, stem) is None)


def _entry_error(what: str, name: str) -> BundleError:
    # Shown as document.py shows a key: what cannot be printed made a space, and a long name cut.
    return BundleError(f"the bundle has {what}: {Fields({}).at(name)}")


def _theme_of(files: Mapping[str, bytes]) -> ReadTheme:
    """theme.json read, with the file of its background among `files`."""
    try:
        document = json.loads(files[_THEME_FILE].decode("utf-8"))
    except (KeyError, UnicodeDecodeError, ValueError, RecursionError) as error:
        raise BundleError("the bundle has no theme it can read") from error
    read = read_theme(document)
    background = read.theme.screen.background
    if isinstance(background, VideoBackground | ImageBackground) and background.file not in files:
        raise BundleError("the bundle has no background file")
    return read

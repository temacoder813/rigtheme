"""A theme bundle is the same bytes everywhere, gives back what went in, and is refused whole (S4-AC-001 to 004)."""
import base64
import contextlib
import io
import json
import zipfile
import zlib
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from rigtheme.core import bundle
from rigtheme.core.bundle import Bundle, BundleError, bundle_hash, open_bundle, pack
from rigtheme.core.document import DocumentError, NewerFormatError
from rigtheme.core.errors import RigThemeError
from rigtheme.core.theme_format import read_theme

REFERENCE = Path(__file__).resolve().parents[2] / "reference"
STORED, DEFLATED = zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED


def _theme_json(background, **change):
    """A theme.json of format 1 with that background and nothing else of its own."""
    theme = {"schema": 1, "id": "small", "name": "Small", "screen": {"background": background}, "lighting": {}}
    return json.dumps({**theme, **change}).encode()


PLAIN = _theme_json({"type": "generated"})
PICTURE = _theme_json({"type": "image", "file": "assets/bg.png"})
THEME = ("theme.json", PLAIN)


def _zip(files, *, compression=STORED, change=None):
    """A zip as any program could make it; `change` edits the entries the central directory is written from."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, content in files:
            entry = zipfile.ZipInfo(name)
            entry.compress_type = compression
            archive.writestr(entry, content)
        if change:
            change(archive.filelist[-1])
    return out.getvalue()


def _with(name, content=b"", **how):
    """A good theme.json and one more entry."""
    return _zip([THEME, (name, content)], **how)


def _patched(written, meant):
    """A name ZipInfo would tidy away, put into both headers of a good bundle afterwards."""
    return _with(written).replace(written.encode(), meant.encode())


def _says(**values):
    def change(entry):
        for field, value in values.items():
            setattr(entry, field, value)
    return change


TWO_FILES = {"theme.json": PICTURE, "assets/bg.png": b"not really a picture"}
SEVERAL = {**TWO_FILES, "b": b"2", "B-side": b"", "assets/Zoë.txt": b"z"}
# Of the zip built header by header from the ZIP format with those fixed fields; the same on Windows and Linux.
TWO_FILES_HASH = "3728805b62c57f689a8c9d12078223d53ac31af721f2a1d181a344c2c7255e58"


@given(st.permutations(list(SEVERAL.items())))
def test_same_files_same_bytes(pairs):
    assert pack(dict(pairs)) == pack(SEVERAL)
    assert bundle_hash(pack(TWO_FILES)) == TWO_FILES_HASH
    assert bundle_hash(pack(dict(reversed(TWO_FILES.items())))) == TWO_FILES_HASH


# Safe by construction: a part starts with "f", so it is no device, a folder ends in "z" and a file in ".bin",
# so no file is also a folder.
MIDDLES = st.text(st.characters(categories=["L", "N"], include_characters=" ._-'()&+"), max_size=6)
NAMES = st.builds(
    lambda folders, leaf: "/".join([*(f"f{folder}z" for folder in folders), f"f{leaf}.bin"]),
    st.lists(MIDDLES, max_size=2), MIDDLES,
)
FILES = st.lists(st.tuples(NAMES, st.binary(max_size=40)), max_size=6, unique_by=lambda pair: pair[0].casefold())
GOLD = json.loads((REFERENCE / "themes.json").read_text(encoding="utf-8"))["gold-vortex"]
GOLD_FILES = {"theme.json": json.dumps(GOLD).encode(), GOLD["screen"]["background"]["file"]: b"stand-in video"}


@given(FILES.map(lambda pairs: {**dict(pairs), "theme.json": PLAIN}))
@example(GOLD_FILES)
def test_files_come_back(files):
    opened = open_bundle(pack(files))
    assert dict(opened.files) == files
    assert list(opened.files) == sorted(files)
    assert opened.read == read_theme(json.loads(files["theme.json"]))


def test_files_are_given_in_name_order():
    blob = _zip([("b", b"2"), THEME, ("a", b"1")])
    assert list(open_bundle(blob).files) == ["a", "b", "theme.json"]


DAMAGED = "the bundle is damaged"
NO_THEME = "the bundle has no theme it can read"
UNSAFE = "the bundle has an unsafe name: "
FOLDER = "the bundle has a name that is also a folder: "
MANY = [(f"{number:03}", b"") for number in range(199)]

# (the bundle, the reason it is refused with, or None when it opens)
BUNDLES: dict[str, tuple[bytes, str | None]] = {
    "parent": (_with("../x"), UNSAFE + "../x"),
    "root": (_with("/x"), UNSAFE + "/x"),
    "drive": (_with("C:x"), UNSAFE + "C:x"),
    "backslash": (_patched("a/b", "a\\b"), UNSAFE + "a\\b"),
    "double-slash": (_with("a//b"), UNSAFE + "a//b"),
    "device": (_with("CON"), UNSAFE + "CON"),
    "device-with-ending": (_with("x/com9.tar.gz"), UNSAFE + "x/com9.tar.gz"),
    "device-space-before-ending": (_with("CON .txt"), UNSAFE + "CON .txt"),
    "device-superscript": (_with("COM¹"), UNSAFE + "COM¹"),
    "device-look-alike": (_with("x/com10"), None),
    "short-name": (_with("theme~1.jso"), UNSAFE + "theme~1.jso"),
    "tilde-without-digits": (_with("a~b.png"), None),
    # Equal by casefold() and not by lower().
    "case-twice-sigma": (_zip([THEME, ("ς.png", b""), ("Σ.png", b"")]), "the bundle has a name twice: Σ.png"),
    "dot-last": (_with("a."), UNSAFE + "a."),
    "space-last": (_with("a /b"), UNSAFE + "a /b"),
    "wildcard": (_with("a?"), UNSAFE + "a?"),
    "control": (_with("a\x1fb"), UNSAFE + "a b"),
    "null-byte": (_patched("q_q", "q\x00q"), UNSAFE + "q q"),
    "long-name-cut": (_with("a" * 100 + ":"), UNSAFE + "a" * 60 + "..."),
    "case-twice": (_zip([THEME, ("A.png", b""), ("a.PNG", b"")]), "the bundle has a name twice: a.PNG"),
    "folder-too": (_zip([THEME, ("a", b""), ("a.b", b""), ("A/c", b"")]), FOLDER + "a"),
    "folder-entry": (_with("assets/"), None),
    "folder-entry-unsafe": (_with("../"), UNSAFE + ".."),
    "files-most": (_zip([THEME, *MANY, ("folder/", b"")]), None),
    "files-too-many": (_zip([THEME, *MANY, ("one-more", b"")]), "the bundle is over the limit of 200 files"),
    "password": (_with("x", change=_says(flag_bits=1)), DAMAGED),
    "checksum": (_with("x", b"held", change=_says(CRC=1)), DAMAGED),
    "checksum-of-nothing": (_with("x", change=_says(CRC=1)), DAMAGED),
    "checksum-of-nothing-deflated": (_with("x", compression=DEFLATED, change=_says(CRC=1)), DAMAGED),
    "fewer-than-declared": (_with("x", b"held", compression=DEFLATED, change=_says(file_size=5)), DAMAGED),
    "other-compression": (_with("x", b"held", compression=zipfile.ZIP_BZIP2), DAMAGED),
    "not-a-zip": (b"not a zip", DAMAGED),
    "cut": (_with("x")[:-10], DAMAGED),
    "two-at-one-place": (_with("folder/", change=_says(header_offset=0)), DAMAGED),
    "no-theme": (_zip([("x", b"")]), NO_THEME),
    "theme-not-utf-8": (_zip([("theme.json", b"\xff")]), NO_THEME),
    "theme-not-json": (_zip([("theme.json", b"{")]), NO_THEME),
    "background-missing": (_zip([("theme.json", PICTURE)]), "the bundle has no background file"),
}


# Compressible, so that everything unpacked is larger than the bundle.
ZEROS = _zip([THEME, ("x", bytes(5000))], compression=DEFLATED)
UNPACKED = len(PLAIN) + 5000
PLAIN_BUNDLE = _zip([THEME])
OVER_BYTES = "the bundle is over the limit of {} bytes"
OVER_THEME = "theme.json is over the limit of {} bytes"
# Its checksum is wrong: unpacked, it would be refused as damaged.
UNREADABLE_THEME = _zip([THEME], change=_says(CRC=1))


def _of_theme(theme):
    return _zip([("theme.json", theme)])


# (the bundle, the reason or the error it is refused with, or None when it opens; what the limits are lowered to)
REFUSALS = {
    **{case: (blob, reason, {}) for case, (blob, reason) in BUNDLES.items()},
    "unpacked-most": (ZEROS, None, {"MOST_BYTES": UNPACKED}),
    "unpacked-too-large": (ZEROS, OVER_BYTES.format(UNPACKED - 1), {"MOST_BYTES": UNPACKED - 1}),
    "bundle-most": (PLAIN_BUNDLE, None, {"MOST_BYTES": len(PLAIN_BUNDLE)}),
    "bundle-too-large": (PLAIN_BUNDLE, OVER_BYTES.format(len(PLAIN_BUNDLE) - 1),
                         {"MOST_BYTES": len(PLAIN_BUNDLE) - 1}),
    "theme-most": (PLAIN_BUNDLE, None, {"MOST_THEME_BYTES": len(PLAIN)}),
    "theme-too-large": (UNREADABLE_THEME, OVER_THEME.format(len(PLAIN) - 1), {"MOST_THEME_BYTES": len(PLAIN) - 1}),
    "nested-600": (_of_theme(b"[" * 600 + b"]" * 600), RigThemeError, {}),
    "nested-100000": (_of_theme(b"[" * 100_000 + b"]" * 100_000), RigThemeError, {}),
    "newer-format": (_of_theme(_theme_json({"type": "generated"}, schema=3)), NewerFormatError, {}),
    "wrong-value": (_of_theme(_theme_json({"type": "moving"})), DocumentError, {}),
}


@pytest.mark.parametrize(("blob", "refusal", "limits"), REFUSALS.values(), ids=REFUSALS)
def test_bad_bundles_are_refused(monkeypatch, blob, refusal, limits):
    for name, most in limits.items():
        monkeypatch.setattr(bundle, name, most)
    if refusal is None:
        assert all(not name.endswith("/") for name in open_bundle(blob).files)
        return
    with pytest.raises(RigThemeError) as refused:
        open_bundle(blob)
    if isinstance(refusal, str):
        assert isinstance(refused.value, BundleError)
        assert (refused.value.reason, str(refused.value)) == (refusal, refusal)
    else:
        assert isinstance(refused.value, refusal)


HELD = b"0123456789ABCDEF"


@pytest.mark.parametrize(("compression", "summed", "given_out"), [
    (STORED, HELD, None),
    (STORED, HELD[:10], None),
    (DEFLATED, HELD, None),
    (DEFLATED, HELD[:10], HELD[:10]),
], ids=["stored-sum-of-all", "stored-sum-of-10", "deflated-sum-of-all", "deflated-sum-of-10"])
def test_declared_size_is_not_trusted(compression, summed, given_out):
    blob = _with("x", HELD, compression=compression, change=_says(file_size=10, CRC=zlib.crc32(summed)))
    if given_out is None:
        with pytest.raises(BundleError) as refused:
            open_bundle(blob)
        assert refused.value.reason == DAMAGED
        return
    assert open_bundle(blob).files["x"] == given_out


GOOD = _zip([THEME, ("assets/x", b"held " * 20)], compression=DEFLATED)
GOOD_STORED = _zip([THEME, ("assets/x", b"held"), ("folder/", b"")])


@st.composite
def _damaged(draw):
    """A good bundle with some bytes changed, then cut."""
    blob = bytearray(draw(st.sampled_from([GOOD, GOOD_STORED])))
    places = st.tuples(st.integers(0, len(blob) - 1), st.integers(0, 255))
    for at, byte in draw(st.lists(places, max_size=8)):
        blob[at] = byte
    return bytes(blob[:draw(st.integers(0, len(blob)) | st.just(len(blob)))])


@given(st.binary(max_size=200) | _damaged())
def test_any_bytes_give_a_bundle_or_a_named_error(blob):
    with contextlib.suppress(RigThemeError):
        assert isinstance(open_bundle(blob), Bundle)


OVER_FILES = "the bundle is over the limit of 2 files"


# (the files, what the two limits are lowered to, the reason, or None when they are packed)
@pytest.mark.parametrize(("files", "limits", "reason"), [
    ({"theme.json": PLAIN, "../x": b""}, {}, UNSAFE + "../x"),
    ({"theme.json": PLAIN, "a\\b": b""}, {}, UNSAFE + "a\\b"),
    ({"theme.json": PLAIN, "a\udcff": b""}, {}, UNSAFE + "a "),
    ({"theme.json": PLAIN, "a" * 240: b""}, {}, None),
    ({"theme.json": PLAIN, "a" * 241: b""}, {}, UNSAFE + "a" * 60 + "..."),
    ({"theme.json": PLAIN, "a": b"", "a/b": b""}, {}, FOLDER + "a"),
    ({"theme.json": PLAIN, "a": b"", "A": b""}, {}, "the bundle has a name twice: A"),
    ({"theme.json": PICTURE}, {}, "the bundle has no background file"),
    ({"x": b""}, {}, NO_THEME),
    ({"theme.json": PLAIN, "x": b""}, {"MOST_FILES": 2}, None),
    ({"theme.json": PLAIN, "x": b"", "y": b""}, {"MOST_FILES": 2}, OVER_FILES),
    ({"theme.json": PLAIN}, {"MOST_BYTES": len(pack({"theme.json": PLAIN}))}, None),
    ({"theme.json": PLAIN}, {"MOST_BYTES": len(pack({"theme.json": PLAIN})) - 1},
     f"the bundle is over the limit of {len(pack({'theme.json': PLAIN})) - 1} bytes"),
    ({"theme.json": PLAIN}, {"MOST_BYTES": len(PLAIN) - 1},
     f"the bundle is over the limit of {len(PLAIN) - 1} bytes"),
    ({"theme.json": PLAIN}, {"MOST_THEME_BYTES": len(PLAIN)}, None),
    ({"theme.json": PLAIN}, {"MOST_THEME_BYTES": len(PLAIN) - 1}, OVER_THEME.format(len(PLAIN) - 1)),
], ids=["unsafe", "backslash", "not-utf-8", "name-longest", "name-too-long", "folder-too", "case-twice",
        "background-missing", "no-theme", "files-most", "files-too-many", "finished-at-limit", "finished-over-limit",
        "contents-over-limit", "theme-most", "theme-too-large"])
def test_pack_refuses_what_open_would(monkeypatch, files, limits, reason):
    for name, most in limits.items():
        monkeypatch.setattr(bundle, name, most)
    if reason is None:
        assert open_bundle(pack(files))
        return
    with pytest.raises(BundleError) as refused:
        pack(files)
    assert refused.value.reason == reason


# Made once on Windows by 0.3.2's own bundle() (rigtheme/theme.py at eb7f41a6, loaded from `git show`) on a folder
# holding OLD_THEME as theme.json and OLD_PICTURE as assets/bg.png: theme.json deflated, the picture stored.
OLD_BUNDLE = base64.b64decode(
    "UEsDBBQAAAAAAAAAIVArOIEUFQAAABUAAAANAAAAYXNzZXRzL2JnLnBuZ25vdCByZWFsbHkgYSBwaWN0dXJlClBLAwQUAAAACAAA"
    "ACFQettn3X0AAACfAAAACgAAAHRoZW1lLmpzb24djDsOwyAQRHufAq3bfITd5RI+QJQCwwaj8LFYXEQWd/dCN/M0b04gvWFQ8BLy"
    "JsAZDpC8uaeIwCCqgA0t3oiloUGwkREj0xNWpX82pyOaXst/72sXlO361/kOFBEWeq72sUcLtbYb7+xWHNdm6uRTJo5vGKWcpnmG"
    "T63DBVBLAQIUABQAAAAAAAAAIVArOIEUFQAAABUAAAANAAAAAAAAAAAAAACkAQAAAABhc3NldHMvYmcucG5nUEsBAhQAFAAAAAgA"
    "AAAhUHrbZ919AAAAnwAAAAoAAAAAAAAAAAAAAKQBQAAAAHRoZW1lLmpzb25QSwUGAAAAAAIAAgBzAAAA5QAAAAAA"
)
OLD_PICTURE = b"not really a picture\n"
OLD_THEME = (
    b'{"schema": 1, "id": "old-one", "name": "Old One",\n'
    b' "screen": {"background": {"type": "image", "file": "assets/bg.png"}},\n'
    b' "lighting": {"colors": ["#112233"]}}\n'
)


def test_old_bundle_opens():
    opened = open_bundle(OLD_BUNDLE)
    assert dict(opened.files) == {"assets/bg.png": OLD_PICTURE, "theme.json": OLD_THEME}
    assert (opened.read.theme.id, opened.read.theme.name, opened.read.problems) == ("old-one", "Old One", ())

"""Lit parts keep their rules, say which of them share their lights, and are written and read (S5-AC-001 to 005)."""
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from rigtheme.core.document import DocumentError, Fields
from rigtheme.core.parts import (
    PART_FIELDS,
    Header,
    Part,
    PartError,
    PartKind,
    Run,
    add_part,
    change_part,
    part_document,
    read_part,
    remove_part,
    shared_parts,
    usual_lanes,
    usual_lights,
)

HEADER = Header("Board", "ARGB 1")
GOOD = Part(id="fans", kind="fan", name="Case fans", header=HEADER, start=0, leds=12, lanes=1, fans=1, ring=0,
            reverse=False, serpentine=False, outside=False, self_lit=False, also=())

BAD_ID = "That part has a bad id"
BAD_KIND = "Pick a fan, a cooler, a strimer or a strip"
BAD_NAME = "Use 40 characters or fewer"
BAD_HEADER = "Pick a light header"
SELF_LIT = "A part on a light header is run by RigTheme, so it has no controller of its own"
BAD_LEDS = "Use 1 to 2,000 lights"
OFF_HEADER = "Those lights are not on this header"
BAD_LANES = "Use 1 to 12 light guides"
NO_LANES = "A fan or a cooler has no light guides"
NO_FOLD = "Only a part with light guides side by side can fold back"
BAD_FANS = "Use 1 to 12 fans"
NO_FANS = "Only a fan or a cooler has fans"
BAD_RING = "One ring cannot have more lights than the part"
TOO_MANY_RUNS = "A part can share up to 4 runs of lights"

STRIP: dict[str, object] = {"kind": "strip"}
LOOSE: dict[str, object] = {"header": None}

# (the change to the good part, the words of the refusal, or None when the part is kept)
RULES: dict[str, tuple[dict[str, object], str | None]] = {
    "id-longest": ({"id": "a-B_9" + "x" * 19}, None),
    "id-too-long": ({"id": "x" * 25}, BAD_ID),
    "id-empty": ({"id": ""}, BAD_ID),
    "id-space": ({"id": "a b"}, BAD_ID),
    "id-line-break": ({"id": "fans\n"}, BAD_ID),
    "kind-cooler": ({"kind": "cooler"}, None),
    "kind-gpu": ({"kind": "gpu_strimer"}, None),
    "kind-board": ({"kind": "board_strimer"}, None),
    "kind-unknown": ({"kind": "cable"}, BAD_KIND),
    "name-empty": ({"name": ""}, None),
    "name-longest": ({"name": "n" * 40}, None),
    "name-too-long": ({"name": "n" * 41}, BAD_NAME),
    "name-space-first": ({"name": " fans"}, BAD_NAME),
    "name-space-last": ({"name": "fans "}, BAD_NAME),
    "name-space-doubled": ({"name": "case  fans"}, BAD_NAME),
    "name-tab": ({"name": "case\tfans"}, BAD_NAME),
    "header-longest": ({"header": Header("d" * 120, "z" * 120)}, None),
    "device-empty": ({"header": Header("", "z")}, BAD_HEADER),
    "device-too-long": ({"header": Header("d" * 121, "z")}, BAD_HEADER),
    "zone-empty": ({"header": Header("d", "")}, BAD_HEADER),
    "zone-too-long": ({"header": Header("d", "z" * 121)}, BAD_HEADER),
    "device-line-break": ({"header": Header("d\ne", "z")}, BAD_HEADER),
    "zone-line-break": ({"header": Header("d", "z\r")}, BAD_HEADER),
    "no-header": (LOOSE, None),
    "self-lit-loose": ({**LOOSE, "self_lit": True}, None),
    "self-lit-on-header": ({"self_lit": True}, SELF_LIT),
    "leds-least": ({"leds": 1}, None),
    "leds-none": ({"leds": 0}, BAD_LEDS),
    "leds-most": ({"leds": 2000}, None),
    "leds-too-many": ({"leds": 2001}, BAD_LEDS),
    "start-negative": ({"start": -1}, OFF_HEADER),
    "end-last-light": ({"start": 1988}, None),
    "end-past-last": ({"start": 1989}, OFF_HEADER),
    "start-no-header": ({**LOOSE, "start": 1}, OFF_HEADER),
    "also-no-header": ({**LOOSE, "also": (Run(20, 1),)}, OFF_HEADER),
    "fan-two-lanes": ({"lanes": 2}, NO_LANES),
    "cooler-no-lane": ({"kind": "cooler", "lanes": 0}, NO_LANES),
    "lanes-least": ({**STRIP, "lanes": 1}, None),
    "lanes-none": ({**STRIP, "lanes": 0}, BAD_LANES),
    "lanes-most": ({**STRIP, "lanes": 12}, None),
    "lanes-too-many": ({**STRIP, "lanes": 13}, BAD_LANES),
    "fold-two-lanes": ({**STRIP, "lanes": 2, "serpentine": True}, None),
    "fold-one-lane": ({**STRIP, "serpentine": True}, NO_FOLD),
    "fold-fan": ({"serpentine": True}, NO_FOLD),
    "fans-most": ({"fans": 12}, None),
    "fans-none": ({"fans": 0}, BAD_FANS),
    "fans-too-many": ({"fans": 13}, BAD_FANS),
    "strip-two-fans": ({**STRIP, "fans": 2}, NO_FANS),
    "strip-ring": ({**STRIP, "ring": 1}, NO_FANS),
    "ring-all": ({"ring": 12}, None),
    "ring-negative": ({"ring": -1}, BAD_RING),
    "ring-past-leds": ({"ring": 13}, BAD_RING),
    "also-most": ({"also": (Run(0, 1), Run(1999, 1), Run(0, 2000), Run(5, 5))}, None),
    "also-too-many": ({"also": (Run(0, 1),) * 5}, TOO_MANY_RUNS),
    "also-first-negative": ({"also": (Run(-1, 2),)}, OFF_HEADER),
    "also-empty-run": ({"also": (Run(0, 0),)}, OFF_HEADER),
    "also-past-last": ({"also": (Run(1999, 2),)}, OFF_HEADER),
    # Two faults each: the first check in the design's list is the one that speaks.
    "id-before-kind": ({"id": "", "kind": "cable"}, BAD_ID),
    "kind-before-name": ({"kind": "cable", "name": "n" * 41}, BAD_KIND),
    "name-before-header": ({"name": "n" * 41, "header": Header("", "z")}, BAD_NAME),
    "header-before-self-lit": ({"header": Header("", "z"), "self_lit": True}, BAD_HEADER),
    "self-lit-before-leds": ({"self_lit": True, "leds": 0}, SELF_LIT),
    "leds-before-start": ({"leds": 0, "start": -1}, BAD_LEDS),
    "start-before-lanes": ({"start": -1, "lanes": 2}, OFF_HEADER),
    "lanes-before-fold": ({"lanes": 2, "serpentine": True}, NO_LANES),
    "strip-lanes-before-fold": ({**STRIP, "lanes": 0, "serpentine": True}, BAD_LANES),
    "fold-before-fans": ({"serpentine": True, "fans": 0}, NO_FOLD),
    "strip-fold-before-fans": ({**STRIP, "serpentine": True, "fans": 2}, NO_FOLD),
    "fans-before-ring": ({"fans": 0, "ring": -1}, BAD_FANS),
    "ring-before-also": ({"ring": -1, "also": (Run(0, 1),) * 5}, BAD_RING),
    "strip-fans-before-also": ({**STRIP, "fans": 2, "also": (Run(0, 1),) * 5}, NO_FANS),
    "runs-counted-before-placed": ({"also": (Run(-1, 1),) * 5}, TOO_MANY_RUNS),
}


@pytest.mark.parametrize(("change", "words"), RULES.values(), ids=RULES)
def test_part_rules(change, words):
    if words is None:
        assert replace(GOOD, **change)
        return
    with pytest.raises(PartError) as refused:
        replace(GOOD, **change)
    assert str(refused.value) == words


def _part(part_id, start, leds, **change):
    """A strip with no name on the first header, unless `change` says otherwise."""
    return replace(GOOD, **{"id": part_id, "start": start, "leds": leds, "kind": "strip", "name": "", **change})


# 0.3.2's own example: the bars also show the fans' and frames' lights 0-19.
TROFEO = (
    _part("fans", 0, 12, name="Case fans", kind="fan"),
    _part("frames", 12, 8, name="Case fan frames"),
    _part("bars", 20, 100, name="Case bars", also=(Run(0, 20),)),
    _part("aio-strip", 0, 30, name="AIO strip", header=Header("Board", "ARGB 2")),
    _part("aio-fans", 0, 24, name="AIO fans", kind="fan", header=Header("Board", "ARGB 3")),
)


@pytest.mark.parametrize(("parts", "tied"), [
    (TROFEO, {"fans": ("Case bars",), "frames": ("Case bars",)}),
    ((_part("a", 0, 12), _part("b", 0, 12, header=Header("Board", "ARGB 2")),
      _part("c", 0, 12, header=Header("Hub", "ARGB 1"))), {}),
    ((_part("a", 0, 12, header=None), _part("b", 0, 12, header=None), _part("c", 0, 12)), {}),
    ((_part("a", 0, 12, name="Left"), _part("b", 0, 12, kind="fan"), _part("c", 11, 5, name="Top")),
     {"a": ("fan", "Top"), "b": ("Left", "Top"), "c": ("Left", "fan")}),
], ids=["shown-through-a-hub", "another-header", "no-header", "one-run"])
def test_shared_parts(parts, tied):
    assert shared_parts(parts) == tied


RUNS = st.builds(Run, st.integers(0, 20), st.integers(1, 8))
PLACED = st.tuples(st.sampled_from([None, HEADER, Header("Board", "ARGB 2")]), RUNS, st.lists(RUNS, max_size=2))


@given(st.lists(PLACED, max_size=6))
def test_sharing_is_about_own_lights(places):
    parts = [_part(f"p{number}", 0 if header is None else own.first, own.count, name=f"part {number}",
                   header=header, also=() if header is None else tuple(shown))
             for number, (header, own, shown) in enumerate(places)]
    own = {part.id: set(range(part.start, part.start + part.leds)) for part in parts}
    lit = {part.id: own[part.id].union(*(range(run.first, run.first + run.count) for run in part.also))
           for part in parts}
    counted = {}
    for part in parts:
        names = tuple(other.name for other in parts if other is not part and part.header is not None
                      and other.header == part.header and own[part.id] & lit[other.id])
        if names:
            counted[part.id] = names
    assert shared_parts(parts) == counted


@pytest.mark.parametrize(("kind", "fans", "lights", "lanes"), [
    ("fan", 1, 12, 1),
    ("fan", 3, 36, 1),
    ("cooler", 1, 16, 1),
    ("cooler", 2, 32, 1),
    ("gpu_strimer", 1, 108, 4),
    ("board_strimer", 1, 120, 6),
    ("strip", 1, 20, 1),
    ("strip", 3, 20, 1),
], ids=["fan", "three-fans", "cooler", "cooler-two-fans", "gpu", "board", "strip", "strip-has-no-fans"])
def test_usual_lights(kind, fans, lights, lanes):
    assert (usual_lights(kind, fans), usual_lanes(kind)) == (lights, lanes)


@st.composite
def _any_part(draw):
    kind: PartKind = draw(st.sampled_from(["fan", "cooler", "gpu_strimer", "board_strimer", "strip"]))
    ring_kind = kind in ("fan", "cooler")
    names = st.text(st.characters(categories=["L", "N", "P"]), min_size=1, max_size=120)
    header = draw(st.none() | st.builds(Header, names, names))
    start = 0 if header is None else draw(st.integers(0, 1999))
    leds = draw(st.integers(1, 2000 - start))
    lanes = 1 if ring_kind else draw(st.integers(1, 12))
    runs = st.integers(0, 1999).flatmap(lambda first: st.builds(Run, st.just(first), st.integers(1, 2000 - first)))
    words = st.lists(st.text(st.characters(categories=["L", "N", "P"]), min_size=1, max_size=9), max_size=4)
    return Part(
        id=draw(st.from_regex(r"[A-Za-z0-9_-]{1,24}", fullmatch=True)),
        kind=kind,
        name=" ".join(draw(words)),
        header=header,
        start=start,
        leds=leds,
        lanes=lanes,
        fans=draw(st.integers(1, 12)) if ring_kind else 1,
        ring=draw(st.integers(0, leds)) if ring_kind else 0,
        reverse=draw(st.booleans()),
        serpentine=lanes > 1 and draw(st.booleans()),
        outside=draw(st.booleans()),
        self_lit=header is None and draw(st.booleans()),
        also=() if header is None else tuple(draw(st.lists(runs, max_size=4))),
    )


@given(_any_part())
def test_parts_round_trip(part):
    assert read_part(Fields(part_document(part))) == part


WRITTEN = {
    "id": "fans", "kind": "fan", "name": "Case fans", "device": "Board", "zone": "ARGB 1", "start": 0, "leds": 12,
    "lanes": 1, "fans": 1, "ring": 0, "reverse": False, "serpentine": False, "outside": False, "self_lit": False,
    "also": [[20, 4]],
}


def test_a_part_is_written_with_the_names_of_0_3_2():
    assert part_document(replace(GOOD, also=(Run(20, 4),))) == WRITTEN
    assert tuple(part_document(GOOD)) == PART_FIELDS == tuple(WRITTEN)
    loose = part_document(replace(GOOD, header=None))
    assert (loose["device"], loose["zone"], loose["also"]) == ("", "", [])


@pytest.mark.parametrize(("change", "path", "expected"), [
    ({"leds": 0}, "own_parts[0]", "a part that keeps the rules"),
    ({"kind": "cable"}, "own_parts[0]", "a part that keeps the rules"),
    ({"zone": "", "also": []}, "own_parts[0]", "a part that keeps the rules"),
    ({"device": "", "also": []}, "own_parts[0]", "a part that keeps the rules"),
    ({"widgets": []}, "own_parts[0].widgets", "no such field"),
    ({"leds": "12"}, "own_parts[0].leds", "a whole number"),
    ({"start": None}, "own_parts[0].start", "a whole number"),
    ({"reverse": 0}, "own_parts[0].reverse", "yes or no"),
    ({"also": None}, "own_parts[0].also", "a list"),
    ({"also": [[20]]}, "own_parts[0].also[0][1]", "a whole number"),
    ({"also": [[20, 4, 1]]}, "own_parts[0].also[0][2]", "no such field"),
    ({"also": [20]}, "own_parts[0].also[0]", "a list"),
], ids=["rule", "kind", "half-header-no-zone", "half-header-no-device", "unknown-key", "text-number", "null-number",
        "flag", "no-list", "short-run", "long-run", "not-a-run"])
def test_a_part_read_is_refused_where_it_does_not_fit(change, path, expected):
    with pytest.raises(DocumentError) as refused:
        read_part(Fields({**WRITTEN, **change}, "own_parts[0]"))
    assert (refused.value.path, refused.value.expected) == (path, expected)


def test_a_broken_rule_keeps_its_sentence():
    with pytest.raises(DocumentError) as refused:
        read_part(Fields({**WRITTEN, "leds": 0}))
    assert refused.value.path == "the file"
    assert isinstance(refused.value.__cause__, PartError)
    assert str(refused.value.__cause__) == BAD_LEDS


def test_parts_list():
    first, second, third = (replace(GOOD, id=name) for name in ("first", "second", "third"))
    parts = add_part(add_part(add_part((), first), second), third)
    assert parts == (first, second, third)
    changed = replace(second, name="Top fans")
    assert change_part(parts, changed) == (first, changed, third)
    assert remove_part(parts, "second") == (first, third)
    assert parts == (first, second, third)

    full = tuple(replace(GOOD, id=f"p{number}") for number in range(23))
    assert len(add_part(full, first)) == 24
    refusals = [
        (lambda: add_part(add_part(full, first), second), "You can add up to 24 parts"),
        (lambda: add_part(add_part(full, first), first), "You can add up to 24 parts"),  # full and taken: full
        (lambda: add_part(parts, changed), "That part is there already"),
        (lambda: change_part((first,), second), "That part was removed"),
        (lambda: remove_part((), "first"), "That part was removed"),
    ]
    for refused_change, words in refusals:
        with pytest.raises(PartError) as refused:
            refused_change()
        assert str(refused.value) == words

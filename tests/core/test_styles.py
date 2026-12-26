"""Light styles, the user's own looks and brightness keep their rules, and are written and read (S6-AC-001 to 005)."""
import json
from contextlib import suppress
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from rigtheme.core.color import RAINBOW, Color, parse_color
from rigtheme.core.document import DocumentError, Fields
from rigtheme.core.looks import REPLACED
from rigtheme.core.styles import (
    LEVELS_FIELDS,
    OWN_LOOK_FIELDS,
    PART_STYLE_FIELDS,
    STYLE_FIELDS,
    DeviceEffect,
    DrawnEffect,
    Levels,
    LightStyle,
    LookError,
    OwnLook,
    PartStyle,
    ShownLevels,
    StyleError,
    delete_look,
    find_look,
    levels_document,
    looks_name,
    own_look_document,
    part_style_document,
    read_levels,
    read_own_look,
    read_part_style,
    read_style,
    same_name,
    save_look,
    shown_levels,
    style_document,
)

REFERENCE = Path(__file__).resolve().parents[2] / "reference"
RECORDED = json.loads((REFERENCE / "colors.json").read_text(encoding="utf-8"))
NINE = ("breathing", "pulse", "static", "rotate", "cycle", "rainbow", "stream", "stream2", "streamout")
BLUE = Color(0, 4, 255)

NO_NAME = "Type a name first"
LONG_NAME = "Use 24 characters or fewer"
DELETED = "That look was deleted"
TAKEN = "That name is taken"
FULL = "You can save up to 24 looks. Delete one first."


def test_effects_offered():
    for name in NINE:
        assert read_style(Fields({"effect": name})) == LightStyle(effect=name)
        assert read_part_style(Fields({"effect": f"draw:{name}"})).effect == DrawnEffect(name)
    for refused_name in ("board:Breathing", "gradient", ""):
        with pytest.raises(DocumentError) as refused:
            read_style(Fields({"effect": refused_name}))
        assert refused.value.path == "effect"
    assert read_part_style(Fields({"effect": "own:Breathing"})).effect == DeviceEffect("Breathing")


def _look(number, name):
    return OwnLook(id=f"own-{number:08x}", name=name, style=LightStyle(), light=None)


DEN, HALL = _look(1, "Den"), _look(2, "Hall")
TWO = (DEN, HALL)
FULL_LIST = tuple(_look(number, f"look {number}") for number in range(24))
ONE_LEFT = FULL_LIST[:23]

# (the saved looks, the look to save, whether it is new, the looks afterwards or the words of the refusal)
SAVES: dict[str, tuple[tuple[OwnLook, ...], OwnLook, bool, tuple[OwnLook, ...] | str]] = {
    "new-goes-last": (TWO, _look(3, "Loft"), True, (DEN, HALL, _look(3, "Loft"))),
    "place-kept": (TWO, _look(1, "Loft"), False, (_look(1, "Loft"), HALL)),
    "own-name-again": (TWO, HALL, False, TWO),
    "own-name-other-case": (TWO, _look(1, "DEN"), False, (_look(1, "DEN"), HALL)),
    "spaces-squeezed": (TWO, _look(3, "  Loft \t  room "), True, (DEN, HALL, _look(3, "Loft room"))),
    "name-longest": ((), _look(3, "n" * 24), True, (_look(3, "n" * 24),)),
    "name-longest-once-squeezed": ((), _look(3, "a" * 11 + "   " + "b" * 12), True,
                                   (_look(3, "a" * 11 + " " + "b" * 12),)),
    "name-empty": (TWO, _look(3, ""), True, NO_NAME),
    "name-only-spaces": (TWO, _look(3, "   "), True, NO_NAME),
    "name-too-long": (TWO, _look(3, "n" * 25), True, LONG_NAME),
    "gone": (TWO, _look(3, "Loft"), False, DELETED),
    "name-taken": (TWO, _look(3, "Den"), True, TAKEN),
    "name-taken-other-case": (TWO, _look(3, "dEN"), True, TAKEN),
    "name-taken-once-squeezed": ((_look(1, "Loft room"),), _look(3, " Loft   room"), True, TAKEN),
    "name-taken-by-casefold-only": ((_look(1, "Stra\u00dfe"),), _look(3, "STRASSE"), True, TAKEN),
    "name-taken-saving-again": (TWO, _look(1, "Hall"), False, TAKEN),
    "last-place": (ONE_LEFT, _look(99, "Loft"), True, (*ONE_LEFT, _look(99, "Loft"))),
    "full": (FULL_LIST, _look(99, "Loft"), True, FULL),
    "full-saving-again": (FULL_LIST, _look(0, "Loft"), False, (_look(0, "Loft"), *FULL_LIST[1:])),
    "name-before-gone": (TWO, _look(3, ""), False, NO_NAME),
    "gone-before-taken": (TWO, _look(3, "Den"), False, DELETED),
    "taken-before-full": (FULL_LIST, _look(99, "look 1"), True, TAKEN),
}


@pytest.mark.parametrize(("looks", "look", "new", "outcome"), SAVES.values(), ids=SAVES)
def test_saving_looks(looks, look, new, outcome):
    if isinstance(outcome, str):
        with pytest.raises(LookError) as refused:
            save_look(looks, look, new=new)
        assert str(refused.value) == outcome
    else:
        assert save_look(looks, look, new=new) == outcome


def test_saving_looks_refuses_a_new_look_with_an_id_that_is_there():
    with pytest.raises(StyleError) as refused:
        save_look(TWO, _look(1, "Loft"), new=True)
    assert refused.value.field == "id"


def test_deleting_looks():
    assert delete_look((DEN, HALL, _look(3, "Loft")), HALL.id) == (DEN, _look(3, "Loft"))
    with pytest.raises(LookError) as refused:
        delete_look(TWO, "own-00000003")
    assert str(refused.value) == DELETED


def test_finding_a_look():
    assert find_look(TWO, HALL.id) == HALL
    with pytest.raises(LookError) as refused:
        find_look(TWO, "own-00000003")
    assert str(refused.value) == DELETED


@pytest.mark.parametrize(("first", "second", "same"), [
    ("Loft room", "  loft \t ROOM ", True),
    ("Stra\u00dfe", "STRASSE", True),
    ("Loft room", "Loftroom", False),
], ids=["spaces-and-case", "casefold-only", "a-space-counts"])
def test_same_name(first, second, same):
    assert same_name(first, second) is same


@pytest.mark.parametrize(("own", "everywhere", "rotating", "shown"), [
    (Levels(40, 40), Levels(70, 70), False, ShownLevels(40, 40)),
    (Levels(40, 40), Levels(70, 70), True, ShownLevels(70, 70)),
    (Levels(), Levels(70, 70), False, ShownLevels(70, 70)),
    (Levels(), Levels(), False, ShownLevels(100, 100)),
    (Levels(40, 40), Levels(), True, ShownLevels(100, 100)),
    (Levels(0, 0), Levels(70, 70), False, ShownLevels(0, 0)),
    (Levels(), Levels(0, 0), False, ShownLevels(0, 0)),
    (Levels(screen=10), Levels(light=20), False, ShownLevels(10, 20)),
    (Levels(light=10), Levels(screen=20), False, ShownLevels(20, 10)),
], ids=["own", "rotating", "pc", "neither", "rotating-without-pc", "own-zero", "pc-zero", "screen-own", "light-own"])
def test_shown_levels(own, everywhere, rotating, shown):
    assert shown_levels(own, everywhere, rotating=rotating) == shown


CHANNELS = st.integers(0, 255)
COLORS = st.builds(Color, CHANNELS, CHANNELS, CHANNELS).filter(lambda color: color not in REPLACED)
LEVELS = st.none() | st.integers(0, 100)
EFFECTS = st.sampled_from(NINE)
STYLES = st.builds(LightStyle, effect=st.none() | EFFECTS, color=st.none() | st.just(RAINBOW) | COLORS,
                   color2=st.none() | COLORS, speed=LEVELS)
DEVICE_NAMES = st.from_regex(r"[A-Za-z0-9 ._+()/&'-]{1,40}", fullmatch=True)
PART_STYLES = st.builds(
    PartStyle,
    effect=st.none() | st.builds(DrawnEffect, EFFECTS) | st.builds(DeviceEffect, DEVICE_NAMES),
    speed=LEVELS,
    colors=st.just(RAINBOW) | st.lists(COLORS, max_size=7).map(tuple),
    brightness=LEVELS,
)
OWN_LOOKS = st.builds(
    OwnLook,
    id=st.from_regex(r"own-[0-9a-f]{8}", fullmatch=True),
    name=st.text(min_size=1, max_size=24).map(looks_name).filter(bool),
    style=STYLES,
    light=LEVELS,
)
PAIRS = {
    "style": (style_document, read_style, STYLES),
    "part-style": (part_style_document, read_part_style, PART_STYLES),
    "own-look": (own_look_document, read_own_look, OWN_LOOKS),
    "levels": (levels_document, read_levels, st.builds(Levels, LEVELS, LEVELS)),
}


@pytest.mark.parametrize(("write", "read", "values"), PAIRS.values(), ids=PAIRS)
@given(data=st.data())
def test_styles_round_trip(write, read, values, data):
    value = data.draw(values)
    assert read(Fields(write(value))) == value


@pytest.mark.parametrize(("old", "new"), RECORDED["replaced"].items())
def test_replaced_colors(old, new):
    color = parse_color(new)
    style = read_style(Fields({"color": old, "color2": old}))
    look = read_own_look(Fields({"id": "own-00000001", "name": "Den", "color": old, "color2": old}))
    part = read_part_style(Fields({"colors": [old, old]}))
    assert (style.color, style.color2) == (color, color)
    assert (look.style.color, look.style.color2) == (color, color)
    assert part.colors == (color, color)


def test_styles_are_written_with_the_names_of_0_3_2():
    style = LightStyle(effect="pulse", color=RAINBOW, color2=BLUE, speed=0)
    assert style_document(style) == {"effect": "pulse", "color": "rainbow", "color2": "#0004FF", "speed": 0}
    device = PartStyle(effect=DeviceEffect("Color Cycle"), speed=1, colors=(BLUE,), brightness=0)
    assert part_style_document(device) == {
        "effect": "own:Color Cycle", "speed": 1, "colors": ["#0004FF"], "brightness": 0}
    drawn = PartStyle(effect=DrawnEffect("static"), colors=RAINBOW)
    assert part_style_document(drawn) == {"effect": "draw:static", "colors": ["rainbow"]}
    look = OwnLook(id="own-0000000a", name="Den", style=LightStyle(color=BLUE), light=5)
    assert own_look_document(look) == {"id": "own-0000000a", "name": "Den", "color": "#0004FF", "light": 5}
    assert levels_document(Levels(screen=100, light=0)) == {"screen": 100, "light": 0}
    unset = (style_document(LightStyle()), part_style_document(PartStyle()), levels_document(Levels()))
    assert unset == ({}, {}, {})


def test_a_document_with_everything_set_has_the_named_keys():
    style = LightStyle(effect="pulse", color=BLUE, color2=BLUE, speed=1)
    part = PartStyle(effect=DrawnEffect("static"), speed=1, colors=(BLUE,), brightness=1)
    look = OwnLook(id="own-0000000a", name="Den", style=style, light=1)
    written = (style_document(style), part_style_document(part), own_look_document(look), levels_document(Levels(1, 1)))
    assert tuple(tuple(document) for document in written) == (
        STYLE_FIELDS, PART_STYLE_FIELDS, OWN_LOOK_FIELDS, LEVELS_FIELDS)


# (what makes the record, the field refused, or None when the record is kept)
RECORDS = {
    "speed-least": (partial(LightStyle, speed=0), None),
    "speed-most": (partial(LightStyle, speed=100), None),
    "speed-under": (partial(LightStyle, speed=-1), "speed"),
    "speed-over": (partial(LightStyle, speed=101), "speed"),
    "speed-not-whole": (partial(replace, LightStyle(), speed=50.5), "speed"),
    "speed-yes": (partial(LightStyle, speed=True), "speed"),
    "part-speed-over": (partial(PartStyle, speed=101), "speed"),
    "brightness-most": (partial(PartStyle, brightness=100), None),
    "brightness-over": (partial(PartStyle, brightness=101), "brightness"),
    "colors-most": (partial(PartStyle, colors=(BLUE,) * 7), None),
    "colors-over": (partial(PartStyle, colors=(BLUE,) * 8), "colors"),
    "screen-over": (partial(Levels, screen=101), "screen"),
    "light-under": (partial(Levels, light=-1), "light"),
    "shown-screen-over": (partial(ShownLevels, 101, 0), "screen"),
    "shown-light-under": (partial(ShownLevels, 0, -1), "light"),
    "look-light-over": (partial(OwnLook, id="own-0123abcf", name="", style=LightStyle(), light=101), "light"),
    "id-kept": (partial(OwnLook, id="own-0123abcf", name="", style=LightStyle(), light=None), None),
    "id-capitals": (partial(OwnLook, id="own-0123ABCF", name="Den", style=LightStyle(), light=None), "id"),
    "id-short": (partial(OwnLook, id="own-0123abc", name="Den", style=LightStyle(), light=None), "id"),
    "id-long": (partial(OwnLook, id="own-0123abcf0", name="Den", style=LightStyle(), light=None), "id"),
    "id-other-start": (partial(OwnLook, id="my-0123abcf", name="Den", style=LightStyle(), light=None), "id"),
    "device-every-sign": (partial(DeviceEffect, "aZ9 ._+()/&'-"), None),
    "device-longest": (partial(DeviceEffect, "n" * 40), None),
    "device-too-long": (partial(DeviceEffect, "n" * 41), "name"),
    "device-empty": (partial(DeviceEffect, ""), "name"),
    "device-colon": (partial(DeviceEffect, "a:b"), "name"),
    "device-other-letter": (partial(DeviceEffect, "caf\u00e9"), "name"),
}


@pytest.mark.parametrize(("make", "field"), RECORDS.values(), ids=RECORDS)
def test_record_rules(make, field):
    if field is None:
        assert make()
        return
    with pytest.raises(StyleError) as refused:
        make()
    assert refused.value.field == field


LOOK = {"id": "own-00000001", "name": "Den"}


@pytest.mark.parametrize(("read", "document", "path"), [
    (read_style, {"color": "s3cret"}, "color"),
    (read_style, {"color2": "rainbow"}, "color2"),
    (read_style, {"speed": 101}, "speed"),
    (read_style, {"speed": "s3cret"}, "speed"),
    (read_style, {"light": 5}, "light"),
    (read_part_style, {"effect": "s3cret"}, "effect"),
    (read_part_style, {"effect": "draw"}, "effect"),
    (read_part_style, {"effect": "draw:s3cret"}, "effect"),
    (read_part_style, {"effect": "own:s3cret:"}, "effect"),
    (read_part_style, {"effect": "board:Breathing"}, "effect"),
    (read_part_style, {"effect": 5}, "effect"),
    (read_part_style, {"colors": "rainbow"}, "colors"),
    (read_part_style, {"colors": ["#FF0000", "rainbow"]}, "colors[1]"),
    (read_part_style, {"colors": ["rainbow", "#FF0000"]}, "colors[0]"),
    (read_part_style, {"colors": [None]}, "colors[0]"),
    (read_part_style, {"colors": ["#FF0000"] * 8}, "colors"),
    (read_part_style, {"brightness": 101}, "brightness"),
    (read_part_style, {"color": "#FF0000"}, "color"),
    (read_own_look, {**LOOK, "id": "s3cret"}, "id"),
    (read_own_look, {"name": "Den"}, "id"),
    (read_own_look, {"id": "own-00000001"}, "name"),
    (read_own_look, {**LOOK, "name": "   "}, "name"),
    (read_own_look, {**LOOK, "name": "s3cret" + "n" * 19}, "name"),
    (read_own_look, {**LOOK, "light": 101}, "light"),
    (read_own_look, {**LOOK, "brightness": 5}, "brightness"),
    (read_levels, {"screen": -1}, "screen"),
    (read_levels, {"light": 1.5}, "light"),
    (read_levels, {"speed": 5}, "speed"),
], ids=[
    "color", "second-color-rainbow", "speed-over", "speed-text", "style-unknown-key", "effect-no-kind",
    "effect-no-name", "effect-not-drawn", "effect-bad-device-name", "effect-other-kind", "effect-not-text",
    "colors-no-list", "rainbow-among-colors", "rainbow-first-of-two", "color-null", "colors-over",
    "brightness-over", "part-unknown-key",
    "id-form", "id-missing", "name-missing", "name-blank", "name-too-long", "light-over", "look-unknown-key",
    "screen-under", "light-not-whole", "levels-unknown-key",
])
def test_a_style_read_is_refused_where_it_does_not_fit(read, document, path):
    with pytest.raises(DocumentError) as refused:
        read(Fields(document, "here"))
    assert refused.value.path == f"here.{path}"
    assert "s3cret" not in str(refused.value)


@pytest.mark.parametrize(("read", "document", "kept"), [
    (read_style, {"effect": None, "color": None, "color2": None, "speed": None}, LightStyle()),
    (read_style, {"color": "Rainbow", "speed": 50.0}, LightStyle(color=RAINBOW, speed=50)),
    (read_part_style, {"colors": []}, PartStyle()),
    (read_part_style, {"colors": ["RAINBOW"]}, PartStyle(colors=RAINBOW)),
    (read_own_look, {**LOOK, "name": "  Loft \t  room "},
     OwnLook(id="own-00000001", name="Loft room", style=LightStyle(), light=None)),
], ids=["nulls-are-unset", "any-case-and-whole-float", "no-colors", "rainbow-any-case", "name-squeezed"])
def test_a_style_read_is_kept_in_one_form(read, document, kept):
    assert read(Fields(document)) == kept


KEYS = (*OWN_LOOK_FIELDS, "colors", "brightness", "screen", "other")
SIMPLE = (st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=30)
          | st.sampled_from(["rainbow", "#FF0000", "own:a", "draw:pulse", "own-00000001"]))
ANYTHING = st.recursive(SIMPLE, lambda inner: st.lists(inner, max_size=9), max_leaves=12)


@given(st.sampled_from([read_style, read_part_style, read_own_look, read_levels]),
       st.none() | st.dictionaries(st.sampled_from(KEYS), ANYTHING, max_size=5))
def test_any_document_is_read_or_refused(read, document):
    with suppress(DocumentError):
        read(Fields(document))

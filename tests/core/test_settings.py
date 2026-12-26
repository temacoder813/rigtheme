"""All of a PC's settings in one record, and each change a user can make to it (S7-AC-001 to 006)."""
from copy import deepcopy
from dataclasses import fields, replace
from functools import partial

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from rigtheme.core.color import RAINBOW, Color
from rigtheme.core.looks import Look, OfferedLook, offered_looks
from rigtheme.core.parts import Header, Part, PartKind, Run
from rigtheme.core.rotation import RotationSettings, next_theme, stamp_step
from rigtheme.core.settings import (
    Settings,
    SettingsError,
    Weather,
    clear_level,
    drop_look,
    keep_look,
    leave_device,
    levels_of,
    part_styles_of,
    rotate,
    set_level,
    set_part_style,
    set_style,
    set_up_device,
    show_theme,
    switch_rotation,
    use_look,
)
from rigtheme.core.styles import Levels, LightStyle, LookError, OwnLook, PartStyle, ShownLevels

RED, BLUE = Color(255, 0, 0), Color(0, 4, 255)

WHOLE = OwnLook(id="own-00000001", name="Den", style=LightStyle(effect="pulse", color=BLUE, color2=RED, speed=20),
                light=30)
SPEEDLESS = OwnLook(id="own-00000002", name="Hall", style=LightStyle(color=RED), light=60)
UNLIT = OwnLook(id="own-00000003", name="Loft", style=LightStyle(effect="static"), light=None)
PLAIN = OwnLook(id="own-00000004", name="Attic", style=LightStyle(), light=10)
NEW = OwnLook(id="own-00000009", name="Porch", style=LightStyle(speed=3), light=1)
DARK = OwnLook(id="own-00000005", name="Cellar", style=LightStyle(effect="static"), light=0)
MINE = (WHOLE, SPEEDLESS, UNLIT, PLAIN)

THEIRS = LightStyle(effect="breathing", color2=BLUE, speed=90)     # theme a's own style
OTHER = LightStyle(speed=1)                                        # theme b's
USING = Settings(active_theme="a", own_looks=MINE, light_styles={"a": THEIRS, "b": OTHER},
                 theme_levels={"a": Levels(40, 50)}, everywhere=Levels(70, 80))
IN_USE = replace(USING, own_look=WHOLE.id)


def test_settings_never_set():
    never_set = {one.name: getattr(Settings(), one.name) for one in fields(Settings)}
    assert never_set == {
        "active_theme": None, "appearance": None, "everywhere": Levels(), "theme_levels": {}, "light_styles": {},
        "own_looks": (), "own_look": None, "parts": (), "part_styles": {},
        "rotation": RotationSettings(on=False, seconds=60), "taken_out": frozenset(), "played": {}, "readouts": None,
        "panel_opacity": None, "text_size": None, "weather": Weather(unit="F", place=None), "lights_on": True,
        "lights_delay": 0.0, "seen_lights": None, "left_alone": frozenset(), "asked_devices": None,
        "tray_told": False, "update_check": True, "update_seen": None,
    }
    assert levels_of(Settings(), None) == ShownLevels(100, 100)


LEVEL = st.none() | st.integers(0, 100)
LEVELS = st.builds(Levels, LEVEL, LEVEL)
NOT_ROTATING = st.builds(
    Settings,
    active_theme=st.sampled_from([None, "a", "b"]),
    everywhere=LEVELS,
    theme_levels=st.dictionaries(st.sampled_from("ab"), LEVELS),
    rotation=st.builds(RotationSettings, st.just(False), st.sampled_from([10, 90])),
)


@given(NOT_ROTATING)
@example(Settings(active_theme="a", theme_levels={"a": Levels(40, 40)}, everywhere=Levels(70, 70)))
def test_rotation_on_keeps_the_brightness(settings):
    switched = switch_rotation(settings, on=True)
    assert levels_of(switched, switched.active_theme) == levels_of(settings, settings.active_theme)
    assert switched.rotation == replace(settings.rotation, on=True)
    assert replace(switched, rotation=settings.rotation, everywhere=settings.everywhere) == settings

    rotating = replace(settings, rotation=replace(settings.rotation, on=True))    # the PC's levels may be unset
    assert switch_rotation(rotating, on=True) == rotating
    assert switch_rotation(rotating, on=False) == settings
    assert switch_rotation(settings, on=False) == settings


FORTY = Settings(active_theme="a", theme_levels={"a": Levels(40, 40), "b": Levels(20, 30)},
                 everywhere=Levels(70, 70))

# (the settings, the theme asked for, what is shown)
SHOWN = {
    "the-themes-own": (FORTY, "a", ShownLevels(40, 40)),
    "the-pcs-while-rotating": (replace(FORTY, everywhere=Levels(10, 10), rotation=RotationSettings(on=True)), "a",
                               ShownLevels(10, 10)),
    "a-theme-not-showing": (FORTY, "b", ShownLevels(20, 30)),
    "kept-when-the-rotation-is-switched-on": (switch_rotation(FORTY, on=True), "a", ShownLevels(40, 40)),
}


@pytest.mark.parametrize(("settings", "theme_id", "shown"), SHOWN.values(), ids=SHOWN)
def test_levels_shown(settings, theme_id, shown):
    assert levels_of(settings, theme_id) == shown


A, B = Levels(40, 50), Levels(screen=5)
LEVELLED = Settings(theme_levels={"a": A, "b": B}, everywhere=Levels(70, 80))
ROTATING = replace(LEVELLED, rotation=RotationSettings(on=True))

# (the settings before, the change, the fields it changes)
LEVEL_CHANGES = {
    "screen-to-zero": (LEVELLED, partial(set_level, theme_id="a", screen=0),
                       {"theme_levels": {"a": Levels(0, 50), "b": B}}),
    "light-to-zero": (LEVELLED, partial(set_level, theme_id="a", light=0),
                      {"theme_levels": {"a": Levels(40, 0), "b": B}}),
    "both-on-a-new-theme": (LEVELLED, partial(set_level, theme_id="c", screen=1, light=2),
                            {"theme_levels": {"a": A, "b": B, "c": Levels(1, 2)}}),
    "nothing-given-adds-no-entry": (LEVELLED, partial(set_level, theme_id="c"), {}),
    "set-while-rotating": (ROTATING, partial(set_level, theme_id="a", screen=10), {"everywhere": Levels(10, 80)}),
    "set-with-no-theme": (LEVELLED, partial(set_level, theme_id=None, light=0), {"everywhere": Levels(70, 0)}),
    "screen-cleared": (LEVELLED, partial(clear_level, theme_id="a", which="screen"),
                       {"theme_levels": {"a": Levels(light=50), "b": B}}),
    "light-cleared": (LEVELLED, partial(clear_level, theme_id="a", which="light"),
                      {"theme_levels": {"a": Levels(screen=40), "b": B}}),
    "last-cleared-takes-the-entry": (LEVELLED, partial(clear_level, theme_id="b", which="screen"),
                                     {"theme_levels": {"a": A}}),
    "cleared-while-rotating": (ROTATING, partial(clear_level, theme_id="a", which="light"),
                               {"theme_levels": {"a": Levels(screen=40), "b": B}}),
    "cleared-where-none-is-set": (LEVELLED, partial(clear_level, theme_id="c", which="light"), {}),
    "cleared-with-no-theme": (LEVELLED, partial(clear_level, theme_id=None, which="screen"), {}),
    "rotation-switched-on-takes-the-themes": (FORTY, partial(switch_rotation, on=True),
                                              {"rotation": RotationSettings(on=True), "everywhere": Levels(40, 40)}),
}


@pytest.mark.parametrize(("before", "change", "changed"), LEVEL_CHANGES.values(), ids=LEVEL_CHANGES)
def test_levels(before, change, changed):
    _check(before, change, changed)


NO_THEME = (SettingsError, "No theme is showing")
DELETED = (LookError, "That look was deleted")

# (the settings before, the change, the fields it changes or the refusal)
LOOK_USES = {
    "whole-look": (USING, partial(use_look, look_id=WHOLE.id, theme_id="a"), {
        "light_styles": {"a": WHOLE.style, "b": OTHER}, "theme_levels": {"a": Levels(40, 30)}, "own_look": WHOLE.id}),
    "no-speed-takes-the-themes-own": (USING, partial(use_look, look_id=SPEEDLESS.id, theme_id="a"), {
        "light_styles": {"a": LightStyle(color=RED), "b": OTHER}, "theme_levels": {"a": Levels(40, 60)},
        "own_look": SPEEDLESS.id}),
    "no-light": (USING, partial(use_look, look_id=UNLIT.id, theme_id="a"), {
        "light_styles": {"a": UNLIT.style, "b": OTHER}, "own_look": UNLIT.id}),
    "no-style": (USING, partial(use_look, look_id=PLAIN.id, theme_id="a"), {
        "light_styles": {"b": OTHER}, "theme_levels": {"a": Levels(40, 10)}, "own_look": PLAIN.id}),
    "while-rotating": (replace(USING, rotation=RotationSettings(on=True)),
                       partial(use_look, look_id=WHOLE.id, theme_id="a"),
                       {"light_styles": {"a": WHOLE.style, "b": OTHER}, "everywhere": Levels(70, 30),
                        "own_look": WHOLE.id}),
    "light-zero-on-a-theme-not-active": (replace(USING, own_looks=(DARK,)),
                                         partial(use_look, look_id=DARK.id, theme_id="b"), {
        "light_styles": {"a": THEIRS, "b": DARK.style},
        "theme_levels": {"a": Levels(40, 50), "b": Levels(light=0)}, "own_look": DARK.id}),
    "no-theme-showing": (USING, partial(use_look, look_id=WHOLE.id, theme_id=None), NO_THEME),
    "unknown-id": (USING, partial(use_look, look_id="own-0000000f", theme_id="a"), DELETED),
    "dropped-while-in-use": (IN_USE, partial(drop_look, look_id=WHOLE.id),
                             {"own_looks": (SPEEDLESS, UNLIT, PLAIN), "own_look": None}),
    "another-dropped": (IN_USE, partial(drop_look, look_id=SPEEDLESS.id), {"own_looks": (WHOLE, UNLIT, PLAIN)}),
    "dropped-unknown": (IN_USE, partial(drop_look, look_id="own-0000000f"), DELETED),
    "kept-new": (IN_USE, partial(keep_look, look=NEW, new=True), {"own_looks": (*MINE, NEW), "own_look": NEW.id}),
    "kept-again": (USING, partial(keep_look, look=replace(WHOLE, light=5), new=False),
                   {"own_looks": (replace(WHOLE, light=5), SPEEDLESS, UNLIT, PLAIN), "own_look": WHOLE.id}),
    "kept-under-a-taken-name": (USING, partial(keep_look, look=replace(NEW, name="Den"), new=True),
                                (LookError, "That name is taken")),
}


@pytest.mark.parametrize(("before", "change", "outcome"), LOOK_USES.values(), ids=LOOK_USES)
def test_using_a_look(before, change, outcome):
    _check(before, change, outcome)


GPU, FAN = PartStyle(speed=1), PartStyle(speed=2)
STYLED = replace(IN_USE, part_styles={"a": {"gpu": GPU}})
BOTH_STYLED = replace(IN_USE, part_styles={"a": {"gpu": GPU, "part:x": FAN}})

# (the settings before, the change, the fields it changes or the refusal)
STYLE_CHANGES = {
    "style-replaced-whole": (IN_USE, partial(set_style, theme_id="a", style=LightStyle(color=RED)),
                             {"light_styles": {"a": LightStyle(color=RED), "b": OTHER}}),
    "empty-style-takes-the-entry": (IN_USE, partial(set_style, theme_id="a", style=LightStyle()),
                                    {"light_styles": {"b": OTHER}}),
    "empty-style-adds-no-entry": (IN_USE, partial(set_style, theme_id="c", style=LightStyle()), {}),
    "part-beside-another": (STYLED, partial(set_part_style, theme_id="a", key="part:x", style=FAN),
                            {"part_styles": {"a": {"gpu": GPU, "part:x": FAN}}}),
    "part-on-a-new-theme": (STYLED, partial(set_part_style, theme_id="b", key="gpu", style=FAN),
                            {"part_styles": {"a": {"gpu": GPU}, "b": {"gpu": FAN}}}),
    "empty-part-leaves-the-rest": (BOTH_STYLED, partial(set_part_style, theme_id="a", key="gpu", style=PartStyle()),
                                   {"part_styles": {"a": {"part:x": FAN}}}),
    "last-part-takes-the-theme": (STYLED, partial(set_part_style, theme_id="a", key="gpu", style=PartStyle()),
                                  {"part_styles": {}}),
    "style-with-no-theme": (IN_USE, partial(set_style, theme_id=None, style=OTHER), NO_THEME),
    "part-style-with-no-theme": (IN_USE, partial(set_part_style, theme_id=None, key="gpu", style=GPU), NO_THEME),
    "another-theme-ends-the-own-look": (IN_USE, partial(show_theme, theme_id="b"),
                                        {"active_theme": "b", "own_look": None}),
    "same-theme-ends-the-own-look": (IN_USE, partial(show_theme, theme_id="a"), {"own_look": None}),
    "no-theme-shown": (IN_USE, partial(show_theme, theme_id=None), {"active_theme": None, "own_look": None}),
}


@pytest.mark.parametrize(("before", "change", "outcome"), STYLE_CHANGES.values(), ids=STYLE_CHANGES)
def test_styles_and_the_theme_showing(before, change, outcome):
    _check(before, change, outcome)


def _part(part_id, own: Run, *, kind: PartKind = "strip", zone="ARGB 1", also=()):
    return Part(id=part_id, kind=kind, name=part_id, header=Header("Board", zone), start=own.first, leds=own.count,
                lanes=1, fans=1, ring=0, reverse=False, serpentine=False, outside=False, self_lit=False, also=also)


# the parts of S5-AC-003: the bars also show the fans' and the frames' lights 0-19
TROFEO = (
    _part("fans", Run(0, 12), kind="fan"),
    _part("frames", Run(12, 8)),
    _part("bars", Run(20, 100), also=(Run(0, 20),)),
    _part("aio-strip", Run(0, 30), zone="ARGB 2"),
    _part("aio-fans", Run(0, 24), kind="fan", zone="ARGB 3"),
)


def test_shared_parts_have_no_style_of_their_own():
    kept = {"part:bars": FAN, "part:aio-fans": FAN, "gpu": GPU, "fans": GPU}    # "fans": a device's key, no part's
    stored = {**kept, "part:fans": FAN, "part:frames": FAN}
    settings = Settings(parts=TROFEO, part_styles={"a": dict(stored)})
    assert part_styles_of(settings, "a") == kept
    assert settings.part_styles == {"a": stored}
    assert part_styles_of(settings, "b") == {}
    assert part_styles_of(settings, None) == {}


VIDEOS = st.sampled_from("abcd")


def _offered(lists, taken_out=()) -> tuple[OfferedLook, ...]:
    looks = [Look(id=f"look{n}", name=f"Look {n}", color=RAINBOW, themes=tuple(one)) for n, one in enumerate(lists)]
    return offered_looks(looks, installed="abcd", too_heavy=(), taken_out=taken_out)


OFFERED = st.builds(_offered, st.lists(st.lists(VIDEOS, min_size=1, max_size=3, unique=True), max_size=3),
                    st.frozensets(VIDEOS, max_size=3))
PLAYING = st.builds(
    partial(replace, IN_USE),
    active_theme=st.none() | VIDEOS,
    played=st.dictionaries(VIDEOS, st.integers(0, 20)),
    rotation=st.builds(RotationSettings, st.booleans()),
)


@given(PLAYING, OFFERED)
@example(IN_USE, _offered([["a"], ["b"]]))
@example(IN_USE, ())
def test_rotate_changes_two_fields(settings, looks):
    stepped = rotate(settings, looks)
    chosen = next_theme(settings.active_theme, looks, settings.played)
    if chosen is None:
        assert stepped is settings
        return
    played = stamp_step(settings.active_theme, chosen, looks, settings.played)
    assert stepped == replace(settings, active_theme=chosen, played=played)


def test_devices_left_alone():
    left = leave_device(Settings(), "gpu")
    assert left == Settings(left_alone=frozenset({"gpu"}), asked_devices=frozenset({"gpu"}))
    another = set_up_device(left, "ram")
    assert another == replace(left, asked_devices=frozenset({"gpu", "ram"}))
    taken = set_up_device(another, "gpu")
    assert taken == replace(another, left_alone=frozenset())
    assert leave_device(taken, "gpu") == another
    assert set_up_device(Settings(), "ram") == Settings(asked_devices=frozenset({"ram"}))

    before = replace(IN_USE, left_alone=frozenset({"gpu"}), asked_devices=frozenset({"gpu", "ram"}))
    every_other = (
        show_theme(before, "b"),
        switch_rotation(before, on=True),
        set_level(before, "a", screen=1),
        set_level(before, None, light=1),
        clear_level(before, "a", "screen"),
        set_style(before, "a", OTHER),
        set_part_style(before, "a", "gpu", GPU),
        keep_look(before, NEW, new=True),
        use_look(before, WHOLE.id, "a"),
        drop_look(before, WHOLE.id),
        rotate(before, _offered([["a"], ["b"]])),
    )
    for after in every_other:
        assert (after.left_alone, after.asked_devices) == (before.left_alone, before.asked_devices)


def _check(before, change, outcome):
    """`change` gives `before` with the fields of `outcome`, or is refused with it; `before` stays as it was."""
    as_given = deepcopy(before)
    if isinstance(outcome, dict):
        assert change(before) == replace(as_given, **outcome)
    else:
        error, words = outcome
        with pytest.raises(error) as refused:
            change(before)
        assert str(refused.value) == words
    assert before == as_given

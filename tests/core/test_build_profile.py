"""0.3.2's build profiles read, the looks a PC offers, and what 1.0.0 leaves behind (S9-AC-002, 003, 004)."""
import json
from pathlib import Path

import pytest

from rigtheme.core.build_profile import build_document, read_build
from rigtheme.core.color import parse_color
from rigtheme.core.config import config_document, read_config
from rigtheme.core.document import NewerFormatError
from rigtheme.core.looks import DEFAULT_LOOKS, Look
from rigtheme.core.looks_format import pc_looks

BUILDS = Path(__file__).resolve().parent / "data" / "builds"
SHIPPED = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted(BUILDS.glob("*.json"))}


@pytest.mark.parametrize("original", SHIPPED.values(), ids=SHIPPED)
def test_shipped_builds_read(original):
    assert len(SHIPPED) == 3
    read = read_build(original)
    assert read.problems == ()
    written = build_document(read.profile)
    assert written["match"] == original["match"]
    assert written.get("looks", []) == original.get("looks", [])
    assert read.profile.lighting == original["lighting"]
    assert read.profile.note == original["note"]


def _look(look_id, name="Card"):
    return Look(id=look_id, name=name, color=parse_color("#FF0000"), themes=("duo-ember",))


NAMED = tuple(look.id for look in DEFAULT_LOOKS)


@pytest.mark.parametrize(("config", "build", "ids"), [
    ((), (), NAMED),
    ((), (_look("card-red"),), (*NAMED, "card-red")),
    ((_look("mine"),), (), ("mine",)),
    ((_look("mine"),), (_look("card-red"),), ("mine", "card-red")),
    ((_look("mine"), _look("mine", "Second")), (_look("mine", "Third"),), ("mine",)),
    ((), (_look("red"),), NAMED),
], ids=["neither", "build-only", "config-only", "both", "double-id", "id-of-a-named-one"])
def test_pc_looks(config, build, ids):
    offered = pc_looks(config, build)
    assert tuple(look.id for look in offered) == ids
    first_given = {look.id: look for look in reversed((*(config or DEFAULT_LOOKS), *build))}
    assert [first_given[look.id] for look in offered] == list(offered)


MARK = "the-marked-key"
LIBRARY = {"hub_url": f"http://{MARK}", "hub_token": MARK}
MODE = {"lights_only": True, "looks_note": MARK}


@pytest.mark.parametrize("wrong", [{}, {"openrgb_port": 0, "screens": [], "sparkles": 1}], ids=["good", "bad-too"])
def test_what_is_left_behind(wrong):
    config = read_config({**LIBRARY, **wrong})
    build = read_build({**MODE, **wrong})
    shown = repr((config_document(config.config), config.problems, build_document(build.profile), build.problems))
    for gone in (MARK, "hub_url", "hub_token", "lights_only", "looks_note"):
        assert gone not in shown
    newer = read_config({**LIBRARY, "schema": 1})          # no 0.3.x key belongs in format 1: named, never shown
    assert MARK not in repr((config_document(newer.config), newer.problems))
    with pytest.raises(NewerFormatError) as refused:
        read_config({**LIBRARY, "schema": 2})
    assert MARK not in str(refused.value)


SINGLE = {"id": "one", "name": "One", "color": "rainbow", "theme": "a"}


@pytest.mark.parametrize(("look", "themes", "paths"), [
    (SINGLE, ["a"], []),
    ({**SINGLE, "themes": None}, ["a"], []),
    ({**SINGLE, "themes": ["b"]}, ["b"], ["looks[0].theme"]),
], ids=["only-the-old-one", "themes-null", "both-said"])
def test_a_single_theme_of_0_3_reads_as_a_list(look, themes, paths):
    config = read_config({"looks": [look]})
    build = read_build({"looks": [look]})
    for read, problems in ((config.config, config.problems), (build.profile, build.problems)):
        assert [problem.path for problem in problems] == paths
        assert [list(kept.themes) for kept in read.looks] == [themes]


@pytest.mark.parametrize(("entry", "turns"), [
    ({"rotate": 0}, {"A1": 0}),
    ({"rotate": 270.0}, {"A1": 270}),
    ({"rotate": 360}, {"A1": 0}),
    ({"rotate": 450}, {"A1": 90}),
    ({"rotate": -90}, {"A1": 270}),
    ({}, {}),
    ({"rotate": None}, {}),
], ids=["upright", "no-fraction", "full-turn", "past-a-turn", "backwards", "not-said", "null"])
def test_screen_turns_are_held_to_one_turn(entry, turns):
    read = read_build({"screens": {"A1": entry}})
    assert (read.profile.screen_turns, read.problems) == (turns, ())

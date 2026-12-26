"""The named colors are 0.3.2's, and offer what this PC can show (S2-AC-001 to S2-AC-003)."""
import json
from pathlib import Path

import pytest

from rigtheme.core.color import RAINBOW, light_color_text
from rigtheme.core.looks import (
    DEFAULT_LOOKS,
    REPLACED,
    Look,
    LookDataError,
    current_color,
    offered_looks,
    pick,
)

REFERENCE = Path(__file__).resolve().parents[2] / "reference"
RECORDED = json.loads((REFERENCE / "colors.json").read_text(encoding="utf-8"))
CYAN = next(row["themes"] for row in RECORDED["looks"] if row["id"] == "cyan")
GOLD_PAIR = ("gold-vortex", "event-horizon")
TWICE = Look(id="mine", name="Mine", color=RAINBOW, themes=("x", "y", "x"))


def test_named_colors_are_the_recorded_ones():
    written = [{"color": light_color_text(look.color), "id": look.id, "name": look.name, "themes": list(look.themes)}
               for look in DEFAULT_LOOKS]
    assert written == RECORDED["looks"]
    assert [(old.hex, new.hex) for old, new in REPLACED.items()] == list(RECORDED["replaced"].items())
    for old, new in REPLACED.items():
        assert (current_color(old), current_color(new)) == (new, new)
    assert current_color(RAINBOW) == RAINBOW
    videos = [theme for look in DEFAULT_LOOKS for theme in look.themes]
    assert len(videos) == len(set(videos))


@pytest.mark.parametrize(("look_id", "name", "themes"), [
    ("", "Red", ("a",)), ("red", "", ("a",)), ("red", "Red", ()),
], ids=["no-id", "no-name", "no-theme"])
def test_a_look_needs_an_id_a_name_and_a_theme(look_id, name, themes):
    with pytest.raises(LookDataError):
        Look(id=look_id, name=name, color=RAINBOW, themes=themes)


@pytest.mark.parametrize(("installed", "too_heavy", "taken_out", "expected"), [
    (GOLD_PAIR, (), (), [("gold", GOLD_PAIR, GOLD_PAIR)]),
    (GOLD_PAIR, ("event-horizon",), (), [("gold", ("gold-vortex",), ("gold-vortex",))]),
    (GOLD_PAIR, (), GOLD_PAIR, [("gold", GOLD_PAIR, ())]),
    (("gold-vortex", "sunset-shore", "skull-emblem-red"), ("sunset-shore",), (),
     [("red", ("skull-emblem-red",), ("skull-emblem-red",)), ("gold", ("gold-vortex",), ("gold-vortex",))]),
    (("x", "y"), (), (), [("mine", ("x", "y"), ("x", "y"))]),
], ids=["installed-only", "too-heavy", "taken-out-still-offered", "a-look-with-nothing", "listed-twice"])
def test_offered_looks(installed, too_heavy, taken_out, expected):
    offered = offered_looks((*DEFAULT_LOOKS, TWICE), installed=installed, too_heavy=too_heavy, taken_out=taken_out)
    assert [(one.look.id, one.themes, one.rotating) for one in offered] == expected


@pytest.mark.parametrize(("active", "taken_out", "expected"), [
    ("prism-eye", (), "rain-gaze"),
    (CYAN[-1], (), "prism-eye"),
    ("gold-vortex", (), "prism-eye"),
    (None, (), "prism-eye"),
    ("prism-eye", ("rain-gaze",), "ghost-isle-cyan"),
    ("rain-gaze", ("rain-gaze",), "ghost-isle-cyan"),
    (CYAN[-1], (CYAN[-1],), "prism-eye"),
    ("prism-eye", tuple(CYAN), "rain-gaze"),
], ids=["next", "wrap", "another-color", "nothing-showing", "over-a-taken-out", "on-a-taken-out",
        "on-the-last-taken-out", "all-taken-out"])
def test_pick(active, taken_out, expected):
    offered = offered_looks(DEFAULT_LOOKS, installed=CYAN, too_heavy=(), taken_out=taken_out)
    assert pick(offered[0], active) == expected

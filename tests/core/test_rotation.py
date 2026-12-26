"""The rotation steps as 0.3.2 did, and its timer never fires early (S2-AC-004 to S2-AC-007)."""
import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from rigtheme.core.color import RAINBOW
from rigtheme.core.looks import DEFAULT_LOOKS, Look, OfferedLook, offered_looks
from rigtheme.core.rotation import (
    RotationError,
    RotationSettings,
    next_theme,
    stamp_step,
    tick,
)

REFERENCE = Path(__file__).resolve().parents[2] / "reference"
RUNS = json.loads((REFERENCE / "rotation.json").read_text(encoding="utf-8"))["runs"]
POOL = "abcdefg"
VIDEOS = st.sampled_from(POOL)


@dataclass(frozen=True)
class World:
    offered: tuple[OfferedLook, ...]
    installed: frozenset[str]
    too_heavy: frozenset[str]
    taken_out: frozenset[str]
    active: str | None
    played: dict[str, int]


@st.composite
def worlds(draw):
    """Looks that may share videos, with some videos missing, too heavy or taken out."""
    lists = draw(st.lists(st.lists(VIDEOS, min_size=1, max_size=4, unique=True), min_size=1, max_size=5))
    looks = [Look(id=f"look{n}", name=f"Look {n}", color=RAINBOW, themes=tuple(one)) for n, one in enumerate(lists)]
    installed = frozenset(POOL) - draw(st.frozensets(VIDEOS, max_size=2))
    too_heavy = draw(st.frozensets(VIDEOS, max_size=2))
    taken_out = draw(st.frozensets(VIDEOS, max_size=3))
    offered = offered_looks(looks, installed=installed, too_heavy=too_heavy, taken_out=taken_out)
    active = draw(st.none() | VIDEOS)
    played = draw(st.dictionaries(st.sampled_from(POOL + "z"), st.integers(0, 20)))    # z: no look lists it
    return World(offered, installed, too_heavy, taken_out, active, played)


def _home(video, offered):
    return next((n for n, one in enumerate(offered) if video in one.themes), None)


def _candidates(n, offered, active):
    return [video for video in offered[n].rotating if video != active and _home(video, offered) == n]


@pytest.mark.parametrize("run", RUNS, ids=[run["name"] for run in RUNS])
def test_rotation_matches_the_recorded_runs(run):
    offered = offered_looks(DEFAULT_LOOKS, installed=run["themes"], too_heavy=(),
                            taken_out=run["start"].get("rotation_skip", ()))
    active, played, steps = None, {}, []
    for _ in run["steps"]:
        chosen = next_theme(active, offered, played)
        steps.append(chosen)
        if chosen is not None:
            played = stamp_step(active, chosen, offered, played)
            active = chosen
    assert len(steps) == 300
    assert steps == run["steps"]


def test_a_video_in_two_colors_is_the_first_colors():
    looks = [Look(id="first", name="First", color=RAINBOW, themes=("one", "both")),
             Look(id="second", name="Second", color=RAINBOW, themes=("both", "two"))]
    offered = offered_looks(looks, installed=("one", "both", "two"), too_heavy=(), taken_out=())
    active, played, steps = None, {}, []
    for _ in range(8):
        chosen = next_theme(active, offered, played)
        assert chosen is not None
        steps.append(chosen)
        played = stamp_step(active, chosen, offered, played)
        active = chosen
    # every other step is the second color's, and it shows "two" even when "both" was played longer ago
    assert steps == ["one", "two", "both", "two", "one", "two", "both", "two"]


@given(worlds())
def test_color_changes_at_every_step(world):
    chosen = next_theme(world.active, world.offered, world.played)
    with_one = [n for n in range(len(world.offered)) if _candidates(n, world.offered, world.active)]
    home = _home(world.active, world.offered)
    assert (chosen is None) == (not with_one)
    if any(n != home for n in with_one):
        assert _home(chosen, world.offered) != home


@given(worlds())
def test_longest_unplayed_is_picked(world):
    chosen = next_theme(world.active, world.offered, world.played)
    assume(chosen is not None)
    assert chosen is not None
    assert chosen != world.active
    assert chosen in world.installed - world.too_heavy - world.taken_out
    others = _candidates(_home(chosen, world.offered), world.offered, world.active)
    assert world.played.get(chosen, -1) == min(world.played.get(video, -1) for video in others)

    history = stamp_step(world.active, chosen, world.offered, world.played)
    listed = {video for one in world.offered for video in one.themes}
    assert set(history) == listed & {*world.played, world.active, chosen}
    assert all(history[chosen] > stamp for video, stamp in history.items() if video != chosen)
    if world.active in listed:
        assert all(history[world.active] > history[video] for video in history if video not in (world.active, chosen))


@given(worlds())
def test_every_color_gets_its_turn(world):
    offered = world.offered
    own = [n for n in range(len(offered)) if _candidates(n, offered, None)]
    assume(len(own) >= 2)
    active, played, homes = world.active, world.played, []
    for _ in own:
        chosen = next_theme(active, offered, played)
        assert chosen is not None
        played = stamp_step(active, chosen, offered, played)
        active = chosen
        homes.append(_home(chosen, offered))
    assert sorted(homes) == own


ADVANCES = st.floats(-100, 100) | st.sampled_from([10.0, 60.0, 86_400.0, 100_000.0])
TICKS = st.lists(st.tuples(ADVANCES, st.sampled_from("ab"), st.booleans(), st.sampled_from([10, 60, 86_400])))


@given(TICKS)
def test_timer_never_fires_early(ticks):
    timer, now, changed_at, before = None, 0.0, 0.0, None
    for advance, active, on, seconds in ticks:
        now += advance
        if before != (active, on) or now < changed_at:    # picked, switched, or the clock went back
            changed_at, before = now, (active, on)
        timer, step = tick(timer, now, RotationSettings(on, seconds), active)
        if step:
            assert on
            assert now - changed_at >= seconds
            changed_at = now


# one tick: (now, the video showing, on, seconds, whether it steps)
@pytest.mark.parametrize("ticks", [
    [(5.0, "a", True, 60, False)],
    [(0.0, "a", True, 60, False), (59.9, "a", True, 60, False), (60.0, "a", True, 60, True),
     (60.5, "b", True, 60, False), (120.0, "b", True, 60, False), (120.5, "b", True, 60, True)],
    [(0.0, "a", True, 60, False), (30.0, "b", True, 60, False), (60.0, "b", True, 60, False),
     (89.9, "b", True, 60, False), (90.0, "b", True, 60, True)],
    [(0.0, "a", True, 60, False), (30.0, "a", False, 60, False), (100.0, "a", False, 60, False),
     (110.0, "a", True, 60, False), (169.9, "a", True, 60, False), (170.0, "a", True, 60, True)],
    [(0.0, "a", True, 60, False), (36_000.0, "a", True, 60, True), (36_000.0, "a", True, 60, False),
     (36_059.9, "a", True, 60, False), (36_060.0, "a", True, 60, True)],
    [(100.0, "a", True, 60, False), (50.0, "a", True, 60, False), (109.9, "a", True, 60, False),
     (110.0, "a", True, 60, True)],
    [(0.0, "a", True, 60, False), (30.0, "a", True, 20, True)],
    [(0.0, "a", True, 60, False), (60.0, "a", True, 120, False), (120.0, "a", True, 120, True)],
], ids=["first-tick", "exactly-due", "picked-by-hand", "off-and-on", "10-hours-asleep", "clock-went-back",
        "seconds-shorter", "seconds-longer"])
def test_timer_table(ticks):
    timer, stepped = None, []
    for now, active, on, seconds, _ in ticks:
        timer, step = tick(timer, now, RotationSettings(on, seconds), active)
        stepped.append(step)
    assert stepped == [expected for *_, expected in ticks]


def test_rotation_seconds_are_held():
    asked = [3, 9, 10, 60, 86_400, 86_401, 100_000]
    assert [RotationSettings.held(True, seconds).seconds for seconds in asked] == [
        10, 10, 10, 60, 86_400, 86_400, 86_400]
    assert RotationSettings() == RotationSettings(on=False, seconds=60)
    assert [RotationSettings(seconds=edge).seconds for edge in (10, 86_400)] == [10, 86_400]
    for outside in (9, 86_401):
        with pytest.raises(RotationError):
            RotationSettings(seconds=outside)

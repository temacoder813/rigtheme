"""The rotation changes colour at every step and shows one screen per colour per visit (owner, 2026-12-16: "each
color can play up to a minute since it might have many themes. we need the color switching every 12 seconds, so
play just one theme per color")."""
import pytest

from rigtheme import looks, paths

ROWS = [("green", ["g1", "g2", "g3"]), ("white", ["w1", "w2"]), ("blue", ["b1"])]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    paths.ensure_home()
    for _, themes in ROWS:
        for tid in themes:
            (paths.themes_dir() / tid).mkdir(parents=True)
            (paths.themes_dir() / tid / "theme.json").write_text("{}", encoding="utf-8")
    cfg = paths.load_config()
    cfg["looks"] = [{"id": i, "name": i.title(), "color": "#FFFFFF", "themes": t} for i, t in ROWS]
    paths.write_json(paths.home() / "config.json", cfg)
    return tmp_path / "home"


def run(steps):
    """What the agent does at every step of the timer: the screens the rotation shows, in order."""
    shown = []
    for _ in range(steps):
        st = paths.get_state()
        nxt = looks.next_theme(st.get("active_theme", ""), looks.looks(state=st), looks.rotation_at(st), looks.played(st))
        if nxt is None:
            break
        looks.step_rotation(nxt)
        shown.append(nxt)
    return shown


def colour(theme_id):
    return next(i for i, themes in ROWS if theme_id in themes)


def test_every_step_is_a_new_colour_and_every_screen_still_gets_its_turn():
    paths.set_active_theme("g1")
    shown = run(12)
    assert [colour(t) for t in ["g1"] + shown][:7] == ["green", "white", "blue", "green", "white", "blue", "green"]
    assert all(colour(a) != colour(b) for a, b in zip(["g1"] + shown, shown))       # never the same colour twice running
    assert shown[:6] == ["w1", "b1", "g2", "w2", "b1", "g3"]                         # each colour steps on by one a visit
    assert set(shown) == {"g1", "g2", "g3", "w1", "w2", "b1"}                        # all of them come round


def test_a_screen_picked_by_hand_counts_as_played():
    paths.set_active_theme("g2")                                       # the owner's own choice, not the rotation's
    assert run(6) == ["w1", "b1", "g1", "w2", "b1", "g3"]              # green: the two not played yet, g2 last
    assert run(3) == ["w1", "b1", "g2"]                                # every green played once: g2 is now the oldest
    assert paths.get_state()["rotation_at"] == {"green": "g2", "white": "w1", "blue": "b1"}


def test_each_colour_plays_the_screen_that_has_gone_longest_without_playing():
    # Owner, 2026-12-20: "rotate all the colors, each time picking a video for that theme [that] hasnt been played
    # the longest ... play a new video for each color each new time through. if you run out ... start again".
    paths.set_active_theme("g1")
    shown = run(18)
    greens = [t for t in shown if t.startswith("g")]
    assert greens == ["g2", "g3", "g1", "g2", "g3", "g1"]              # a new one each time round, then over again
    assert [t for t in shown if t.startswith("w")] == ["w1", "w2"] * 3
    assert {t for t in shown if t.startswith("b")} == {"b1"}           # one screen: it plays every time round


def test_a_screen_added_later_plays_on_its_colours_next_turn():
    paths.set_active_theme("g1")
    assert run(6)[-1] == "g3"                                         # green has played all three ...
    (paths.themes_dir() / "g4").mkdir()
    (paths.themes_dir() / "g4" / "theme.json").write_text("{}", encoding="utf-8")
    cfg = paths.load_config()
    cfg["looks"][0]["themes"] = ["g1", "g2", "g3", "g4"]
    paths.write_json(paths.home() / "config.json", cfg)
    assert [t for t in run(6) if t.startswith("g")] == ["g4", "g1"]    # ... so the new g4 is next, then the oldest


def test_a_pc_that_took_this_update_goes_on_from_where_each_colour_was():
    with paths.changing_state() as st:                                 # the older rule kept only the last screen
        st["rotation_at"] = {"green": "g2", "white": "w2"}
        st["active_theme"] = "b1"
    assert run(3) == ["g3", "w1", "b1"]                                # not back to every colour's first


def test_only_the_screens_left_in_the_rotation_are_shown_and_an_empty_colour_is_passed_over():
    looks.change_rotation(out=["g2", "g3", "w1", "b1"])
    paths.set_active_theme("g1")
    assert run(4) == ["w2", "g1", "w2", "g1"]                          # one screen per colour, blue never
    looks.change_rotation(out=["w2"])                                  # one colour left with one screen: nothing to change to
    paths.set_active_theme("g1")
    assert run(3) == []
    looks.change_rotation(back=["g2"])                                 # one colour left with two: it steps through them
    assert run(3) == ["g2", "g1", "g2"]
    paths.set_active_theme("b1")                                       # on a screen that is out: on to the first colour in
    assert run(1) == ["g1"]


def test_the_agents_timer_uses_the_same_rule():
    looks.set_rotation(True, 12)
    paths.set_active_theme("g1")
    r, now, shown = looks.Rotator(), 0.0, []
    assert r.tick(now) is None
    for _ in range(4):
        now += 12.5
        nxt = r.tick(now)
        looks.step_rotation(nxt)
        shown.append(nxt)
        assert r.tick(now + 0.1) is None                               # the change starts the count again
    assert shown == ["w1", "b1", "g2", "w2"]

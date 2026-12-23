"""A rotation never changes the brightness (owner, 2026-12-16: "each time it rotates the brightness is reset back
to 72"): while the themes rotate they all use the PC's one level, and the levers set that one level."""
import json
from pathlib import Path

import pytest

from rigtheme import agent as agent_mod
from rigtheme import looks, paths
SAMPLES = Path(__file__).resolve().parent / "themes"      # made-here themes RigTheme no longer ships, kept as test samples

THEMES = Path(__file__).resolve().parent.parent / "themes"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def install(*ids):
    full = {}
    for tid in ids:
        (paths.themes_dir() / tid).mkdir(parents=True)
        data = json.loads((THEMES / tid / "theme.json").read_text(encoding="utf-8"))
        data["screen"]["background"] = {"type": "generated", "generator": "solid", "params": {"color": "#000000"}}
        (paths.themes_dir() / tid / "theme.json").write_text(json.dumps(data), encoding="utf-8")
        full[tid] = float(data["lighting"].get("brightness", 1.0))
    paths.set_active_theme(ids[0])
    return full


def save(**keys):
    paths.write_json(paths.home() / "state.json", {**paths.get_state(), **keys})


def test_while_the_looks_rotate_every_look_has_the_same_brightness():
    install("ufo-city", "hyperspace")
    # The owner's PC as it was: 72 for the PC, and two looks dimmed by hand.
    save(light_brightness=72, screen_brightness=100, rotate={"on": True, "seconds": 12},
         theme_levels={"ufo-city": {"light": 27}, "hyperspace": {"light": 55, "screen": 40}})
    assert looks.levels(theme_id="ufo-city") == looks.levels(theme_id="hyperspace") == {"screen": 100, "light": 72}
    save(light_brightness=20)                                            # dimmed while rotating: every look follows
    assert [looks.levels(theme_id=t)["light"] for t in ("ufo-city", "hyperspace")] == [20, 20]
    assert paths.get_state()["theme_levels"]["ufo-city"] == {"light": 27}    # a look's own level is left alone
    looks.set_rotation(on=False)                                         # rotation off: each look's own counts again
    assert looks.levels(theme_id="ufo-city") == {"screen": 100, "light": 27}
    assert looks.levels(theme_id="hyperspace") == {"screen": 40, "light": 55}


def test_switching_rotation_on_keeps_the_brightness_that_is_showing():
    install("ufo-city", "hyperspace")
    save(light_brightness=72, theme_levels={"ufo-city": {"light": 27, "screen": 35}})
    assert looks.levels() == {"screen": 35, "light": 27}
    looks.set_rotation(on=True)
    st = paths.get_state()
    assert (st["light_brightness"], st["screen_brightness"]) == (27, 35)    # what was showing is now the PC's level
    assert looks.levels(theme_id="hyperspace") == {"screen": 35, "light": 27}
    looks.set_rotation(seconds=30)                                       # already on: nothing is carried again
    save(light_brightness=10)
    looks.set_rotation(on=True)
    assert looks.levels()["light"] == 10
    save(rotate={"on": False, "seconds": 30}, theme_levels={})           # a screen never set stays "the theme's own"
    paths.get_state()
    st = paths.get_state()
    st.pop("screen_brightness")
    paths.write_json(paths.home() / "state.json", st)
    looks.set_rotation(on=True)
    assert paths.get_state().get("screen_brightness", 100) == looks.levels()["screen"] == looks.SCREEN_DEFAULT == 100


def test_the_agent_keeps_the_lights_dimmed_through_a_rotation(home):
    full = install("ufo-city", "hyperspace")
    save(light_brightness=20, screen_brightness=60, rotate={"on": True, "seconds": 12},
         theme_levels={"ufo-city": {"light": 90, "screen": 90}, "hyperspace": {"light": 55}})
    a = agent_mod.Agent(sim_screens=[(480, 116)], sim_lighting=True, preview_dir=home / "preview")
    a.reload_theme()
    a.sync_lights()

    def lights():
        return a.lighting.lighting["brightness"]

    assert a.screen_brightness == 60 and lights() == pytest.approx(full["ufo-city"] * 0.2)
    paths.set_active_theme("hyperspace")                                 # what a rotation does
    a.reload_theme()
    a.sync_lights()
    assert a.screen_brightness == 60 and lights() == pytest.approx(full["hyperspace"] * 0.2)
    paths.set_active_theme("ufo-city")
    a.reload_theme()
    a.sync_lights()
    assert a.screen_brightness == 60 and lights() == pytest.approx(full["ufo-city"] * 0.2)


def test_the_levers_set_the_one_level_while_the_themes_rotate():
    from rigtheme.cli import main
    from test_ui import Client
    assert main(["install", str(SAMPLES / "glacier-frost"), str(SAMPLES / "sakura-drift")]) == 0 and main(["use", "glacier-frost"]) == 0
    owner = Client("home")
    try:
        assert owner.call("/api/settings", {"theme": "glacier-frost", "light_brightness": 45})[0] == 200   # not rotating
        assert paths.get_state()["theme_levels"] == {"glacier-frost": {"light": 45}}
        assert owner.call("/api/rotate", {"on": True})[0] == 200
        assert paths.get_state()["light_brightness"] == 45               # carried: switching it on changed nothing
        assert owner.call("/api/settings", {"theme": "glacier-frost", "light_brightness": 12, "screen_brightness": 30})[0] == 200
        st = paths.get_state()
        assert (st["light_brightness"], st["screen_brightness"]) == (12, 30)
        assert st["theme_levels"] == {"glacier-frost": {"light": 45}}    # the theme's own level was not touched
        page = owner.call("/api/state")[1]
        assert page["settings"]["light_brightness"] == 12 and page["levels"]["light"] == 12
        assert main(["use", "sakura-drift"]) == 0                        # the next theme: the same brightness
        page = owner.call("/api/state")[1]
        assert page["active"] == "sakura-drift" and page["settings"]["light_brightness"] == 12
        assert page["settings"]["screen_brightness"] == 30
        assert owner.call("/api/settings", {"theme": "glacier-frost", "light_brightness": ""})[0] == 200   # handing back still works
        assert "glacier-frost" not in paths.get_state()["theme_levels"]
        assert owner.call("/api/rotate", {"on": False})[0] == 200
        assert owner.call("/api/settings", {"light_brightness": 70})[0] == 200    # not rotating: the theme showing again
        assert paths.get_state()["theme_levels"] == {"sakura-drift": {"light": 70}} and paths.get_state()["light_brightness"] == 12
    finally:
        owner.close()

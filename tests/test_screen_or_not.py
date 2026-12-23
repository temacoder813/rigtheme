"""Every feature works on a PC with a screen and on one without (the owner, 2026-12-22, on a lights-only B550M DS3H
that showed none of the new effects: "we need to make sure all the features we add work with a screen or without").

These tests run the effects, the Lights panel and the owner's own looks in both modes, so a gap fails the suite:
- every effect the app offers runs on a lights-only Gigabyte board with no light map and no parts, and none is
  swapped for one of the board's own;
- where the board cannot run them (no colour per light), the app says so in a line rather than hiding them silently;
- "My looks" (save, use, rename, delete) works the same with a screen and without;
- a lights-only PC hides only what belongs to a screen."""
from __future__ import annotations

import re

import pytest

from rigtheme import lighting as L
from rigtheme import paths
from test_part_groups import BOARD, clock, run, trofeo  # noqa: F401  (the lights fixtures)
from test_ui import STATIC, home, owner  # noqa: F401  (the app's fixtures)

TWO = ["#FF0000", "#0004FF"]


# ---------------- the effects, on a lights-only Gigabyte board with nothing mapped ----------------
@pytest.mark.parametrize("effect", L.CHOICES)
def test_every_effect_runs_on_a_lights_only_board_with_nothing_mapped(effect, clock):
    sim, runner = trofeo({"effect": effect, "colors": TWO, "speed": 0.5}, groups=[])
    run(runner, clock, 1.0)
    assert (runner.stepped or runner.drawn) and sim.board == []     # RigTheme's own clock, never a board effect
    if runner.drawn:                                               # drawn light by light (a small rig's colour wheel)
        heads = [sim.sent[0], sim.sent[1]]
    else:
        frame = (sim.light_frames[-1] if getattr(sim, "light_frames", None) else {}).get(BOARD) or []
        heads = [frame[:120], frame[120:240]] if frame else []
    if effect in L.ALONG:                                          # it moves along the lights: drawn light by light
        assert len(heads) == 2 and all(len(h) == 120 and len(set(h)) > 3 for h in heads), effect
    else:                                                          # one colour on every light at a time
        assert all(len(set(h)) == 1 for h in heads)
        assert any(sum(c) for c, *_ in sim.steady)


def test_a_moving_effect_is_drawn_as_itself_not_as_the_board_effect_it_stands_for(clock):
    sim, runner = trofeo({"effect": "rotate", "colors": TWO, "speed": 0.5}, groups=[])
    run(runner, clock, 0.5)
    t = round(runner._step_next - runner._step_interval() - 100.0, 6)
    spec = {**L.zone_spec(runner.lighting, "fans"), "sweep": False, "seed": 0}
    assert sim.light_frames[-1][BOARD][:120] == L.render_effect(spec, 120, t)


def test_a_board_without_a_colour_per_light_keeps_one_colour_and_the_app_says_why(owner, home, clock):
    sim, runner = trofeo({"effect": "stream", "colors": TWO, "speed": 0.5}, groups=[], board_direct=False)
    run(runner, clock, 0.5)
    assert not (sim.light_frames[-1] if getattr(sim, "light_frames", None) else {}).get(BOARD)
    modes = [{"name": n, "color": True, "speed": True} for n in ("Static", "Breathing", "Flashing")]
    paths.write_json(home / "build.json", {"lights_only": True, "lighting": {"board_effects": True}})
    paths.write_json(home / "status.json", {"board_modes": modes, "board_direct": False})
    st = owner.call("/api/state")[1]
    assert st["board_only"] is True and st["along"] == [c for c in L.CHOICES if c in L.ALONG]
    page = owner.call("/", raw=True)[1].decode("utf-8")
    # the note under the effects is gone (the owner, 2026-12-22), and the grayed effects no longer carry its words
    assert 'id="fx-why"' not in page and "so moving effects are grayed out" not in page
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    assert "fx-why" not in js and "${FX_NO}`" not in js
    # the moving effects are still listed there, grayed, and a click says why (the owner: a board's limit is said,
    # never hidden)
    assert '...(st.along || []).map(c => ({ fx: c, no: true }))' in js
    assert 'const FX_NO = "Your lights can only show one color at a time.";' in js
    assert 'b.getAttribute("aria-disabled") === "true") return toast(' in js


# ---------------- the app in both modes ----------------
def _mode(home, mode: str) -> None:
    """A PC with a screen, or a lights-only Gigabyte board that takes a colour per light."""
    if mode == "lights only":
        paths.write_json(home / "build.json", {"lights_only": True, "lighting": {"board_effects": True}})
        paths.write_json(home / "status.json", {"board_direct": True, "board_modes": [
            {"name": n, "color": True, "speed": True} for n in ("Static", "Breathing", "Flashing", "Color Cycle")]})
    else:
        paths.write_json(home / "build.json", {"lights_only": False, "lighting": {}})


@pytest.mark.parametrize("mode", ["screen", "lights only"])
def test_the_app_offers_every_effect_in_both_modes(owner, home, mode):
    _mode(home, mode)
    st = owner.call("/api/state")[1]
    assert st["lights_only"] is (mode == "lights only")
    assert st["board_only"] is False and set(L.CHOICES) <= set(st["choices"])


@pytest.mark.parametrize("mode", ["screen", "lights only"])
def test_my_looks_save_use_rename_and_delete_in_both_modes(owner, home, mode):
    _mode(home, mode)
    tid = owner.call("/api/state")[1]["active"]
    owner.call("/api/style", {"theme": tid, "effect": "stream2", "color": "#FF0000", "color2": "#0004FF", "speed": 70})
    owner.call("/api/settings", {"theme": tid, "light_brightness": 40})
    code, got = owner.call("/api/look/save", {"name": "  Night   red ", "theme": tid})
    assert code == 200
    row = got["look"]
    assert row["name"] == "Night red" and row["effect"] == "stream2" and row["color"] == "#FF0000"
    assert (row["color2"], row["speed"], row["light"]) == ("#0004FF", 70, 40)
    st = owner.call("/api/state")[1]
    assert st["own_looks"] == [row] and st["own_look"] == row["id"]
    # other lights, then the look again: its style and brightness come back on the theme showing
    owner.call("/api/style", {"theme": tid, "effect": "static", "color": "#19E62E", "speed": 10})
    owner.call("/api/settings", {"theme": tid, "light_brightness": 90})
    owner.call("/api/active", {"id": tid})
    assert owner.call("/api/state")[1]["own_look"] == ""                   # another look picked: none in use
    assert owner.call("/api/look/use", {"id": row["id"], "theme": tid})[0] == 200
    st = owner.call("/api/state")[1]
    assert st["styles"][tid] == {"effect": "stream2", "color": "#FF0000", "color2": "#0004FF", "speed": 70}
    assert st["settings"]["light_brightness"] == 40 and st["own_look"] == row["id"]
    # rename and update: same id, the lights as they are now
    owner.call("/api/style", {"theme": tid, "speed": 20})
    code, got = owner.call("/api/look/save", {"id": row["id"], "name": "Night", "theme": tid})
    assert code == 200 and got["look"]["id"] == row["id"] and got["look"]["speed"] == 20
    assert [k["name"] for k in owner.call("/api/state")[1]["own_looks"]] == ["Night"]
    assert owner.call("/api/look/delete", {"id": row["id"]})[1]["ok"] is True
    st = owner.call("/api/state")[1]
    assert st["own_looks"] == [] and st["own_look"] == ""


def test_my_looks_refuse_a_bad_name_a_taken_one_and_a_25th(owner, home):
    tid = owner.call("/api/state")[1]["active"]
    assert owner.call("/api/look/save", {"name": "   ", "theme": tid}) == (400, {"errors": ["Type a name first"]})
    assert owner.call("/api/look/save", {"name": "x" * 25, "theme": tid})[0] == 400
    for i in range(24):
        assert owner.call("/api/look/save", {"name": f"Look {i}", "theme": tid})[0] == 200
    assert owner.call("/api/look/save", {"name": "look 3", "theme": tid}) == (400, {"errors": ["That name is taken"]})
    code, got = owner.call("/api/look/save", {"name": "One more", "theme": tid})
    assert code == 400 and "24" in got["errors"][0]
    assert owner.call("/api/look/use", {"id": "own-00000000", "theme": tid})[0] == 404
    assert owner.call("/api/look/save", {"id": "own-00000000", "name": "Gone", "theme": tid})[0] == 400


def test_my_looks_in_the_page_work_in_both_modes_and_show_names_as_text(owner):
    page = owner.call("/", raw=True)[1].decode("utf-8")
    lights = page[page.index('id="p-lights"'):page.index('id="p-screen"')]       # in the Lights panel, not the screen's
    assert 'id="ownlooks"' in lights and 'id="own-new"' in lights and 'id="ownlk"' in page
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    assert "b.textContent = k.name;" in js and "renderOwn();" in js
    assert "st.lights_only" not in js[js.index("function renderOwn()"):js.index("async function ownFresh()")]


# ---------------- a lights-only PC hides only what belongs to a screen ----------------
# Hidden by what it needs, not by "lights-only PC" (the owner, 2026-12-22: "it makes sense to hide things that are not
# applicable. but all the effects are for fans, not for the screen, so assuming it isnt applicable is not good logic").
SCREEN_ONLY = {
    "#screen": "the screen's picture",
    ".traywrap": "the row of screen themes, as pictures",
    "#p-screen": "the screen's panel (screen brightness, what the screen shows)",
    ".ropicks": "the screen pictures in the rotation dialog (its colors and timing stay)",
    ".edpanes": "the editor's picture and clock panes (its name, Save, Cancel and the Lights panel stay)",
    "#mk-pick": "the video or picture for a new theme (its name and light color stay)",
}
LAYOUT_ONLY = {
    "#lookslab": "the row's word \"Themes\" (the colors row itself stays)",
    ".thead .grow": "a spacer in the themes header (the row is centered)",
}
# Every light control, on every PC with lights.
# New, Edit and Delete theme among them (the owner, 2026-12-22, on the B550 PC: "i dont see edit theme and new theme
# buttons"): with no screen a theme is its lights.
LIGHT_ITEMS = ["#power", "#colors", "#colors .look", "#anyc", "#colors2", "#row2", "#lb", "#ls", "#fx", ".ownrow",
               "#ownlooks", "#own-new", "#dvwrap", "#dvpop", "#looks", "#rotate", "#rs", "#ro-on", "#ro-time", "#new",
               "#edit", "#del", "#editor", "#ed-save", "#ed-cancel", "#ed-name", "#mk-name", "#mk-colors", "#mk-go"]


def _hidden_on_lights_only() -> set[str]:
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "app.css").read_text(encoding="utf-8"), flags=re.S)
    hidden = set()
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if re.search(r"display:\s*none", body):
            for one in sel.split(","):
                one = " ".join(one.split())
                if one.startswith(".lightsonly "):
                    hidden.add(one[len(".lightsonly "):])
    return hidden


def test_a_lights_only_pc_hides_what_needs_a_screen_and_every_light_control_stays():
    hidden = _hidden_on_lights_only()
    assert set(SCREEN_ONLY) <= hidden                                         # what needs a screen: hidden
    assert hidden <= set(SCREEN_ONLY) | set(LAYOUT_ONLY), f"hidden with no reason: {hidden - set(SCREEN_ONLY) - set(LAYOUT_ONLY)}"
    for item in LIGHT_ITEMS:                                                  # every light control: shown
        assert not any(h == item or item.startswith(h + " ") or h.startswith(item + " ") for h in hidden), item
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert not re.search(r"body:not\(\.lightsonly\)[^{]*\{[^}]*display:\s*none", css)        # nor the other way round


def test_one_name_for_the_rotation_on_every_pc():
    """One flow, one set of words (the owner, 2026-12-22: "we should not have two flows")."""
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    for gone in ("Choose colors", "Colors that take turns", "Pick which colors take turns", "lightsOpened", "panelOpenQuiet",
                 "showLightsPanel", "ownOpen(null);       //", "data-own", "Theme saved"):
        assert gone not in js, gone
    page = (STATIC / "home.html").read_text(encoding="utf-8")
    assert "Choose themes" in page and "Rotating themes" in page


# ---------------- My looks: one model on every PC ----------------
@pytest.mark.parametrize("mode", ["screen", "lights only"])
def test_a_saved_look_is_put_on_the_theme_showing_on_every_pc(owner, home, mode):
    """A saved look is put on the theme showing, and stays there, with a screen or without (the owner, 2026-12-22:
    "its one flow"). RigTheme 0.3.2 kept the color theme under it on a PC with no screen; that is gone."""
    _mode(home, mode)
    tid = owner.call("/api/state")[1]["active"]
    owner.call("/api/style", {"theme": tid, "effect": "stream2", "color": "#FF0000", "color2": "#0004FF", "speed": 70})
    owner.call("/api/settings", {"theme": tid, "light_brightness": 40})
    party = owner.call("/api/look/save", {"name": "Party", "theme": tid})[1]["look"]
    owner.call("/api/active", {"id": tid})
    owner.call("/api/style", {"theme": tid, "effect": "static", "color": "#19E62E", "speed": 10})
    owner.call("/api/settings", {"theme": tid, "light_brightness": 90})
    blue = {"effect": "static", "color": "#19E62E", "speed": 10}
    assert owner.call("/api/look/use", {"id": party["id"], "theme": tid})[0] == 200
    st = owner.call("/api/state")[1]
    assert st["styles"][tid]["effect"] == "stream2" and st["settings"]["light_brightness"] == 40
    owner.call("/api/look/use", {"id": party["id"], "theme": tid})          # again: the color's lights are still kept
    owner.call("/api/active", {"id": tid})                                  # the color picked again
    st = owner.call("/api/state")[1]
    assert {k: st["styles"][tid].get(k) for k in blue} != blue
    assert st["styles"][tid]["effect"] == "stream2" and st["settings"]["light_brightness"] == 40
    # deleting the one in use does the same
    owner.call("/api/look/use", {"id": party["id"], "theme": tid})
    assert owner.call("/api/look/delete", {"id": party["id"]})[1]["ok"] is True
    st = owner.call("/api/state")[1]
    assert st["own_look"] == "" and st["styles"][tid]["effect"] == "stream2"


@pytest.mark.parametrize("mode", ["screen", "lights only"])
def test_my_looks_refusals_are_the_same_on_every_pc(owner, home, mode):
    _mode(home, mode)
    tid = owner.call("/api/state")[1]["active"]
    assert owner.call("/api/look/save", {"name": "Party", "theme": tid})[0] == 200
    assert owner.call("/api/look/save", {"name": "party", "theme": tid}) == (400, {"errors": ["That name is taken"]})
    assert owner.call("/api/look/save", {"id": "own-00000000", "name": "Gone", "theme": tid}) == \
        (400, {"errors": ["That look was deleted"]})


# ---------------- About: which RigTheme this is, on every PC ----------------
@pytest.mark.parametrize("mode", ["screen", "lights only"])
def test_the_about_icon_shows_the_version_update_status_gives_in_both_modes(owner, home, mode):
    """The owner, 2026-12-22: "add an about icon that shows the version". Its words come from the same place as
    `rigtheme update status` (release.json after an update; never built.json, which an update takes away)."""
    from rigtheme import __version__, update as updates
    _mode(home, mode)
    st = owner.call("/api/state")[1]
    want = updates.status()
    assert st["update"]["version"] == want["version"] == __version__ and st["update"]["serial"] == want["serial"]
    page = owner.call("/", raw=True)[1].decode("utf-8")
    assert '<button class="ib" id="about" data-i="info" data-tip-press data-tip="About" aria-label="About"></button>' in page
    assert "#about" not in "".join(_hidden_on_lights_only())                 # shown with a screen or without
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    assert 'setTip($("#about"), `About\\nRigTheme ${u.version || ""}`);' in js     # the version only (the owner, 2026-12-22)
    assert "(build ${u.serial})" not in js



# ---------------- no light map, and a board with no colour per light (2026-12-23) ----------------
# CUSTOMPC-1860, an ASRock B450M/ac R2.0 (Polychrome on the SMBus): the image installs RigTheme on every PC now
# (the owner: "it installs the software it was told to install"), so a board no map was made for runs unmapped.
# That board has no Direct mode: colours sent light by light would leave it on its own effect.
ASROCK = "ASRock B450M/ac R2.0"
POLY = [{"name": n, "color": c, "speed": s} for n, c, s in
        (("Off", False, False), ("Static", True, False), ("Breathing", True, True), ("Strobe", True, True),
         ("Spectrum Cycle", False, True), ("Random", False, True), ("Wave", False, True))]


def _asrock(look, direct=False, profile=None, logs=None):
    zones = [{"device": ASROCK, "zone": "RGB LED 1 Header", "leds": 1, "slow": True, "single": True},
             {"device": ASROCK, "zone": "Addressable Header", "leds": 1, "slow": True, "single": True}]
    sim = L.SimLighting(zones, own={ASROCK: {"direct": direct, "modes": POLY}})
    sim.modes = POLY
    runner = L.LightingRunner(sim, fps=30, log=(logs.append if logs is not None else lambda *_: None))
    runner.set_theme(look, profile if profile is not None else {})
    runner._read_devices()
    return sim, runner


@pytest.mark.parametrize("effect", L.CHOICES)
def test_every_effect_runs_on_an_unmapped_board_with_no_colour_per_light(effect, clock):
    said = []
    sim, runner = _asrock({"effect": effect, "colors": TWO, "speed": 0.5}, logs=said)
    run(runner, clock, 6.0)
    assert runner.stepped and sim.board == [] and not sim.sent, effect     # RigTheme's clock, on its Static colour
    steps = [c for c, *_ in sim.steady]
    assert steps and any(sum(c) for c in steps)
    if effect not in ("static",):
        assert len(set(steps)) > 3, effect                                    # it changes
    assert sum("takes no colour per light and this PC has no light map" in m for m in said) == 1
    # a new look keeps it so, without saying it again
    runner.set_theme({"effect": "cycle", "colors": TWO, "speed": 0.5}, {})
    assert runner.profile.get("board_effects") and runner.stepped


def test_a_board_with_direct_or_a_light_map_is_driven_as_before(clock):
    sim, runner = _asrock({"effect": "rotate", "colors": TWO, "speed": 0.5}, direct=True)
    run(runner, clock, 1.0)
    assert not runner._own_fx and not runner.profile.get("board_effects") and sim.sent     # light by light
    mapped = {"zones": [{"device": ASROCK, "zone": "Addressable Header", "leds": 1, "role": "fans"}]}
    sim, runner = _asrock({"effect": "static", "colors": TWO}, profile=mapped)
    assert not runner._own_fx and not runner.profile.get("board_effects")                # a map's word stands


def test_the_app_shows_an_unmapped_one_colour_board_as_one(owner, home):
    paths.write_json(home / "build.json", {"lights_only": True})                         # no light map
    paths.write_json(home / "status.json", {"own_fx": True, "board_direct": False, "board_modes": [
        {"name": m["name"], "color": m["color"], "speed": m["speed"]} for m in POLY if m["name"] != "Off"]})
    st = owner.call("/api/state")[1]
    assert st["board_only"] is True and st["along"] == [c for c in L.CHOICES if c in L.ALONG]
    paths.write_json(home / "status.json", {"own_fx": False, "board_direct": True})       # a board with Direct
    assert owner.call("/api/state")[1]["board_only"] is False

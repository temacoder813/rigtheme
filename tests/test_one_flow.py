"""One flow on every PC, clicked through in a real browser (the owner, 2026-12-22, on the B550 PC: "clicking on the
edit theme does nothing", "making a change does not trigger a save button", "its one flow. adding a screen simply
lets you upload a video, thats the only difference", and "we should also be able to control individual components").

The same walk runs on a PC with a screen and on one without; only the picture parts differ. Every step is a mouse
click on the page and a check of what the PC kept, so a dead button fails the suite:
select a theme (nothing opens) -> Edit theme (the editor and the Lights panel open) -> change the color and the
effect -> Save -> a part's own effect -> Save -> switch away and back (all kept) -> Cancel throws a change away ->
rename a built-in theme -> New theme -> Edit it (rename) -> Delete it -> Any color and back.

RT_SHOTS=<folder> keeps a screenshot of each step."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from cdp import Browser
from rigtheme import paths
from test_screen_or_not import _mode
from test_ui import home, owner  # noqa: F401  (the app's fixtures)

CARD = {"key": "EVGA Card", "name": "EVGA Card", "kind": "graphics card", "direct": True, "lights": 3,
        "modes": [{"name": "Color Cycle", "color": True, "colors": 7, "speed": True}]}
LOOKS = [{"id": "ice", "name": "Light blue", "color": "#45C4FF", "themes": ["glacier-frost"]},
         {"id": "pink", "name": "Pink", "color": "#FF4FA0", "themes": ["sakura-drift"]}]


def _item(mode: str, tid: str) -> str:
    """A theme as the owner clicks it: its picture with a screen, its color (or name) without one."""
    return f'#tray .card[data-id="{tid}"]' if mode == "screen" else f'#looks .look[data-themes~="{tid}"]'


@pytest.mark.parametrize("mode", ["screen", "lights only"])
def test_one_flow_on_every_pc(owner, home, mode):
    _mode(home, mode)
    paths.write_json(home / "config.json", {**paths.read_json(home / "config.json", {}), "looks": LOOKS})
    paths.write_json(home / "status.json", {**paths.read_json(home / "status.json", {}), "devices": [CARD]})
    shots = Path(os.environ["RT_SHOTS"]) if os.environ.get("RT_SHOTS") else None
    n = [0]

    def shot(name):
        if shots:
            n[0] += 1
            shots.mkdir(parents=True, exist_ok=True)
            p.shot(shots / f"{'screen' if mode == 'screen' else 'no-screen'}-{n[0]:02d}-{name}.png")

    def kept(test, what, seconds=10.0):
        end = time.time() + seconds
        while time.time() < end:
            st = owner.call("/api/state")[1]
            if test(st):
                return st
            time.sleep(0.15)
        raise AssertionError(f"the PC did not keep {what}")

    def shown(sel):
        return p.js(f"""(() => {{ const e = document.querySelector({json.dumps(sel)});
            return !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden"; }})()""")

    b = Browser()
    try:
        p = b.page(owner.base + "/")
        p.until("typeof H !== 'undefined' && !!H.state && H.state.themes.length === 2", 30, "the page")
        assert p.js("document.body.classList.contains('lightsonly')") is (mode == "lights only")
        if mode == "screen":                                                  # the weather question a screen asks once
            p.until("$('#wx').open", what="the weather question")
            p.click("#wx-off")
            p.until("!$('#wx').open")
        assert p.js("$('#console').hidden"), "nothing opens by itself"
        shot("start")

        # select: a click only selects
        p.click(_item(mode, "sakura-drift"))
        kept(lambda st: st["active"] == "sakura-drift", "the theme picked")
        p.until("H.state.active === 'sakura-drift'")
        time.sleep(0.4)
        assert p.js("$('#editor').hidden && $('#console').hidden && !document.querySelector('dialog[open]')"), \
            "a click on a theme opened something"
        shot("selected")

        # Edit theme: the editor and the Lights panel, Save and Cancel in sight
        p.click("#edit")
        p.until("!$('#editor').hidden && !$('#console').hidden && PANEL.open", what="the editor and the Lights panel")
        time.sleep(0.6)                                                       # the panel slides open
        for sel in ("#ed-save", "#ed-cancel", "#colors", "#fx", "#lb", "#ls", "#dvpop"):
            assert shown(sel), f"{sel} not shown"
        assert shown(".edpanes") is (mode == "screen")                         # the picture and the clock: a screen's
        assert shown("#ed-name")                                              # every PC (the owner, 2026-12-22: "Show it everywhere")
        shot("edit-open")

        # change the color and the effect, then Save
        color = p.js("[...document.querySelectorAll('#colors .look')].map(b => b.dataset.color)"
                     ".find(c => c !== 'rainbow' && c !== style(H.state.active).color)")
        p.click(f'#colors .look[data-color="{color}"]')
        fx = p.js("[...document.querySelectorAll('#fx .fx:not(.no)')].map(b => b.dataset.fx)"
                  ".find(f => f && f !== 'off' && f !== style(H.state.active).effect)")
        p.click(f'#fx .fx[data-fx="{fx}"]')
        kept(lambda st: (st["styles"].get("sakura-drift") or {}).get("color") == color
             and st["styles"]["sakura-drift"].get("effect") == fx, "the new color and effect")
        shot("changed")
        p.click("#ed-save")
        p.until("$('#editor').hidden && !ED.open", what="Save to close the editor")
        shot("saved")

        # a part's own effect, in the editor, saved
        p.click("#edit")
        p.until("!$('#editor').hidden && PANEL.open")
        time.sleep(0.6)                                                       # the panel slides open
        p.click("#dvpop .dvchip")
        p.until("!$('#dvpanel').hidden", what="the part's panel")
        mark = p.js("""(() => { const c = [...document.querySelectorAll('#dvpanel .chip')].find(c => /Color Cycle/.test(c.textContent));
            if (!c) return null; c.setAttribute('data-test', 'cycle'); return true; })()""")
        assert mark, "the part's own effect is offered"
        shot("part-panel")
        p.click('#dvpanel .chip[data-test="cycle"]')
        kept(lambda st: (st["device_styles"].get("EVGA Card") or {}).get("effect") == "own:Color Cycle", "the part's effect")
        p.js("dvClose()")
        p.click("#ed-save")
        p.until("$('#editor').hidden && !ED.open")

        # away and back: all of it kept
        p.click(_item(mode, "glacier-frost"))
        kept(lambda st: st["active"] == "glacier-frost", "the other theme")
        p.until("H.state.active === 'glacier-frost'")
        assert (kept(lambda st: True, "")["device_styles"].get("EVGA Card") or {}).get("effect") != "own:Color Cycle"
        p.click(_item(mode, "sakura-drift"))
        st = kept(lambda st: st["active"] == "sakura-drift", "the theme picked again")
        assert st["styles"]["sakura-drift"]["color"] == color and st["styles"]["sakura-drift"]["effect"] == fx
        assert st["device_styles"]["EVGA Card"]["effect"] == "own:Color Cycle"
        p.until(f"H.state.active === 'sakura-drift' && style('sakura-drift').color === {json.dumps(color)}", what="the page to show it")
        shot("kept-after-switching")

        # Cancel throws a change away (two presses once something changed)
        p.click("#edit")
        p.until("!$('#editor').hidden && PANEL.open")
        time.sleep(0.6)                                                       # the panel slides open
        other = p.js(f"[...document.querySelectorAll('#colors .look')].map(b => b.dataset.color).find(c => c !== 'rainbow' && c !== {json.dumps(color)})")
        p.click(f'#colors .look[data-color="{other}"]')
        kept(lambda st: st["styles"].get("sakura-drift", {}).get("color") == other, "the trial color")
        p.click("#ed-cancel")
        p.until("$('#ed-cancel').classList.contains('armed')", what="Cancel to ask again")
        p.click("#ed-cancel")
        p.until("$('#editor').hidden && !ED.open")
        kept(lambda st: st["styles"].get("sakura-drift", {}).get("color") == color, "the color as it was saved")

        # A theme that came with RigTheme takes a new name too, screen or not (the owner, 2026-12-22: "Show it everywhere")
        p.click("#edit")
        p.until("!$('#editor').hidden && PANEL.open")
        time.sleep(0.6)                                                       # the panel slides open
        assert shown("#ed-name")
        p.js("$('#ed-name').select()")
        p.type("Sakura 2")
        shot("built-in-name")
        p.click("#ed-save")
        kept(lambda st: next(t for t in st["themes"] if t["id"] == "sakura-drift")["name"] == "Sakura 2", "the built-in theme's new name")
        p.until("$('#editor').hidden && !ED.open", what="Save to close the editor")

        # New theme: the same dialog; a screen adds the picture
        p.click("#new")
        p.until("$('#maker').open", what="the New theme dialog")
        assert shown("#mk-pick") is (mode == "screen")
        if mode == "screen":                                                  # a picture, as dropped on the dialog
            p.js("""new Promise(done => { const c = document.createElement('canvas'); c.width = c.height = 64;
                c.getContext('2d').fillRect(0, 0, 64, 64); c.toBlob(b => { mkFile(new File([b], 'night.png', {type: 'image/png'})); done(true); }); })""")
        p.click("#mk-name")
        p.js("$('#mk-name').select()")                                       # a picked file fills in its own name
        p.type("Night")
        p.click('#mk-colors .look')
        p.until("!$('#mk-go').disabled", what="Make theme to be ready")
        shot("new-theme")
        p.click("#mk-go")
        st = kept(lambda st: any(t["custom"] and t["name"] == "Night" for t in st["themes"]), "the new theme", 30)
        mine = next(t["id"] for t in st["themes"] if t["name"] == "Night")
        kept(lambda st: st["active"] == mine, "the new theme in use", 15)
        p.until(f"H.state.active === {json.dumps(mine)} && !$('#maker').open")
        assert shown(_item(mode, mine))                                       # in the row, by name with no screen
        p.until("$('#name').textContent === 'Night'", what="its name on the page")
        if mode == "lights only":                                             # one theme marked as on: the new one
            assert p.js("[...document.querySelectorAll('#looks .look.on')].map(b => b.textContent)") == ["Night"]
        shot("new-theme-made")

        # Edit the owner's own: a name to change, on every PC
        p.click("#edit")
        p.until("!$('#editor').hidden && PANEL.open")
        time.sleep(0.6)                                                       # the panel slides open
        assert shown("#ed-name")
        p.js("$('#ed-name').select()")
        p.type("Night 2")
        p.click("#ed-save")
        kept(lambda st: next(t for t in st["themes"] if t["id"] == mine)["name"] == "Night 2", "the new name")
        p.until("$('#editor').hidden && $('#name').textContent === 'Night 2'", what="the new name on the page")
        shot("renamed")

        # Delete: two presses
        assert shown("#del")
        # Two presses: the first arms it, the second (within 3.5 s) deletes. A slow test PC may let it disarm in
        # between; then the next press arms it again, so it is pressed until the theme is gone (at most four times).
        gone = lambda: all(t["id"] != mine for t in owner.call("/api/state")[1]["themes"])
        for _ in range(4):
            if gone():
                break
            p.click("#del")
            end = time.time() + 2
            while time.time() < end and not gone():
                time.sleep(0.1)
        kept(lambda st: all(t["id"] != mine for t in st["themes"]), "the theme deleted")
        p.until(f"!H.state.themes.some(t => t.id === {json.dumps(mine)})")
        shot("deleted")

        # Any color, last in the row of colors, on every PC (the owner, 2026-12-22: "On every PC"): the wheel opens,
        # a color code typed in is kept, and the color in use pressed again gives that color back
        look = '#looks .look[data-themes~="sakura-drift"]'
        p.click(look)
        kept(lambda st: st["active"] == "sakura-drift", "the theme picked")
        p.until("H.state.active === 'sakura-drift' && !!$('#anyl')", what="Any color in the row")
        assert shown("#anyl")
        p.click("#anyl")
        p.until("$('#wheel').open", what="the color wheel")
        p.js("$('#wh-hex').select()")
        p.type("#12AB34")
        kept(lambda st: st["styles"].get("sakura-drift", {}).get("color") == "#12AB34", "the color typed in")
        p.click("#wh-done")
        p.until("!$('#wheel').open && $('#anyl').classList.contains('on')", what="Any color marked as on")
        assert p.js("[...document.querySelectorAll('#looks .look.on')].map(b => b.id)") == ["anyl"]
        shot("any-color")
        p.click(look)
        kept(lambda st: not st["styles"].get("sakura-drift", {}).get("color"), "the theme's own color back")
        p.until(f"!$('#anyl').classList.contains('on') && document.querySelector({json.dumps(look)}).classList.contains('on')",
                what="the color marked as on again")
        assert p.js("H.state.active") == "sakura-drift"                       # pressed again: no other theme
        shot("any-color-back")
    finally:
        b.close()

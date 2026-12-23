"""Parts grouped by where they sit (the owner, 2026-12-21, the Trofeo PC: "group the fans by location. instead of
1-10, we should have exhaust fan as a unit, the 3 bottom fans as a unit, the 3 side fans as a unit and the 3 aio fans
as a unit", and "it should really be synced to those fans if we decide to make changes"). A group is one part on a
header; its style reaches its own lights and no others, on RigTheme's one clock, also on a board that runs its own
effects but takes a colour per light."""
from __future__ import annotations

import pytest

from rigtheme import lighting as L
from rigtheme import looks, paths
from rigtheme.lighting import LightingRunner, SimLighting, read_walk, walk_colors
from test_ui import _lights, home, owner  # noqa: F401  (the app's fixtures)

BOARD = "B550M GAMING X WIFI6"
DRAM = {"direct": True, "modes": [{"name": "Static", "color": True, "colors": 5, "speed": False},
                                  {"name": "Spectrum Cycle", "color": False, "colors": 0, "speed": True}]}
BUILD = {"board_effects": True, "draw_cycle_up_to": 40, "draw_fps": 10, "header_leds": 120,
         "board_map": {"hue_cycle": "Color Cycle", "breathing": "Breathing", "static": "Static", "off": "Static"}}
RED = {"effect": "static", "colors": ["#FF0000"]}


def group(pid, zone, start, leds, fans=1, kind="fan", name=""):
    return {"id": pid, "kind": kind, "device": BOARD, "zone": zone, "start": start, "leds": leds, "lanes": 1,
            "fans": fans, "reverse": False, "serpentine": False, "name": name, "self_lit": False}


GROUPS = [group("exhaust", "D_LED1", 0, 12, name="Exhaust fan"), group("bottom", "D_LED1", 20, 36, 3, name="Bottom fans"),
          group("side", "D_LED2", 0, 36, 3, name="Side fans"), group("aio", "D_LED2", 40, 36, 3, name="AIO fans"),
          group("strip", "D_LED2", 80, 20, kind="strip", name="AIO light strip")]
BOTTOM, SIDE = range(20, 56), range(120, 156)            # where those two groups sit in the board's 241 lights


def trofeo(look=RED, board_direct=True, groups=GROUPS, d_led1=120, logs=None):
    """The Trofeo's lights as OpenRGB lists them after header_leds: the board's two headers and a single light on
    USB, then two five-light memory sticks on the SMBus."""
    zones = [{"device": BOARD, "zone": "D_LED1", "leds": d_led1, "max": d_led1, "slow": False},
             {"device": BOARD, "zone": "D_LED2", "leds": 120, "slow": False},
             {"device": BOARD, "zone": "LED_C1", "leds": 1, "slow": False, "single": True},
             {"device": "ENE DRAM", "zone": "DRAM", "leds": 5, "type": "DRAM", "single": True},
             {"device": "ENE DRAM #2", "zone": "DRAM", "leds": 5, "type": "DRAM", "single": True}]
    sim = SimLighting(zones, own={BOARD: {"direct": board_direct, "modes": []}, "ENE DRAM": DRAM, "ENE DRAM #2": DRAM})
    sim.modes = [{"name": n, "color": c, "speed": s} for n, c, s in
                 (("Static", True, False), ("Breathing", True, True), ("Color Cycle", False, True), ("Random", False, False))]
    runner = LightingRunner(sim, fps=30, log=(logs.append if logs is not None else lambda *_: None))
    runner.set_theme(look, BUILD)
    runner.groups = [dict(g) for g in groups]
    runner._read_devices()
    return sim, runner


@pytest.fixture
def clock(monkeypatch):
    now = {"mono": 100.0, "perf": 0.0, "wall": 5000.0}
    monkeypatch.setattr(L.time, "monotonic", lambda: now["mono"])
    monkeypatch.setattr(L.time, "perf_counter", lambda: now["perf"])
    monkeypatch.setattr(L.time, "time", lambda: now["wall"])
    return now


def run(runner, clock, seconds, tick=0.01):
    start = clock["mono"]
    while clock["mono"] - start < seconds - 1e-9:
        runner.step(clock["mono"] - start)
        clock["mono"] += tick
        clock["wall"] += tick


# ---------------- a part of several fans ----------------
def test_a_part_can_be_several_fans_and_is_one_part(home):
    bottom = looks.add_part({"kind": "fan", "device": BOARD, "zone": "D_LED1", "start": 20, "leds": 36, "fans": 3, "name": "Bottom fans"})
    assert (bottom["fans"], bottom["lanes"], bottom["leds"]) == (3, 1, 36)
    assert looks.add_part({"kind": "fan", "device": BOARD, "zone": "D_LED1", "leds": 12, "fans": 40})["fans"] == looks.MOST_FANS
    assert looks.add_part({"kind": "strip", "device": BOARD, "zone": "D_LED2", "leds": 20, "fans": 3})["fans"] == 1
    assert looks.add_part({"kind": "cooler", "fans": 3})["leds"] == 48                       # listed by hand: 16 for each
    assert looks.own_parts()[0] == bottom                                                    # kept as one part
    st = paths.get_state()
    for row in st["own_parts"]:
        row.pop("fans")                                                                       # a row from before
    paths.write_json(paths.home() / "state.json", st)
    assert [p["fans"] for p in looks.own_parts()] == [1, 1, 1, 1]
    # merged into a light map, a part of three fans is three rings: each turns on its own
    run_ = L.with_own_parts({"zones": [{"device": BOARD, "zone": "D_LED9", "leds": 4, "role": "skip"}]}, [GROUPS[1]])
    assert run_["zones"][-1]["parts"] == [{"role": "fans", "start": 20, "leds": 36, "lanes": 3, "serpentine": False,
                                          "reverse": False, "own": "bottom"}]
    shown = L.parts_map(GROUPS)["zones"]
    assert [(z["zone"], z["leds"], [p["own"] for p in z["parts"]]) for z in shown] == [
        ("D_LED1", 56, ["exhaust", "bottom"]), ("D_LED2", 100, ["side", "aio", "strip"])]


def test_a_parts_style_takes_a_brightness_and_only_rigthemes_patterns(home):
    looks.set_device_style("part:bottom", "draw:breathing", 40, ["#0000ff"], theme_id="t", brightness=55)
    assert looks.device_styles(theme_id="t")["part:bottom"] == {"effect": "draw:breathing", "speed": 40, "colors": ["#0000FF"], "brightness": 55}
    looks.set_device_style("part:bottom", "own:Rainbow Wave", theme_id="t", brightness="")    # a header has no effects of its own
    assert looks.device_styles(theme_id="t")["part:bottom"] == {"speed": 40, "colors": ["#0000FF"]}
    looks.set_device_style("EVGA Card", "own:Rainbow Wave", theme_id="t", brightness=30)     # a device keeps the look's brightness
    assert looks.device_styles(theme_id="t")["EVGA Card"] == {"effect": "own:Rainbow Wave"}


# ---------------- the one clock ----------------
def test_with_no_style_of_their_own_the_lights_are_exactly_as_before(clock):
    look = {"effect": "breathing", "colors": ["#0020FF"], "speed": 0.4}
    frames = []
    for groups in ([], GROUPS):
        clock["mono"], clock["perf"] = 100.0, 0.0
        sim, runner = trofeo(look, groups=groups)
        run(runner, clock, 4.0)
        frames.append((sim.steady, sim.steady_frames))
        assert not any(sim.light_frames) and not sim.sent                 # one colour a device, as before
    assert frames[0] == frames[1] and len(frames[0][0]) > 20


def test_a_groups_style_changes_its_own_lights_and_no_others(clock):
    sim, runner = trofeo(RED)
    runner.device_styles = {"part:bottom": {"effect": "draw:static", "colors": ["#0000FF"]}}
    runner.step(0.0)
    red, blue = (255, 0, 0), (0, 0, 255)
    board = sim.light_frames[-1][BOARD]
    assert len(board) == 241 and set(sim.light_frames[-1]) == {BOARD}     # the board in one write; the memory as before
    assert [i for i, c in enumerate(board) if c == blue] == list(BOTTOM)
    assert all(c == red for i, c in enumerate(board) if i not in BOTTOM)  # the other groups, the rest, LED_C1
    assert sim.steady_frames[-1] == {"ENE DRAM": red, "ENE DRAM #2": red, BOARD: red} and not sim.sent
    writes = len(sim.steady)
    clock["mono"] += 1.0
    runner.step(1.0)
    assert len(sim.steady) == writes                                      # nothing changed: nothing sent again
    runner.device_styles = {}                                             # handed back: painted at once
    clock["mono"] += 1.0
    runner.step(2.0)
    assert len(sim.steady) == writes + 1 and sim.light_frames[-1] == {}


def test_groups_and_the_rest_keep_one_clock(clock):
    """A group breathing at the look's speed breathes with it, a steady one holds, and the memory goes with the
    board: every light is worked out from the same moment."""
    look = {"effect": "breathing", "colors": ["#FF0000"], "speed": 0.4}
    sim, runner = trofeo(look)
    runner.device_styles = {"part:bottom": {"effect": "draw:breathing", "speed": 40, "colors": ["#0000FF"]},
                            "part:side": {"effect": "draw:static", "colors": ["#00FF00"], "brightness": 50}}
    run(runner, clock, 6.0)
    assert len(sim.light_frames) > 60
    levels = set()
    for step, lights in zip(sim.steady_frames, sim.light_frames):
        base, board = step[BOARD], lights[BOARD]
        assert step["ENE DRAM"] == step["ENE DRAM #2"] == base
        assert all(board[i] == (0, 0, base[0]) for i in BOTTOM)          # in phase: its blue is the look's red
        assert all(board[i] == (0, 128, 0) for i in SIDE)                 # half as bright, nothing else dimmed
        assert board[0] == board[240] == base                             # the exhaust fan (no style) and LED_C1
        levels.add(base[0])
    assert len(levels) > 30                                               # and it breathes


def test_a_board_effect_look_cannot_split_the_groups_and_says_so_once(clock):
    logs = []
    sim, runner = trofeo({"effect": "board:Random", "colors": ["#FF0000"]}, logs=logs)
    runner.device_styles = {"part:bottom": {"effect": "draw:static", "colors": ["#0000FF"]}}
    for t in (0.0, 1.0, 2.0):
        runner.step(t)
    assert runner.board_effects and sim.board[-1][0] == "Random" and not getattr(sim, "steady", [])
    assert sum("board runs this look's effect itself" in line for line in logs) == 1


def test_a_drawn_look_lays_a_styled_group_over_its_header(clock):
    rainbow = {"effect": "rainbow", "speed": 0.4}
    sim, runner = trofeo(rainbow)
    assert runner.drawn
    runner.step(0.0)
    plain = list(sim.sent[0])
    sim2, runner2 = trofeo(rainbow)
    runner2.device_styles = {"part:bottom": {"effect": "draw:static", "colors": ["#0000FF"]}}
    runner2.step(0.0)
    assert sim2.sent[0][20:56] == [(0, 0, 255)] * 36
    assert sim2.sent[0][:20] == plain[:20] and sim2.sent[0][56:] == plain[56:] and sim2.sent[1] == sim.sent[1]


# ---------------- the builder's parts tool on a board that runs its own effects ----------------
def test_the_walk_shows_on_a_board_that_takes_a_colour_per_light(clock):
    for look in (RED, {"effect": "off"}):                                 # stepped, and left to the board
        sim, runner = trofeo(look)
        assert [h["zone"] for h in runner.headers] == ["D_LED1", "D_LED2"]                    # offered to the builder
        assert runner.headers[0] == {"device": BOARD, "zone": "D_LED1", "leds": 120, "max": 120, "mapped": 56, "fixed": False}
        runner.step(0.0)
        runner.walk = read_walk({"device": BOARD, "zone": "D_LED1", "mode": "count", "start": 20, "leds": 36,
                                 "at": clock["wall"], "until": clock["wall"] + 5})
        assert runner.walking and not runner.board_effects               # the board is driven light by light meanwhile
        runner.step(0.5)
        assert sim.sent[0] == walk_colors("count", 120, 20, 36, 1, False, False, 0.0)
        assert sim.sent[1] == [(0, 0, 0)] * 120 and sim.sent[3] == [(0, 0, 0)] * 5     # everything else dark
        steady = len(getattr(sim, "steady", []))
        clock["wall"] += 6                                                # the window closed
        clock["mono"] += 6
        runner.step(6.5)
        if look is RED:                                                   # the step paints every light again
            assert not runner.walking and len(sim.steady) == steady + 1 and sim.steady[-1][0] == (255, 0, 0)
        else:
            assert runner.board_effects                                   # back to the board's own effect
    sim, runner = trofeo(RED, board_direct=False)                         # a board with no Direct: no walk, no headers
    runner.walk = read_walk({"device": BOARD, "zone": "D_LED1", "mode": "count", "start": 0, "leds": 4,
                             "at": clock["wall"], "until": clock["wall"] + 5})
    runner.step(0.0)
    assert runner.headers == [] and not runner.walking and not sim.sent


def test_a_header_shorter_than_a_group_is_said_and_the_group_kept_as_it_was(clock):
    logs = []
    kept = GROUPS + [group("gone", "D_LED3", 0, 12, name="Top fan")]
    sim, runner = trofeo(RED, groups=kept, d_led1=30, logs=logs)
    assert runner.parts_warning == ("Bottom fans needs D_LED1 lights 20-55; the header has 30; "
                                    "Top fan needs D_LED3 lights 0-11 on B550M GAMING X WIFI6; that header is not there")
    assert sum("check the parts" in line for line in logs) == 1
    runner.device_styles = {"part:bottom": {"effect": "draw:static", "colors": ["#0000FF"]},
                            "part:exhaust": {"effect": "draw:static", "colors": ["#00FF00"]}}
    runner.step(0.0)
    board = sim.light_frames[-1][BOARD]
    assert board[:12] == [(0, 255, 0)] * 12 and board[12:30] == [(255, 0, 0)] * 18    # not moved, not cut short: left out
    assert runner.groups == kept                                          # kept as stored
    runner.backend._zones[0]["leds"] = runner.backend._zones[0]["max"] = 120          # a longer header after a new scan
    runner._read_devices()
    assert runner.parts_warning.startswith("Top fan") and "Bottom" not in runner.parts_warning


def test_the_agent_reports_the_headers_and_the_warning(home, clock):
    from rigtheme import agent as agent_mod
    paths.write_json(paths.home() / "build.json", {"lighting": BUILD})
    a = agent_mod.Agent(sim_screens=[(480, 116)], sim_lighting=True, preview_dir=home / "preview")
    sim, _ = trofeo()
    a.lighting.backend = sim
    a.lighting.log = lambda *_: None
    a.reload_theme()
    for g in GROUPS[:2] + [group("x", "D_LED2", 110, 20, name="Long strip", kind="strip")]:
        looks.add_part({k: v for k, v in g.items() if k != "id"})
    a.apply_settings()
    a.lighting._read_devices()
    assert [g["name"] for g in a.lighting.groups] == ["Exhaust fan", "Bottom fans", "Long strip"]
    a.write_status()
    status = paths.read_json(paths.home() / "status.json", {})
    assert [h["zone"] for h in status["headers"]] == ["D_LED1", "D_LED2"]
    assert status["parts_warning"] == "Long strip needs D_LED2 lights 110-129; the header has 120"


def test_one_write_to_the_board_on_openrgb(clock):
    from openrgb.utils import ModeColors, RGBColor
    sent = []

    class Mode:
        def __init__(self, name):
            self.name, self.color_mode, self.colors = name, ModeColors.PER_LED, None

    class Dev:
        def __init__(self, name, kind, where, zones):
            self.name, self.type = name, type("T", (), {"name": kind})()
            self.metadata = type("M", (), {"location": where, "description": ""})()
            self.zones = [type("Z", (), {"leds": [0] * n})() for n in zones]
            self.modes = [Mode("Direct"), Mode("Static")]
        def set_mode(self, m):
            sent.append((self.name, "mode", m.name))
        def set_color(self, c, fast=False):
            sent.append((self.name, "one", c))
        def set_colors(self, cs, fast=False):
            sent.append((self.name, "all", cs))

    board, ram = Dev(BOARD, "MOTHERBOARD", "HID: /dev/x", [4, 3, 1]), Dev("ENE DRAM", "DRAM", "I2C: /dev/i2c", [5])
    lights = L.OpenRGBLighting()
    lights.client = type("C", (), {"devices": [board, ram], "comms": type("K", (), {"requestDeviceNum": lambda self: None})()})()
    red, blue = (255, 0, 0), (0, 0, 255)
    lights.steady_color(red, lights={BOARD: {1: [blue, blue]}})
    assert [s[:2] for s in sent if s[1] != "mode"] == [("ENE DRAM", "one"), (BOARD, "all")]     # one write each
    whole = next(s[2] for s in sent if s[1] == "all")
    assert whole == [RGBColor(*c) for c in [red] * 4 + [blue, blue, red] + [red]]


# ---------------- the owner's app ----------------
HEADERS = [{"device": BOARD, "zone": "D_LED1", "leds": 120, "max": 120, "mapped": 0},
           {"device": BOARD, "zone": "D_LED2", "leds": 120, "max": 120, "mapped": 0}]


def test_the_builder_finds_and_keeps_a_group_on_a_board_that_runs_its_own_effects(owner, home):
    paths.write_json(home / "build.json", {"lighting": BUILD})
    lit = owner.call("/api/state")[1]["lit"]
    assert lit["hand"] is True                                            # no headers reported: listed by hand as before
    paths.write_json(home / "status.json", {"headers": HEADERS, "parts_warning": "Bottom fans needs D_LED1 lights 20-55; the header has 30"})
    st = owner.call("/api/state")[1]
    assert st["lit"]["hand"] is False and [h["zone"] for h in st["lit"]["headers"]] == ["D_LED1", "D_LED2"]
    assert st["parts_warning"].startswith("Bottom fans needs")
    assert owner.call("/api/lit/walk", {"device": BOARD, "zone": "D_LED1", "mode": "count", "start": 20, "leds": 36})[0] == 200
    code, out = owner.call("/api/lit/add", {"kind": "fan", "device": BOARD, "zone": "D_LED1", "start": 20, "leds": 36,
                                            "fans": 3, "name": "Bottom fans"})
    part = out["part"]
    assert code == 200 and (part["fans"], part["start"], part["leds"], part["zone"]) == (3, 20, 36, "D_LED1")
    assert "light_walk" not in paths.get_state()
    # offered for a style of its own, under its name
    st = owner.call("/api/state")[1]
    row = next(d for d in st["devices"] if d.get("group"))
    assert row == {"key": "part:" + part["id"], "label": "Bottom fans", "group": True, "name": "3 fans, 36 lights on D_LED1",
                   "kind": "3 fans", "direct": True, "lights": 36, "modes": []}
    code, out = owner.call("/api/device", {"device": row["key"], "effect": "draw:static", "speed": None, "colors": ["#0000ff"], "brightness": 40})
    assert code == 200 and out["style"] == {"effect": "draw:static", "colors": ["#0000FF"], "brightness": 40}
    # the picture: three rings under the group's name, in its own style
    first, frame = _lights(owner, "e=static&c=%23FF0000")
    assert [r["label"] for r in first["rig"]] == ["Bottom fans 1", "Bottom fans 2", "Bottom fans 3"]
    assert [len(c) for c in frame["c"]] == [12, 12, 12] and set(frame["c"][0]) == {"#000066"}     # blue at 40 %
    # the page: the brightness lever for a part on a header, and the fans counted in the wizard
    from rigtheme.ui.server import STATIC
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    assert '"Brightness"' in js and "if (d.group)" in js and 'ltStepper("Fans"' in js and "fans: ltKind(LT.kind)" in js


def test_the_trofeo_template_holds_the_groups_as_wired():
    """The light check of 2026-12-21: the case's hub gives every case fan and light bar one signal (D_LED1), each
    fan ring lights 0-11; the AIO is chained on D_LED2, its strip first (24 lights), then three fans of 12."""
    import json
    from pathlib import Path
    data = json.loads((Path(__file__).resolve().parent.parent / "deploy" / "builds" / "gigabyte-b550m-trofeo.state.json").read_text(encoding="utf-8"))
    rows = looks.own_parts(data)
    assert [(p["name"], p["kind"], p["fans"], p["ring"], p["zone"], p["start"], p["leds"], p["outside"]) for p in rows] == [
        ("Case fans", "fan", 7, 12, "D_LED1", 0, 12, False), ("Case fan frames", "strip", 1, 0, "D_LED1", 12, 8, False),
        ("Case bars", "strip", 1, 0, "D_LED1", 20, 100, True),
        ("AIO strip", "strip", 1, 0, "D_LED2", 0, 24, False), ("AIO fans", "fan", 3, 0, "D_LED2", 24, 36, False)]
    assert {p["device"] for p in rows} == {BOARD} and {p["zone"] for p in rows} == {"D_LED1", "D_LED2"}
    assert "one shared signal" in data["note"] and not any("strimer" in p["kind"] for p in rows)
    for zone in ("D_LED1", "D_LED2"):                                     # no two groups share a light
        runs = sorted((p["start"], p["start"] + p["leds"]) for p in rows if p["zone"] == zone)
        assert all(a[1] <= b[0] for a, b in zip(runs, runs[1:])) and runs[-1][1] <= BUILD["header_leds"]


# ---------------- Stream: light flowing down the bars and round the fans (owner, 2026-12-21) ----------------
STREAM = {"effect": "stream2", "colors": ["#FF0000", "#0040FF"], "speed": 0.3}     # two colours taking turns


def _bright(colors):
    return [max(c) for c in colors]


def test_stream_flows_from_the_first_light_to_the_last():
    """Down a bar (light 0 is its top on the Trofeo's case) and round a ring: the streaks move to higher lights."""
    for n, role in ((12, "fans"), (24, "strip"), (60, "strip")):
        spec = {**STREAM, "_role": role}
        a, b = _bright(L.render_effect(spec, n, 1.00)), _bright(L.render_effect(spec, n, 1.04))
        head = a.index(max(a))
        assert b[(head + 1) % n] > a[(head + 1) % n]                    # the light past the head brightens next
        assert b[(head - 3) % n] <= a[(head - 3) % n]                   # the tail behind it fades


def test_stream_joins_up_round_a_ring_and_keeps_one_pace_everywhere():
    ring = L.render_effect(STREAM, 12, 2.5)
    strip = L.render_effect({**STREAM, "_role": "strip"}, 24, 2.5)
    v = _bright(ring)
    assert sum(1 for i in range(12) if v[i] > 100 and v[i] >= v[i - 1] and v[i] > v[(i + 1) % 12]) == 2   # two streaks
    assert strip[:12] == strip[12:] == ring                             # the same flow, light for light, on the one clock
    assert {c for c in ring if max(c) > 200} <= {c for c in L.render_effect(STREAM, 12, 2.5)}
    assert len({tuple(L.render_effect(STREAM, 12, t)) for t in (0.0, 0.3, 0.6)}) == 3     # it moves


def test_stream_takes_the_looks_colours_and_runs_on_a_memory_stick():
    ring = L.render_effect(STREAM, 12, 0.0)
    assert any(c[0] > 200 and c[2] < 80 for c in ring) and any(c[2] > 200 for c in ring)  # red streaks and blue ones
    for t in (0.0, 0.1, 0.2, 0.3):                                     # a board's single light glows
        cs = L.render_effect(STREAM, 1, t)
        assert 200 <= cs[0][0] <= 255 and cs[0][1:] == (0, 0)
    # A memory stick (5 lights) is too short for streaks: one slow wave of the first colour, fading, never blinking.
    period = 2 * 12 / ((0.2 + 1.3 * 0.3) * 12)                         # two turns of a 12-light ring, in seconds
    ALT = {**STREAM, "stick": "alternate"}
    stick = [L.render_effect(ALT, 5, k / 20) for k in range(int(period * 20) + 1)]      # 20 frames a second
    for a, b in zip(stick, stick[1:]):
        assert all(abs(x[i] - y[i]) <= 40 for x, y in zip(a, b) for i in range(3))   # smooth: no light jumps or flips
    lit = [max(range(5), key=lambda i: max(f[i])) for f in stick]
    assert len(set(lit)) == 5 and min(max(f[0]) for f in stick) < 15
    twice = [L.render_effect(ALT, 5, k / 20) for k in range(int(2 * period * 20) + 1)]
    assert any(c[0] > 200 for f in twice for c in f) and any(c[2] > 200 for f in twice for c in f)   # passes alternate
    assert all(min(c[0], c[2]) < 30 for f in twice for c in f)        # never red and blue on one light at once
    assert L.render_effect(ALT, 5, 0.0) == L.render_effect(ALT, 5, 2 * period)             # red, blue, then again
    # The owner's pick, the default: the lit part red, the rest blue, at full brightness (no muddy middle), and
    # mostly the true colours with a short fade between them (at an even mix he saw "pink and bright blue").
    deep = {**STREAM, "colors": ["#FF000F", "#0004FF"]}
    frames = [L.render_effect(deep, 5, k / 20) for k in range(int(period * 20) + 1)]
    lights = [c for f in frames for c in f]
    assert sum(1 for c in lights if max(c) >= 250) / len(lights) >= 0.7    # mostly full red or full blue
    # Where they change over a light dims gently to a low glow and changes colour there, never a blink to dark: a
    # quick dip read as "abit rough" (2026-12-21).
    assert 40 <= min(max(c) for c in lights) < 80
    smooth = [L.render_effect(deep, 5, k / 25) for k in range(200)]       # 25 frames a second
    assert max(abs(x[i] - y[i]) for a, b in zip(smooth, smooth[1:]) for x, y in zip(a, b) for i in range(3)) <= 70
    # Never a mix (2026-12-21, red and blue mixes read "pink and light blue" on the LEDs): every light anywhere is
    # one of the look's colours at some brightness, on a stick, a strip, a fan ring or the case hub.
    def one_colour(c, cols=((255, 0, 15), (0, 4, 255))):
        return max(c) == 0 or any(all(abs(c[i] - r[i] * max(c) / max(r)) <= 1.5 for i in range(3)) for r in cols)
    assert all(one_colour(c) for c in lights)
    for n in (12, 24, 120):
        assert all(one_colour(c) for k in range(60) for c in L.render_effect(deep, n, k / 25))



def test_fans_on_a_hub_that_copies_one_signal_are_that_many_rings_of_the_same_lights(home):
    case = looks.add_part({"kind": "fan", "device": BOARD, "zone": "D_LED1", "start": 0, "leds": 120, "fans": 7,
                           "ring": 12, "name": "Case fans and bars"})
    assert (case["fans"], case["ring"]) == (7, 12)
    assert looks.add_part({"kind": "strip", "device": BOARD, "zone": "D_LED2", "leds": 24, "ring": 12})["ring"] == 0
    run_ = L.own_run(case)
    assert run_["lanes"] == 10                                          # 120 lights, a ring every 12
    lights = L.lane_colors(STREAM, 120, run_["lanes"], 1.7, None, False)
    assert all(lights[k * 12:(k + 1) * 12] == lights[:12] for k in range(10))   # every fan and bar shows the same
    assert L.own_run({**case, "ring": 0})["lanes"] == 7                 # not counted: the lights split by fans


def frame_t(runner, clock):
    """The moment of the last step the runner drew (run() steps at clock - start, start = 100.0)."""
    return round(runner._step_next - runner._step_interval() - 100.0, 6)


def test_a_stream_look_is_drawn_on_every_part_and_stepped_on_the_rest(clock):
    sim, runner = trofeo(STREAM, groups=[group("case", "D_LED1", 0, 120, 10), group("aio", "D_LED2", 24, 36, 3),
                                         group("strip", "D_LED2", 0, 24, kind="strip")])
    assert runner.stepped and "stream" in L.CHOICES and "stream" in __import__("rigtheme.theme").theme.EFFECTS
    run(runner, clock, 1.0)
    board = sim.light_frames[-1][BOARD]
    assert len(board) == 241 and len(set(board[:120])) > 3 and len(set(board[120:240])) > 3   # both headers flow
    step, frame = sim.steady_frames[-1], sim.light_frames[-1]
    assert frame["ENE DRAM"] == frame["ENE DRAM #2"] and len(set(frame["ENE DRAM"])) > 1       # the memory streams too
    assert frame["ENE DRAM"] == L.render_effect({**STREAM, "_role": "fans"}, 5, frame_t(runner, clock))
    assert board[240] == step[BOARD] and step[BOARD][0] > 150           # the board's single light glows with it


def test_the_stream_family_one_colour_two_colours_and_the_outside_steady(home):
    """The owner (2026-12-21): "convert these into new effects. single color stream. dual color stream, stream while
    outside is fixe". Stream takes the look's first colour only; Two-color stream takes turns with the second;
    Stream, outside steady streams both inside while the parts marked outside the case hold the second colour."""
    for name in ("stream", "stream2", "streamout"):
        assert name in L.CHOICES and name in L.PER_LIGHT and name in __import__("rigtheme.theme").theme.EFFECTS
    two = ["#FF0000", "#0004FF"]
    def hues(effect, colors):
        return {c[0] > c[2] for k in range(80) for c in L.render_effect({"effect": effect, "colors": colors, "speed": 0.3}, 24, k / 25) if max(c) > 60}
    assert hues("stream", two) == {True}                                   # one colour: red only
    assert hues("stream2", two) == {True, False} == hues("streamout", two)  # red and blue take turns
    # The second colour: the owner's, else the theme's own second, else none (one colour)
    assert L.with_choice({"colors": two}, "stream2", None, "#00FF00")["colors"] == ["#00FF00", "#0004FF"]
    assert L.with_choice({"colors": two}, "stream2", None, "#00FF00", "#6D03FF")["colors"] == ["#00FF00", "#6D03FF"]
    assert L.with_choice({"colors": ["#FF0000"]}, "stream2", None, None, "#6D03FF")["colors"] == ["#FF0000", "#6D03FF"]
    assert L.with_choice({"colors": ["#FF0000"]}, "stream2", None, "#00FF00")["colors"] == ["#00FF00"]
    # The outside of the case
    fans = looks.add_part({"kind": "fan", "device": BOARD, "zone": "D_LED1", "start": 0, "leds": 12, "fans": 7,
                           "ring": 12, "name": "Case fans"})
    bars = looks.add_part({"kind": "strip", "device": BOARD, "zone": "D_LED1", "start": 20, "leds": 100,
                           "outside": True, "name": "Case bars"})
    assert bars["outside"] and not fans["outside"]
    assert looks.set_outside(fans["id"], True) and looks.own_parts()[0]["outside"]
    assert looks.set_outside(fans["id"], False) and not looks.own_parts()[0]["outside"] and not looks.set_outside("nope", True)
    out = {"effect": "streamout", "colors": two}
    steady = {"effect": "draw:static", "colors": ["#0004FF"]}
    assert L.own_part_style({}, bars, out) == steady == L.own_part_style({}, L.own_run(bars), out)
    assert L.own_part_style({}, fans, out) is None                         # inside: it streams
    assert L.own_part_style({}, bars, {**out, "effect": "stream2"}) is None # any other look: as the rest
    assert L.own_part_style({}, bars, {**out, "colors": ["#FF0000"]})["colors"] == ["#FF0000"]   # one colour: that one
    mine = {"effect": "draw:rotate", "colors": ["#00FF00"]}
    assert L.own_part_style({L.PART + bars["id"]: mine}, bars, out) == mine # his style for the part wins
    spec = L.group_spec(out, steady, {**STREAM, "effect": "streamout", "_role": "strip"})
    assert set(L.lane_colors(spec, 100, 1, 1.234, None, False)) == {(0, 4, 255)}
    # A memory stick on one colour runs the one-colour wave (lit and dark), on two the change-over through a glow
    one = [L.render_effect({"effect": "stream", "colors": ["#6D03FF"], "speed": 0.3}, 5, k / 25) for k in range(120)]
    assert min(max(c) for f in one for c in f) < 15 and max(max(c) for f in one for c in f) > 240


def test_the_picture_shows_what_the_lights_show_on_the_three_stream_effects(home, clock):
    """The owner (2026-12-21) on Stream, outside steady: "rig theme is showing that case bars are running red and blue
    while in reality they are solid blue". The app's picture and the real lights take a part's style from one place
    (own_part_style), so a part outside the case must reach it marked outside on both paths."""
    from rigtheme.ui.server import light_rig, rig_frame
    two = ["#FF0000", "#0004FF"]
    looks.add_part({"kind": "fan", "device": BOARD, "zone": "D_LED1", "start": 0, "leds": 12, "fans": 7, "ring": 12, "name": "Case fans"})
    looks.add_part({"kind": "strip", "device": BOARD, "zone": "D_LED1", "start": 12, "leds": 8, "name": "Case fan frames"})
    bars = looks.add_part({"kind": "strip", "device": BOARD, "zone": "D_LED1", "start": 20, "leds": 100, "outside": True, "name": "Case bars"})
    own = looks.own_parts()
    rig = light_rig(L.parts_map(own), [], {}, own, loose_too=True)          # the app's picture of the Trofeo (UiApp.rig)
    for effect in ("stream", "stream2", "streamout"):
        look = {"effect": effect, "colors": two, "speed": 0.3}
        clock.update(mono=100.0, perf=0.0, wall=5000.0)                       # each effect from the same start
        sim, runner = trofeo(look, groups=own)
        run(runner, clock, 1.0)
        t = frame_t(runner, clock)
        real = sim.light_frames[-1][BOARD]
        shown = rig_frame(rig, look, {}, t)
        drawn = {w.get("own"): set(shown[k]) for k, w in enumerate(rig["shown"])}
        on_bars = {"#%02X%02X%02X" % c for c in real[20:120]}
        if effect == "streamout":
            assert on_bars == {"#0004FF"}                                    # the PC: the bars hold the second colour
        else:
            assert len(on_bars) > 3                                          # the PC: the bars stream with the rest
        assert drawn[bars["id"]] <= on_bars and (len(drawn[bars["id"]]) == 1) == (effect == "streamout")
        # Inside: the hub copies one ring to all seven case fans, so every fan in the picture is that whole ring
        ring = ["#%02X%02X%02X" % c for c in real[0:12]]
        fans = [shown[k] for k, w in enumerate(rig["shown"]) if w.get("kind") == "fan"]
        assert len(fans) == 7 and all(f == ring for f in fans) and len(set(ring)) > 1


# ---------------- only the parts that can be set on their own (owner, 2026-12-21) ----------------
# "we should disable parts that we cannot control seperately in the part list menu, only show parts you can control
# by themselves". The Trofeo as measured: the case hub copies one signal to every fan (lights 0-11) and the bars show
# lights 0-19 as well (the fans' and the frames'), so only the bars past 19 and the AIO's parts are set alone.
def _as_wired():
    import json
    from pathlib import Path
    return json.loads((Path(__file__).resolve().parent.parent / "deploy" / "builds" / "gigabyte-b550m-trofeo.state.json")
                      .read_text(encoding="utf-8"))


def test_a_part_is_set_alone_only_when_no_other_part_lights_its_lights():
    rows = looks.own_parts(_as_wired())
    names = {p["id"]: p["name"] for p in rows}
    assert {names[k]: v for k, v in looks.shared(rows).items()} == {"Case fans": ["Case bars"],
                                                                  "Case fan frames": ["Case bars"]}
    bars = next(p for p in rows if p["name"] == "Case bars")
    assert bars["also"] == [[0, 20]] and (bars["start"], bars["leds"]) == (20, 100)
    # the rule is the lights, not the Trofeo: without the splitter every part is alone again
    assert looks.shared([{k: v for k, v in p.items() if k != "also"} for p in rows]) == {}
    # two parts kept on the same lights (copies of one signal) change together: neither is set alone
    a, b = group("a", "D_LED1", 0, 12, name="Front fan"), group("b", "D_LED1", 6, 12, name="Rear fan")
    c = group("c", "D_LED2", 0, 12, name="Top fan")                       # another header: never in the way
    assert looks.shared(looks.own_parts({"own_parts": [a, b, c]})) == {"a": ["Rear fan"], "b": ["Front fan"]}
    # one part of seven fans on a copying hub is one part: set as one
    assert looks.shared(looks.own_parts({"own_parts": [group("f", "D_LED1", 0, 12, 7, name="Case fans")]})) == {}


def test_shared_lights_are_checked_and_kept_with_the_part(home):
    looks.add_part({k: v for k, v in group("x", "D_LED1", 20, 100, kind="strip", name="Bars").items() if k != "id"})
    pid = looks.own_parts()[0]["id"]
    assert looks.set_also(pid, [[0, 20]]) and looks.own_parts()[0]["also"] == [[0, 20]]
    with pytest.raises(ValueError):
        looks.set_also(pid, [[-1, 5]])
    with pytest.raises(ValueError):
        looks.set_also(pid, [["a"]])
    assert looks.set_also(pid, []) and "also" not in looks.own_parts()[0]
    assert not looks.set_also("nope", [[0, 1]])


def test_a_shared_part_is_not_offered_and_keeps_no_style_of_its_own(owner, home):
    paths.write_json(home / "build.json", {"lighting": BUILD})
    paths.write_json(home / "status.json", {"headers": HEADERS})
    wired = _as_wired()
    ids = {p["name"]: p["id"] for p in wired["own_parts"]}
    styles = {"part:" + ids[n]: {"effect": "draw:static", "colors": ["#00FF00"]} for n in ("Case fans", "Case bars")}
    paths.write_json(home / "state.json", {**paths.get_state(), "own_parts": wired["own_parts"],
                                           "active_theme": "t", "part_styles": {"t": styles}})
    st = owner.call("/api/state")[1]
    assert [d["label"] for d in st["devices"] if d.get("group")] == ["Case bars", "AIO strip", "AIO fans"]
    # a style kept from before can't linger on the fans' lights: only the bars keep theirs
    assert set(looks.device_styles(theme_id="t")) == {"part:" + ids["Case bars"]}
    # the picture: the fans and frames say why, and the bars show the fans' and frames' lights on their top
    first, frame = _lights(owner, "e=static&c=%23FF0000")
    rig = first["rig"]
    fan = next(r for r in rig if r["label"].startswith("Case fans"))
    assert "Shares its lights with Case bars, so it can't be changed on its own" in fan["note"]
    bar = next(i for i, r in enumerate(rig) if r["label"] == "Case bars")
    assert "Shares its lights" not in rig[bar]["note"] and len(frame["c"][bar]) > 0


def test_the_wizard_says_a_part_on_lights_already_taken_follows_the_rest(owner, home):
    paths.write_json(home / "build.json", {"lighting": BUILD})
    paths.write_json(home / "status.json", {"headers": HEADERS})
    code, out = owner.call("/api/lit/add", {"kind": "fan", "device": BOARD, "zone": "D_LED1", "start": 0, "leds": 12, "name": "Front fan"})
    assert code == 200 and out["shares"] == []
    code, out = owner.call("/api/lit/add", {"kind": "fan", "device": BOARD, "zone": "D_LED1", "start": 0, "leds": 12, "name": "Rear fan"})
    assert code == 200 and out["shares"] == ["Front fan"]
    st = owner.call("/api/state")[1]
    assert not [d for d in st["devices"] if d.get("group")]                    # neither is offered now
    from rigtheme.ui.server import STATIC
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    assert "const { shares = [] } = await api(\"lit/add\"" in js and "so they change together" in js


# ---------------- his replaced color picks (owner, 2026-12-21) ----------------
def test_a_style_saved_with_an_old_pick_shows_his_new_one(home):
    """"update purple to this #DD00FF" (was #FF09FC), "this is gold #FF4500" (was #F55F00), "this is orange #FF8200"
    (was #FF7A1A): a look saved on a PC before, its color or second color, and a part's colors, read as the new."""
    paths.write_json(home / "state.json", {**paths.get_state(), "active_theme": "t",
                     "light_styles": {"astro-skull": {"color": "#FF09FC"}, "t": {"color": "#f55f00", "color2": "#FF7A1A"},
                                      "u": {"color": "#00FF00"}},
                     "part_styles": {"t": {"gpu": {"effect": "draw:static", "colors": ["#FF09FC", "#123456"]}}}})
    got = looks.styles()
    assert got["astro-skull"]["color"] == "#DD00FF" and got["u"]["color"] == "#00FF00"
    assert (got["t"]["color"], got["t"]["color2"]) == ("#FF4500", "#FF8200")
    assert looks.device_styles(theme_id="t")["gpu"]["colors"] == ["#DD00FF", "#123456"]
    assert next(x for x in looks.DEFAULT_LOOKS if x["id"] == "purple")["color"] == "#DD00FF"
    import json
    from pathlib import Path
    for t in ("amethyst-glow", "astro-skull", "synthwave-purple"):
        lit = json.loads((Path(__file__).resolve().parent.parent / "themes" / t / "theme.json").read_text(encoding="utf-8"))["lighting"]
        assert lit["colors"] == ["#DD00FF"]


def test_a_header_the_builder_mapped_is_not_news_after_an_update(owner, home):
    """The Trofeo, 2026-12-21: its first look was while the board ran its own effects, so it kept no headers; once the
    headers were reported, both showed "Set up D_LED1" / "Set up D_LED2" though the builder had mapped them. A header
    never seen before is news only when nothing on it is in use."""
    paths.write_json(home / "build.json", {"lighting": BUILD})
    heads = [{**HEADERS[0], "mapped": 120}, {**HEADERS[1], "mapped": 60}]
    spare = {"device": "Hub", "zone": "Port 1", "leds": 20, "max": 60, "mapped": 0}
    paths.write_json(home / "status.json", {"headers": heads + [spare]})
    paths.write_json(home / "state.json", {**paths.get_state(), "seen_lit": {"devices": [], "headers": {}}})
    news = owner.call("/api/state")[1]["lit"]["news"]
    assert [(n["what"], n["zone"]) for n in news] == [("header", "Port 1")]            # only the one nothing uses


def test_the_picture_names_only_the_parts_the_list_offers(owner, home):
    paths.write_json(home / "build.json", {"lighting": BUILD})
    paths.write_json(home / "status.json", {"headers": HEADERS})
    wired = _as_wired()
    paths.write_json(home / "state.json", {**paths.get_state(), "own_parts": wired["own_parts"]})
    rig = _lights(owner, "e=static&c=%23FF0000")[0]["rig"]
    quiet = {r["name"].rsplit(" ", 1)[0] if r["name"][-1].isdigit() else r["name"] for r in rig if r.get("quiet")}
    assert quiet == {"Case fans", "Case fan frames"}                     # drawn, with no words under them
    assert not any(r.get("quiet") for r in rig if r["name"].startswith(("Case bars", "AIO")))
    from rigtheme.ui.server import STATIC
    js = (STATIC / "common.js").read_text(encoding="utf-8")
    assert 'rig[i].quiet ? ""' in js and "!p.quiet && ++fan" in js and "if (!named || rig[i].quiet) return;" in js


# ---------------- identify on a board that runs its own effects (a B550M DS3H test PC, 2026-12-22) ----------------
BREATHE = {"effect": "breathing", "colors": ["#FF3C00"]}


@pytest.mark.parametrize("own_effects", [False, True], ids=["stepped", "board effects"])
def test_identify_shows_on_a_gigabyte_board_and_the_look_comes_back_after(clock, own_effects):
    """A board that takes a colour per light shows identify light by light, whatever its build does with looks; when
    identify ends the look is sent again. Before, such a board showed nothing of identify and, after it, nothing."""
    logs = []
    sim, runner = trofeo(BREATHE, logs=logs)
    runner.set_theme(BREATHE, {**BUILD, "step_cycle": not own_effects})
    run(runner, clock, 0.3)
    boards, steps = len(sim.board), len(getattr(sim, "steady", []))
    runner.identify = True
    assert runner.benching and not runner.board_effects and not runner.stepped
    run(runner, clock, 0.3)
    dim = lambda rgb: tuple(round(c * 0.3) for c in rgb)
    assert sim.sent[0][-1] == dim((255, 0, 0)) and sim.sent[1][-1] == dim((0, 255, 0))     # D_LED1 red, D_LED2 green
    runner.identify = False
    run(runner, clock, 0.3)
    assert "lighting: identify is off; back to the look" in logs
    if own_effects:
        assert len(sim.board) == boards + 1 and sim.board[-1][0] == "Breathing"           # the board's effect again
    else:
        assert len(sim.steady) > steps and runner.stepped                                 # the one clock again


def test_identify_leaves_a_board_without_a_colour_per_light_on_its_look(clock):
    sim, runner = trofeo(BREATHE, board_direct=False)
    runner.set_theme(BREATHE, {**BUILD, "step_cycle": False})
    run(runner, clock, 0.2)
    writes = sim.writes
    runner.identify = True
    run(runner, clock, 0.2)
    assert not runner.benching and runner.board_effects and sim.writes == writes


def test_listing_the_lights_never_switches_a_board_to_direct(home, monkeypatch, capsys):
    """`rigtheme lights` (with --identify on/off too) only lists: the agent does the rest. Its connection used to put
    every device on Direct, and a Gigabyte board running its own effect went dark until the next look."""
    from rigtheme import cli
    seen = []

    class Server(SimLighting):
        def connect(self):
            seen.append(self.direct)
    monkeypatch.setattr(L, "OpenRGBLighting", lambda host, port: Server())               # imported where it is used
    for args in (["lights"], ["lights", "--identify", "on"], ["lights", "--identify", "off"]):
        assert cli.main(args) == 0
    assert seen == [False, False, False]
    assert paths.get_state()["identify"] is False

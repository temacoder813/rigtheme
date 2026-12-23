"""One clock for every light (2026-12-21, the Trofeo PC: Gigabyte B550M on RGB Fusion 2 USB, two G.Skill Trident Z
RGB sticks on the SMBus). The owner: "the ram still lags behind the rest of the colors. what can we do to put them on
the same schedule". RigTheme's clock now gives the board and both sticks the same colour at the same step, for
breathing and the colour cycle alike."""
from __future__ import annotations

import pytest

from rigtheme import lighting as L
from rigtheme.lighting import LightingRunner, SimLighting, render_effect, step_spec, write_timing

DRAM = {"direct": True, "modes": [{"name": "Static", "color": True, "colors": 5, "speed": False},
                                  {"name": "Breathing", "color": True, "colors": 5, "speed": True},
                                  {"name": "Spectrum Cycle", "color": False, "colors": 0, "speed": True}]}
BUILD = {"board_effects": True, "draw_cycle_up_to": 40, "draw_fps": 10,
         "board_map": {"hue_cycle": "Color Cycle", "breathing": "Breathing", "rotate": "Breathing",
                       "sparkle": "Flashing", "pulse": "Double Flash", "static": "Static", "off": "Static"}}
BREATHING = {"effect": "breathing", "colors": ["#0020FF"], "speed": 0.4}
CYCLE = {"effect": "static", "colors": ["#FFFFFF"], "speed": 0.4, "hue_cycle": 12}       # the "kaleidoscope" look
KEYS = ("B550M GAMING X WIFI6", "ENE DRAM", "ENE DRAM #2")


def trofeo(board_direct: bool = False, profile: dict | None = None, look: dict | None = None):
    """The Trofeo's lights as OpenRGB lists them: the board's two headers (given 120 lights) and three single
    lights on USB, then two five-light sticks on the SMBus."""
    zones = [{"device": KEYS[0], "zone": "D_LED1", "leds": 120, "slow": False},
             {"device": KEYS[0], "zone": "D_LED2", "leds": 120, "slow": False},
             {"device": KEYS[0], "zone": "LED_C1", "leds": 1, "slow": False, "single": True},
             {"device": KEYS[1], "zone": "DRAM", "leds": 5, "type": "DRAM"},
             {"device": KEYS[2], "zone": "DRAM", "leds": 5, "type": "DRAM"}]
    sim = SimLighting(zones, own={KEYS[0]: {"direct": board_direct, "modes": []}, KEYS[1]: DRAM, KEYS[2]: DRAM})
    sim.modes = [{"name": n, "color": c, "speed": s} for n, c, s in
                 (("Static", True, False), ("Breathing", True, True), ("Flashing", True, True),
                  ("Color Cycle", False, True), ("Double Flash", True, True), ("Random", False, False))]
    runner = LightingRunner(sim, fps=30, log=lambda *_: None)
    runner.set_theme(look or BREATHING, profile or BUILD)
    runner._read_devices()
    return sim, runner


@pytest.fixture
def clock(monkeypatch):
    """A clock the test moves: the runner's schedule (monotonic) and its timing of each write (perf_counter)."""
    now = {"mono": 100.0, "perf": 0.0}
    monkeypatch.setattr(L.time, "monotonic", lambda: now["mono"])
    monkeypatch.setattr(L.time, "perf_counter", lambda: now["perf"])
    return now


def run(runner, clock, seconds: float, tick: float = 0.01):
    """The runner's loop for `seconds`: a call every `tick`, the effect time read from the same clock."""
    start = clock["mono"]
    while clock["mono"] - start < seconds - 1e-9:
        runner.step(clock["mono"] - start)
        clock["mono"] += tick


@pytest.mark.parametrize("look", [BREATHING, CYCLE], ids=["breathing", "colour cycle"])
@pytest.mark.parametrize("board_direct", [False, True], ids=["board without Direct", "board with Direct"])
def test_board_and_both_sticks_get_the_same_colour_at_every_step(clock, look, board_direct):
    sim, runner = trofeo(board_direct, look=look)
    assert runner.stepped and not runner.drawn and not runner.board_effects
    run(runner, clock, 6.0)
    assert sim.board == [] and not sim.sent                       # no board effect, nothing drawn light by light
    frames = sim.steady_frames
    assert len(frames) > 60                                       # smooth: well over 10 colours a second
    for frame in frames:
        assert set(frame) == set(KEYS)
        assert frame[KEYS[0]] == frame[KEYS[1]] == frame[KEYS[2]]  # one colour for all, in the same step
        assert list(frame)[:2] == [KEYS[1], KEYS[2]]              # the SMBus sticks are sent first
    assert len({f[KEYS[0]] for f in frames}) > 30                 # and it moves
    assert sim.syncs == len(frames)                               # every step waits for the server's answer


def test_each_step_is_the_effect_at_that_moment_so_nothing_drifts(clock):
    """However late a step comes, its colour is the effect's colour for that moment, not the step before's plus a bit."""
    sim, runner = trofeo(look=BREATHING)
    spec = step_spec(BREATHING, BUILD["board_map"])
    for gap, t in ((0.0, 0.0), (0.7, 2.9), (0.3, 3.05), (2.0, 40.0), (0.06, 4000.4)):
        clock["mono"] += gap                                       # late steps, uneven gaps
        runner.step(t)
        want = render_effect(spec, 1, t)[0]
        assert runner._step_last[0] == want
        assert set(sim.steady_frames[-1].values()) == {want}


def test_breathing_is_smooth_and_an_unchanged_colour_is_not_sent_again(clock):
    sim, runner = trofeo(look=BREATHING)
    run(runner, clock, 9.0)
    levels = [max(f[KEYS[0]]) for f in sim.steady_frames]
    assert max(abs(a - b) for a, b in zip(levels, levels[1:])) <= 14      # no visible jumps at 20 steps a second
    assert all(a != b for a, b in zip(sim.steady_frames, sim.steady_frames[1:]))
    steps = len(sim.steady_frames)
    sim2, runner2 = trofeo(look={"effect": "static", "colors": ["#FF0000"]})
    run(runner2, clock, 3.0)
    assert 50 < steps < 9 * L.STEP_FPS_MAX                          # the breath's resting time at full is not re-sent
    assert len(sim2.steady_frames) == 1                             # a steady look is written once


def test_the_step_rate_follows_how_long_a_step_takes(clock):
    """Writes that take 80 ms (the sticks on a busy SMBus) slow the clock to about 1/(1.3 x 80 ms); the colour
    still comes from the clock. Fast writes run it at STEP_FPS_MAX."""
    sim, runner = trofeo(look=CYCLE)
    real = sim.steady_color
    def slow_write(*a, **k):
        clock["perf"] += 0.08
        real(*a, **k)
    sim.steady_color = slow_write
    run(runner, clock, 4.0)
    assert runner._step_interval() == pytest.approx(1.3 * 0.08)
    assert runner.rate == pytest.approx(1 / (1.3 * 0.08))
    assert 30 <= len(sim.steady_frames) <= 42                      # about 9.6 a second over 4 s
    sim, runner = trofeo(look=CYCLE)
    run(runner, clock, 1.0)
    assert runner._step_interval() == pytest.approx(1 / L.STEP_FPS_MAX) and 17 <= len(sim.steady_frames) <= 20
    sim, runner = trofeo(look=CYCLE, profile={**BUILD, "step_fps": 8})                 # a build pins it
    assert runner.rate == pytest.approx(8)


def test_slow_devices_can_be_given_the_colour_of_a_moment_ahead(clock):
    sim, runner = trofeo(look=CYCLE, profile={**BUILD, "slow_lead_ms": 40})
    runner.step(3.0)
    frame = sim.steady_frames[-1]
    spec = step_spec(CYCLE)
    assert frame[KEYS[0]] == render_effect(spec, 1, 3.0)[0]
    assert frame[KEYS[1]] == frame[KEYS[2]] == render_effect(spec, 1, 3.04)[0] != frame[KEYS[0]]


def test_every_look_is_on_the_clock_but_off_and_board_effects_it_cannot_copy(clock):
    for look in (BREATHING, CYCLE, {"effect": "pulse", "colors": ["#FF0000"]},
                 {"effect": "rotate", "colors": ["#00FF00"], "speed": 0.4},             # the board's Breathing, drawn
                 {"effect": "board:Breathing", "colors": ["#00FF00"], "speed": 0.0},
                 {"effect": "board:Double Flash", "colors": ["#00FF00"]},
                 {"effect": "board:Static", "colors": ["#00FF00"]},
                 {"effect": "snowfall", "colors": ["#FFFFFF", "#88CCFF"], "loop_seconds": 20},
                 {"effect": "rainbow", "speed": 0.4}):
        sim, runner = trofeo(look=look)
        assert runner.stepped and not runner.board_effects, look
        runner.step(1.0)
        assert sim.board == [] and len(sim.steady_frames) == 1
    for look in ({"effect": "off"}, {"effect": "board:Random"}):
        sim, runner = trofeo(look=look)
        assert not runner.stepped and runner.board_effects
        runner.step(1.0)
        assert sim.board and not getattr(sim, "steady_frames", [])
    spec = step_spec({"effect": "rotate", "colors": ["#00FF00"], "speed": 0.4}, BUILD["board_map"])
    assert spec["effect"] == "breathing" and spec["min"] == 0.0       # what the board was sent before, now on the clock
    spec = step_spec({"effect": "board:Breathing", "colors": ["#00FF00"], "hue_cycle": 12})
    assert spec["effect"] == "breathing" and spec["hue_cycle"] == 12   # breathing in the colour cycle: both


def test_a_stick_on_a_style_of_its_own_is_left_out_and_painted_again_when_handed_back(clock):
    sim, runner = trofeo(look={"effect": "static", "colors": ["#FF0000"]})
    runner.device_styles = {KEYS[2]: {"effect": "own:Breathing"}}
    runner.step(0.0)
    assert sim.device_log[-1][:2] == (KEYS[2], "Breathing")
    assert set(sim.steady_frames[-1]) == {KEYS[0], KEYS[1]}
    runner.device_styles = {}
    clock["mono"] += 1.0
    runner.step(1.0)                                              # the same colour, but the stick is back with the rest
    assert sim.steady_frames[-1] == {KEYS[1]: (255, 0, 0), KEYS[2]: (255, 0, 0), KEYS[0]: (255, 0, 0)}


def test_the_opt_out_keeps_the_boards_own_effects(clock):
    for look, name in ((BREATHING, "Breathing"), (CYCLE, "Color Cycle")):
        sim, runner = trofeo(look=look, profile={**BUILD, "step_cycle": False})
        assert not runner.stepped and runner.board_effects
        runner.step(0.0)
        assert sim.board[-1][0] == name and not getattr(sim, "steady_frames", [])


def test_the_colour_cycle_on_a_board_with_direct_is_one_colour_not_a_slice_per_part(clock):
    """Drawn light by light, the cycle laid a fifth of the colour wheel along every part: the five-light sticks
    showed colours the board's single lights did not. Stepped, every light shows the same colour."""
    sim, runner = trofeo(board_direct=True, look=CYCLE)
    assert runner.stepped and not runner.drawn
    sim, runner = trofeo(board_direct=True, look={"effect": "rainbow", "speed": 0.4})
    assert runner.drawn                                            # a rainbow along the lights is still drawn


def test_write_timing_reports_every_device_and_the_step():
    sim, _ = trofeo()
    lines = []
    out = write_timing(sim, writes=5, pause=0.0, log=lines.append)
    assert [d["key"] for d in out["devices"]] == [KEYS[1], KEYS[2], KEYS[0]]          # slow first
    assert out["devices"][0]["slow"] and not out["devices"][2]["slow"]
    for row in out["devices"] + [out["step"]]:
        assert 0 <= row["min_ms"] <= row["median_ms"] <= row["max_ms"]
    assert out["step_fps"] == L.STEP_FPS_MAX and out["slow_lead_ms"] >= 0
    assert len(lines) == 4 and "median" in lines[-1]

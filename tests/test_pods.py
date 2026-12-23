"""The Trofeo panels (layouts._pods, render._paint, render.frost): missing sensors, hot readings, long forecasts,
and the owner's panel strength over glass. Round 2 of the readout redesign, 2026-12-21."""
from __future__ import annotations

import time

import numpy as np
import pytest
from PIL import Image, ImageDraw

from rigtheme import layouts, render
from rigtheme.sensors import Sensors, demo_values
from rigtheme.theme import Theme

W, H = 1280, 480
NOW = time.mktime((2026, 9, 30, 12, 58, 0, 0, 0, -1))


def trofeo(strength=None, key=None):
    data = {"schema": 1, "id": "t-pods", "name": "T", "version": 1, "lighting": {"effect": "off"},
            "screen": {"background": {"type": "generated", "generator": "solid"}, "overlay": {"layout": "gpu"}},
            "readouts": ["time", "weather", "gpu", "cpu"]}
    if strength is not None:
        data["panel_opacity"] = strength
    if key:
        data["key_color"] = key
    return Theme(data)


@pytest.fixture
def drawn(monkeypatch):
    """Every line of writing the overlay draws: (text, x, y, fill, font size)."""
    seen = []
    real = render._text_draw

    def spy(d, xy, text, font, fill, anchor, tab=False):
        seen.append((text, round(xy[0]), round(xy[1]), tuple(fill), getattr(font, "size", None)))
        return real(d, xy, text, font, fill, anchor, tab)

    monkeypatch.setattr(render, "_text_draw", spy)
    return seen


def texts(seen):
    return [s[0] for s in seen]


# ---------------- B1: a sensor that is silent, and one that is gone ----------------
def test_a_silent_sensor_shows_a_dash_in_the_label_tint_and_no_bar(drawn):
    t = trofeo()
    ws = t.widgets(W, H)
    label = layouts.pod_tones(None)["label"]
    v = {**demo_values(0), "cpu_temp": None, "cpu_power": None, "cpu_power_load": None, "gpu_load": None}
    img = render.render_overlay(t, W, H, v, now=NOW)
    dashes = [s for s in drawn if s[0] == "—"]
    assert len(dashes) == 3 and all(s[3] == render.rgba(label) for s in dashes)      # TEMP, the CPU's POWER and the GPU load
    assert "TEMP" in texts(drawn) and texts(drawn).count("POWER") == 2                         # each keeps its place for now
    # no bar, not even its groove: an empty groove would read as 0
    a = np.asarray(img.getchannel("A"))
    for src in ("cpu_temp", "cpu_power_load"):
        bar = next(w for w in ws if w["type"] == "bar" and w["source"] == src)
        x, y = round(bar["x"] * W), round(bar["y"] * H)
        assert a[y, x] == round(255 * layouts.OPACITY_DEFAULT / 100)                 # the bare panel
    full = np.asarray(render.render_overlay(t, W, H, demo_values(0), now=NOW).getchannel("A"))
    bar = next(w for w in ws if w["type"] == "bar" and w["source"] == "cpu_temp")
    assert full[round(bar["y"] * H), round(bar["x"] * W)] > a[round(bar["y"] * H), round(bar["x"] * W)]


def test_a_sensor_gone_for_good_takes_its_row_and_the_rest_close_up(drawn):
    t = trofeo()
    v = {**demo_values(0), "cpu_temp": None, "_gone": ("cpu_temp",)}
    render.render_overlay(t, W, H, v, now=NOW)
    assert texts(drawn).count("TEMP") == 1 and "—" not in texts(drawn)              # only the GPU's TEMP is left
    ws = t.widgets(W, H)
    ram = next(w for w in ws if w.get("text") == "RAM")
    pitch = ram["row"]["pitch"]
    got = next(s for s in drawn if s[0] == "RAM")
    assert got[2] == round((ram["y"] - pitch / 2) * H)                              # half a row up: the two sit centred
    assert render._restack(ws, {"cpu_temp"})[("cpu", 2)] == pytest.approx(-pitch / 2)


def test_a_pc_whose_graphics_card_cannot_be_read_loses_the_gpu_panel(drawn):
    t = trofeo()
    gpu = ["gpu_temp", "gpu_load", "gpu_mem_load", "gpu_power", "gpu_name", "gpu_mem_used_gb", "gpu_mem_total_gb",
           "gpu_power_load"]
    v = {**demo_values(0), **{k: None for k in gpu}}
    render.render_overlay(t, W, H, {**v, "_gone": ()}, now=NOW)                    # the first seconds: dashes
    assert "VRAM" in texts(drawn) and "Graphics card" in texts(drawn)
    drawn.clear()
    img = render.render_overlay(t, W, H, {**v, "_gone": tuple(gpu)}, now=NOW)       # then the panel goes
    assert not {"VRAM", "GPU", "Graphics card"} & set(texts(drawn)) and "CPU" in texts(drawn)
    assert texts(drawn).count("POWER") == 1                                         # the CPU's own, since 2026-12-21
    a = np.asarray(img.getchannel("A"))
    assert a[400, 1100] == 0 and a[400, 200] > 0                                    # the GPU corner is the picture's


def test_the_network_reads_from_the_first_read_and_lost_sensors_are_named(monkeypatch):
    # No LibreHardwareMonitor and no RigTheme-Temp helper: no CPU temperature, ever. The helper is switched off here,
    # since a test PC with PawnIO runs a real one (Gaming, 2026-12-22).
    from rigtheme import cputemp
    monkeypatch.setattr(cputemp, "read_all", lambda *a, **k: None)
    s = Sensors()
    time.sleep(0.3)
    v = s.read()
    assert v["net_mb"] is not None and v["cpu_load"] is not None                    # no blank NETWORK at start
    assert "cpu_temp" not in v["_gone"]                                             # not yet: a slow answer is not a loss
    s._born -= 10
    s._seen.pop("cpu_temp", None)
    v = s.read()
    assert "cpu_temp" in v["_gone"] and "cpu_load" not in v["_gone"] and "net_mb" not in v["_gone"]


# ---------------- M1 / N2: hot is amber and says HOT; at the limit only the chip changes, to MAX ----------------
def test_a_hot_reading_turns_amber_says_hot_and_only_the_chip_says_max_at_the_limit(drawn):
    t = trofeo()
    render.render_overlay(t, W, H, {**demo_values(0), "cpu_temp": 70}, now=NOW)
    assert "HOT" not in texts(drawn) and "MAX" not in texts(drawn)
    drawn.clear()
    render.render_overlay(t, W, H, {**demo_values(0), "cpu_temp": 92}, now=NOW)
    assert texts(drawn).count("HOT") == 1 and "MAX" not in texts(drawn)
    assert next(s for s in drawn if s[0] == "92")[3] == render.rgba(layouts.HOT)    # the number, amber
    ws = t.widgets(W, H)
    bar = next(w for w in ws if w["type"] == "bar" and w["source"] == "cpu_temp")
    value = next(w for w in ws if w.get("text") == "{cpu_temp:.0f}°C")
    for v in (92, 96, 105):                     # the bar and the number stay amber at the limit: never near AMD red
        assert render._color(bar, {"cpu_temp": v}) == render.rgba(layouts.HOT)
        assert render._color(value, {"cpu_temp": v}) == render.rgba(layouts.HOT)
    drawn.clear()
    render.render_overlay(t, W, H, {**demo_values(0), "cpu_temp": 97}, now=NOW)
    assert texts(drawn).count("MAX") == 1 and "HOT" not in texts(drawn)
    chip = next(w for w in ws if w.get("text") == "MAX")
    assert chip["chip"] == layouts.LIMIT and chip["color"] == "#0A0C10"             # dark writing on the red chip
    assert all(w.get("color") != layouts.LIMIT for w in ws if w["type"] == "bar")


@pytest.mark.parametrize("name,v,chip", [
    ("Ryzen 7 9700X", 95, "HOT"),               # a Ryzen holds 95 °C under all-core load by design: not a limit
    ("Ryzen 7 9700X", 96, "MAX"),
    ("Ryzen 7 9800X3D", 95, "HOT"),             # a 9000 X3D runs to 95 like the others
    ("Ryzen 7 7800X3D", 86, "HOT"),             # a 7000 X3D stops at 89
    ("Ryzen 7 7800X3D", 89, "MAX"),
    ("Core i9-14900K", 92, None),               # Intel is hot from 95 and at its limit at 100
    ("Core i9-14900K", 97, "HOT"),
    ("Core i9-14900K", 100, "MAX"),
    (None, 95, "HOT"),                          # no name: read like a Ryzen
])
def test_the_cpu_levels_go_by_its_maker(drawn, name, v, chip):
    t = trofeo()
    render.render_overlay(t, W, H, {**demo_values(0), "cpu_name": name, "cpu_temp": v}, now=NOW)
    got = [s for s in texts(drawn) if s in ("HOT", "MAX")]
    assert got == ([chip] if chip else []), (name, v, got)
    assert layouts.cpu_family("Threadripper PRO 7995WX") == "amd" and layouts.cpu_family("Xeon w9-3595X") == "intel"
    assert layouts.cpu_family("Core Ultra 9 285K") == "intel" and layouts.cpu_family("") == ""


# ---------------- M3: a long forecast goes onto two lines, never below 24 px ----------------
def test_the_strip_shows_no_forecast_words(drawn):
    """His reference widget has none: the sky is the icon. The forecast phrase still comes (the app uses it)."""
    render.render_overlay(trofeo(), W, H, {**demo_values(0), "weather_text": "Chance Light Rain And Patchy Fog"},
                          now=NOW)
    assert not any(w in s[0] for s in drawn for w in ("Chance", "Rain", "Fog", "Light Snow"))


# ---------------- the owner's panel strength, over glass ----------------
def test_panel_strength_steps_from_solid_to_clear_glass():
    assert layouts.opacity(None) is None and layouts.opacity("70") is None and layouts.opacity(True) is None
    assert layouts.opacity(30) == 30 and layouts.opacity(33) == 35 and layouts.opacity(100) == 100
    assert layouts.opacity(-5) == 0 and layouts.opacity(140) == 100
    # the owner: "it should go back from 0-100. if the user wants no background he can get no background"
    assert layouts.OPACITY == tuple(range(100, -1, -5)) and layouts.OPACITY_DEFAULT == 75   # "fill set to 75%"
    for step in layouts.OPACITY:
        panels = [w for w in trofeo(step).widgets(W, H) if w["type"] == "panel"]
        assert len(panels) == 4                          # the strip, the clock's own (without weather), two dials
        assert all(w["fill"].endswith("%02X" % round(255 * step / 100)) for w in panels)
        assert all(("glass" in w) == (0 < step < 100) and ("keyline" in w) == (step < 100) for w in panels)
        assert all(("edge" in w) == (step > 0) for w in panels)          # no background: no box, no edge
    std = [w for w in trofeo().widgets(W, H) if w["type"] == "panel"]
    assert all(w["fill"].endswith("%02X" % round(255 * layouts.OPACITY_DEFAULT / 100)) for w in std)
    assert layouts.OPACITY_DEFAULT < 91                                              # more see-through than round 1


def test_glass_keeps_a_white_picture_dark_enough_for_amd_red_and_leaves_a_dark_one_be():
    # At 75 % fill only a quarter of the glass shows, so it may keep four times the light of bare glass, and twice
    # that again for the keyline round every readout (JUDGE-R2 N3, its S14). One cap for all four panels.
    pal = layouts.pod_tones(None)
    dial = layouts.glass_cap((layouts.MAKER["cpu"], layouts.MAKER["gpu"], layouts.HOT, layouts.LIMIT, pal["text"]),
                             (pal["text"], pal["label"], layouts.HOT))
    cap = min(1.0, 2 * dial / 0.25)
    panels = [w for w in trofeo(75).widgets(W, H) if w["type"] == "panel"]
    assert {w["glass"]["cap"] for w in panels} == {round(cap, 4)}                   # the four panels match
    assert {w["keyline"] for w in panels} == {pal["panel"][:7] + "D9"}
    ov = render.render_overlay(trofeo(75), W, H, demo_values(0), now=NOW)
    assert len(ov.info["glass"]) == 3                    # the strip and the two dial panels
    white = render.frost(Image.new("RGB", (W, H), (255, 255, 255)), ov)
    lum = render._TO_LIN[np.asarray(white)] @ np.array([0.2126, 0.7152, 0.0722])
    assert lum[400, 200] <= cap + 0.002                                             # under the CPU panel: frosted, toned
    assert lum[240, 640] == pytest.approx(1.0)                                      # the middle: the picture as it is
    # The glass scales the picture as a whole, so a bright one keeps its texture: two grays twice apart in light
    # stay twice apart under the panel (the knee before round 3 bent both onto the cap: flat gray).
    stripes = np.full((H, W, 3), 255, np.uint8)
    stripes[:, :, :] = np.where((np.arange(W) // 64 % 2)[None, :, None] == 0, 255, 186)   # 1.0 and about 0.49
    glass = render._TO_LIN[np.asarray(render.frost(Image.fromarray(stripes), ov))] @ np.array([0.2126, 0.7152, 0.0722])
    row = glass[440, 40:400]
    assert row.max() / row.min() > 1.6
    dark = render.frost(Image.new("RGB", (W, H), (10, 14, 28)), ov)
    assert np.abs(np.asarray(dark, int)[400, 200] - (10, 14, 28)).max() <= 3      # a night scene shows through
    solid = render.render_overlay(trofeo(100), W, H, demo_values(0), now=NOW)
    assert "glass" not in solid.info and render.frost(white, solid) is white


@pytest.mark.parametrize("step", [s for s in layouts.OPACITY if s >= layouts.OPACITY_DEFAULT])
def test_every_step_keeps_the_writing_and_the_dials_readable_on_white(step):
    """The worst picture for a dark panel is a white one: from the standard fill up to solid the panel stays dark
    enough. Clearer than that is the owner's own choice ("if the user wants no background he can get no
    background"): there the writing is read off its keyline (test_the_writing_keeps_its_keyline_with_no_box)."""
    t = trofeo(step)
    ov = render.render_overlay(t, W, H, demo_values(0), now=NOW)
    out = render.frost(Image.new("RGB", (W, H), (255, 255, 255)), ov).convert("RGBA")
    out.alpha_composite(ov)
    lum = render._TO_LIN[np.asarray(out.convert("RGB"))] @ np.array([0.2126, 0.7152, 0.0722])
    red = render._TO_LIN[[0xED, 0x1C, 0x24]] @ np.array([0.2126, 0.7152, 0.0722])
    for y, x in ((440, 40), (285, 30), (460, 300)):                                # bare places on the CPU panel
        assert (red + 0.05) / (lum[y, x] + 0.05) >= 3.0, (step, x, y)
    clock_ground = lum[120, 310]                                                    # the clock panel's bare corner
    assert (0.52 + 0.05) / (clock_ground + 0.05) >= 4.5                             # the soft tint of the date


# ---------------- N1: a fresh PC (nothing chosen) shows all four panels on a panel screen ----------------
@pytest.mark.parametrize("layout", ["gpu", "gauges", "minimal", "clock"])
def test_a_fresh_pc_shows_all_four_panels_whatever_the_themes_layout(layout, drawn):
    data = {"schema": 1, "id": "t-fresh", "name": "T", "version": 1, "lighting": {"effect": "off"},
            "screen": {"background": {"type": "generated", "generator": "solid"},
                       "overlay": {"layout": layout}}}
    t = Theme(data)                                     # no "readouts", no "panel_opacity": as a new PC seeds it
    ws = t.widgets(W, H)
    assert [w for w in ws if w["type"] == "panel"] and not [w for w in ws if w["type"] in ("ring", "scrim")]
    # no CPU temperature (no LibreHardwareMonitor) and no weather place: the default state of a new PC
    v = {**demo_values(0), **{k: None for k in demo_values(0) if k.startswith("weather_")}, "cpu_temp": None,
         "_gone": ("cpu_temp",)}
    img = render.render_overlay(t, W, H, v, now=time.mktime((2026, 9, 30, 22, 58, 0, 0, 0, -1)))
    got = texts(drawn)
    assert "CPU" in got and "GPU" in got and "RAM" in got and "VRAM" in got      # both dial panels
    assert "10:58" in got and "Wednesday, September 30" in got                   # 12 h with the date
    assert "--°" not in got and not any("°" in s for s in got if s.startswith("--"))
    a = np.asarray(img.getchannel("A"))
    assert a[:, :16].max() == 0 and a[:, -16:].max() == 0                         # nothing off the edges
    assert a[60, 1100] == 0                                                      # no forecast: its corner is empty
    assert layouts.own_parts(data["screen"]["overlay"], (W, H)) == list(layouts.PARTS)
    assert layouts.own_parts(data["screen"]["overlay"], (480, 800)) == list(layouts.OWN[layout])
    assert layouts.own_parts({"layout": "none"}, (W, H)) == []


def test_the_owners_choice_still_wins_on_a_panel_screen():
    t = trofeo()
    t.data["readouts"] = ["time", "gpu"]
    kinds = {w.get("text") for w in t.widgets(W, H)}
    assert "{gpu_load:.0f}%" in kinds and "{cpu_load:.0f}%" not in kinds
    t.data["readouts"] = []
    assert t.widgets(W, H) == []


# ---------------- the weather strip (the owner, 2026-12-21: his pick of the mockups, one strip at the top) -------
DAY = lambda hh, mm: time.mktime((2026, 9, 30, hh, mm, 0, 0, 0, -1))
SUNNY = {"weather_temp": 54, "weather_unit": "F", "weather_town": "Springfield", "weather_icon": "cloud",
         "weather_lo": 52, "weather_hi": 62, "weather_sunrise": DAY(7, 41), "weather_sunset": DAY(17, 34),
         "weather_wind": "4", "weather_wind_unit": "mph", "weather_place": "Springfield, IL"}


BASE = 82          # the one baseline of every number on the strip, the clock's (16 + 66; the owner, 2026-12-21)


def strip(seen):
    """The writing on the strip's baseline right of the clock, left to right: (text, x, fill, size)."""
    row = [s for s in seen if s[2] == BASE and s[1] > 330]
    return [(s[0], s[1], s[3], s[4]) for s in sorted(row, key=lambda s: s[1])]


def words(seen):
    return [s[0] for s in strip(seen)]


def test_the_strip_reads_like_his_widget_on_one_baseline(drawn):
    t = trofeo()
    ws = t.widgets(W, H)
    boxes = [w for w in ws if w["type"] == "panel"]
    top = next(w for w in boxes if w["y"] < 0.5 and not w.get("unless"))
    clock_own = next(w for w in boxes if w.get("unless"))                         # only without the weather
    assert round((top["x"] - top["w"] / 2) * W) == 16 and round((top["x"] + top["w"] / 2) * W) == 1264
    assert round(top["h"] * H) == 112 == round(clock_own["h"] * H) and top["y"] == clock_own["y"]
    rule = next(w for w in ws if w["type"] == "rule")
    assert round(rule["x"] * W) == 16 + 304                                        # where the clock's panel ended
    render.render_overlay(t, W, H, {**demo_values(0), **SUNNY}, now=NOW)
    at = {s[0]: s for s in drawn}
    assert at["12:58"][1:3] == (32, BASE) and at["Wednesday, September 30"][2] == 112  # the date under the clock
    # his order: the temperature, its unit and the town; the sky with low | high; sunrise, sunset and the wind
    assert words(drawn) == ["54°", "F", "Springfield", "52°", "|", "62°", "7:41", "AM", "5:34", "PM", "4", "mph"]
    text, label = render.rgba(layouts.pod_tones(None)["text"]), render.rgba(layouts.pod_tones(None)["label"])
    row = {s[0]: s for s in strip(drawn)}
    # figures white; units, names and times in the tint
    assert all(row[k][2] == text for k in ("54°", "52°", "62°", "4"))
    assert all(row[k][2] == label for k in ("F", "Springfield", "|", "7:41", "AM", "5:34", "PM", "mph"))
    # sizes at 1.5 m: the temperature light and large, under the clock's 64; the rest 28, small units 21 to 26
    # (about 17% up from 24, 22 and 18, the owner on 2026-12-21: "Go bigger"); the town may give a little
    assert row["54°"][3] == 62 and at["12:58"][4] == layouts.TX["clock"]          # 64 until 2026-12-22, now 76
    assert row["F"][3] == 26 and all(row[k][3] == 28 for k in ("52°", "62°", "7:41", "5:34", "4"))
    assert 22 <= row["Springfield"][3] <= 28
    assert row["AM"][3] == row["PM"][3] == row["mph"][3] == 21
    # the three groups spread over the strip: its first piece after the line, its last at the right margin
    d = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    assert row["54°"][1] == pytest.approx(16 + 304 + 22, abs=1)
    end = row["mph"][1] + d.textlength("mph", font=render.load_font("din", 21))
    assert end == pytest.approx(1264 - 12, abs=1)


def test_the_strip_has_no_writing_off_the_screens_own_baselines(drawn):
    render.render_overlay(trofeo(), W, H, {**demo_values(0), **SUNNY}, now=NOW)
    assert {s[2] for s in drawn if s[2] < 140} == {BASE, 112}                       # every number's, and the date's


def test_a_place_with_no_forecast_yet_shows_its_town_and_a_dash(drawn):
    """JUDGE-WX M4: weather.py names the town as soon as a place is set; until a forecast comes (and again once the
    last one is hours old) the strip waits quietly. Sunrise and sunset, worked out on the PC, wait with it."""
    t = trofeo()
    label = render.rgba(layouts.pod_tones(None)["label"])
    waiting = {**{k: None for k in demo_values(0) if k.startswith("weather_")}, "weather_place": "Richland, GA",
               "weather_town": "Richland", "weather_unit": "F", "weather_sunrise": DAY(7, 41),
               "weather_sunset": DAY(17, 34)}
    img = render.render_overlay(t, W, H, {**demo_values(0), **waiting}, now=NOW)
    at = {s[0]: s for s in drawn}
    dash = at["\u2013"]
    assert dash[2] < BASE and words(drawn) == ["°", "F", "Richland"]      # the dash lifted to the figures' middle
    f = render.load_font("din-light", 62)
    (t0, t1), (z0, z1) = render._ink_rows(f, "\u2013"), render._ink_rows(f, "0")
    assert abs(dash[2] + (t0 + t1) / 2 - (BASE + (z0 + z1) / 2)) <= 1              # its ink mid-way up the figures
    assert dash[3] == label and all(s[2] == label for s in strip(drawn)) and dash[4] == 62
    a = np.asarray(img.getchannel("A"))
    assert a[60, 1000] > 0 and a[60, 700] > 0                                       # its strip, with nothing else on it
    assert a[60:110, 640:1250].max() == a[60, 1000]


def test_with_no_place_the_clock_keeps_a_panel_of_its_own(drawn):
    t = trofeo()
    for gone in ({k: None for k in demo_values(0) if k.startswith("weather_")},
                 {"weather_icon": None, "weather_temp": None, "weather_text": None, "weather_town": None}):
        drawn.clear()
        img = render.render_overlay(t, W, H, {**demo_values(0), **gone}, now=NOW)
        a = np.asarray(img.getchannel("A"))
        assert not strip(drawn) and "12:58" in texts(drawn)
        assert a[16:128, 330:1264].max() == 0 and a[60, 200] > 0                     # the clock's panel only
    # and the owner's choice: weather off, the same
    off = trofeo()
    off.data["readouts"] = ["time", "gpu", "cpu"]
    drawn.clear()
    a = np.asarray(render.render_overlay(off, W, H, {**demo_values(0), **SUNNY}, now=NOW).getchannel("A"))
    assert not strip(drawn) and a[16:128, 330:1264].max() == 0 and a[60, 200] > 0


def test_without_the_clock_the_weather_takes_the_whole_strip(drawn):
    t = trofeo()
    t.data["readouts"] = ["weather", "gpu", "cpu"]
    assert not any(w["type"] == "rule" for w in t.widgets(W, H))
    render.render_overlay(t, W, H, {**demo_values(0), **SUNNY}, now=NOW)
    first = min((s for s in drawn if s[2] == BASE), key=lambda s: s[1])
    assert first[0] == "54°" and first[1] == 32 and "12:58" not in texts(drawn)


def test_a_temperature_below_zero_has_a_minus_as_wide_as_a_figure(drawn):
    render.render_overlay(trofeo(), W, H, {**demo_values(0), **SUNNY, "weather_temp": -12, "weather_hi": -8,
                                           "weather_lo": -18, "weather_unit": "C"}, now=NOW)
    got = words(drawn)[:6]
    assert got[:2] == ["–12°", "C"] and got[2].startswith("Spring") and got[3:] == ["–18°", "|", "–8°"]
    assert not any("-" in w for w in words(drawn))                                  # never a hyphen
    f = render.load_font("din-light", 62)                            # a hyphen would be a third of a figure
    assert f.getlength(render.MINUS) >= 0.9 * f.getlength("0") and f.getbbox(render.MINUS)[2] > 0


@pytest.mark.parametrize("hi,lo,want", [(58, None, ["58°"]), (None, 35, ["35°"]), (None, None, [])])
def test_a_missing_high_or_low_shows_the_other_alone(drawn, hi, lo, want):
    render.render_overlay(trofeo(), W, H, {**demo_values(0), **SUNNY, "weather_hi": hi, "weather_lo": lo}, now=NOW)
    got = words(drawn)
    assert got[3:3 + len(want)] == want and "|" not in got and got[3 + len(want)] == "7:41"


HOT = {"weather_temp": 104, "weather_lo": 84, "weather_hi": 109, "weather_wind": "15–25", "weather_wind_unit": "mph"}
COLD = {"weather_temp": -12, "weather_lo": -15, "weather_hi": -4, "weather_unit": "C", "weather_wind": "16–32",
        "weather_wind_unit": "km/h"}


@pytest.mark.parametrize("day", ["HOT", "COLD"])
# Springfield stayed whole on these days until the step up of 2026-12-21; now only a short town does
@pytest.mark.parametrize("town,whole", [("Springfield", None), ("Phoenix", True), ("Lake Havasu City", None),
                                        ("Rancho Santa Margarita", False),
                                        ("Village of Indian Hill Heights Estates North Side", False)])
def test_a_long_town_gives_way_and_the_figures_keep_their_size(drawn, town, whole, day):
    """The town is the one piece that gives way when the strip is full: a little smaller (to 20 px), then cut with
    "…", at a word break where one fits; the groups stay at least 36 px apart and no figure shrinks. The widest real
    days: 3-digit figures and a range of wind (°F, mph), or minus signs and km/h (°C)."""
    render.render_overlay(trofeo(), W, H, {**demo_values(0), **SUNNY, "weather_town": town, **globals()[day]},
                          now=NOW)
    row = strip(drawn)
    shown = next(s for s in row if s[0].startswith(town.split()[0][:5]))
    assert whole is None or (shown[0] == town) == whole
    assert (shown[0] == town or shown[0].endswith("…")) and 20 <= shown[3] <= 28
    assert {s[3] for s in row if s[0][0].isdigit() or s[0][0] == "–"} <= {62, 28}
    d = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    ends = {s[0]: s[1] + d.textlength(s[0], font=render.load_font("din", s[3])) for s in row}
    lo = row[row.index(next(s for s in row if s[0] == "|")) - 1]
    # 36 px clear of the cloud on most days; about 18 on the widest real days since the owner's "Go bigger"
    # (2026-12-21: he saw that cost beside the smaller step and took it)
    assert lo[1] - 18 - 42 * 1.6 - ends[shown[0]] >= 18 - 1
    assert max(ends.values()) <= 1264 - 12 + 1


def test_the_24_hour_clock_gives_sun_times_without_am_pm(drawn):
    t = trofeo()
    t.screen["overlay"] = {**(t.screen.get("overlay") or {}), "clock": "24h"}
    render.render_overlay(t, W, H, {**demo_values(0), **SUNNY}, now=NOW)
    assert words(drawn)[6:9] == ["07:41", "17:34", "4"]


@pytest.mark.parametrize("name", ["clear-day", "clear-night", "partly-day", "partly-night", "cloud", "rain", "snow",
                                  "fog", "storm"])
def test_every_weather_icon_is_level_with_the_numbers_as_an_outline(name):
    """Each pictogram fills the same box (42 px high), centred on the middle of the small figures beside it (the
    owner, 2026-12-21: "vertically aligned"), drawn as a line, so a flat cloud reads as big as a storm, in the
    reference's line-drawn style. Our own drawing."""
    t = trofeo()
    st = next(w for w in t.widgets(W, H) if w["type"] == "strip" and not w.get("when"))
    piece = next(p for g in st["groups"] for p in g["pieces"] if "icon" in p)
    alone = {**st, "groups": [{"pieces": [piece]}]}
    a = np.asarray(render._paint(t, W, H, [alone], {**SUNNY, "weather_icon": name}, time.localtime(NOW)).getchannel("A"))
    ys, xs = np.nonzero(a > 100)
    box_w, box_h = piece["size"] * H * piece["aspect"], piece["size"] * H
    z0, z1 = render._ink_rows(render.load_font("din", round(piece["mid_of"] * H)), "0")
    assert abs((ys.min() + ys.max()) / 2 - (BASE + (z0 + z1) / 2)) <= 1.5              # level with the figures
    assert ys.max() - ys.min() <= 1.25 * box_h + 2 and xs.max() - xs.min() <= box_w + 2      # in its box
    assert xs.max() - xs.min() >= (0.5 if name == "storm" else 0.6) * box_w          # and not drawn narrow
    if name in ("cloud", "clear-day", "partly-day"):                                  # hollow: a line, not a blot
        cy, cx = (ys.min() + ys.max()) // 2, (xs.min() + xs.max()) // 2
        assert a[cy + 2, cx] < 60


def test_every_number_on_the_strip_shares_one_baseline(drawn):
    """The owner, 2026-12-21: "make sure the time, temperature and the rest of the weather numbers are all
    vertically aligned. currently they are not". The time, the temperature, low | high, sunrise, sunset and the
    wind, with their units and the town, stand on one baseline (within 1 px), on his PC tonight, an ordinary day, the
    hard case (-12°C, a long town, km/h, 24 h) and the widest day; only the date sits under the clock. The sky and
    sun marks are centred on the small figures' middle."""
    tonight = {**SUNNY, "weather_temp": 49, "weather_lo": 35, "weather_hi": 61, "weather_town": "Richland",
               "weather_icon": "clear-night", "weather_wind": "0"}
    hard = {**SUNNY, **COLD, "weather_icon": "snow", "weather_town": "Rancho Santa Margarita"}
    widest = {**SUNNY, **HOT, "weather_icon": "clear-day", "weather_town": "Richland"}
    for values, clock in ((tonight, "12h"), (SUNNY, "12h"), (hard, "24h"), (widest, "12h")):
        t = trofeo()
        t.screen["overlay"] = {**(t.screen.get("overlay") or {}), "clock": clock}
        drawn.clear()
        img = render.render_overlay(t, W, H, {**demo_values(0), **values}, now=NOW)
        top = [s for s in drawn if s[2] < 140]
        date = [s for s in top if "day" in s[0]]
        line = [s for s in top if s not in date]
        assert len(date) == 1 and len(line) >= 10
        assert max(s[2] for s in line) - min(s[2] for s in line) <= 1, line
        # the marks: each one's ink centred on the small figures' middle, within a pixel and a half
        st = next(w for w in t.widgets(W, H) if w["type"] == "strip" and not w.get("when"))
        z0, z1 = render._ink_rows(render.load_font("din", 28), "0")
        middle = line[0][2] + (z0 + z1) / 2
        for piece in [p for g in st["groups"] for p in g["pieces"] if "icon" in p or "sun" in p]:
            assert round(piece["mid_of"] * H) == 28
            alone = {**st, "groups": [{"pieces": [piece]}]}
            a = np.asarray(render._paint(t, W, H, [alone], values, time.localtime(NOW)).getchannel("A"))
            ys = np.nonzero(a > 100)[0]
            assert abs((ys.min() + ys.max()) / 2 - middle) <= 1.5, piece


def test_the_sunrise_and_sunset_marks_point_up_and_down():
    t = trofeo()
    for kind in ("rise", "set"):
        st = {"type": "strip", "x": 0.1, "y": 0.5, "w": 0.2, "groups": [{"pieces": [{"sun": kind, "size": 0.2}]}]}
        a = np.asarray(render._paint(t, W, H, [st], {}, time.localtime(NOW)).getchannel("A")).astype(int)
        mid = 128 + round(0.2 * H * 1.15 / 2)                                           # the arrow's column
        col = a[:, mid - 1:mid + 2].max(axis=1)
        ys = np.nonzero(col > 100)[0]
        arrow = ys[ys < 240 - 40]                                                       # above the half sun
        head, tail = arrow.min(), arrow.max()
        wide = lambda y: (a[y, mid - 20:mid + 21] > 100).sum()
        assert (wide(head + 2) > wide(tail - 2)) == (kind == "rise")                  # the head is the wide end


def test_unless_and_when_any_gate_a_widget():
    t = trofeo()
    wd = {"type": "text", "text": "x", "x": 0.5, "y": 0.5, "size": 0.1, "unless": ["b"]}
    tm = time.localtime(NOW)
    assert render._paint(t, 200, 100, [wd], {"b": 1}, tm).getbbox() is None
    assert render._paint(t, 200, 100, [wd], {"b": None}, tm).getbbox() is not None
    assert render._paint(t, 200, 100, [wd], {"b": ""}, tm).getbbox() is not None
    wd = {"type": "text", "text": "x", "x": 0.5, "y": 0.5, "size": 0.1, "when_any": ["a", "b"]}
    assert render._paint(t, 200, 100, [wd], {"a": None, "b": ""}, tm).getbbox() is None
    assert render._paint(t, 200, 100, [wd], {"a": None, "b": 2}, tm).getbbox() is not None


# ---------------- N7: a long name loses words, not its model number ----------------
@pytest.mark.parametrize("part,name,want", [
    ("cpu_name", "Ryzen Threadripper PRO 7995WX 96-Cores", "7995WX"),
    ("cpu_name", "Ryzen 7 8700G w/ Radeon 780M Graphics", "Ryzen 7 8700G"),
    ("gpu_name", "RTX PRO 6000 Blackwell Workstation Edition", "RTX PRO 6000"),
])
def test_a_long_part_name_keeps_its_model_number_whole(drawn, part, name, want):
    render.render_overlay(trofeo(), W, H, {**demo_values(0), part: name}, now=NOW)
    shown = next(s[0] for s in drawn if want.split()[-1] in s[0])
    assert want in shown and "…" not in shown and "Cores" not in shown and "Radeon" not in shown
    assert "Edition" not in shown


# ---------------- N3: every readout on a see-through panel has a keyline of the panel's shade ----------------
def test_readouts_on_glass_carry_a_keyline_and_solid_panels_need_none():
    v = demo_values(0)
    ws = trofeo(75).widgets(W, H)
    ov = np.asarray(render.render_overlay(trofeo(75), W, H, v, now=NOW))
    plain = np.asarray(render._paint(trofeo(75), W, H, ws, v, time.localtime(NOW)))
    # just outside the letters the keyline is more solid than the panel alone
    ring = (ov[..., 3] > plain[..., 3])
    assert ring.sum() > 2000 and not (ring & (plain[..., 3] == 255)).any()
    solid = trofeo(100)
    assert all("keyline" not in w for w in solid.widgets(W, H) if w["type"] == "panel")
    # on solid panels only the writing has a rim: its black outline (the owner, 2026-12-22); the dials have none
    sw = solid.widgets(W, H)
    tm = time.localtime(NOW)
    want = render._paint(solid, W, H, [w for w in sw if w["type"] == "panel"], v, tm)
    want.alpha_composite(render._paint(solid, W, H, [w for w in sw if w["type"] not in ("panel",) + render.WRITING], v, tm))
    want.alpha_composite(render.outlined(render._paint(solid, W, H, [w for w in sw if w["type"] in render.WRITING], v, tm),
                                         (0, 0, 0, 255), render.text_outline_px(W, H)))
    assert np.array_equal(np.asarray(render.render_overlay(solid, W, H, v, now=NOW)), np.asarray(want))


def _frame(step, picture):
    ov = render.render_overlay(trofeo(step), W, H, demo_values(0), now=NOW)
    out = render.frost(picture, ov).convert("RGBA")
    out.alpha_composite(ov)
    return np.asarray(out.convert("RGB"), float)


def test_the_transparency_slider_changes_the_frame_from_solid_to_no_box():
    """The owner (2026-12-21): "our transparancy slider does not seem to do anything". Between the old 75 % and
    50 % steps the panels changed by 1.5 of 255. Now Transparency 0, 50 and 100 (fill 100, 50, 0) each change
    the frame plainly, and at 100 the picture under a box is the picture itself, apart from the writing."""
    rng = np.random.default_rng(1)
    busy = Image.fromarray((rng.random((H // 16, W // 16, 3)) * 255).astype(np.uint8)).resize((W, H), Image.Resampling.NEAREST)
    cpu = (slice(290, 460), slice(20, 420))                                         # the CPU panel
    solid, half, none = (_frame(fill, busy) for fill in (100, 50, 0))
    assert np.abs(solid[cpu] - half[cpu]).mean() > 15 and np.abs(half[cpu] - none[cpu]).mean() > 30
    assert solid[cpu].mean() < half[cpu].mean() < none[cpu].mean()                 # more of the picture each time
    bare = (slice(296, 300), slice(150, 160))                                       # a corner of it with no writing
    assert np.abs(none[bare] - np.asarray(busy, float)[bare]).max() <= 1            # no box: the picture as it is
    assert np.abs(solid[bare] - np.asarray(busy, float)[bare]).mean() > 40
    # each step between differs from its neighbors, so every move of the slider shows
    frames = [_frame(fill, busy)[cpu] for fill in layouts.OPACITY]
    assert all(np.abs(a - b).mean() > 0.8 for a, b in zip(frames, frames[1:]))


def test_the_writing_keeps_its_keyline_with_no_box():
    """With no box at all the writing still carries a keyline of the panel's shade: white figures on a white
    picture are still read, off the line round each one."""
    white = Image.new("RGB", (W, H), (255, 255, 255))
    out = _frame(0, white)
    clock = out[30:80, 30:200]                                                      # the clock's figures
    lum = clock.mean(axis=2)
    assert (lum < 60).mean() > 0.05 and (lum > 200).mean() > 0.2                    # dark lines round white figures

"""The writing on the screen is as large as its place allows, and never spills (2026-12-22).

The owner, filming a PC with its screen on: "text we currently have resolves very poorely. it is too small" and
"lets increase the font size as much as we can without spilling to new lines. across all components of the UI".
Every theme is drawn here at each real panel size with the longest real readings (12:59 PM on a Wednesday in
September, 100 % loads, 100 °C, four-digit watts, 127.9 / 128 GB, the widest summer and winter days, an
eight-letter town), and every line of writing must stay whole: on the screen, inside its own panel, clear of
every other line, and not cut short with "…".
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest
from PIL import ImageDraw

from rigtheme import layouts, render
from rigtheme.sensors import demo_values
from rigtheme.theme import load_theme

REPO = Path(__file__).resolve().parent.parent
THEMES = sorted(p for p in (REPO / "themes").iterdir() if (p / "theme.json").is_file())
SIZES = [(1280, 480), (1920, 462), (720, 720), (480, 960)]       # Trofeo, Cougar strip, Cougar square, Jungle Leopard
NOW = time.mktime((2026, 9, 30, 12, 59, 0, 0, 0, -1))          # "12:59 PM", "Wednesday, September 30"
TOWN = "Portland"            # eight letters, a little wider than the owner's own town: it must fit whole
SUNRISE = time.mktime((2026, 6, 21, 6, 26, 0, 0, 0, -1))
SUNSET = time.mktime((2026, 6, 21, 20, 59, 0, 0, 0, -1))


def longest(**more) -> dict:
    v = demo_values(0)
    v.update(cpu_load=100, gpu_load=100, cpu_temp=100, gpu_temp=100, gpu_mem_load=100, cpu_power=1888,
             gpu_power=1888, cpu_power_load=100, gpu_power_load=100, ram_used_gb=127.9, ram_total_gb=128.0,
             gpu_mem_used_gb=31.9, gpu_mem_total_gb=32.0, gpu_name="GeForce RTX 5090", cpu_name="Core i9-14900KS",
             weather_town=TOWN, weather_unit="F", weather_wind="25", weather_wind_unit="mph",
             weather_text="Thunderstorms", net_mb=999.9)
    v.update(more)
    return v


DAYS = {
    "summer": longest(weather_temp=104, weather_lo=82, weather_hi=104, weather_sunrise=SUNRISE, weather_sunset=SUNSET),
    "winter": longest(weather_temp=-10, weather_lo=-12, weather_hi=-1),
    "32 GB": longest(weather_temp=45, weather_lo=38, weather_hi=52, ram_used_gb=31.9, ram_total_gb=32.0),
    "new PC": longest(weather_temp=None, weather_icon=None, weather_town=None, weather_hint=True),
}


def lines_drawn(theme, w, h, values):
    """Every line of writing the overlay draws, as (text, ink box), and every panel, as a box."""
    texts, panels = [], []
    real_text, real_panel = ImageDraw.ImageDraw.text, render._panel

    def text(d, xy, t, *a, font=None, anchor=None, **k):
        if font is not None and str(t).strip() and d._image.size == (w, h):
            texts.append((str(t), tuple(d.textbbox(xy, t, font=font, anchor=anchor))))
        return real_text(d, xy, t, *a, font=font, anchor=anchor, **k)

    def panel(img, wd, w_, h_):
        cx, cy, pw, ph = (float(wd[k]) for k in ("x", "y", "w", "h"))
        panels.append(((cx - pw / 2) * w_, (cy - ph / 2) * h_, (cx + pw / 2) * w_, (cy + ph / 2) * h_))
        return real_panel(img, wd, w_, h_)

    ImageDraw.ImageDraw.text, render._panel = text, panel
    try:
        with render._PANELS_LOCK:
            render._PANELS.clear()
        render.render_overlay(theme, w, h, values, now=NOW)
    finally:
        ImageDraw.ImageDraw.text, render._panel = real_text, real_panel
    # a tabular number is drawn a figure at a time: join the figures of one number back into one line
    joined = []
    for t, b in texts:
        if joined and len(t) == 1 and joined[-1][0][-1:].isdigit() and abs(b[3] - joined[-1][1][3]) < 6 \
                and 0 <= b[0] - joined[-1][1][2] < (b[3] - b[1]) * 0.4:
            a = joined[-1]
            joined[-1] = (a[0] + t, (min(a[1][0], b[0]), min(a[1][1], b[1]), max(a[1][2], b[2]), max(a[1][3], b[3])))
        else:
            joined.append((t, b))
    return joined, panels


def spills(texts, panels, w, h, inset=2) -> list[str]:
    o = render.text_outline_px(w, h) if panels else 0     # each letter on a panel carries a black outline
    bad = []
    for t, (x0, y0, x1, y1) in texts:
        x0, y0, x1, y1 = x0 - o, y0 - o, x1 + o, y1 + o
        if "…" in t:
            bad.append(f"cut short: {t!r}")
        if x0 < 0 or y0 < 0 or x1 > w or y1 > h:
            bad.append(f"off the screen: {t!r}")
        if panels and not any(x0 >= p[0] + inset and x1 <= p[2] - inset and y0 >= p[1] + inset and y1 <= p[3] - inset
                              for p in panels):
            bad.append(f"out of its panel: {t!r}")
    for i, (a, A) in enumerate(texts):
        for b, B in texts[i + 1:]:
            if a == b and max(abs(u - v) for u, v in zip(A, B)) <= 4:     # the same line again: its shadow
                continue
            if A[0] < B[2] - 0.5 and B[0] < A[2] - 0.5 and A[1] < B[3] - 0.5 and B[1] < A[3] - 0.5:
                bad.append(f"overlap: {a!r} / {b!r}")
            elif o:
                # outlines running into each other; a number and its unit drawn in pieces abut, and are one word
                gx, gy = max(B[0] - A[2], A[0] - B[2]), max(B[1] - A[3], A[1] - B[3])
                if (gx > 1.5 and gx < 2 * o and gy < 0) or (gy > 1.5 and gy < 2 * o and gx < 0):
                    bad.append(f"outlines touch: {a!r} / {b!r}")
    return bad


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_no_writing_spills_on_any_theme_with_the_longest_readings(size):
    w, h = size
    bad = {}
    for folder in THEMES:
        theme = load_theme(folder)
        for day, values in DAYS.items():
            texts, panels = lines_drawn(theme, w, h, values)
            assert texts, f"{folder.name} {day}: nothing drawn"
            for b in spills(texts, panels, w, h):
                bad.setdefault(f"{day}: {b}", []).append(folder.name)
    assert not bad, {k: v[:3] + ([f"+{len(v) - 3}"] if len(v) > 3 else []) for k, v in bad.items()}


@pytest.mark.parametrize("step", [layouts.TEXT_SIZES[0], layouts.TEXT_SIZES[-1]])
def test_the_smallest_and_largest_text_size_spill_nowhere(step):
    """The owner's Text size (2026-12-22): its two ends still keep every line whole on every theme."""
    w, h = 1280, 480
    bad = {}
    for folder in THEMES:
        theme = load_theme(folder)
        theme.data["text_size"] = step
        for day, values in DAYS.items():
            texts, panels = lines_drawn(theme, w, h, values)
            for b in spills(texts, panels, w, h):
                bad.setdefault(f"{day}: {b}", []).append(folder.name)
    assert not bad, {k: v[:3] for k, v in bad.items()}


def test_text_size_grows_the_boxes_from_the_outer_edges():
    theme = load_theme(THEMES[0])
    boxes = {}
    for step in (layouts.TEXT_SIZES[0], 100, layouts.TEXT_SIZES[-1]):
        theme.data["text_size"] = step
        _, panels = lines_drawn(theme, 1280, 480, DAYS["32 GB"])
        boxes[step] = sorted(panels)
    small, std, big = (boxes[s] for s in (layouts.TEXT_SIZES[0], 100, layouts.TEXT_SIZES[-1]))
    cpu = lambda b: next(p for p in b if p[0] < 100 and p[1] > 200)
    gpu = lambda b: next(p for p in b if p[0] > 600)
    assert cpu(small)[0] == cpu(std)[0] == cpu(big)[0] and cpu(small)[3] == cpu(big)[3]       # left and bottom edges
    assert gpu(small)[2] == gpu(std)[2] == gpu(big)[2]                                         # right edge
    assert cpu(small)[2] < cpu(std)[2] < cpu(big)[2] and gpu(big)[0] < gpu(std)[0] < gpu(small)[0]
    assert boxes[100][0] == boxes[layouts.TEXT_SIZES[0]][0]                                    # the top strip stays
    assert layouts.text_size(None) is None and layouts.text_size(117) == 120 and layouts.TEXT_SIZE_DEFAULT == 100


def test_the_wide_screen_writing_is_larger_than_before_and_whole():
    """The Trofeo's sizes went up (the owner, 2026-12-22); the names and the readings are still drawn in full."""
    before = {"clock": 64, "load": 50, "part": 20, "name": 26, "value": 36, "value_small": 24, "label": 22, "chip": 14}
    assert all(layouts.TX[k] > v for k, v in before.items()), layouts.TX
    assert layouts.TX["clock"] > layouts.TX["now"]                  # the clock stays the largest figure
    theme = load_theme(THEMES[0])
    texts, _ = lines_drawn(theme, 1280, 480, DAYS["32 GB"])
    drawn = [t for t, _ in texts]
    for whole in ("GeForce RTX 5090", "Core i9-14900KS", "Wednesday, September 30", TOWN, "TEMP", "VRAM", "POWER"):
        assert whole in drawn, whole
    sizes = {t: b[3] - b[1] for t, b in texts}
    assert sizes["1888"] >= 28 and sizes["TEMP"] >= 16                # cap heights in pixels, up from 26 and 16


def test_a_128_gb_pc_keeps_its_ram_reading_clear_of_its_label():
    theme = load_theme(THEMES[0])
    texts, _ = lines_drawn(theme, 1280, 480, DAYS["summer"])
    ram = next(b for t, b in texts if t == "RAM")
    used = next(b for t, b in texts if t == "127.9")
    assert used[0] - ram[2] >= 5                                    # set a little smaller, not over the label


def test_the_writing_on_the_panels_has_a_thin_black_outline():
    """The owner, 2026-12-22: "give it a black thin outline ... so the text resolves and isnt washed out"."""
    import numpy as np
    theme = load_theme(THEMES[0])
    img = render.render_overlay(theme, 1280, 480, DAYS["32 GB"], now=NOW)
    texts, _ = lines_drawn(theme, 1280, 480, DAYS["32 GB"])
    x0, y0, x1, y1 = (round(v) for v in next(b for t, b in texts if t == "POWER"))
    px = np.asarray(img.convert("RGBA"))[y0 - 3:y1 + 3, x0 - 3:x1 + 3].astype(int)
    black = (px[..., :3].sum(axis=2) < 30) & (px[..., 3] > 240)
    assert black.sum() > 150                                        # a solid black ring round the letters
    assert render.text_outline_px(1280, 480) == 2


# ---- the owner's app: Text size, beside Screen brightness, on a screen with boxes only ----
from test_screen_or_not import _mode  # noqa: E402
from test_ui import home, owner  # noqa: E402,F401  (the app's fixtures)


def test_text_size_in_the_owners_app(owner, home):
    """Clicked as the owner would: the slider's two ends, kept by the PC, the screen's picture following."""
    import os
    from cdp import Browser
    from rigtheme import paths
    _mode(home, "screen")
    assert owner.call("/api/state")[1]["text_size"] is None                    # a tall screen: no boxes, no control
    paths.write_json(home / "status.json", {**paths.read_json(home / "status.json", {}),
                                            "screens": [{"logical": [1280, 480]}]})      # a Trofeo
    st = owner.call("/api/state")[1]
    assert st["text_size"] == {"value": 100, "steps": list(layouts.TEXT_SIZES), "own": False}
    shots = Path(os.environ["RT_SHOTS"]) if os.environ.get("RT_SHOTS") else None
    b = Browser()
    try:
        p = b.page(owner.base + "/")
        p.until("typeof H !== 'undefined' && !!H.state && H.state.themes.length >= 1", 30, "the page")
        if p.js("$('#wx').open"):
            p.click("#wx-off")
            p.until("!$('#wx').open")
        p.click("#edit")
        p.until("!$('#console').hidden && !!document.querySelector('#textsize input')", what="the Text size control")
        time.sleep(0.6)
        assert p.js("$('#sbwrap').nextElementSibling.id") == "textsize"           # beside Screen brightness
        assert p.js("$('#textsize .lab').textContent") == "Text size"
        assert p.js("$('#textsize output').textContent") == "100%"

        def press(at):                                                       # a real click on the slider's track
            p._spot("#textsize input")
            r = p.js("(() => { const r = $('#textsize input').getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; })()")
            x, y = r[0] + (r[2] - 3 if at == "end" else 3), r[1] + r[3] / 2
            for kind in ("mousePressed", "mouseReleased"):
                p.cmd("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

        for at, want in (("end", layouts.TEXT_SIZES[-1]), ("start", layouts.TEXT_SIZES[0])):
            stamp = owner.call("/api/state")[1]["themes"][0]["stamp"]
            press(at)
            end = time.time() + 10
            while time.time() < end and paths.get_state().get("text_size") != want:
                time.sleep(0.15)
            assert paths.get_state().get("text_size") == want, at
            p.until(f"H.state.text_size.value === {want} && $('#textsize output').textContent === '{want}%'",
                    what=f"the control at {want}%")
            assert owner.call("/api/state")[1]["themes"][0]["stamp"] != stamp    # every picture is fetched anew
            if shots:
                shots.mkdir(parents=True, exist_ok=True)
                p.shot(shots / f"text-size-{want}.png")
        assert owner.call("/api/text_size", {"value": 100})[1] == {"ok": True, "value": 100}
        assert "text_size" not in paths.get_state()                              # the standard size: nothing kept
        assert owner.call("/api/text_size", {"value": 120}, token=False)[0] == 401
    finally:
        b.close()

"""2026-12-21 performance review: the screen loop's shortcuts give the same pictures as the long way round.

The panels are built once (render._panel), the keyline's dilation is numpy (render._grow), a live screen redraws
its readouts only when they change (Compositor.overlay), the readouts are pasted straight onto the RGB picture
(Compositor.frame) and the Trofeo dims through a lookup table (thermalright.dim_table). Speed is checked by
counting work, never by the clock, so these do not flake on a busy PC."""
from __future__ import annotations

import time

import numpy as np
import pytest
from PIL import Image, ImageEnhance, ImageFilter

from rigtheme import render
from rigtheme.devices import thermalright
from rigtheme.sensors import demo_values
from rigtheme.theme import Theme

W, H = 1280, 480
NOW = time.mktime((2026, 9, 30, 12, 58, 0, 0, 0, -1))


def trofeo(strength=75):
    """Four panels, see-through at 75 (glass and a keyline), solid at 100."""
    return Theme({"schema": 1, "id": "t-speed", "name": "T", "version": 1, "lighting": {"effect": "off"},
                  "screen": {"background": {"type": "generated", "generator": "solid"}, "overlay": {"layout": "gpu"}},
                  "readouts": ["time", "weather", "gpu", "cpu"], "panel_opacity": strength})


def _uncached(monkeypatch, fn):
    """fn() with the panel cache emptied before and after, so every panel is computed afresh."""
    monkeypatch.setattr(render, "_PANELS", {})
    try:
        return fn()
    finally:
        render._PANELS.clear()


@pytest.mark.parametrize("strength", [75, 100])
def test_panels_are_built_once_and_draw_the_same(monkeypatch, strength):
    th, v = trofeo(strength), demo_values(0)
    panels = sum(1 for x in th.widgets(W, H) if x["type"] == "panel" and not x.get("unless"))   # drawn
    assert panels >= 3
    monkeypatch.setattr(render, "_PANELS", {})
    before = render._panel_builds
    first = render.render_overlay(th, W, H, v, now=NOW)
    assert render._panel_builds - before == panels
    for k in range(3):                                       # new readings, same panels: nothing rebuilt
        again = render.render_overlay(th, W, H, demo_values(k + 1), now=NOW)
    assert render._panel_builds - before == panels
    assert render.render_overlay(th, 850, 318, v, now=NOW) is not None   # another size is a panel of its own
    assert render._panel_builds - before == 2 * panels
    # a hit draws exactly what a fresh build draws, glass notes included
    hit = render.render_overlay(th, W, H, v, now=NOW)
    fresh = _uncached(monkeypatch, lambda: render.render_overlay(th, W, H, v, now=NOW))
    assert hit.tobytes() == fresh.tobytes() == first.tobytes()
    notes = lambda img: [(x0, y0, m.tobytes(), cap, step) for x0, y0, m, cap, step in img.info.get("glass", [])]
    assert notes(hit) == notes(fresh) and (len(notes(hit)) == panels) == (strength < 100)
    if strength < 100:
        assert again.info["glass"] is not hit.info["glass"]           # each overlay carries its own list


def test_the_panel_cache_stays_small(monkeypatch):
    monkeypatch.setattr(render, "_PANELS", {})
    img = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    for i in range(render._PANELS_MAX * 2):
        render._panel(img, {"x": 0.5, "y": 0.5, "w": 0.2 + i / 1000, "h": 0.5}, 200, 100)
    assert len(render._PANELS) == render._PANELS_MAX


@pytest.mark.parametrize("px", [1, 2, 3, 4, 6])
def test_the_keyline_dilation_is_exactly_pils_max_filter(px):
    rng = np.random.default_rng(px)
    shapes = [(1, 1), (1, 9), (7, 1), (2, 3), (px, px + 1), (31, 17), (480, 1280)]
    for shape in shapes:
        for density in (0.003, 0.1, 1.0):
            a = ((rng.random(shape) < density) * rng.integers(1, 256, shape)).astype(np.uint8)
            a[0, -1] = 255                                   # something on the borders and in the corners
            a[-1, 0] = rng.integers(0, 256)
            want = np.asarray(Image.fromarray(a, "L").filter(ImageFilter.MaxFilter(2 * px + 1)))
            assert np.array_equal(render._grow(a, px), want), (shape, density)


def test_outlined_keeps_its_rim():
    img = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    img.putpixel((0, 0), (255, 255, 255, 255))
    img.putpixel((20, 10), (255, 255, 255, 128))
    out = render.outlined(img, (10, 20, 30, 208), 2)
    assert out.getpixel((2, 2)) == (10, 20, 30, 208) and out.getpixel((3, 0))[3] == 0
    assert out.getpixel((22, 8)) == (10, 20, 30, 128 * 208 // 255)


class _Counting:
    def __init__(self):
        self.calls = []

    def __call__(self, theme, w, h, values):
        self.calls.append(dict(values))
        return Image.new("RGBA", (w, h), (0, 0, 0, 0))


def _comp(live, monkeypatch, clock):
    draw = _Counting()
    monkeypatch.setattr(render, "render_overlay", draw)
    monkeypatch.setattr(render.time, "time", lambda: clock[0])
    comp = render.Compositor.__new__(render.Compositor)
    comp.theme, comp.w, comp.h, comp.overlay_interval, comp.live = None, 4, 2, 0.5, live
    comp._overlay, comp._overlay_at, comp._drawing = None, -1e9, None
    comp._shown, comp._seconds, comp._split = None, False, None
    return comp, draw


def _settle(comp):
    if comp._drawing is not None:
        comp._drawing.join()


def test_a_live_screen_redraws_its_readouts_only_when_they_change(monkeypatch):
    clock = [1_000_030.0]                                    # 10 s into a minute
    comp, draw = _comp(True, monkeypatch, clock)
    v = {"cpu_temp": 50}
    for i in range(40):                                      # 2 s at 20 pictures a second, nothing changes
        comp.overlay(v, i / 20)
        _settle(comp)
    assert len(draw.calls) == 1
    comp.overlay({"cpu_temp": 51}, 2.0)                      # a new reading: drawn
    _settle(comp)
    comp.overlay({"cpu_temp": 52}, 2.2)                      # another, too soon: waits out the interval
    _settle(comp)
    assert len(draw.calls) == 2
    comp.overlay({"cpu_temp": 52}, 2.5)
    _settle(comp)
    assert [c["cpu_temp"] for c in draw.calls] == [50, 51, 52]
    clock[0] = 1_000_085.0                                   # the clock's minute turns: drawn, same readings
    comp.overlay({"cpu_temp": 52}, 3.0)
    _settle(comp)
    assert len(draw.calls) == 4
    comp.overlay({"cpu_temp": 52}, 3.0 + render.OVERLAY_SAFETY - 0.1)
    _settle(comp)
    assert len(draw.calls) == 4
    comp.overlay({"cpu_temp": 52}, 3.0 + render.OVERLAY_SAFETY)   # and now and then anyway
    _settle(comp)
    assert len(draw.calls) == 5
    comp.overlay({"cpu_temp": 52}, 1.0)                      # time ran backwards (a new loop): drawn
    _settle(comp)
    assert len(draw.calls) == 6


def test_readings_once_a_second_halve_the_redraws(monkeypatch):
    clock = [1_000_000.0]
    comp, draw = _comp(True, monkeypatch, clock)
    for i in range(18 * 10):                                 # 10 s at 18 pictures a second
        comp.overlay({"cpu_temp": 50 + int(i / 18)}, i / 18)
        _settle(comp)
    assert len(draw.calls) == 10                             # was 20: one every half second


def test_a_clock_with_seconds_is_redrawn_every_second(monkeypatch):
    clock = [1_000_000.0]
    comp, draw = _comp(True, monkeypatch, clock)
    comp._seconds = True
    for i in range(40):
        clock[0] = 1_000_000.0 + i / 20
        comp.overlay({}, i / 20)
        _settle(comp)
    assert len(draw.calls) == 2


def test_previews_and_bakes_keep_drawing_by_the_interval(monkeypatch):
    comp, draw = _comp(False, monkeypatch, [1_000_000.0])
    for i in range(40):
        comp.overlay({"cpu_temp": 50}, i / 20)
    assert len(draw.calls) == 4                              # 0, 0.5, 1.0, 1.5: the readings did not matter


def test_compositor_sees_a_clock_with_seconds():
    th = Theme({"schema": 1, "id": "t-sec", "name": "T", "version": 1, "lighting": {"effect": "off"},
                "screen": {"background": {"type": "generated", "generator": "solid"},
                           "widgets": [{"type": "clock", "x": 0.5, "y": 0.5, "format": "%H:%M:%S"}]}})
    assert render.Compositor(th, 64, 32)._seconds
    assert not render.Compositor(trofeo(), 64, 32)._seconds


class _Still:
    def __init__(self, img):
        self.img = img

    def frame(self, t):
        return self.img

    def close(self):
        pass


@pytest.mark.parametrize("strength", [75, 100])
def test_a_frame_is_the_same_picture_and_leaves_the_background_alone(strength):
    th = trofeo(strength)
    rng = np.random.default_rng(strength)
    still = Image.fromarray(rng.integers(0, 256, (H, W, 3), dtype=np.uint8))
    kept = still.tobytes()
    comp = render.Compositor(th, W, H)
    comp.bg.close()
    comp.bg = _Still(still)
    v = demo_values(0)
    ov = comp.overlay(v, 0.0)
    want = render.frost(still, ov).convert("RGBA")
    want.alpha_composite(ov)
    for t in (0.0, 0.1):                                     # a fresh split, then the kept one
        got = comp.frame(t, v)
        assert got.mode == "RGB" and got.tobytes() == want.convert("RGB").tobytes()
        assert got is not still and still.tobytes() == kept
    assert comp._split[0] is ov


def test_paste_through_alpha_equals_alpha_composite_on_an_opaque_picture():
    rng = np.random.default_rng(7)
    base = Image.fromarray(rng.integers(0, 256, (97, 131, 3), dtype=np.uint8))
    ov = Image.fromarray(rng.integers(0, 256, (97, 131, 4), dtype=np.uint8), "RGBA")
    want = base.convert("RGBA")
    want.alpha_composite(ov)
    got = base.copy()
    got.paste(ov.convert("RGB"), (0, 0), ov.getchannel("A"))
    assert got.tobytes() == want.convert("RGB").tobytes()


@pytest.mark.parametrize("level", [0.0, 0.01, 0.1, 0.33, 0.5, 0.55, 0.7, 0.85, 0.9, 0.99])
def test_the_dimming_table_is_exactly_pils_brightness(level):
    rng = np.random.default_rng(int(level * 100))
    img = Image.fromarray(rng.integers(0, 256, (64, 256, 3), dtype=np.uint8))
    img.paste(Image.fromarray(np.tile(np.arange(256, dtype=np.uint8), (3, 1)).T[None].repeat(2, 0)), (0, 0))
    want = ImageEnhance.Brightness(img).enhance(level)
    assert img.point(thermalright.dim_table(level) * 3).tobytes() == want.tobytes()
    assert thermalright.dim_table(level) is thermalright.dim_table(level)          # kept, not rebuilt

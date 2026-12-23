"""The app's preview shows the screen the LCD shows, weather strip and all (the owner, 2026-12-22: "everything we
discussed looks good. only the weather strip does not show up in the preview"). The agent fetches the weather and
draws the LCD; it passes its weather readings on in status.json, and the app's preview draws with them, through the
same renderer. No weather is fetched here: the agent's readings are set by hand."""
from __future__ import annotations

import io
import json
import threading
import time

import numpy as np
import pytest
from PIL import Image

from rigtheme import paths
from rigtheme.sensors import demo_values

W, H = 1280, 480
STRIP = (340, 16, 1264, 128)              # the weather's part of the top strip (the clock, left of it, moves on)
WX = {"weather_temp": 45, "weather_lo": 35, "weather_hi": 61, "weather_town": "Richland", "weather_place": "Richland, GA",
      "weather_icon": "clear-night", "weather_unit": "F", "weather_wind": "0", "weather_wind_unit": "mph",
      "weather_text": "Clear", "weather_sunrise": time.time() - 3600, "weather_sunset": time.time() + 3600,
      "weather_hint": None}
SENSORS = {k: v for k, v in demo_values(0).items() if not k.startswith("weather_")}   # a PC's own: no weather


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    paths.ensure_home()
    t = paths.themes_dir() / "t-pods"
    t.mkdir(parents=True)
    (t / "theme.json").write_text(json.dumps({
        "schema": 1, "id": "t-pods", "name": "T", "version": 1, "lighting": {"effect": "off"},
        "screen": {"background": {"type": "generated", "generator": "solid"}, "overlay": {"layout": "gpu"}},
        "readouts": ["time", "weather", "gpu", "cpu"]}), encoding="utf-8")
    with paths.changing_state() as st:
        st["active_theme"] = "t-pods"
        st["panel_opacity"] = 50
    return tmp_path / "home"


def _lcd(home, weather):
    """The LCD frame as the agent sends it, and the status.json it writes."""
    from rigtheme.agent import Agent
    agent = Agent(sim_screens=[(W, H)], sim_lighting=True, preview_dir=home / "preview")
    agent.weather.values = dict(weather)                           # no fetch: a simulated agent starts none
    # A simulated agent draws demo readings; this one draws as a PC does, {**sensors, **weather} (Agent.values),
    # with the sensors the preview is given too.
    agent.values = lambda: {**SENSORS, **agent.weather.values}
    run = threading.Thread(target=agent.run, kwargs={"duration": 4.0})
    run.start()
    run.join(timeout=30)
    assert not run.is_alive()
    return np.asarray(Image.open(home / "preview" / "sim0" / "preview.png").convert("RGB"), np.int16)


def _preview():
    from rigtheme.ui.server import UiApp as App
    app = App("home")
    try:
        app.sensors.stop()
        app.sensors.values = dict(SENSORS)
        jpg = app.still(app.find("t-pods"), W, H, 0.0)
    finally:
        app.closing.set()
        app.sensors.stop()
    return np.asarray(Image.open(io.BytesIO(jpg)).convert("RGB"), np.int16)


def _ink(img):
    """Where the writing and marks of the weather are: the bright pixels' box in the strip."""
    x0, y0, x1, y1 = STRIP
    ys, xs = np.nonzero(img[y0:y1, x0:x1].max(axis=2) > 170)
    return (xs.min() + x0, ys.min() + y0, xs.max() + x0, ys.max() + y0) if len(xs) else None


def test_the_preview_shows_the_weather_strip_the_lcd_shows(home):
    lcd = _lcd(home, WX)
    told = paths.read_json(home / "status.json", {})["weather"]
    assert told["ready"] and told["values"]["weather_town"] == "Richland"          # passed on to the app
    preview = _preview()
    assert preview.shape == lcd.shape
    a, b = _ink(lcd), _ink(preview)
    assert a is not None and b is not None                                        # the strip on both
    assert all(abs(p - q) <= 2 for p, q in zip(a, b)), (a, b)                      # in the same place
    x0, y0, x1, y1 = STRIP
    assert np.abs(lcd[y0:y1, x0:x1] - preview[y0:y1, x0:x1]).mean() < 6          # and the same picture (JPEG aside)


def test_no_place_set_shows_the_same_hint_on_both(home):
    hint = {k: None for k in WX} | {"weather_hint": "set"}
    lcd = _lcd(home, hint)
    preview = _preview()
    a, b = _ink(lcd), _ink(preview)
    assert a is not None and b is not None and all(abs(p - q) <= 2 for p, q in zip(a, b)), (a, b)

"""2026-12-21 performance review: theme tiles kept on disk, and the live preview's stream drawn without a hitch."""
from __future__ import annotations

import json
import os
import threading
import urllib.request
from pathlib import Path

import pytest

from rigtheme import paths
from rigtheme.ui import server
from rigtheme.ui.server import UiApp, serve

SAMPLES = Path(__file__).resolve().parent / "themes"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    from rigtheme.cli import main
    assert main(["install", str(SAMPLES / "glacier-frost"), str(SAMPLES / "sakura-drift")]) == 0
    return tmp_path / "home"


@pytest.fixture
def made(monkeypatch):
    """Counts the pictures drawn (each one builds a Compositor) and records how each was built."""
    calls = []

    class Counted(server.Compositor):
        def __init__(self, *a, **kw):
            calls.append(kw)
            super().__init__(*a, **kw)
    monkeypatch.setattr(server, "Compositor", Counted)
    return calls


@pytest.fixture
def apps(monkeypatch):
    # No live sensors: a first reading arriving between two windows changed the tile's key now and then, so a
    # tile was drawn twice in a busy full run (2026-12-22). The tiles' sample readings are the point here.
    monkeypatch.setattr(server.Sensors, "start", lambda self: None)
    started = []

    def start(mode="home"):
        app = UiApp(mode)
        started.append(app)
        return app
    yield start
    for app in started:
        app.closing.set()
        app.sensors.stop()


def tile(app, theme_id="glacier-frost"):
    return app.still(app.find(theme_id), 96, 48, 2.0, sample=True)


def test_a_theme_tile_is_drawn_once_and_then_served_from_disk(apps, made, home, monkeypatch):
    first = tile(apps())
    assert len(made) == 1 and first[:2] == b"\xff\xd8"
    assert len(list((home / "cache" / "tiles").glob("*.jpg"))) == 1
    again = tile(apps())                                           # the next window open
    assert again == first and len(made) == 1
    # The live picture at the top is not a tile: it is drawn each time as before.
    apps().still(apps().find("glacier-frost"), 96, 48, 2.0)
    assert len(made) == 2


def test_a_tile_is_drawn_afresh_after_a_change_or_an_update(apps, made, home, monkeypatch):
    tile(apps())
    app = apps()
    theme = app.find("glacier-frost")
    theme.data["readouts"] = ["cpu_load"]                          # other readouts chosen
    app.still(theme, 96, 48, 2.0, sample=True)
    assert len(made) == 2
    f = home / "themes" / "glacier-frost" / "theme.json"           # the theme changed on disk
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
    tile(apps())
    assert len(made) == 3
    monkeypatch.setattr(server, "__version__", "99.0.0")          # a new program
    tile(apps())
    assert len(made) == 4
    monkeypatch.setattr(server.updates, "installed", lambda: {"serial": 12345})    # a new build of it
    tile(apps())
    assert len(made) == 5
    tile(apps())
    assert len(made) == 5


def test_a_broken_tile_cache_never_stops_a_tile(apps, made, home):
    (home / "cache").mkdir(parents=True, exist_ok=True)
    (home / "cache" / "tiles").write_text("not a folder")
    assert tile(apps())[:2] == b"\xff\xd8"
    assert tile(apps())[:2] == b"\xff\xd8" and len(made) == 2     # nothing kept, so drawn again, without a fuss
    assert not list((home / "cache").glob("*.tmp"))


def test_the_tile_cache_keeps_to_its_cap_oldest_first(apps, home, monkeypatch):
    monkeypatch.setattr(server, "TILE_CAP", 3)
    tiles = home / "cache" / "tiles"
    tiles.mkdir(parents=True)
    for i in range(5):
        (tiles / f"old{i}.jpg").write_bytes(b"x")
        os.utime(tiles / f"old{i}.jpg", (1000 + i, 1000 + i))
    tile(apps())
    assert sorted(p.name for p in tiles.glob("old*.jpg")) == ["old3.jpg", "old4.jpg"]
    assert len(list(tiles.glob("*.jpg"))) == 3


def _first_frame(base, path):
    with urllib.request.urlopen(base + path, timeout=15) as r:
        assert r.headers["Content-Type"].startswith("multipart/x-mixed-replace")
        chunk = r.read(4000)
    assert b"--frame" in chunk and b"\xff\xd8" in chunk


@pytest.mark.parametrize("mode", ["home", "studio"])
def test_the_live_preview_decodes_at_its_own_rate_and_draws_readouts_aside(made, mode, monkeypatch):
    monkeypatch.setattr(server, "REPO_THEMES", SAMPLES)
    srv, app = serve(mode)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        _first_frame(base, "/api/stream/glacier-frost?w=96&h=192&fps=20")
        assert made[-1] == {"fps": 20.0, "live": True, "fitted": "use"}
        if mode == "studio":                                        # the editor's change being previewed
            data = json.loads((SAMPLES / "sakura-drift" / "theme.json").read_text(encoding="utf-8"))
            req = urllib.request.Request(base + "/api/draft", data=json.dumps({"theme": data}).encode(),
                                         headers={"X-RigTheme-UI": app.token})
            assert json.loads(urllib.request.urlopen(req, timeout=15).read())["ok"]
            _first_frame(base, "/api/stream/~draft?w=96&h=192&fps=12")
            assert made[-1] == {"fps": 12.0, "live": True, "fitted": "use"}
    finally:
        app.closing.set()
        app.sensors.stop()
        srv.shutdown()
        srv.server_close()


def test_the_owner_page_stops_its_moving_previews_while_hidden():
    js = (server.STATIC / "home.js").read_text(encoding="utf-8")
    common = (server.STATIC / "common.js").read_text(encoding="utf-8")
    hidden = js[js.index('addEventListener("visibilitychange"'):][:200]
    assert "live.pause()" in hidden and "lights.pause()" in hidden and "live.resume()" in hidden and "lights.resume()" in hidden
    assert common.count("pause() {") == 2 and common.count("resume() {") == 2      # the screen and the lights
    assert common.count("if (document.hidden) { this.pause(); this.held = url; return; }") == 2

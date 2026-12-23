"""Named layouts, owner settings in the agent, and the local server behind Studio and Home."""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

import pytest

from rigtheme import paths
from rigtheme.layouts import LAYOUTS, expand
from rigtheme.theme import Theme, load_theme, validate
from rigtheme.ui.server import REPO_THEMES, STATIC, serve
SAMPLES = __import__("pathlib").Path(__file__).resolve().parent / "themes"      # made-here themes RigTheme no longer ships, kept as test samples


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


# ---------------- layouts ----------------
@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("shape", ["tall", "square", "wide"])
def test_every_layout_gives_valid_widgets_for_every_shape(layout, shape):
    widgets = expand({"layout": layout, "text": "#112233", "card": "#FFFFFFB3"}, shape)
    assert (widgets == []) == (layout == "none")
    data = {"schema": 1, "id": "t-one", "name": "T", "version": 1,
            "screen": {"background": {"type": "generated", "generator": "solid"}, "widgets": widgets}, "lighting": {"effect": "off"}}
    assert validate(data) == []
    assert all(0 <= w["x"] <= 1 and 0 <= w["y"] <= 1 for w in widgets)


def test_overlay_expands_by_shape_and_hand_placed_widgets_win():
    base = {"schema": 1, "id": "t-two", "name": "T", "version": 1, "lighting": {"effect": "off"},
            "screen": {"background": {"type": "generated", "generator": "solid"}, "overlay": {"layout": "clock"}}}
    t = Theme(base)
    assert [w["type"] for w in t.widgets(480, 960)] == ["clock"]
    assert t.widgets(480, 960)[0]["size"] != t.widgets(1920, 462)[0]["size"]
    hand = [{"type": "text", "text": "hi", "x": 0.5, "y": 0.5}]
    assert Theme({**base, "screen": {**base["screen"], "widgets": hand}}).widgets(480, 960) == hand
    assert t.without_overlay().widgets(480, 960) == []
    assert validate({**base, "screen": {**base["screen"], "overlay": {"layout": "nope"}}})


# ---------------- agent honours the owner's settings ----------------
def test_agent_follows_brightness_and_lights_switch(home):
    from rigtheme.agent import Agent
    from rigtheme.cli import main
    assert main(["install", str(SAMPLES / "midnight-pop")]) == 0 and main(["use", "midnight-pop"]) == 0
    agent = Agent(sim_screens=[(240, 480)], sim_lighting=True, preview_dir=home / "preview")
    th = threading.Thread(target=agent.run, kwargs={"duration": 5.0})
    th.start()
    try:
        time.sleep(2.0)
        assert set(agent.lighting.backend.sent[0]) == {(255, 255, 255)}
        status = paths.read_json(home / "status.json", {})
        assert status["theme"] == "midnight-pop" and status["screens"][0]["logical"] == [240, 480]
        generation = agent.generation
        paths.write_json(home / "state.json", {**paths.get_state(), "lights_on": False, "screen_brightness": 40})
        time.sleep(1.5)
        assert set(agent.lighting.backend.sent[0]) == {(0, 0, 0)}
        assert agent.screen_brightness == 40
        assert agent.generation == generation          # a slider must not restart the screen
        paths.write_json(home / "state.json", {**paths.get_state(), "lights_on": True, "light_brightness": 50})
        time.sleep(1.5)
        assert set(agent.lighting.backend.sent[0]) == {(128, 128, 128)}
    finally:
        th.join(timeout=15)
    assert not th.is_alive()


# ---------------- the owner chooses the readouts: time, weather, GPU, CPU ----------------
def _sources(widgets):
    return {w.get("source") for w in widgets} | {w["text"] for w in widgets if w.get("type") == "text"}


@pytest.mark.parametrize("shape", ["tall", "square", "wide"])
def test_any_mix_of_readouts_draws_on_every_shape(shape):
    import itertools
    from rigtheme.layouts import PARTS, chosen, own_parts
    o = {"layout": "gpu", "text": "#FFFFFF", "outline": "#000000D0"}
    assert expand(o, shape, parts=list(own_parts(o))) == expand(o, shape)                # the same three, the same picture
    assert expand(o, shape, parts=[]) == [] and expand({"layout": "none"}, shape, parts=["time"])   # every theme follows
    for n in range(1, 5):
        for mix in itertools.combinations(PARTS, n):
            widgets = expand(o, shape, "#1438FF", parts=list(mix))
            data = {"schema": 1, "id": "t-mix", "name": "T", "version": 1, "lighting": {"effect": "off"},
                    "screen": {"background": {"type": "generated", "generator": "solid"}, "widgets": widgets}}
            assert validate(data) == [], mix
            assert all(0 <= w["x"] <= 1 and 0 <= w["y"] <= 1 for w in widgets), mix
            seen, clocks = _sources(widgets), [w for w in widgets if w["type"] == "clock"]
            assert bool(clocks) == ("time" in mix) and ("weather_icon" in seen) == ("weather" in mix), mix
            assert ("gpu_load" in seen) == ("gpu" in mix) and ("cpu_load" in seen) == ("cpu" in mix), mix
            assert ("{gpu_temp:.0f}°C" in seen) == ("gpu" in mix)                        # the GPU's bars go with its dial
    assert chosen(["cpu", "nonsense", "time"]) == ["time", "cpu"] and chosen(None) is None and chosen("time") is None
    assert own_parts({"layout": "gauges"}) == ["time", "gpu", "cpu"] and own_parts({"layout": "none"}) == []


def test_owner_switches_readouts_for_every_theme(owner, home):
    st = owner.call("/api/state")[1]
    assert st["readouts"] == {"shown": ["time", "gpu", "cpu"], "own": False}             # glacier-frost's own layout
    before = owner.call("/api/frame/glacier-frost?w=384&h=92&t=2", raw=True)[1]
    stamp = st["themes"][0]["stamp"]
    assert owner.call("/api/readouts", {"shown": ["weather", "bogus", "cpu"]})[1] == {"ok": True, "shown": ["weather", "cpu"]}
    assert paths.get_state()["readouts"] == ["weather", "cpu"]
    st = owner.call("/api/state")[1]
    assert st["readouts"] == {"shown": ["weather", "cpu"], "own": True}
    assert st["themes"][0]["stamp"] == f"{stamp}.wc"                                     # every picture is fetched anew
    only_cpu = owner.call("/api/frame/glacier-frost?w=384&h=92&t=2", raw=True)[1]
    assert only_cpu[:2] == b"\xff\xd8" and only_cpu != before
    assert owner.call("/api/readouts", {"shown": []})[0] == 200                          # nothing at all: the bare wallpaper
    bare = owner.call("/api/frame/glacier-frost?w=384&h=92&t=2", raw=True)[1]
    assert bare != only_cpu and paths.get_state()["readouts"] == []
    assert owner.call("/api/readouts", {"shown": None})[0] == 200                        # back to each theme's own
    assert "readouts" not in paths.get_state() and owner.call("/api/state")[1]["readouts"]["own"] is False
    assert owner.call("/api/frame/glacier-frost?w=384&h=92&t=2", raw=True)[1] == before
    assert owner.call("/api/readouts", {"shown": ["time"]}, token=False)[0] == 401


def test_owner_sets_how_solid_the_panels_are(owner, home):
    """The owner (2026-12-21): "make it a bit more transparent, or give the user a toggle of transparency"."""
    from rigtheme import layouts
    assert owner.call("/api/state")[1]["panel_opacity"] is None              # a tall screen: its readouts have no panels
    paths.write_json(home / "status.json", {"screens": [{"logical": [1280, 480]}]})        # a Trofeo
    st = owner.call("/api/state")[1]
    assert st["panel_opacity"] == {"value": layouts.OPACITY_DEFAULT, "steps": list(layouts.OPACITY), "own": False}
    owner.call("/api/readouts", {"shown": ["time", "weather", "gpu", "cpu"]})
    stamp = owner.call("/api/state")[1]["themes"][0]["stamp"]
    before = owner.call("/api/frame/glacier-frost?w=1280&h=480&t=2", raw=True)[1]
    assert owner.call("/api/panel_opacity", {"value": 48})[1] == {"ok": True, "value": 50}   # the nearest 5 %
    assert paths.get_state()["panel_opacity"] == 50
    st = owner.call("/api/state")[1]
    assert st["panel_opacity"]["value"] == 50 and st["panel_opacity"]["own"] is True
    assert st["themes"][0]["stamp"] == f"{stamp}.o50"                                     # every picture is fetched anew
    assert st["panel_opacity"]["steps"][0] == 100 and st["panel_opacity"]["steps"][-1] == 0   # solid .. no box
    assert owner.call("/api/panel_opacity", {"value": 0})[1] == {"ok": True, "value": 0}     # "no background"
    assert owner.call("/api/frame/glacier-frost?w=1280&h=480&t=2", raw=True)[1] != before
    assert owner.call("/api/panel_opacity", {"value": None})[0] == 200                   # back to the standard strength
    assert "panel_opacity" not in paths.get_state()
    assert owner.call("/api/panel_opacity", {"value": 100}, token=False)[0] == 401


def test_the_screen_follows_the_owners_readouts_without_restarting(home):
    from rigtheme.agent import Agent
    from rigtheme.cli import main
    assert main(["install", str(SAMPLES / "midnight-pop")]) == 0 and main(["use", "midnight-pop"]) == 0
    agent = Agent(sim_screens=[(480, 116)], sim_lighting=True, preview_dir=home / "preview")
    th = threading.Thread(target=agent.run, kwargs={"duration": 6.0})
    th.start()
    try:
        time.sleep(2.0)
        generation = agent.generation
        own = _sources(agent.theme.widgets(480, 116))
        assert "cpu_temp" in own and "weather_icon" not in own                           # the theme's own gauges
        paths.write_json(home / "state.json", {**paths.get_state(), "readouts": ["weather", "gpu"]})
        time.sleep(1.5)
        now = _sources(agent.theme.widgets(480, 116))
        assert {"weather_icon", "gpu_load"} <= now and "cpu_load" not in now and "cpu_temp" not in now
        assert not [w for w in agent.theme.widgets(480, 116) if w["type"] == "clock"]
        assert agent.generation == generation                                            # the video does not jump
        paths.write_json(home / "state.json", {k: v for k, v in paths.get_state().items() if k != "readouts"})
        time.sleep(1.5)
        assert _sources(agent.theme.widgets(480, 116)) == own
    finally:
        th.join(timeout=15)
    assert not th.is_alive()


# ---------------- the local server ----------------
class Client:
    def __init__(self, mode):
        self.server, self.app = serve(mode)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def call(self, path, body=None, token=None, host=None, raw=False):
        headers = {}
        if token is not False:
            headers["X-RigTheme-UI"] = self.app.token if token is None else token
        if host:
            headers["Host"] = host
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        req = urllib.request.Request(self.base + path, data=data, headers=headers if data is not None or host else {})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                blob = r.read()
                return r.status, (blob if raw else json.loads(blob))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def close(self):
        self.app.closing.set()
        self.app.sensors.stop()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def studio(monkeypatch):
    # The studio edits starter themes; it is pointed at the small drawn samples (tests/themes), not the footage.
    monkeypatch.setattr("rigtheme.ui.server.REPO_THEMES", SAMPLES)
    c = Client("studio")
    yield c
    c.close()


@pytest.fixture
def owner(home):
    from rigtheme.cli import main
    assert main(["install", str(SAMPLES / "glacier-frost"), str(SAMPLES / "sakura-drift")]) == 0 and main(["use", "glacier-frost"]) == 0
    c = Client("home")
    yield c
    c.close()


def test_owner_app_lists_themes_draws_them_and_switches(owner):
    code, st = owner.call("/api/state")
    assert code == 200 and st["mode"] == "home" and st["active"] == "glacier-frost"
    assert {t["id"] for t in st["themes"]} == {"glacier-frost", "sakura-drift"}        # installed ones only
    code, jpg = owner.call("/api/frame/sakura-drift?w=120&h=240", raw=True)
    assert code == 200 and jpg[:2] == b"\xff\xd8"
    assert owner.call("/api/active", {"id": "sakura-drift"})[0] == 200
    assert paths.get_state()["active_theme"] == "sakura-drift"
    assert owner.call("/api/settings", {"screen_brightness": 250, "lights_on": False})[0] == 200
    st = paths.get_state()
    assert st["theme_levels"] == {"sakura-drift": {"screen": 100}}                      # brightness: the theme showing
    assert "screen_brightness" not in st and st["lights_on"] is False and st["active_theme"] == "sakura-drift"


def test_owner_app_cannot_reach_studio(owner):
    page = owner.call("/", raw=True)[1].decode()
    assert "home.js" in page and "studio" not in page.lower() and owner.app.token in page
    assert owner.call("/api/theme/glacier-frost")[0] == 404
    assert owner.call("/api/library")[0] == 404
    assert owner.call("/api/build")[0] == 404
    for route in ("draft", "theme/save", "theme/delete", "config", "payload", "library/push", "build/profile"):
        assert owner.call("/api/" + route, {"id": "glacier-frost", "theme": {}})[0] == 404, route
    assert owner.call("/api/frame/soft-aurora?w=64&h=128")[0] == 404                   # a starter theme that is not installed
    assert (paths.themes_dir() / "glacier-frost" / "theme.json").is_file()


def test_changes_need_the_page_token_and_a_local_address(owner):
    assert owner.call("/api/active", {"id": "sakura-drift"}, token=False)[0] == 401
    assert owner.call("/api/active", {"id": "sakura-drift"}, token="guess")[0] == 401
    assert paths.get_state()["active_theme"] == "glacier-frost"
    assert owner.call("/api/state", host="evil.example:80")[0] == 403                   # DNS rebinding
    assert owner.call("/static/..%2Fserver.py")[0] == 404
    assert owner.call("/static/studio.js")[0] == 404 and owner.call("/static/studio.html")[0] == 404
    assert owner.call("/static/home.js", raw=True)[0] == 200


def _lights(owner, query=""):
    """The lights preview's first two messages: what there is to draw, then one frame of colours."""
    out = []
    with urllib.request.urlopen(owner.base + "/api/lights/glacier-frost?" + query, timeout=10) as r:
        while len(out) < 2:
            line = r.readline()
            if line.startswith(b"data: "):
                out.append(json.loads(line[6:]))
    return out


def test_live_stream_sends_jpeg_frames(owner):
    with urllib.request.urlopen(owner.base + "/api/stream/glacier-frost?w=96&h=192&fps=20", timeout=10) as r:
        assert r.headers["Content-Type"].startswith("multipart/x-mixed-replace")
        chunk = r.read(6000)
    assert chunk.count(b"--frame") >= 1 and b"\xff\xd8" in chunk
    first, frame = _lights(owner)
    assert [p["kind"] for p in first["rig"]] == ["fan", "fan", "fan", "strip"] and first["example"] is True
    assert [len(c) for c in frame["c"]] == [12, 12, 12, 40] and frame["c"][0][0].startswith("#")
    time.sleep(0.3)
    assert owner.app.streams == 0                                                       # the stream ended with its reader


def test_studio_edit_save_duplicate_and_remove(studio, home):
    st = studio.call("/api/state")[1]
    assert st["mode"] == "studio" and len(st["themes"]) == len(list(SAMPLES.iterdir()))
    theme = studio.call("/api/theme/glacier-frost")[1]["theme"]
    theme["screen"]["overlay"]["layout"] = "minimal"
    assert studio.call("/api/draft", {"theme": theme})[1]["ok"]
    assert studio.call("/api/frame/~draft?w=96&h=192", raw=True)[1][:2] == b"\xff\xd8"
    bad = {**theme, "lighting": {"effect": "disco"}}
    assert studio.call("/api/draft", {"theme": bad})[1]["ok"] is False
    saved = studio.call("/api/theme/save", {"theme": theme})[1]
    assert saved == {"ok": True, "version": theme["version"] + 1}                       # a change bumps the version
    on_disk = load_theme(home / "themes" / "glacier-frost")
    assert on_disk.screen["overlay"]["layout"] == "minimal"
    assert load_theme(SAMPLES / "glacier-frost").screen["overlay"]["layout"] == "gauges"   # the starter is untouched
    again = studio.call("/api/theme/save", {"theme": on_disk.data})[1]
    assert again["version"] == on_disk.version                                          # saving nothing new changes nothing
    copy = studio.call("/api/theme/duplicate", {"id": "glacier-frost", "name": "My Frost"})[1]
    assert copy["id"] == "my-frost" and load_theme(home / "themes" / "my-frost").name == "My Frost"
    assert studio.call("/api/active", {"id": "my-frost"})[0] == 200
    assert studio.call("/api/theme/delete", {"id": "my-frost"})[1]["ok"] is False       # in use
    assert studio.call("/api/active", {"id": "glacier-frost"})[0] == 200
    assert studio.call("/api/theme/delete", {"id": "my-frost"})[1]["ok"] is True
    assert not (home / "themes" / "my-frost").exists() and any((home / "trash").iterdir())   # kept, not erased


def test_studio_media_upload_and_library_offline(studio, home):
    code, out = studio.call("/api/theme/asset?id=cloud-nine&name=My%20Clip.exe", b"MZ")
    assert out["ok"] is False
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    out = studio.call("/api/theme/asset?id=cloud-nine&name=My%20Pic.PNG", png)[1]
    assert out == {"ok": True, "file": "assets/my-pic.png", "type": "image"}
    assert (home / "themes" / "cloud-nine" / "assets" / "my-pic.png").read_bytes() == png
    paths.write_json(home / "config.json", {"hub_url": "http://127.0.0.1:9"})
    lib = studio.call("/api/library")[1]
    assert lib["reachable"] is False and lib["themes"] == {}
    assert studio.call("/api/library/push", {"id": "cloud-nine"})[1]["ok"] is False
    assert studio.call("/api/library/record", {"serial": "bad serial!"})[1]["ok"] is False
    prof = {"lighting": {"zones": [{"device": "B", "zone": "Z", "role": "skip", "leds": 12, "reverse": False}], "white_balance": [1, 1, 0.8]}}
    assert studio.call("/api/build/profile", prof)[1]["ok"]
    assert paths.read_json(home / "build.json", {})["lighting"]["white_balance"] == [1, 1, 0.8]


# ---------------- the owner's own theme: one video or picture, one light colour ----------------
def _finished(client, made):
    assert made.get("ok") and made.get("job"), made
    for _ in range(600):
        job = client.call("/api/job/" + made["job"])[1]
        if job["state"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("the job never finished")


def _png(color=(20, 60, 200)) -> bytes:
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (320, 180), color).save(buf, "PNG")
    return buf.getvalue()


def test_owner_makes_a_theme_from_a_picture_with_any_of_the_pcs_colours(owner, home):
    st = owner.call("/api/state")[1]
    colours = {c["color"] for c in st["palette"]}
    assert {"#FFFFFF", "#0004FF", "rainbow"} <= colours and all(c["name"] for c in st["palette"])     # every look's colour, installed or not
    job = _finished(owner, owner.call("/api/theme/make?name=Blue%20%20Room&file=shot.PNG&color=%231438ff", _png())[1])
    assert job["state"] == "done" and job["result"] == {"id": "blue-room"}
    t = load_theme(home / "themes" / "blue-room")
    assert t.name == "Blue Room" and t.data["tags"] == ["custom"] and t.lighting == {"effect": "static", "colors": ["#1438FF"], "speed": 0.4}
    assert t.screen["background"] == {"type": "image", "file": "assets/picture.jpg"}
    assert t.screen["overlay"]["layout"] == "gauges" and t.screen["overlay"]["accent"] == "#1438FF"   # readouts like this PC's own themes
    assert not list((home / "incoming").iterdir())                                       # the upload is not kept twice
    row = next(r for r in owner.call("/api/state")[1]["themes"] if r["id"] == "blue-room")
    assert row["custom"] is True and row["light"]["color"] == "#1438FF"
    assert owner.call("/api/frame/blue-room?w=120&h=240", raw=True)[1][:2] == b"\xff\xd8"
    # the same name again gets its own folder; the colour cycle is a colour too
    job = _finished(owner, owner.call("/api/theme/make?name=Blue%20Room&file=b.jpg&color=rainbow", _png())[1])
    assert job["result"] == {"id": "blue-room-2"}
    assert load_theme(home / "themes" / "blue-room-2").lighting["hue_cycle"] == 12
    assert owner.call("/api/active", {"id": "blue-room-2"})[0] == 200 and paths.get_state()["active_theme"] == "blue-room-2"


def test_owner_theme_refuses_what_it_cannot_use_and_removes_only_its_own(owner, home):
    before = {p.name for p in (home / "themes").iterdir()}
    assert owner.call("/api/theme/make?name=X&file=a.png&color=%23FFFFFF", _png(), token=False)[0] == 401
    for query, body, why in (("name=X&file=virus.exe&color=%23FFFFFF", b"MZ" * 40, "can't use"),
                             ("name=X&file=a.png&color=red", _png(), "light color"),
                             ("name=X&file=a.png&color=%23FFFFFF", b"not a picture at all", "couldn't read")):
        job = _finished(owner, owner.call("/api/theme/make?" + query, body)[1])
        assert job["state"] == "error" and why in job["log"], job
    assert {p.name for p in (home / "themes").iterdir()} == before and not list((home / "incoming").iterdir())
    assert owner.call("/api/theme/remove", {"id": "sakura-drift"})[1]["ok"] is False     # came with the PC: stays
    assert (home / "themes" / "sakura-drift" / "theme.json").is_file()
    made = _finished(owner, owner.call("/api/theme/make?name=Mine&file=a.png&color=%23FFC61A", _png())[1])["result"]["id"]
    assert owner.call("/api/active", {"id": made})[0] == 200
    assert owner.call("/api/theme/remove", {"id": made})[1]["ok"] is False               # on the screen right now
    assert owner.call("/api/active", {"id": "glacier-frost"})[0] == 200
    assert owner.call("/api/theme/remove", {"id": made})[1]["ok"] is True
    assert not (home / "themes" / made).exists() and any((home / "trash").iterdir())     # kept in the trash, not erased


def test_a_refused_upload_still_gets_its_answer(owner):
    """A request without the window's token is answered 401 even when its file arrives after the server has
    read the headers: the server reads the file away first, or Windows would cut the answer off with it."""
    import socket
    body = b"x" * 4000
    for _ in range(5):
        with socket.create_connection(("127.0.0.1", owner.server.server_address[1]), timeout=5) as s:
            s.sendall(b"POST /api/theme/make?name=X&file=a.png&color=%23FFFFFF HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                      b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n")
            time.sleep(0.05)
            s.sendall(body)
            time.sleep(0.05)
            got = b""
            while chunk := s.recv(65536):
                got += chunk
        assert got.split(b"\r\n")[0].endswith(b" 401 Unauthorized") and b"please use the RigTheme window" in got


def _row(client, theme_id):
    return next(r for r in client.call("/api/state")[1]["themes"] if r["id"] == theme_id)


def test_owner_changes_a_theme_tries_it_first_and_can_go_back(owner, home):
    folder = home / "themes" / "glacier-frost"
    before = json.loads((folder / "theme.json").read_text(encoding="utf-8"))
    row = _row(owner, "glacier-frost")
    assert row["edited"] is False and row["edit"]["text"] == before["screen"]["overlay"]["text"][:7].upper()
    as_it_came = owner.call("/api/frame/glacier-frost?w=120&h=240", raw=True)[1]
    # trying a change draws it and keeps nothing
    change = {"name": "  Ice   Cave ", "text": "#00ff88", "dials": "#FF2A2A"}
    assert owner.call("/api/theme/edit", {"id": "glacier-frost", "preview": True, "change": change})[1]["ok"] is True
    tried = owner.call("/api/frame/~draft?w=120&h=240", raw=True)[1]
    assert tried[:2] == b"\xff\xd8" and tried != as_it_came
    assert json.loads((folder / "theme.json").read_text(encoding="utf-8")) == before and not (folder / "theme.orig.json").exists()
    # saving keeps the theme as it came beside it
    assert owner.call("/api/theme/edit", {"id": "glacier-frost", "change": change})[1] == {"ok": True, "changed": True}
    t = load_theme(folder)
    ov, was = t.screen["overlay"], before["screen"]["overlay"]
    assert t.name == "Ice Cave" and t.version == before["version"] + 1 and t.id == "glacier-frost"
    assert ov["text"] == "#00FF88" and ov["accent"] == "#FF2A2A" and ov["layout"] == was["layout"]
    assert ov["label"][:7] == "#00FF88" and ov["label"][7:] == (was.get("label") or "")[7:9] or ov["label"] == "#00FF88EB"
    assert ov["track"][:7] == "#FF2A2A" and len(ov["track"]) == 9
    assert json.loads((folder / "theme.orig.json").read_text(encoding="utf-8")) == before
    row = _row(owner, "glacier-frost")
    assert row["edited"] is True and row["name"] == "Ice Cave" and row["edit"]["dials"] == "#FF2A2A"
    assert {r["id"] for r in owner.call("/api/state")[1]["themes"]} == {"glacier-frost", "sakura-drift"}    # the kept copy is no theme
    # a second change keeps the FIRST version, not the one in between; saving nothing changes nothing
    assert owner.call("/api/theme/edit", {"id": "glacier-frost", "change": {"name": "Ice"}})[1]["changed"] is True
    assert owner.call("/api/theme/edit", {"id": "glacier-frost", "change": {"name": "Ice"}})[1]["changed"] is False
    assert json.loads((folder / "theme.orig.json").read_text(encoding="utf-8")) == before
    # and back
    assert owner.call("/api/theme/restore", {"id": "glacier-frost"})[1]["ok"] is True
    assert json.loads((folder / "theme.json").read_text(encoding="utf-8")) == before and not (folder / "theme.orig.json").exists()
    assert owner.call("/api/theme/restore", {"id": "glacier-frost"})[1]["ok"] is False
    assert _row(owner, "glacier-frost")["edited"] is False


def test_owner_puts_their_own_picture_on_a_theme_and_places_it(owner, home):
    folder = home / "themes" / "sakura-drift"
    before = json.loads((folder / "theme.json").read_text(encoding="utf-8"))
    first = _finished(owner, owner.call("/api/theme/media?id=sakura-drift&file=mine.PNG", _png())[1])
    assert first["state"] == "done", first
    bg = first["result"]["background"]
    assert bg["type"] == "image" and re.fullmatch(r"assets/own-[0-9a-f]{8}\.jpg", bg["file"]) and (folder / bg["file"]).is_file()
    assert json.loads((folder / "theme.json").read_text(encoding="utf-8")) == before            # nothing shows it until it is saved
    change = {"background": bg, "focus": [0.2, 7], "zoom": 1.5}
    assert owner.call("/api/theme/edit", {"id": "sakura-drift", "change": change})[1]["changed"] is True
    t = load_theme(folder)
    assert t.screen["background"] == {"type": "image", "file": bg["file"], "focus": [0.2, 1.0], "zoom": 1.5}
    assert t.screen["overlay"] == before["screen"]["overlay"] and t.lighting == before["lighting"]
    assert owner.call("/api/frame/sakura-drift?w=120&h=240", raw=True)[1][:2] == b"\xff\xd8"
    assert _row(owner, "sakura-drift")["edit"] == {**_row(owner, "sakura-drift")["edit"], "media": True, "focus": [0.2, 1.0], "zoom": 1.5}
    # a second picture replaces the first, whose file goes; one tried and never saved goes at the next save too
    second = _finished(owner, owner.call("/api/theme/media?id=sakura-drift&file=two.jpg", _png((200, 30, 30)))[1])["result"]["background"]
    stray = _finished(owner, owner.call("/api/theme/media?id=sakura-drift&file=three.jpg", _png())[1])["result"]["background"]
    assert owner.call("/api/theme/edit", {"id": "sakura-drift", "change": {"background": second}})[1]["changed"] is True
    assert sorted(f.name for f in (folder / "assets").glob("own-*")) == [second["file"].split("/")[1]]
    assert not (folder / stray["file"]).exists()
    # going back takes the owner's picture away with it
    assert owner.call("/api/theme/restore", {"id": "sakura-drift"})[1]["ok"] is True
    assert json.loads((folder / "theme.json").read_text(encoding="utf-8")) == before and not list((folder / "assets").glob("own-*"))
    assert not list((home / "incoming").iterdir())


def test_readouts_follow_the_lights_until_the_owner_picks_colours(owner, home):
    """Themes ship with the clock and dials toned from the light colour (the gpu layout's rule). Picking own
    colours switches that rule off for the theme; switching it back on restores it."""
    from rigtheme.cli import main
    assert main(["install", "ink-dragons"]) == 0
    folder = home / "themes" / "ink-dragons"
    assert _row(owner, "ink-dragons")["edit"]["match"] is True and _row(owner, "glacier-frost")["edit"]["match"] is False
    ruled = owner.call("/api/frame/ink-dragons?w=480&h=116", raw=True)[1]
    own = {"match": False, "text": "#FF2A2A", "dials": "#00FF88"}
    assert owner.call("/api/theme/edit", {"id": "ink-dragons", "change": own})[1]["changed"] is True
    ov = load_theme(folder).screen["overlay"]
    assert ov["contrast"] == "off" and ov["text"] == "#FF2A2A" and ov["accent"] == "#00FF88" and ov["layout"] == "gpu"
    assert _row(owner, "ink-dragons")["edit"]["match"] is False
    picked = owner.call("/api/frame/ink-dragons?w=480&h=116", raw=True)[1]
    from PIL import Image
    import io
    raw = Image.open(io.BytesIO(picked)).convert("RGB").tobytes()
    red = sum(1 for i in range(0, len(raw), 3) if raw[i] > 200 and raw[i + 1] < 90 and raw[i + 2] < 90)
    assert picked != ruled and red > 40                                                               # a red clock is on the screen
    assert owner.call("/api/theme/edit", {"id": "ink-dragons", "change": {"match": True}})[1]["changed"] is True
    assert load_theme(folder).screen["overlay"]["contrast"] == "auto" and _row(owner, "ink-dragons")["edit"]["match"] is True


def test_theme_changes_are_checked(owner, home):
    folder = home / "themes" / "glacier-frost"
    before = (folder / "theme.json").read_bytes()
    assert owner.call("/api/theme/edit", {"id": "glacier-frost", "change": {"name": "X"}}, token=False)[0] == 401
    (home / "themes" / "sakura-drift" / "assets").mkdir(exist_ok=True)
    (home / "themes" / "sakura-drift" / "assets" / "own-0123abcd.jpg").write_bytes(_png())
    for theme_id, change, why in (
            ("glacier-frost", {"name": "   "}, "name"),
            ("glacier-frost", {"text": "red"}, "color"),
            ("glacier-frost", {"dials": "#12345"}, "color"),
            ("glacier-frost", {"background": {"type": "image", "file": "assets/own-0123abcd.jpg"}}, "picture not found"),     # another theme's file
            ("glacier-frost", {"background": {"type": "image", "file": "../sakura-drift/assets/own-0123abcd.jpg"}}, "picture not found"),
            ("glacier-frost", {"background": {"type": "video", "file": "theme.json"}}, "picture not found"),
            ("no-such-theme", {"name": "X"}, "theme not found"),
            ("../glacier-frost", {"name": "X"}, "theme not found")):
        for preview in (True, False):
            got = owner.call("/api/theme/edit", {"id": theme_id, "change": change, "preview": preview})[1]
            assert got["ok"] is False and why in got["errors"][0], (theme_id, change, got)
    job = _finished(owner, owner.call("/api/theme/media?id=glacier-frost&file=virus.exe", b"MZ" * 40)[1])
    assert job["state"] == "error" and "can't use" in job["log"]
    job = _finished(owner, owner.call("/api/theme/media?id=nope&file=a.png", _png())[1])
    assert job["state"] == "error" and "theme not found" in job["log"]
    assert (folder / "theme.json").read_bytes() == before and not (folder / "theme.orig.json").exists()
    assert not list((folder / "assets").glob("own-*")) if (folder / "assets").is_dir() else True
    # what the lights do, the layout and the theme's id are not the editor's to change
    owner.call("/api/theme/edit", {"id": "glacier-frost", "change": {"id": "evil", "lighting": {"effect": "off"}, "tags": ["custom"], "name": "Kept"}})
    t = load_theme(folder)
    assert t.id == "glacier-frost" and t.name == "Kept" and t.lighting == json.loads(before)["lighting"] and "custom" not in t.data.get("tags", [])
    assert owner.call("/api/theme/remove", {"id": "glacier-frost"})[1]["ok"] is False        # still a theme the PC came with


def test_a_theme_the_owner_made_is_changed_in_place(owner, home):
    made = _finished(owner, owner.call("/api/theme/make?name=Mine&file=a.png&color=%23FFC61A", _png())[1])["result"]["id"]
    folder = home / "themes" / made
    new = _finished(owner, owner.call(f"/api/theme/media?id={made}&file=b.png", _png((9, 9, 9)))[1])["result"]["background"]
    assert owner.call("/api/theme/edit", {"id": made, "change": {"name": "Mine 2", "background": new}})[1]["changed"] is True
    assert load_theme(folder).name == "Mine 2" and not (folder / "theme.orig.json").exists()     # theirs from the start: no first version to keep
    assert [f.name for f in (folder / "assets").iterdir()] == [new["file"].split("/")[1]]         # the picture it was made from is gone
    assert _row(owner, made)["edited"] is False and _row(owner, made)["custom"] is True


def test_removing_a_theme_whose_video_is_still_open(owner, home):
    """Windows will not move a folder with an open file in it; the preview may still be playing the theme just left."""
    import os
    if os.name != "nt":
        pytest.skip("only Windows holds a folder by its open files")
    made = _finished(owner, owner.call("/api/theme/make?name=Held&file=a.png&color=%23FFFFFF", _png())[1])["result"]["id"]
    folder = home / "themes" / made
    with open(folder / "assets" / "picture.jpg", "rb"):
        assert owner.call("/api/theme/remove", {"id": made})[1]["ok"] is True
        assert made not in {t["id"] for t in owner.call("/api/state")[1]["themes"]}      # gone from the app at once
        assert folder.is_dir() and len(list((home / "trash").glob("held-*/theme.json"))) == 1
        owner.app.sweep()
        assert folder.is_dir()                                                           # still held: left for later
    again = _finished(owner, owner.call("/api/theme/make?name=Held&file=a.png&color=%23FFFFFF", _png())[1])["result"]["id"]
    assert again == "held-2"                                                             # the name is not reused meanwhile
    owner.app.sweep()
    assert not folder.exists() and len(list((home / "trash").glob("held-*/rest/assets/picture.jpg"))) == 1
    assert len(list((home / "trash").iterdir())) == 1                                    # one copy, not two


def test_owner_makes_a_theme_from_a_video(owner, home, tmp_path):
    import subprocess
    ffmpeg = paths.find_ffmpeg()
    if not ffmpeg:
        pytest.skip("no ffmpeg on this machine")
    clip = tmp_path / "My Clip.mov"
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=2560x1440:rate=30:duration=2",
                    "-f", "lavfi", "-i", "sine=duration=2", "-shortest", "-pix_fmt", "yuv420p", str(clip)], check=True)
    assert owner.call("/api/state")[1]["can_make"] is True
    job = _finished(owner, owner.call("/api/theme/make?name=&file=My%20Clip.mov&color=%2345C4FF", clip.read_bytes())[1])
    assert job["state"] == "done" and job["result"] == {"id": "my-clip"}                 # no name given: the file's
    t = load_theme(home / "themes" / "my-clip")
    bg = t.screen["background"]
    assert bg["type"] == "video" and bg["file"] == "assets/video.mp4" and 1.5 < bg["params"]["loop_seconds"] < 2.5
    info = subprocess.run([ffmpeg, "-hide_banner", "-i", str(home / "themes" / "my-clip" / bg["file"])], capture_output=True, text=True).stderr
    assert "1920x1080" in info and "Audio:" not in info                                  # sized for the screen, no sound
    assert owner.call("/api/frame/my-clip?w=192&h=46", raw=True)[1][:2] == b"\xff\xd8"


def test_skipped_zone_is_left_alone():
    from rigtheme.lighting import LightingRunner, SimLighting
    backend = SimLighting()
    runner = LightingRunner(backend, log=lambda *_: None)
    runner.set_theme({"effect": "static", "colors": ["#FF0000"]},
                     {"zones": [{"device": "Sim Board", "zone": "ARGB 1", "role": "skip"}, {"device": "Sim Board", "zone": "ARGB 2", "role": "strip"}]})
    runner.step(0.0)
    assert list(backend.sent) == [1]


def test_the_built_program_packs_every_file_the_owner_app_serves():
    """A file the owner's app serves but the build leaves out works at the bench and is missing on the customer's PC."""
    from rigtheme.ui.server import HOME_FILES
    spec = (STATIC.parents[2] / "phase2" / "rigtheme.spec").read_text(encoding="utf-8")
    packed = set(re.findall(r'"([\w.-]+\.(?:css|js|html|svg))"', spec))
    assert HOME_FILES | {"home.html"} <= packed, sorted((HOME_FILES | {"home.html"}) - packed)
    assert all((STATIC / name).is_file() for name in packed) and "studio.js" not in packed


def test_editing_a_theme_happens_on_the_page_under_the_preview_which_shows_each_change(owner, home):
    """Edit theme is a part of the page, not a window over it: the preview above shows every change, drawn with
    the light colour being tried, and a lever that cannot move the picture is told so."""
    html = (STATIC / "home.html").read_text(encoding="utf-8")
    at = [html.index(mark) for mark in ('id="screen"', 'id="edit"', '<section class="editor" id="editor"', 'id="tray"', 'id="colors"', 'id="fx"')]
    assert at == sorted(at) and "<dialog class=\"maker editor" not in html
    for words in ("Left / right", "Up / down", "Zoom", 'id="ed-cancel"', 'id="ed-save"', 'id="ed-name"'):
        assert words in html, words
    assert 'popover: "manual"' in (STATIC / "common.js").read_text(encoding="utf-8")       # tips show over an open dialog too
    # the clock of a theme that matches its lights is drawn in the colour being tried
    assert owner.call("/api/readouts", {"shown": ["time", "gpu"]})[1]["ok"] is True          # the readouts every theme can match
    def tried(color):
        got = owner.call("/api/theme/edit", {"id": "glacier-frost", "preview": True, "change": {"match": True}, "color": color})[1]
        assert got["ok"] is True and got["room"] == [False, False]                          # a drawn background has nothing to slide
        return owner.call("/api/frame/~draft?w=120&h=240", raw=True)[1]
    assert tried("#FF2A2A") != tried("#45C4FF")
    # and once kept, the picture in the app follows the owner's light colour, as the screen on the PC does
    assert owner.call("/api/theme/edit", {"id": "glacier-frost", "change": {"match": True}})[1]["changed"] is True
    plain = owner.call("/api/frame/glacier-frost?w=120&h=240", raw=True)[1]
    assert owner.call("/api/style", {"theme": "glacier-frost", "color": "#FF2A2A"})[1]["ok"] is True
    assert owner.call("/api/frame/glacier-frost?w=120&h=240&k=%23FF2A2A", raw=True)[1] != plain
    # a picture slides only where it is larger than the screen: zoomed in, both ways
    bg = _finished(owner, owner.call("/api/theme/media?id=sakura-drift&file=mine.PNG", _png())[1])["result"]["background"]
    room = lambda change: owner.call("/api/theme/edit", {"id": "sakura-drift", "preview": True, "change": {"background": bg, **change}})[1]["room"]
    from PIL import Image
    with Image.open(home / "themes" / "sakura-drift" / bg["file"]) as im:
        wider = (im.width / im.height) > (480 / 960)                                          # the test home has the tall screen
    assert room({}) == [wider, not wider] and room({"zoom": 1.5}) == [True, True]


def test_the_app_offers_exactly_the_styles_the_lights_can_run(owner):
    """The row of effects is built from what the lighting engine says it can run, so the app never shows a
    style the lights cannot do; Colour cycle and Rainbow have their name, icon and place ready."""
    from rigtheme.lighting import CHOICES
    assert owner.call("/api/state")[1]["choices"] == list(CHOICES)
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    row = re.findall(r'"(\w+)"', re.search(r"const STYLES = \[([^\]]+)\]", js).group(1))
    assert set(CHOICES) <= set(row) and row[:4] == ["breathing", "pulse", "static", "rotate"]
    table = js[js.index("const FX = {"):js.index("};", js.index("const FX = {"))]
    for key, name in (("cycle", "Color cycle"), ("rainbow", "Rainbow")):
        assert key in row and re.search(rf'\b{key}: \["fx-[a-z]+", "{name}"', table), key
    assert 'OWN_COLOURS = ["cycle", "rainbow"]' in js                                  # the colour row rests while one is on


def test_what_the_review_found_stays_fixed(owner, home):
    """A second theme of the same name says so in its name, a speed tried and cancelled leaves nothing behind,
    a size that is not a number is answered rather than dropped, and the page hears whether weather has come."""
    assert _finished(owner, owner.call("/api/theme/make?name=Beach&file=a.png&color=%231438ff", _png())[1])["result"] == {"id": "beach"}
    assert _finished(owner, owner.call("/api/theme/make?name=beach&file=b.png&color=%231438ff", _png())[1])["result"] == {"id": "beach-2"}
    assert load_theme(home / "themes" / "beach-2").name == "beach 2"                     # told apart on the ribbon
    assert owner.call("/api/style", {"theme": "glacier-frost", "speed": 70})[1]["style"] == {"speed": 70}
    assert owner.call("/api/style", {"theme": "glacier-frost", "speed": ""})[0] == 200  # cancelled: the theme's own speed again
    assert "glacier-frost" not in owner.call("/api/state")[1]["styles"]
    assert owner.call("/api/style", {"theme": "glacier-frost", "color": "#FF2A2A", "speed": 70})[0] == 200
    assert owner.call("/api/style", {"theme": "glacier-frost", "speed": ""})[0] == 200
    assert owner.call("/api/state")[1]["styles"]["glacier-frost"] == {"color": "#FF2A2A"}     # only the speed goes
    assert owner.call("/api/frame/glacier-frost?w=abc&h=92", raw=True)[0] == 400
    assert owner.call("/api/state")[1]["weather_ready"] is False                         # no weather has arrived on a new PC


def test_each_theme_keeps_its_own_brightness(owner, home):
    """The owner chose it on 2026-12-15: a lever moved on one theme leaves the other themes as they were, the
    page gets every theme's levels (it shows a theme before the PC has reached it), and "" hands a level back."""
    paths.write_json(home / "state.json", {**paths.get_state(), "screen_brightness": 60})      # as set before this version
    st = owner.call("/api/state")[1]
    assert st["active"] == "glacier-frost" and st["settings"]["screen_brightness"] == 60 and st["settings"]["light_brightness"] == 100
    assert st["levels"] == {"screen": 60, "light": 100, "themes": {}}
    assert owner.call("/api/settings", {"theme": "glacier-frost", "screen_brightness": 30, "light_brightness": 45})[0] == 200
    assert owner.call("/api/settings", {"theme": "sakura-drift", "light_brightness": 80})[0] == 200    # one that is not showing
    st = owner.call("/api/state")[1]
    assert st["settings"]["screen_brightness"] == 30 and st["settings"]["light_brightness"] == 45
    assert st["levels"] == {"screen": 60, "light": 100, "themes": {"glacier-frost": {"screen": 30, "light": 45}, "sakura-drift": {"light": 80}}}
    assert paths.get_state()["screen_brightness"] == 60                                  # the starting level stays
    assert owner.call("/api/active", {"id": "sakura-drift"})[0] == 200
    st = owner.call("/api/state")[1]["settings"]
    assert st["screen_brightness"] == 60 and st["light_brightness"] == 80              # its own light level, the PC's screen level
    assert owner.call("/api/settings", {"light_brightness": 20})[0] == 200               # no theme named: the one showing
    assert paths.get_state()["theme_levels"]["sakura-drift"] == {"light": 20}
    assert owner.call("/api/settings", {"theme": "sakura-drift", "light_brightness": "", "screen_brightness": ""})[0] == 200
    assert "sakura-drift" not in paths.get_state()["theme_levels"]                       # handed back: no row left
    assert owner.call("/api/settings", {"theme": "glacier-frost", "screen_brightness": ""})[0] == 200
    assert paths.get_state()["theme_levels"] == {"glacier-frost": {"light": 45}}
    assert owner.call("/api/settings", {"theme": "no-such-theme", "light_brightness": 10})[1]["ok"] is False
    assert owner.call("/api/settings", {"theme": "glacier-frost", "light_brightness": "bright"})[0] == 400
    assert paths.get_state()["theme_levels"] == {"glacier-frost": {"light": 45}}        # neither left a mark
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    assert "useLevels(st)" in js and 'setLevel("screen"' in js and 'setLevel("light"' in js
    assert "same on every theme" not in js + (STATIC / "home.html").read_text(encoding="utf-8")


def test_ribbon_pictures_are_samples_drawn_once(owner):
    """The owner asked on 2026-12-15: only the preview is live. A theme's small picture (p=1) shows a set time and
    sample readings, so it is drawn once and kept; the page never asks for the row again for the clock. The
    theme's name and details sit inside the preview's box, right under the screen and the lights."""
    url = "/api/frame/glacier-frost?w=384&h=92&t=2"
    sample = owner.call(url + "&p=1", raw=True)[1]
    assert sample[:2] == b"\xff\xd8" and sample != owner.call(url, raw=True)[1]        # 10:10 and sample readings, not now's
    kept = [k for k in owner.app.stills if k[-1]]
    assert len(kept) == 1 and kept[0][8] == 0                                           # no minute in what it is kept under
    owner.app.stills.clear()
    assert owner.call(url + "&p=1", raw=True)[1] == sample                              # drawn again, whenever: the same picture
    owner.app.stills.update({("live", i, None): b"x" for i in range(301)})            # the preview's pictures fill the store
    owner.call("/api/frame/sakura-drift?w=120&h=240&p=1", raw=True)
    assert {k[0] for k in owner.app.stills} == {"glacier-frost", "sakura-drift"}        # those go, the samples stay
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    assert "&p=1" in js and "fiveMin" not in js and "--glow" in js
    html = (STATIC / "home.html").read_text(encoding="utf-8")
    hero = html[html.index('class="hero"'):html.index("</section>")]
    assert hero.index('id="stage"') < hero.index('id="lights"') < hero.index('id="name"') < hero.index('id="edit"')


def test_help_lives_in_tooltips_only():
    """The pages carry no paragraphs of instructions: help is a data-tip on the control it explains."""
    for name in ("home.html", "studio.html"):
        html = (STATIC / name).read_text(encoding="utf-8")
        assert "<p" not in html and "data-tip=" in html
        loaded = re.findall(r'(?:src|href)="([^"]+)"', html)
        assert loaded and all(u.startswith(("/static/", "data:")) for u in loaded)       # nothing loaded from the internet


def test_owner_app_on_a_pc_without_a_screen_offers_the_boards_own_effects(owner, home):
    paths.write_json(home / "build.json", {"lights_only": True, "lighting": {"board_effects": True, "board_map": {"static": "Static"}}})
    paths.write_json(home / "status.json", {"board_modes": [{"name": "Static", "color": True, "speed": False},
                                                            {"name": "Wave", "color": False, "speed": True}]})
    st = owner.call("/api/state")[1]
    assert st["lights_only"] is True and [m["name"] for m in st["board_modes"]] == ["Static", "Wave"]
    assert all(t["light"]["effect"].startswith("board:") for t in st["themes"])        # each look's style, as the board names it
    assert all("_lighting" not in t for t in st["themes"])
    assert owner.call("/api/style", {"theme": "glacier-frost", "effect": "board:Wave", "speed": 70})[0] == 200
    assert owner.call("/api/state")[1]["styles"]["glacier-frost"]["effect"] == "board:Wave"
    assert owner.call("/api/style", {"theme": "glacier-frost", "effect": "board:<script>"})[1]["style"].get("effect") is None
    first, frame = _lights(owner, "e=board%3AWave&s=70")
    assert first["example"] is True and len(frame["c"]) == len(first["rig"]) == 4     # a board that runs its own effects has no light map
    paths.write_json(home / "build.json", {})
    st = owner.call("/api/state")[1]
    assert st["lights_only"] is False and st["board_modes"] == []
    assert not any(t["light"]["effect"].startswith("board:") for t in st["themes"])


def test_settings_save_over_read_only_files_from_an_install_image(home):
    """Files copied off the install ISO arrive read-only; Windows then refused every save ("Access is denied")."""
    import os
    import stat
    from rigtheme import looks
    home.mkdir(parents=True, exist_ok=True)
    state, tmp = home / "state.json", home / "state.json.tmp"
    state.write_text('{"active_theme": "dragon-oath"}')
    tmp.write_text("{}")                                   # a leftover from an interrupted save, read-only too
    for f in (state, tmp):
        os.chmod(f, stat.S_IREAD)
    assert not os.access(state, os.W_OK)
    looks.set_style("dragon-oath", "board:Breathing", 50, "#00FF00")
    assert paths.get_state()["light_styles"]["dragon-oath"] == {"effect": "board:Breathing", "speed": 50, "color": "#00FF00"}
    assert paths.get_state()["active_theme"] == "dragon-oath" and os.access(state, os.W_OK)
    paths.set_active_theme("sakura-drift")
    assert paths.get_state()["active_theme"] == "sakura-drift"


def test_owner_app_offers_each_part_with_its_own_effects_a_style_of_its_own(owner, home):
    card = {"key": "EVGA Card", "name": "EVGA Card", "kind": "graphics card", "direct": True, "lights": 3,
            "modes": [{"name": "Color Cycle", "color": True, "colors": 7, "speed": True}]}
    assert owner.call("/api/state")[1]["devices"] == []                                # none found: nothing offered
    paths.write_json(home / "status.json", {"devices": [card, "junk"]})
    st = owner.call("/api/state")[1]
    assert st["devices"] == [card] and st["device_styles"] == {}
    code, out = owner.call("/api/device", {"device": "EVGA Card", "effect": "own:Color Cycle", "speed": 60, "colors": ["#ff0000", "#0000ff"]})
    assert code == 200 and out["style"] == {"effect": "own:Color Cycle", "speed": 60, "colors": ["#FF0000", "#0000FF"]}
    assert owner.call("/api/state")[1]["device_styles"]["EVGA Card"]["effect"] == "own:Color Cycle"
    assert owner.call("/api/device", {"device": "EVGA Card", "effect": "", "speed": None, "colors": []})[1]["style"] == {"speed": 60}
    html = (STATIC / "home.html").read_text(encoding="utf-8")
    assert 'id="dvwrap" hidden' in html and 'id="dvpop"' in html                       # hidden until a part is found


# ---------------- the owner app's layout, its dark and light versions, and the lit cable in the light preview ----------------
def test_dark_or_light_follows_windows_until_the_owner_chooses_and_is_remembered(owner, studio):
    page = owner.call("/", raw=True)[1].decode()
    assert '<html lang="en" data-theme="">' in page and "__THEME__" not in page          # nothing chosen: as Windows is
    assert owner.call("/api/state")[1]["settings"]["appearance"] == ""
    assert owner.call("/api/settings", {"appearance": "light"})[0] == 200
    assert paths.get_state()["appearance"] == "light" and paths.get_state()["active_theme"] == "glacier-frost"
    assert owner.call("/api/state")[1]["settings"]["appearance"] == "light"
    assert 'data-theme="light"' in owner.call("/", raw=True)[1].decode()               # on the page before anything is drawn
    assert 'data-theme="light"' in studio.call("/", raw=True)[1].decode()              # Studio wears the same one
    assert owner.call("/api/settings", {"lights_on": False})[0] == 200                 # another setting leaves it alone
    assert paths.get_state()["appearance"] == "light"
    for back in ("", "pink\"><script>"):                                               # as Windows again; junk is never put on the page
        assert owner.call("/api/settings", {"appearance": "dark"})[0] == 200
        assert owner.call("/api/settings", {"appearance": back})[0] == 200
        assert "appearance" not in paths.get_state()
        assert '<html lang="en" data-theme="">' in owner.call("/", raw=True)[1].decode()


def test_light_preview_shows_a_lit_cable_drawn_by_the_code_that_drives_a_real_one(owner, monkeypatch):
    # The example rig lost its strimer on 2026-12-21 (the owner: "it doesnt have a strimer"); a rig with one still
    # draws it with the code that drives a real one.
    from rigtheme.ui import server
    monkeypatch.setattr(server, "EXAMPLE_RIG", server.EXAMPLE_RIG[:1] + [
        {"zone": "", "leds": 70, "parts": [{"role": "strip", "leds": 70, "lanes": 5}]}] + server.EXAMPLE_RIG[1:])
    first, frame = _lights(owner, "e=static&c=%2345C4FF")
    cable = first["rig"][3]
    assert cable["kind"] == "cable" and cable["lanes"] == 5 and len(frame["c"][3]) == 70
    assert all(len(set(fan)) == 1 for fan in frame["c"][:3])                           # steady: the fans hold one colour
    assert len(set(frame["c"][3])) > 1 and "#000000" not in frame["c"][3]              # the cable is lit, with its slow sway along it
    for effect in ("breathing", "pulse", "rotate", "cycle", "rainbow"):
        lit = _lights(owner, f"e={effect}&c=%2345C4FF")[1]["c"][3]
        assert len(lit) == 70 and any(c != "#000000" for c in lit), effect            # every effect lights the cable


def test_lights_preview_draws_every_fan_strip_cable_and_part_this_pc_has(owner, home):
    """The picture under the screen is this PC's own lights: one ring for each fan, each light strip, each lit
    cable and each part with lights of its own, from the build's light map and what the lighting server found."""
    from rigtheme import paths
    from rigtheme.ui.server import light_rig, rig_frame
    first, _ = _lights(owner)
    assert first["example"] is True and all("example" in p["note"].lower() for p in first["rig"])   # no map: it says so
    card = {"key": "EVGA Card", "name": "EVGA Card", "kind": "graphics card", "direct": True, "lights": 3,
            "modes": [{"name": "Rainbow Wave", "color": False, "colors": 0, "speed": True}]}
    zones = [{"device": "Board", "zone": "Header 1", "leds": 60, "role": "fans", "lanes": 5},
             {"device": "Board", "zone": "Header 2", "leds": 100, "role": "fans", "parts": [
                 {"role": "fans", "start": 0, "leds": 8}, {"role": "strip", "start": 8, "leds": 30, "lanes": 3}]},
             {"device": "Board", "zone": "Header 3", "leds": 300, "role": "strip"},
             {"device": "Board", "zone": "Header 4", "leds": 20, "role": "skip"}]
    paths.write_json(home / "build.json", {"lighting": {"zones": zones}})
    paths.write_json(home / "status.json", {"theme": "glacier-frost", "devices": [card]})
    first, frame = _lights(owner, "e=static&c=%2345C4FF")
    rig = first["rig"]
    assert first["example"] is False
    assert [p["kind"] for p in rig] == ["fan"] * 6 + ["cable", "strip", "card"]        # five fans in a chain, one more, a cable, a strip, the card
    assert [p["name"] for p in rig[:6]] == [f"Fan {i} of 6" for i in range(1, 7)] and rig[0]["note"] == "12 lights\nLight header: Header 1"
    assert rig[6]["name"] == "Strimer" and rig[6]["what"] == "cable" and rig[6]["lanes"] == 3 and rig[6]["note"] == "3 light guides of 10 lights each\nLight header: Header 2"
    assert rig[7]["note"] == "300 lights\nLight header: Header 3" and len(frame["c"][7]) == 80     # a long header is not drawn light for light
    # the few words drawn under each picture: which fan, which cable, what kind of part
    assert [p["label"] for p in rig] == [f"Fan {i}" for i in range(1, 7)] + ["Strimer", "Light strip", "Graphics card"]
    assert rig[8]["name"] == "EVGA Card" and rig[8]["note"] == "Graphics card, 3 lights. It does what the other lights do"
    assert [len(c) for c in frame["c"][:7]] == [12] * 5 + [8, 30] and set(frame["c"][8]) == {"#45C4FF"}
    # The part's own style on this look: the picture shows the part running it, the fans as before.
    assert owner.call("/api/device", {"device": "EVGA Card", "effect": "own:Rainbow Wave"})[0] == 200
    first, frame = _lights(owner, "e=static&c=%2345C4FF")
    assert first["rig"][8]["note"] == "Graphics card, 3 lights. It runs its own effect, Rainbow Wave"
    assert len(set(frame["c"][8])) == 3 and set(frame["c"][0]) == {"#45C4FF"}
    # A hub repeats one signal on every fan, and a cable is not always a run of its own: the map's "picture"
    # says what the eye sees, each entry a window onto one header's lights.
    picture = [{"kind": "fan", "zone": "Header 2", "start": 0, "leds": 8, "count": 4},
               {"kind": "cable", "zone": "Header 2", "start": 8, "leds": 30, "lanes": 3, "name": "24-pin cable"},
               {"kind": "strip", "zone": "Header 9"}, {"kind": "disco ball", "zone": "Header 2"}]
    rig = light_rig({"zones": zones, "picture": picture}, [card])
    assert [(w["kind"], w["name"]) for w in rig["shown"]] == [("fan", f"Fan {i} of 4") for i in range(1, 5)] + [("cable", "24-pin cable"), ("card", "EVGA Card")]
    colours = rig_frame(rig, {"effect": "rotate", "colors": ["#FF0000"], "speed": 0.5}, {}, 1.0)
    assert colours[0] == colours[3] and len(colours[0]) == 8 and len(colours[4]) == 30 # the four fans show the same lights
    # A part the light map already covers is drawn there, not twice; a board that runs its own effects has no map.
    assert [w["kind"] for w in light_rig({"zones": zones}, [{**card, "name": "Board"}])["shown"]].count("card") == 0
    assert light_rig({"zones": zones, "board_effects": True})["example"] is True
    js = (STATIC / "common.js").read_text(encoding="utf-8")
    assert "tipchange" in js and "rigchange" in js and "drawRig" not in js             # each one names itself under the pointer


def test_owner_app_is_laid_out_screen_first_then_the_theme_its_ribbon_the_levers_and_the_effects():
    html = (STATIC / "home.html").read_text(encoding="utf-8")
    order = ['id="screen"', 'id="name"', 'id="f-color"', 'id="f-fx"', 'id="f-speed"', 'id="edit"',        # preview, then what runs, then Edit
             'id="tray"', 'id="power"', 'id="colors"', 'id="lb"', 'id="ls"', 'id="fx"', 'id="wheel"']
    at = [html.index(mark) for mark in order]
    assert at == sorted(at), [m for m, a, b in zip(order, at, sorted(at)) if a != b]
    assert 'id="wh-disc"' in html and 'id="wh-hex"' in html                            # the wheel, and the colour's number
    assert 'id="mode"' in html and 'id="mode"' in (STATIC / "studio.html").read_text(encoding="utf-8")
    js, common = (STATIC / "home.js").read_text(encoding="utf-8"), (STATIC / "common.js").read_text(encoding="utf-8")
    drawn = set(re.findall(r'"(fx-[a-z0-9]+)":', common))
    assert set(re.findall(r'"(fx-[a-z0-9]+)"', js)) <= drawn, "an effect names an icon nobody drew"
    from rigtheme.lighting import CHOICES
    table = js[js.index("const FX = {"):js.index("};", js.index("const FX = {"))]
    assert all(re.search(rf'\b{c}: \["fx-', table) for c in CHOICES), "every style the owner can pick has its own icon"
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert ':root[data-theme="dark"]' in css and "prefers-color-scheme: dark" in css and ':root:not([data-theme="light"])' in css


def test_a_pc_with_no_screen_offers_any_color_in_its_row_of_colors():
    """Owner, 2026-12-20, on a lights-only PC: "the ability to choose your own color (via the color picker wheel
    with the hex number) is gone". It was only out of sight, in the Lights panel. The row of colors at the top
    now ends with Any color, which opens the same wheel; a named color always gives that color back."""
    js, css = (STATIC / "home.js").read_text(encoding="utf-8"), (STATIC / "app.css").read_text(encoding="utf-8")
    looks = js[js.index("function renderLooks()"):js.index("// ---- parts with light effects of their own")]
    assert 'id: "anyl"' in looks and "pickAny(any)" in looks
    assert "st.lights_only" not in looks.split('id: "anyl"')[0].splitlines()[-2]      # on every PC since 2026-12-22
    assert 'setStyle({ color: "" })' in looks                                         # a named color takes the owner's own off
    wheel = js[js.index("function pickAny(anchor)"):js.index("// ---- the colour wheel")]
    assert "openWheel(anchor" in wheel and "setStyle({ color: c })" in wheel
    assert js.count("pickAny(any)") == 2                                              # the panel's wheel button and the row's item: one wheel
    mark = js[js.index("function markLooks()"):js.index("function renderLooks()")]
    assert "b === any ? mine" in mark and "now.own.color" in mark                     # only one item in the row is on
    assert ".lightsonly .looks .look.anyl::before" in css and "body:not(.lightsonly) .looks .look.anyl" in css
    # the Lights panel keeps its colors too, screen or not (the owner, 2026-12-22: "all the effects are for fans, not for
    # the screen"); tests/test_screen_or_not.py holds that rule for every light control
    assert ".lightsonly #colors .look { display: none; }" not in css


def test_a_looks_board_effect_is_shown_under_the_boards_own_name_for_it(owner, home):
    """A board that calls breathing "Pulse" has no Breathing button: the look's effect is shown as the one it runs."""
    paths.write_json(home / "build.json", {"lights_only": True, "lighting": {"board_effects": True,
                                           "board_map": {"gradient": "Breathing", "wave": "Spectrum"}}})
    paths.write_json(home / "status.json", {"board_modes": [{"name": "Pulse", "color": True, "colors": 1, "speed": True}, "junk",
                                                            {"name": "Color Cycle", "color": False, "colors": 0, "speed": True}]})
    shown = {t["id"]: t["light"]["effect"] for t in owner.call("/api/state")[1]["themes"]}
    assert shown == {"glacier-frost": "board:Pulse", "sakura-drift": "board:Color Cycle"}
    paths.write_json(home / "status.json", {"board_modes": [{"name": "Wave", "color": False, "speed": True}]})
    shown = {t["id"]: t["light"]["effect"] for t in owner.call("/api/state")[1]["themes"]}
    assert shown == {"glacier-frost": "board:Breathing", "sakura-drift": "board:Spectrum"}     # none of that family: the name as planned

# ---------------- Add a lit part ----------------
BOARD_ZONES = [{"device": "Board", "zone": "Header 1", "leds": 36, "role": "fans", "lanes": 3},
               {"device": "Board", "zone": "Header 2", "leds": 100, "role": "strip", "parts": [{"role": "strip", "start": 0, "leds": 32}]}]
BOARD_HEADERS = [{"device": "Board", "zone": "Header 1", "leds": 36, "max": 120, "mapped": 36},
                 {"device": "Board", "zone": "Header 2", "leds": 100, "max": 120, "mapped": 32},
                 {"device": "Board", "zone": "RGB Header", "leds": 1, "max": 1, "mapped": 0}]


def test_owner_adds_a_lit_part_step_by_step(owner, home):
    """The owner decided on 2026-12-15 to build it: a fan, lit cable or light strip plugged into a light header is
    set up in the app itself. The PC's own lights answer each step (state.json "light_walk", shown by the agent
    and dropped by itself when the window stops saying it is there), and the part then is in the picture."""
    paths.write_json(home / "build.json", {"lighting": {"zones": BOARD_ZONES}})
    paths.write_json(home / "status.json", {"headers": BOARD_HEADERS})
    lit = owner.call("/api/state")[1]["lit"]
    assert lit["headers"] == BOARD_HEADERS and lit["parts"] == [] and lit["news"] == [] and lit["map"] is True
    # the header lights up, then the part with its last light red, then the running dot
    now = time.time()
    code, out = owner.call("/api/lit/walk", {"device": "Board", "zone": "Header 2", "mode": "header", "start": 0, "leds": 500})
    walk = paths.get_state()["light_walk"]
    assert code == 200 and walk["mode"] == "header" and walk["leds"] == 120 and now <= walk["at"] <= walk["until"] <= now + 20   # held to the header
    paths.write_json(home / "state.json", {**paths.get_state(), "light_walk": {**walk, "until": time.time() + 3}})
    assert owner.call("/api/lit/walk", {"keep": True})[1]["live"] is True
    assert paths.get_state()["light_walk"]["until"] > time.time() + 8                   # the window is still there: pushed on
    assert owner.call("/api/lit/walk", {"device": "Board", "zone": "Header 2", "mode": "count", "start": 32, "leds": 12})[0] == 200
    assert (paths.get_state()["light_walk"]["start"], paths.get_state()["light_walk"]["leds"]) == (32, 12)
    code, out = owner.call("/api/lit/walk", {"device": "Board", "zone": "Header 2", "mode": "film", "start": 32, "leds": 40})
    walk = paths.get_state()["light_walk"]
    assert out["seconds"] == 13.0 and out["lead"] > 0 and walk["at"] > time.time()      # the filmed test starts a moment later
    assert walk["until"] >= walk["at"] + out["seconds"]
    assert owner.call("/api/lit/walk", {"device": "Board", "zone": "No such header", "mode": "count", "leds": 3})[0] == 400
    assert owner.call("/api/lit/walk", {"device": "Board", "zone": "Header 2", "mode": "disco", "leds": 3})[0] == 400
    assert owner.call("/api/lit/stop", {})[0] == 200 and "light_walk" not in paths.get_state()
    assert owner.call("/api/lit/walk", {"keep": True})[1]["live"] is False              # nothing to keep: nothing comes back
    assert "light_walk" not in paths.get_state()
    # the part is kept, and the lights go back to the theme
    owner.call("/api/lit/walk", {"device": "Board", "zone": "Header 2", "mode": "dot", "start": 32, "leds": 12})
    code, out = owner.call("/api/lit/add", {"kind": "fan", "device": "Board", "zone": "Header 2", "start": 32, "leds": 12, "name": "  Top   fan "})
    part = out["part"]
    assert code == 200 and part["name"] == "Top fan" and part["lanes"] == 1 and "light_walk" not in paths.get_state()
    assert paths.get_state()["own_parts"] == [part]
    assert owner.call("/api/lit/add", {"kind": "lamp", "device": "Board", "zone": "Header 2", "leds": 3})[0] == 400
    assert owner.call("/api/lit/add", {"kind": "fan", "device": "Board", "zone": "Elsewhere", "leds": 3})[0] == 400
    lit = owner.call("/api/state")[1]["lit"]
    assert lit["parts"] == [part] and lit["stamp"] and lit["hand"] is False
    first, frame = _lights(owner)
    mine = [(i, r) for i, r in enumerate(first["rig"]) if r["own"]]
    assert len(mine) == 1 and mine[0][1]["own"] == part["id"] and mine[0][1]["kind"] == "fan" and mine[0][1]["label"] == "Top fan"
    assert "Added by you" in mine[0][1]["note"] and "Header 2" in mine[0][1]["note"]
    assert len(frame["c"][mine[0][0]]) == 12 and all(not r["own"] for i, r in enumerate(first["rig"]) if i != mine[0][0])
    # a part on a hub that repeats lights the map already drives is in the picture too, and one more header is drawn
    hub = owner.call("/api/lit/add", {"kind": "strip", "device": "Board", "zone": "Header 1", "start": 0, "leds": 12, "name": "Desk strip"})[1]["part"]
    one = owner.call("/api/lit/add", {"kind": "strip", "device": "Board", "zone": "RGB Header", "start": 5, "leds": 9})[1]["part"]
    assert (one["start"], one["leds"]) == (0, 1)                                        # one colour for everything on it
    first, _ = _lights(owner)
    assert sorted(r["label"] for r in first["rig"] if r["own"]) == ["Desk strip", "Light strip 2", "Top fan"]     # Header 2's own strip is "Light strip 1"
    # taken out again
    assert owner.call("/api/lit/remove", {"id": hub["id"]})[1]["ok"] is True and owner.call("/api/lit/remove", {"id": hub["id"]})[1]["ok"] is False
    assert [p["id"] for p in owner.call("/api/state")[1]["lit"]["parts"]] == [part["id"], one["id"]]


def test_a_board_that_runs_its_own_effects_shows_the_parts_it_was_set_up_with(owner, home):
    """The owner on 2026-12-15, about a PC whose board runs its lights itself and whose preview drew the example:
    "I see wrong parts on the preview list. I think, for PCs we ship with RigTheme, we need to set them up with the
    devices they have, and let users add/update devices after the fact". Such a board has no header to light and
    no part that can be lit alone, so the PC has a list (state.json "own_parts", rows on no header): the builder
    fills it, the owner changes it, and the picture draws it and never the example."""
    from rigtheme import looks
    paths.write_json(home / "build.json", {"lighting": {"board_effects": True, "zones": BOARD_ZONES}})
    lit = owner.call("/api/state")[1]["lit"]
    assert lit["hand"] is True and lit["headers"] == [] and lit["parts"] == [] and lit["stamp"] == "" and lit["most"] == 24
    assert _lights(owner)[0]["example"] is True                                         # nothing listed yet: the example, and it says so
    for _ in range(4):                                                                  # the builder's set-up: the same list
        looks.add_part({"kind": "fan"})
    first, frame = _lights(owner)
    assert first["example"] is False and [(r["kind"], r["label"]) for r in first["rig"]] == [("fan", f"Fan {i}") for i in (1, 2, 3, 4)]
    assert all(r["own"] and "list of parts" in r["note"] and "Added by you" not in r["note"] for r in first["rig"])
    assert [len(c) for c in frame["c"]] == [12] * 4 and len({tuple(c) for c in frame["c"]}) >= 1
    # the owner adds by hand: one part, or several of a kind at once, named and numbered
    code, out = owner.call("/api/lit/add", {"kind": "fan", "name": " CPU   cooler "})
    assert code == 200 and out["part"]["name"] == "CPU cooler" and out["part"]["zone"] == "" and out["parts"] == [out["part"]]
    code, out = owner.call("/api/lit/add", {"kind": "strip", "count": 2, "name": "Case strip"})
    strips = out["parts"]
    assert code == 200 and [p["name"] for p in strips] == ["Case strip 1", "Case strip 2"]
    assert owner.call("/api/lit/add", {"kind": "lamp"})[0] == 400
    # a part gets another name and keeps its place; the picture is told (the stamp changes)
    lit = owner.call("/api/state")[1]["lit"]
    fan, stamp = lit["parts"][0], lit["stamp"]
    assert owner.call("/api/lit/rename", {"id": fan["id"], "name": " Rear  fan "})[1]["ok"] is True
    assert owner.call("/api/lit/rename", {"id": "nope", "name": "x"})[1]["ok"] is False
    lit = owner.call("/api/state")[1]["lit"]
    assert lit["stamp"] != stamp and lit["parts"][0] == {**fan, "name": "Rear fan"}
    # what the PC does not have is taken out
    assert all(owner.call("/api/lit/remove", {"id": p["id"]})[1]["ok"] for p in strips)
    assert [r["label"] for r in _lights(owner)[0]["rig"]] == ["Rear fan", "Fan 1", "Fan 2", "Fan 3", "CPU cooler"]
    # the list has an end
    for _ in range(24 - 5):
        looks.add_part({"kind": "fan"})
    code, out = owner.call("/api/lit/add", {"kind": "fan"})
    assert code == 400 and "Up to 24 parts" in out["errors"][0] and len(paths.get_state()["own_parts"]) == 24
    code, out = owner.call("/api/lit/add", {"kind": "fan", "count": 2})
    assert code == 400 and len(paths.get_state()["own_parts"]) == 24                    # not half of them
    # on a PC whose headers RigTheme drives, parts on no header are not drawn: its picture comes from the lights
    paths.write_json(home / "build.json", {"lighting": {"zones": BOARD_ZONES}})
    paths.write_json(home / "status.json", {"headers": BOARD_HEADERS})
    first, _ = _lights(owner)
    assert first["example"] is False and first["rig"] and all(not r["own"] for r in first["rig"])


def test_a_part_lit_by_its_own_controller_is_drawn_gray_on_any_pc(owner, home):
    """Owner, 2026-12-20: a case hub that takes no signal from the board lights its fans and strips itself, and
    the app drew them in the theme's color "as though RigTheme drives them". Such a part is marked (self_lit),
    in the app without the command line; the picture gets it with "self": true and draws it gray. It works on
    a board that runs its own lights and on a PC with a light map alike."""
    from rigtheme import looks
    paths.write_json(home / "build.json", {"lights_only": True, "lighting": {"board_effects": True}})
    code, out = owner.call("/api/lit/add", {"kind": "fan", "count": 3, "self_lit": True})
    assert code == 200 and [p["self_lit"] for p in out["parts"]] == [True, True, True]
    strip = owner.call("/api/lit/add", {"kind": "strip"})[1]["part"]
    assert strip["self_lit"] is False
    first, frame = _lights(owner)
    assert [(r["label"], r["self"]) for r in first["rig"]] == [("Fan 1", True), ("Fan 2", True), ("Fan 3", True), ("Light strip", False)]
    assert first["rig"][0]["note"].startswith("Lit by its own controller, not by RigTheme") and "list of parts" in first["rig"][3]["note"]
    assert len(frame["c"]) == 4                                                    # every picture still gets its run of lights
    # the switch in Parts: on and off, and the picture is told (the stamp changes)
    stamp = owner.call("/api/state")[1]["lit"]["stamp"]
    assert owner.call("/api/lit/self", {"id": strip["id"], "on": True})[1]["ok"] is True
    lit = owner.call("/api/state")[1]["lit"]
    assert lit["stamp"] != stamp and [p["self_lit"] for p in lit["parts"]] == [True] * 4
    assert owner.call("/api/lit/self", {"id": strip["id"], "on": False})[1]["ok"] is True
    assert owner.call("/api/lit/self", {"id": "nope", "on": True})[1]["ok"] is False
    assert [r["self"] for r in _lights(owner)[0]["rig"]] == [True, True, True, False]
    # a PC with a light map: the parts on its headers as before, the marked ones after them; a loose part
    # without the mark is still not drawn there, and a part on a header cannot take the mark
    paths.write_json(home / "build.json", {"lighting": {"zones": BOARD_ZONES}})
    paths.write_json(home / "status.json", {"headers": BOARD_HEADERS})
    first, frame = _lights(owner)
    mine = [r for r in first["rig"] if r["own"]]
    assert first["example"] is False and [r["self"] for r in mine] == [True, True, True]
    drawn = sum(1 for r in first["rig"] if r["what"] == "fan" and not r["own"])                # the map's own fans come first in the count
    assert [r["label"] for r in mine] == [f"Fan {drawn + n}" for n in (1, 2, 3)]
    assert [r["own"] for r in first["rig"]][-3:] == [r["own"] for r in mine] and not any(r["self"] for r in first["rig"][:-3])
    assert len(frame["c"]) == len(first["rig"])
    h = BOARD_HEADERS[0]
    code, out = owner.call("/api/lit/add", {"kind": "cooler", "self_lit": True})   # "None of these" in the header step
    assert code == 200 and out["part"]["self_lit"] is True and out["part"]["zone"] == ""
    on_header = looks.add_part({"kind": "fan", "device": h["device"], "zone": h["zone"], "start": 0, "leds": 4})
    code, out = owner.call("/api/lit/self", {"id": on_header["id"], "on": True})
    assert code == 400 and "run by RigTheme" in out["errors"][0]
    # the page: gray outlines and the words on the plate, the switch in the list, the choice in the header step
    js, common = (STATIC / "home.js").read_text(encoding="utf-8"), (STATIC / "common.js").read_text(encoding="utf-8")
    assert "if (p.self) {" in common and "GRAY: OWN CONTROLLER" in common
    assert 'api("lit/self", { id: p.id, on: !p.self_lit })' in js and "self_lit: !!LT.self" in js and "ltAddOwn" in js


def test_a_cooler_and_the_two_strimers_are_parts_of_their_own(owner, home):
    """The owner on 2026-12-15: "id like to have a cooler as a standalone part. so should strimer be a standalone part
    from case strip or rgb strip. strimers can be GPU and Motherboard". Five kinds: fan, cooler, GPU strimer,
    motherboard strimer, light strip. A cooler is drawn as a ring, a strimer as its light guides."""
    from rigtheme import looks
    from rigtheme.ui.server import PART_WORDS, light_rig
    assert set(looks.PART_KINDS) <= set(PART_WORDS)                                     # every kind the list can hold has its words
    paths.write_json(home / "build.json", {"lighting": {"board_effects": True}})        # a list kept by hand
    for kind in ("fan", "cooler", "gpu_strimer", "board_strimer", "strip"):
        assert owner.call("/api/lit/add", {"kind": kind})[0] == 200, kind
    kept = paths.get_state()["own_parts"]
    first, frame = _lights(owner)
    assert [(r["what"], r["kind"], r["label"]) for r in first["rig"]] == [
        ("fan", "fan", "Fan"), ("cooler", "ring", "Cooler"), ("gpu_strimer", "cable", "GPU strimer"),
        ("board_strimer", "cable", "Motherboard strimer"), ("strip", "strip", "Light strip")]
    assert [r["lanes"] for r in first["rig"]] == [p["lanes"] for p in kept] and kept[1]["lanes"] == 1 and kept[2]["lanes"] > 1
    assert all(frame["c"]) and owner.call("/api/lit/add", {"kind": "cable"})[0] in (200, 400)   # the old word: read as a strimer or refused, never a crash
    # a build map's picture takes the same kinds; an older map's "cable" is still drawn, as a strimer of no sort
    rig = light_rig({"zones": [{"device": "Board", "zone": "H", "leds": 100, "role": "fans"}], "picture": [
        {"kind": "cooler", "zone": "H", "start": 0, "leds": 16, "lanes": 2}, {"kind": "board_strimer", "zone": "H", "start": 16, "leds": 40, "lanes": 4},
        {"kind": "cable", "zone": "H", "start": 56, "leds": 20, "lanes": 2}, {"kind": "lamp", "zone": "H"},
        {"kind": "cable", "zone": "H", "start": 76, "leds": 12, "name": "24-pin cable"}, {"kind": "cable", "zone": "H", "start": 88, "leds": 12, "name": "Graphics card cable"}]})
    assert [(w["what"], w["kind"], w["label"], w["lanes"]) for w in rig["shown"]] == [
        ("cooler", "ring", "Cooler", 1), ("board_strimer", "cable", "Motherboard strimer", 4), ("cable", "cable", "Strimer", 2),
        ("board_strimer", "cable", "24-pin cable", 1), ("gpu_strimer", "cable", "Graphics card cable", 1)]     # an old row with a name is read by it
    # (a builder's map may give a cooler several rings in one chain: one picture still, of its first ring)
    assert rig["shown"][0]["leds"] == 8 and rig["shown"][0]["note"].startswith("16 lights in 2 rings")
    # step by step on a header RigTheme drives: a cooler there is a ring of the lights the owner counted
    for p in kept:
        looks.remove_part(p["id"])
    for p in looks.own_parts():
        looks.remove_part(p["id"])
    paths.write_json(home / "build.json", {"lighting": {"zones": BOARD_ZONES}})
    paths.write_json(home / "status.json", {"headers": BOARD_HEADERS})
    # (in the owner's list a cooler is one ring, whatever is sent: its own fans are fans of their own)
    code, out = owner.call("/api/lit/add", {"kind": "cooler", "device": "Board", "zone": "Header 2", "start": 32, "leds": 16, "lanes": 3, "serpentine": True})
    assert code == 200 and out["part"]["kind"] == "cooler" and out["part"]["lanes"] == 1 and out["part"]["serpentine"] is False
    first, frame = _lights(owner)
    mine = [(i, r) for i, r in enumerate(first["rig"]) if r["own"]]
    assert [(r["what"], r["kind"], r["label"], r["lanes"]) for _, r in mine] == [("cooler", "ring", "Cooler", 1)] and len(frame["c"][mine[0][0]]) == 16
    assert mine[0][1]["note"].startswith("16 lights\nLight header: Header 2")
    js, common = (STATIC / "home.js").read_text(encoding="utf-8"), (STATIC / "common.js").read_text(encoding="utf-8")
    for kind in looks.PART_KINDS:
        assert f"  {kind}: {{ word:" in js, kind                                       # each is a choice in "What"
    assert "  cooler: \"" in common and "Lit cable" not in js + common


def test_new_lit_things_are_noticed_once(owner, home):
    """A motherboard cannot tell what is plugged into a header. What a PC can notice by itself: a part with lights
    of its own that was never there, a header that was never there, or a header with lights nothing uses."""
    card = {"key": "EVGA Card", "name": "EVGA Card", "kind": "graphics card", "direct": True, "lights": 3, "modes": []}
    paths.write_json(home / "build.json", {"lighting": {"zones": BOARD_ZONES}})
    paths.write_json(home / "status.json", {"headers": BOARD_HEADERS[:2], "devices": [card]})
    assert owner.call("/api/state")[1]["lit"]["news"] == []                             # the first look: this is what the PC has
    assert paths.get_state()["seen_lit"]["devices"] == ["EVGA Card"]
    assert owner.call("/api/state")[1]["lit"]["news"] == []
    ram = {"key": "RAM 1", "name": "Vengeance", "kind": "memory", "direct": True, "lights": 10, "modes": []}
    grown = [BOARD_HEADERS[0], {**BOARD_HEADERS[1], "leds": 120}, {"device": "Hub", "zone": "Port 1", "leds": 20, "max": 60, "mapped": 0}]
    paths.write_json(home / "status.json", {"headers": grown, "devices": [card, ram]})
    news = owner.call("/api/state")[1]["lit"]["news"]
    assert [n["what"] for n in news] == ["part", "header", "header"] and news[0]["key"] == "RAM 1" and news[0]["kind"] == "memory"
    assert [(n["device"], n["zone"]) for n in news[1:]] == [("Board", "Header 2"), ("Hub", "Port 1")]
    # while the wizard has the lights a header's length moves about: that is not news
    owner.call("/api/lit/walk", {"device": "Board", "zone": "Header 2", "mode": "count", "leds": 5})
    assert [n["what"] for n in owner.call("/api/state")[1]["lit"]["news"]] == ["part"]
    owner.call("/api/lit/stop", {})
    owner.app.walked = 0.0
    assert owner.call("/api/lit/seen", {})[0] == 200
    assert owner.call("/api/state")[1]["lit"]["news"] == []                             # looked at: said once
    paths.write_json(home / "status.json", {"headers": grown, "devices": [ram]})        # a part that is away for a while
    paths.write_json(home / "status.json", {"headers": grown, "devices": [card, ram]})  # is not new when it is back
    assert owner.call("/api/state")[1]["lit"]["news"] == []
    # a board that only runs its own effects reports no headers: nothing to add, nothing new
    paths.write_json(home / "status.json", {"devices": [card]})
    lit = owner.call("/api/state")[1]["lit"]
    assert lit["headers"] == [] and lit["news"] == []


def _test_film(things, leds, lead=1.3, tail=1.0, noise=2.0):
    """A film of the light test as the phone would have it: [frames, 160, 160] grey, 20 a second. things is
    [(first light, [(x, y) of each of its lights])]: several rows lit by the same light numbers are a hub."""
    import numpy as np
    from rigtheme.lighting import FILM_END, FILM_FLASH, FILM_GAP, FILM_STEP
    from rigtheme.ui import film
    side, fps, rng = film.SIDE, film.FPS, np.random.default_rng(7)
    steps = FILM_FLASH + FILM_GAP
    total = lead + steps + FILM_STEP * leds + FILM_GAP + FILM_END + tail
    yy, xx = np.mgrid[0:side, 0:side].astype(np.float64)
    room = 18 + 10 * np.sin(xx / 23.0) * np.cos(yy / 31.0)
    glow = lambda x, y: 210 * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 1.6 * 1.6))
    frames = np.zeros((int(total * fps), side, side), dtype=np.uint8)
    for f in range(len(frames)):
        t = (f + 0.5) / fps - lead
        if 0 <= t < FILM_FLASH or steps + FILM_STEP * leds + FILM_GAP <= t < steps + FILM_STEP * leds + FILM_GAP + FILM_END:
            on = [p for first, pts in things for i, p in enumerate(pts) if first + i < leds]
        elif steps <= t < steps + FILM_STEP * leds:
            i = int((t - steps) / FILM_STEP)
            on = [pts[i - first] for first, pts in things if 0 <= i - first < len(pts)]
        else:
            on = []
        img = room + rng.normal(0, noise, room.shape)
        for x, y in on:
            img = img + glow(x, y)
        frames[f] = np.clip(img, 0, 255).astype(np.uint8)
    return frames


def test_a_film_of_the_light_test_is_read_by_plain_code():
    """The owner's rule (2026-12-15): the wizard may read a phone film of the light test, but nothing in it may be
    "a claude figuring stuff out". rigtheme.ui.film is arithmetic on the film's pictures and nothing else."""
    import math
    from rigtheme.ui import film
    ring = lambda cx, cy, r, n: [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    line = lambda x0, y0, x1, y1, n: [(x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * i / (n - 1)) for i in range(n)]
    guides = [p for k in range(3) for p in (line(70, 30 + 9 * k, 140, 30 + 9 * k, 8)[::-1] if k % 2 else line(70, 30 + 9 * k, 140, 30 + 9 * k, 8))]
    # a chain: a 12-light fan, then a lit cable of 3 guides folded back and forth, then a strip
    out = film.read_frames(_test_film([(0, ring(35, 45, 22, 12)), (12, guides), (36, line(20, 130, 140, 125, 14))], 60), 60)
    assert out["lights"] == 50 and out["notes"] == []
    assert [(p["kind"], p["start"], p["leds"], p["lanes"], p["serpentine"], p["together"]) for p in out["parts"]] == [
        ("fan", 0, 12, 1, False, 1), ("cable", 12, 24, 3, True, 1), ("strip", 36, 14, 1, False, 1)]
    assert all(len(p["path"]) == p["leds"] and all(0 <= v <= 1 for xy in p["path"] for v in xy) for p in out["parts"])
    # a hub repeats one signal: three fans light up together, and the reader says so
    hub = film.read_frames(_test_film([(0, ring(30, 30, 14, 8)), (0, ring(30, 80, 14, 8)), (0, ring(30, 128, 14, 8))], 24), 24)
    assert [(p["kind"], p["leds"], p["together"]) for p in hub["parts"]] == [("fan", 8, 3)] * 3 and hub["lights"] == 8
    # every light of the test answered: the part may be longer than the test was
    assert "more lights" in " ".join(film.read_frames(_test_film([(0, line(20, 80, 140, 80, 20))], 20), 20)["notes"])
    with pytest.raises(film.FilmError, match="No lights"):
        film.read_frames(_test_film([], 20), 20)                                        # a film of something else
    with pytest.raises(film.FilmError, match="too short"):
        film.read_frames(_test_film([(0, ring(80, 80, 30, 12))], 20)[:40], 20)
    with pytest.raises(film.FilmError, match="no video reader"):
        film.read("", "film.mp4", 20)                                                   # a PC without ffmpeg
    source = (STATIC.parent / "film.py").read_text(encoding="utf-8")
    imports = set(re.findall(r"^(?:from|import)\s+([\w.]+)", source, re.M))
    assert imports == {"__future__", "math", "subprocess", "numpy", "..lighting"}        # no network, no model, nothing learned


def test_a_film_is_read_right_when_the_lights_change_late():
    """The lights are written a few times a second (12 on the Cougar), so a light's turn of 0.2 s starts up to a
    twelfth of a second late, and by a different amount each time. The film here is made from the very sequence the
    agent shows (lighting.walk_colors) held to those writes, on a phone whose clock is a touch off; this timing
    once split the strip into four."""
    import math
    import numpy as np
    from rigtheme.lighting import film_seconds, walk_colors
    from rigtheme.ui import film
    ring = lambda cx, cy, r, n: [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    line = lambda x0, y0, x1, y1, n: [(x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * i / (n - 1)) for i in range(n)]
    cable = line(70, 30, 140, 30, 10) + line(70, 39, 140, 39, 10)[::-1] + line(70, 48, 140, 48, 10)
    things, leds = [(0, ring(35, 45, 22, 12)), (12, cable), (42, line(20, 130, 140, 125, 18))], 70
    side, fps, lead, writes, late, took = film.SIDE, film.FPS, 1.37, 12.0, 7 / 8 / 12, 0.02
    phone = fps * 30 / 29.97                            # a phone's 30 a second is really 29.97: its clock runs a little off
    rng = np.random.default_rng(1)
    yy, xx = np.mgrid[0:side, 0:side].astype(np.float64)
    room = 18 + 10 * np.sin(xx / 23.0) * np.cos(yy / 31.0)
    glow = {(first + i): 210 * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 1.6 * 1.6))
            for first, pts in things for i, (x, y) in enumerate(pts)}
    frames = np.zeros((int((lead + film_seconds(leds) + 1.0) * phone), side, side), dtype=np.uint8)
    for f in range(len(frames)):
        img = room.copy()
        for sub in range(6):                                # the phone gathers light for the whole frame
            t = (f + (sub + 0.5) / 6) / phone - lead - took
            t = late + math.floor((t - late) * writes) / writes        # the moment the lights were last written for
            for i, c in enumerate(walk_colors("film", leds, 0, leds, 1, False, False, t)):
                if c[0] > 0 and i in glow:
                    img = img + glow[i] / 6
        frames[f] = np.clip(img + rng.normal(0, 2.5, img.shape), 0, 255).astype(np.uint8)
    out = film.read_frames(frames, leds)
    assert [(p["kind"], p["start"], p["leds"], p["lanes"], p["together"]) for p in out["parts"]] == [
        ("fan", 0, 12, 1, 1), ("cable", 12, 30, 3, 1), ("strip", 42, 18, 1, 1)]
    assert out["lights"] == 60 and out["notes"] == []


def test_a_film_goes_through_the_app_and_a_wrong_file_says_so(owner, home):
    import subprocess
    ffmpeg = paths.find_ffmpeg()
    if not ffmpeg:
        pytest.skip("no ffmpeg on this machine")
    import math
    from rigtheme.ui import film
    ring = [(80 + 40 * math.cos(2 * math.pi * i / 12), 80 + 40 * math.sin(2 * math.pi * i / 12)) for i in range(12)]
    frames = _test_film([(0, ring)], 20)
    clip = home / "phone.mp4"
    home.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{film.SIDE}x{film.SIDE}", "-r", str(film.FPS),
                    "-i", "-", "-vf", "scale=480:480,fps=30", "-pix_fmt", "yuv420p", str(clip)], input=frames.tobytes(), check=True)
    code, out = owner.call("/api/lit/film?leds=20&file=phone.mp4", clip.read_bytes())
    job = _finished(owner, out)
    assert code == 200 and job["state"] == "done", job
    assert [(p["kind"], p["start"], p["leds"]) for p in job["result"]["parts"]] == [("fan", 0, 12)]
    code, out = owner.call("/api/lit/film?leds=20&file=notes.mp4", b"this is not a film at all" * 50)
    job = _finished(owner, out)
    assert job["state"] == "error" and "could not be read as a video" in job["log"]
    assert not list((home / "incoming").glob("*/*"))                                    # the film is not kept


def test_add_a_lit_part_is_a_wizard_in_the_owner_app(owner):
    html, js = (STATIC / "home.html").read_text(encoding="utf-8"), (STATIC / "home.js").read_text(encoding="utf-8")
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert 'id="lit"' in html and 'id="lt-steps"' in html and 'id="lt-body"' in html and 'id="lt-next"' in html
    assert 'const LT_STEPS = ["What", "Where", "How many", "Direction", "Name"]' in js
    assert 'const LT_BY_HAND = ["What", "How many", "Name"]' in js and "Your parts" in js      # a board that runs its own effects
    # (the levers' tooltips still say whether a level is saved per theme or shared while rotating)
    assert "Shared by all themes while rotating" in js
    for route in ('"lit/walk"', '"lit/stop"', '"lit/add"', '"lit/remove"', '"lit/rename"', '"lit/seen"', '"/api/lit/film?"'):
        assert route in js, route
    assert "keep: true" in js and 'addEventListener("pagehide", ltStop)' in js           # the lights never stay with a window that is gone
    assert "First light" in js and "Count from a phone video" in js and "Add a part" in js
    assert ".ltsteps" in css and ".ltdots" in css and ".dvadd" in css
    assert "cable:" in (STATIC / "common.js").read_text(encoding="utf-8")                # the lit cable has a picture of its own
    assert owner.call("/api/lit/walk", {"keep": True}, token="wrong")[0] == 401


def test_the_page_is_three_boxes_and_the_panel_opens_at_the_bottom():
    """The preview on top, the themes under it, and the panel that changes the lights and the screen: shut until
    its button is pressed, then last on the page. Each box is nine tenths of the window wide."""
    html, js = (STATIC / "home.html").read_text(encoding="utf-8"), (STATIC / "home.js").read_text(encoding="utf-8")
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    order = ['class="hero"', '<section class="editor" id="editor"', '<section class="themes"', '<section class="console" id="console"']
    at = [html.index(mark) for mark in order]
    assert at == sorted(at)
    assert '<section class="console" id="console" aria-labelledby="co-title" hidden>' in html           # not on the page until it is opened
    panel = html[at[3]:html.index("</section>", at[3])]
    for mark in ('id="adjust-x"', 'id="power"', 'id="colors"', 'id="lb"', 'id="ls"', 'id="sb"', 'id="readouts"', 'id="fx"', 'id="dvwrap"'):
        assert mark in panel, mark                                   # everything changed on the fly is in the panel
    hero = html[html.index('class="hero"'):html.index("</section>")]
    assert 'id="adjust"' in hero and 'aria-controls="console"' in hero and "Lights and screen" in hero and 'class="util"' not in hero
    assert ".home > section { width: 90vw; margin-left: 5vw;" in css
    assert ".console.shut { grid-template-rows: 0fr;" in css and ".editing .nowacts { visibility: hidden; }" in css
    # the preview's size never asks whether the panel is open; the themes' size does
    size = js[js.index("function sizePreview("):js.index("// ---- the panel that changes")]
    assert "PANEL" not in size and "innerHeight" in size
    assert "PANEL.open ? PANEL.height() + gap : 0" in js[js.index("function ribbon("):js.index("function sizePreview(")]
    assert 'if (on) { ED.panel = PANEL.open; panel(true); } else if (!ED.panel) panel(false);' in js      # a theme being edited keeps it open
    from rigtheme import ui
    w, h = ui.WINDOWS["home"][1:3]
    assert ui._fits(w, h) <= (w, h) and ui._fits(10 ** 6, 10 ** 6) < (10 ** 6, 10 ** 6)                # never larger than the screen has free


def test_the_owner_picks_which_themes_rotate(owner, home):
    """One row for each colour, each of its themes in or out; a whole colour at once is one saved change."""
    html, js = (STATIC / "home.html").read_text(encoding="utf-8"), (STATIC / "home.js").read_text(encoding="utf-8")
    assert 'id="rotor"' in html and 'id="ro-list"' in html and 'id="ro-on"' in html and 'id="ro-time"' in html and "Choose themes" in html
    assert 'id="rspop"' not in html and "rspop" not in js
    assert "Change color every ${each}" in js and 'api("rotating", { themes: ids, on })' in js and 'api("rotate", { seconds: s })' in js
    # themes that belong to colours, whichever the PC's colours hold today
    from rigtheme import looks as lk
    from rigtheme.cli import main
    want = [t for row in lk.DEFAULT_LOOKS for t in row.get("themes") or [row["theme"]] if (REPO_THEMES / t / "theme.json").is_file()][:5]
    assert len(want) > 1 and main(["install", *want]) == 0
    rows = owner.call("/api/state")[1]["looks"]
    ids = sorted({i for r in rows for i in r["themes"]})
    assert ids == sorted(want) and all(sorted(r["rotating"]) == sorted(r["themes"]) for r in rows)                   # all in until the owner says otherwise
    code, out = owner.call("/api/rotating", {"themes": ids, "on": False})
    assert code == 200 and out == {"ok": True, "skip": ids}
    assert json.loads((home / "state.json").read_text(encoding="utf-8"))["rotation_skip"] == ids
    assert all(r["rotating"] == [] for r in owner.call("/api/state")[1]["looks"])                     # a colour with none in is passed over
    assert owner.call("/api/rotating", {"themes": ids[:1], "on": True})[1]["skip"] == ids[1:]
    assert owner.call("/api/rotating", {"theme": ids[0], "on": False})[1]["skip"] == ids              # one at a time still works
    assert owner.call("/api/rotating", {"themes": ids, "on": True})[1]["skip"] == []
    code, out = owner.call("/api/rotating", {"themes": ids + ["no-such-theme"], "on": False})         # a theme that is not there: nothing changes
    assert code != 200 or out.get("ok") is False
    assert json.loads((home / "state.json").read_text(encoding="utf-8")).get("rotation_skip") == []
    assert owner.call("/api/rotate", {"seconds": 12})[1]["rotate"]["seconds"] == 12
    assert owner.call("/api/rotating", {"themes": ids, "on": False}, token=False)[0] == 401


def test_a_theme_can_take_another_themes_picture_or_any_picture_file(owner, home):
    """The editor offers the videos and pictures of the themes on this PC as well as the owner's own file
    (2026-12-20: it only asked for a new file). A borrowed one is copied, so it stays when the other changes."""
    import io
    from PIL import Image
    assert owner.call("/api/backgrounds")[1] == {"ok": True, "backgrounds": []}        # both draw their own
    buf = io.BytesIO()
    Image.new("RGB", (320, 180), (200, 40, 40)).save(buf, "BMP")                       # any picture file, a BMP too
    made = _finished(owner, owner.call("/api/theme/media?id=sakura-drift&file=mine.bmp", buf.getvalue())[1])
    assert made["state"] == "done", made
    assert owner.call("/api/theme/edit", {"id": "sakura-drift", "change": {"background": made["result"]["background"]}})[1]["changed"]
    rows = owner.call("/api/backgrounds")[1]["backgrounds"]
    assert [(r["from"], r["type"]) for r in rows] == [("sakura-drift", "image")]
    code, jpg = owner.call("/api/bgstill/sakura-drift?w=150&h=300", raw=True)
    assert code == 200 and jpg[:2] == b"\xff\xd8"
    got = owner.call("/api/theme/borrow", {"id": "glacier-frost", "from": "sakura-drift"})[1]
    assert got["ok"] and got["background"]["type"] == "image", got
    own = home / "themes" / "glacier-frost" / got["background"]["file"]
    assert own.is_file()
    assert owner.call("/api/theme/edit", {"id": "glacier-frost", "change": {"background": got["background"]}})[1]["changed"]
    with Image.open(own) as im:
        assert im.getpixel((10, 10))[0] > 150                                         # the red picture, now its own
    assert owner.call("/api/theme/borrow", {"id": "glacier-frost", "from": "no-such"})[1]["ok"] is False


def _give_picture(owner, theme_id, color=(200, 40, 40)) -> None:
    """A picture of one colour becomes the theme's own, as the owner would do it in Edit theme."""
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (320, 180), color).save(buf, "BMP")
    made = _finished(owner, owner.call(f"/api/theme/media?id={theme_id}&file=mine.bmp", buf.getvalue())[1])
    assert made["state"] == "done", made
    assert owner.call("/api/theme/edit", {"id": theme_id, "change": {"background": made["result"]["background"]}})[1]["changed"]


def test_a_new_theme_can_be_made_from_a_video_or_picture_already_on_this_pc(owner, home):
    """The owner (2026-12-21): "creating a new theme should let me choose between existing videos, not just new
    uploads". New theme offers what Edit theme offers; the chosen one is copied, so the new theme keeps it."""
    from PIL import Image
    _give_picture(owner, "sakura-drift")
    before = {p.name for p in (home / "themes").iterdir()}
    job = _finished(owner, owner.call("/api/theme/make_from", {"name": "", "from": "sakura-drift", "color": "#1438ff"})[1])
    assert job["state"] == "done" and job["result"] == {"id": "sakura-drift-2"}, job       # its name, as a second one
    t = load_theme(home / "themes" / "sakura-drift-2")
    assert t.name == "Sakura Drift 2" and t.data["tags"] == ["custom"] and t.lighting["colors"] == ["#1438FF"]
    assert t.screen["background"] == {"type": "image", "file": "assets/picture.jpg"}
    assert not list((home / "incoming").iterdir())                                       # nothing left half-made
    # the other theme goes back to its own drawing; the new one keeps the picture
    assert owner.call("/api/theme/restore", {"id": "sakura-drift"})[1]["ok"]
    assert not list((home / "themes" / "sakura-drift" / "assets").glob("own-*"))
    with Image.open(home / "themes" / "sakura-drift-2" / "assets" / "picture.jpg") as im:
        assert im.getpixel((10, 10))[0] > 150
    job = _finished(owner, owner.call("/api/theme/make_from", {"name": " Red  Room ", "from": "sakura-drift-2", "color": "rainbow"})[1])
    assert job["result"] == {"id": "red-room"} and load_theme(home / "themes" / "red-room").lighting["hue_cycle"] == 12
    # a theme that draws its own background: the new one draws the same (New theme with no screen starts from the
    # theme showing, which may be a drawn one)
    job = _finished(owner, owner.call("/api/theme/make_from", {"name": "Frost copy", "from": "glacier-frost", "color": "#FFFFFF"})[1])
    assert job["result"] == {"id": "frost-copy"}
    assert load_theme(home / "themes" / "frost-copy").screen["background"] == load_theme(home / "themes" / "glacier-frost").screen["background"]
    made = before | {"sakura-drift-2", "red-room", "frost-copy"}
    for body, why in (({"from": "no-such", "color": "#FFFFFF"}, "not found"),
                      ({"from": "red-room", "color": "red"}, "light color")):
        job = _finished(owner, owner.call("/api/theme/make_from", {"name": "X", **body})[1])
        assert job["state"] == "error" and why in job["log"], job
    assert {p.name for p in (home / "themes").iterdir()} == made and not list((home / "incoming").iterdir())
    assert owner.call("/api/theme/make_from", {"from": "red-room", "color": "#FFFFFF"}, token=False)[0] == 401


def test_a_new_theme_from_a_video_on_this_pc_copies_that_video(owner, home, tmp_path):
    import subprocess
    ffmpeg = paths.find_ffmpeg()
    if not ffmpeg:
        pytest.skip("no ffmpeg on this machine")
    clip = tmp_path / "clip.mp4"
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=24:duration=1",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    assert _finished(owner, owner.call("/api/theme/make?name=Waves&file=clip.mp4&color=%2345C4FF", clip.read_bytes())[1])["result"] == {"id": "waves"}
    rows = owner.call("/api/backgrounds")[1]["backgrounds"]
    assert [(r["from"], r["type"]) for r in rows] == [("waves", "video")]               # videos first, as the tiles show them
    job = _finished(owner, owner.call("/api/theme/make_from", {"name": "Waves Red", "from": "waves", "color": "#FF0000"})[1])
    assert job["state"] == "done" and job["result"] == {"id": "waves-red"}, job
    a, b = load_theme(home / "themes" / "waves"), load_theme(home / "themes" / "waves-red")
    assert b.screen["background"] == a.screen["background"]                             # assets/video.mp4, same loop
    assert (home / "themes" / "waves-red" / "assets" / "video.mp4").read_bytes() == (home / "themes" / "waves" / "assets" / "video.mp4").read_bytes()
    assert owner.call("/api/frame/waves-red?w=192&h=46", raw=True)[1][:2] == b"\xff\xd8"
    assert [r["from"] for r in owner.call("/api/backgrounds")[1]["backgrounds"]] == ["waves"]      # one video: one tile


def test_a_video_too_heavy_for_this_screen_is_not_offered(owner, home):
    """A theme hidden on this PC's screen (weight.py) is not offered to a new or a changed theme either: a copy of
    its video would play just as badly."""
    _give_picture(owner, "sakura-drift")
    assert [r["from"] for r in owner.call("/api/backgrounds")[1]["backgrounds"]] == ["sakura-drift"]
    paths.write_json(home / "status.json", {"screens": [{"logical": [1280, 480], "heavy": ["sakura-drift"]}]})
    assert owner.call("/api/backgrounds")[1]["backgrounds"] == []
    job = _finished(owner, owner.call("/api/theme/make_from", {"from": "sakura-drift", "color": "#FFFFFF"})[1])
    assert job["state"] == "error" and "doesn't play well on this screen" in job["log"], job
    got = owner.call("/api/theme/borrow", {"id": "glacier-frost", "from": "sakura-drift"})[1]
    assert got["ok"] is False and "doesn't play well" in got["errors"][0]
    paths.write_json(home / "status.json", {"screens": [{"logical": [1280, 480], "heavy": []}]})
    assert [r["from"] for r in owner.call("/api/backgrounds")[1]["backgrounds"]] == ["sakura-drift"]


def test_new_theme_offers_the_pcs_videos_before_a_file_of_ones_own():
    """One picker for New theme and Edit theme: the PC's videos and pictures first, "Your own file..." for a file."""
    html, js = (STATIC / "home.html").read_text(encoding="utf-8"), (STATIC / "home.js").read_text(encoding="utf-8")
    assert html.count('id="bgpick"') == 1 and "Your own file..." in html and "Videos use the first minute" in html
    assert '$("#mk-pick").onclick = () => { if (!MK.busy) bgPick(mkBorrow, mkPickOwn); };' in js
    assert "function edFrom() { if (!ED.busy && ED.open) bgPick(edBorrow, edPickOwn); }" in js
    assert '$("#bp-own").onclick = () => { $("#bgpick").close(); if (BP.own) BP.own(); };' in js
    assert "b.onclick = () => pick(r, dlg);" in js and "edBorrow(r, dlg)" not in js.replace("function edBorrow(r, dlg)", "")
    go = js[js.index("async function mkGo("):js.index('$("#new").onclick')]
    assert 'api("theme/make_from", { name, from: MK.from.from, color: MK.color })' in go and "/api/theme/make?" in go
    assert "MK.file = null; MK.from = H.state.lights_only ? { from: H.state.active } : null;" in js and "mkSource(file, null)" in js and "mkSource(null, r)" in js
    assert '"drop", e => { e.preventDefault(); $("#mk-pick").classList.remove("over"); mkFile(e.dataTransfer.files[0]); }' in js


def _log(home) -> str:
    f = home / "rigtheme.log"
    return f.read_text(encoding="utf-8") if f.is_file() else ""


@pytest.mark.skipif(os.name != "nt", reason="Windows permissions")
def test_a_save_windows_refuses_is_said_plainly_and_logged_in_full(owner, home):
    """The Trofeo (2026-12-21): skull-emblem-red was moved into place by an administrator and kept ProgramData's
    plain permissions. The app could write theme.json.tmp but not put it over theme.json, said only Windows' error
    text, and logged nothing. Here the same refusal is made with a deny rule for this account."""
    import subprocess
    from rigtheme.ui.server import NO_WRITE_THEME
    sid = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, check=True).stdout.strip().split(",")[-1].strip('"')
    folder = home / "themes" / "glacier-frost"
    before = (folder / "theme.json").read_bytes()
    deny = [(folder / "theme.json", f"*{sid}:(DE)"), (folder, f"*{sid}:(DC)")]       # it may not be deleted or replaced
    for path, rule in deny:
        subprocess.run(["icacls", str(path), "/deny", rule], capture_output=True, check=True)
    try:
        code, out = owner.call("/api/theme/edit", {"id": "glacier-frost", "change": {"name": "Blue Skull, Red Flame"}})
        assert code == 200 and out == {"ok": False, "errors": [NO_WRITE_THEME]}
        assert (folder / "theme.json").read_bytes() == before
        assert not (folder / "theme.orig.json").exists()                                # no "back to original" for nothing
        line = next(x for x in _log(home).splitlines() if " app: save glacier-frost: " in x)
        assert "PermissionError" in line and "theme.json" in line                       # Windows' own words, and the file
    finally:
        for path, _ in deny:
            subprocess.run(["icacls", str(path), "/remove:d", f"*{sid}"], capture_output=True)
    out = owner.call("/api/theme/edit", {"id": "glacier-frost", "change": {"name": "Blue Skull, Red Flame"}})[1]
    assert out["changed"] is True and load_theme(folder).name == "Blue Skull, Red Flame"


def test_other_refusals_by_windows_are_said_plainly_and_logged(owner, home, monkeypatch):
    from rigtheme.ui.server import NO_WRITE

    def refuse(*a, **k):
        raise PermissionError(13, "Access is denied", r"C:\ProgramData\RigTheme\state.json")
    monkeypatch.setattr("rigtheme.looks.set_rotation", refuse)
    assert owner.call("/api/rotate", {"seconds": 12})[1] == {"ok": False, "errors": [NO_WRITE]}
    assert "app: /api/rotate: PermissionError" in _log(home) and "state.json" in _log(home)
    _give_picture(owner, "sakura-drift")
    monkeypatch.setattr(owner.app, "_new_theme", refuse)
    job = _finished(owner, owner.call("/api/theme/make_from", {"from": "sakura-drift", "color": "#FFFFFF"})[1])
    assert job["state"] == "error" and job["log"] == NO_WRITE and "app: make: PermissionError" in _log(home)


@pytest.mark.parametrize("size", [(1280, 480), (1920, 462), (1600, 720), (1920, 480)])
@pytest.mark.parametrize("parts", [["time", "weather", "gpu"], ["time", "weather", "gpu", "cpu"]])
def test_the_gauges_keep_clear_of_each_other_on_every_wide_screen(size, parts):
    """On the Trofeo's 1280x480 the readouts ran into the dial and the GPU name was squeezed small
    (2026-12-20): the wide layout was measured for a 1920x462 strip only."""
    w, h = size
    widgets = expand({"layout": "gpu", "outline": "#000000D0"}, "wide", parts=parts, aspect=h / w)
    dials = [d for d in widgets if d["type"] == "gauge"]
    texts = {d.get("text"): d for d in widgets if d["type"] == "text"}
    temp = texts["TEMP"]
    for d in dials:                                   # each dial, ticks and all, ends before the readout column
        assert (d["x"] * w) + 1.15 * d["radius"] * h < temp["x"] * w
    if len({d["x"] for d in dials}) == 2:              # and the two dials keep apart
        a, b = sorted({d["x"]: d for d in dials}.values(), key=lambda d: d["x"])     # ticks and ring share a place
        assert (b["x"] - a["x"]) * w > 2.2 * a["radius"] * h
    name = texts["{gpu_name}"]
    assert name["fit"] * w >= (0.42 if len(parts) == 3 else 0.35) * h   # room to read the GPU name (old: 0.34 h at 1280x480)
    assert name["size"] * h >= 0.04 * h
    # the label and its number never overlap: the number keeps clear of the label's real right edge (and is
    # trimmed, not shrunk, when it would not; see "trim" in render._paint)
    value = texts["{gpu_temp:.0f}°C"]
    if "clear" in value:
        assert value["clear"]["id"] == temp["mark"] and value["fit"] * w <= (1 - temp["x"]) * w
    else:                                             # the Trofeo's panels: fixed rooms side by side
        assert temp["fit"] * w + value["fit"] * w <= (1 - temp["x"]) * w
    clock = [d for d in widgets if d["type"] == "clock"][0]
    tops = min(d["y"] * h - 1.15 * d["radius"] * h for d in dials)
    if h / w >= 0.3:                                  # two tiers: the clock's band ends above the dials' ticks
        assert clock["y"] * h + 0.05 * h < tops
        assert clock["size"] <= 0.2                   # and it is smaller than the one-row clock (0.40)
    else:                                             # one row: "12:58 PM" ends before the first dial
        assert clock["x"] * w + clock["size"] * h * 3.3 < min(d["x"] * w - 1.15 * d["radius"] * h for d in dials)
    # every readout column starts right of its own dial's ticks and ends inside the screen
    names = [d for d in widgets if d.get("text") in ("{gpu_name}", "{cpu_name}")]
    assert len(names) == len({d["x"] for d in dials})
    for d, n in zip(sorted({d["x"]: d for d in dials}.values(), key=lambda d: d["x"]), sorted(names, key=lambda n: n["x"])):
        assert d["x"] * w + 1.15 * d["radius"] * h < n["x"] * w
        assert (n["x"] + n["fit"]) * w <= w


def test_gauges_wear_their_makers_colour_except_on_a_theme_of_that_colour():
    """The owner (2026-12-20): AMD red for the CPU, NVIDIA green for the GPU, other colours on red and green themes."""
    from rigtheme.layouts import gauge_colors, expand, MAKER, INSTEAD
    assert gauge_colors("#FFFFFF") == MAKER and gauge_colors("rainbow") == MAKER and gauge_colors("#1438FF") == MAKER
    assert gauge_colors("#62E66C") == {"cpu": MAKER["cpu"], "gpu": INSTEAD["gpu"]}      # light green
    assert gauge_colors("#0B9E26")["gpu"] == INSTEAD["gpu"]                             # rich green
    assert gauge_colors("#F0288C") == {"cpu": INSTEAD["cpu"], "gpu": MAKER["gpu"]}      # rich pink counts as red
    ws = expand({"layout": "gpu"}, "wide", "#45C4FF", parts=["time", "gpu", "cpu"], aspect=480 / 1280)
    fills = {w["source"]: w["color"] for w in ws if w["type"] == "gauge" and w.get("parts") != "ticks"}
    assert fills == {"cpu_load": MAKER["cpu"], "gpu_load": MAKER["gpu"]}
    bars = {w["source"]: w["color"] for w in ws if w["type"] == "bar"}
    assert bars["ram_load"] == MAKER["cpu"] and bars["gpu_power_load"] == MAKER["gpu"]


def test_the_brightness_slider_shows_what_the_screen_is_given(home):
    """The owner, 2026-12-21: "i noticed that the screen is set to 85% brightness. why not 100?", then "lets make sure
    the default is 100 and the screen runs at 100 when that is the setting". The app showed 85 when no level was
    set, while the screen ran at the theme's own 100. Now one number (looks.levels) feeds both."""
    from pathlib import Path
    from types import SimpleNamespace
    from rigtheme import looks
    from rigtheme.agent import DeviceRunner
    from rigtheme.cli import main
    from rigtheme.theme import load_theme
    real = Path(__file__).resolve().parent.parent / "themes"
    assert main(["install", str(real / "duo-ember")]) == 0 and main(["use", "duo-ember"]) == 0   # it had 85 of its own
    c = Client("home")
    theme = load_theme(paths.themes_dir() / "duo-ember")

    def sent():
        got = []
        me = SimpleNamespace(agent=SimpleNamespace(screen_level=lambda th: looks.levels(None, th.id)["screen"]),
                             device=SimpleNamespace(set_brightness=got.append))
        DeviceRunner._apply_brightness(me, theme)
        return got[-1]

    shown = lambda: c.call("/api/state")[1]["settings"]["screen_brightness"]
    assert shown() == sent() == 100                                   # never set: the panel at full, and the app says so
    assert c.call("/api/settings", {"screen_brightness": 40})[0] == 200
    assert shown() == sent() == 40                                    # the PC-wide level
    assert c.call("/api/settings", {"theme": "duo-ember", "screen_brightness": 70})[0] == 200
    assert shown() == sent() == 70                                    # this look's own
    assert all(json.loads((real / t / "theme.json").read_text(encoding="utf-8"))["screen"].get("brightness", 100) == 100
               for t in os.listdir(real) if (real / t / "theme.json").exists())   # no theme ships dimmer


def test_no_text_the_owner_sees_says_this_theme():
    """The owner, 2026-12-21: "remove all the 'this theme' wordings from the rightheme UI", "for example, lights this
    theme, should just be lights". Comments may say it; nothing on screen may: the page, the app's strings, the
    server's messages, the screen's errors."""
    import ast
    import re as re_
    html = re_.sub(r"<!--.*?-->", "", (STATIC / "home.html").read_text(encoding="utf-8"), flags=re_.S)
    assert "this theme" not in html.lower()
    for name in ("home.js", "common.js"):
        js = (STATIC / name).read_text(encoding="utf-8")
        js = re_.sub(r"/\*.*?\*/", "", js, flags=re_.S)
        js = "\n".join(line.split("//")[0] if line.lstrip().startswith("//") or " // " in line else line
                       for line in js.splitlines())                   # comments may say it
        strings = re_.findall(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`", js)
        assert not [x for x in strings if "this theme" in x.lower()
                    or ("all themes" in x.lower() and "Shared by all themes" not in x)], name
    root = STATIC.parent.parent
    for py in ("ui/server.py", "agent.py", "render.py", "cli.py", "looks.py"):
        tree = ast.parse((root / py).read_text(encoding="utf-8"))
        docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef,
                ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0], ast.Expr)
                and isinstance(n.body[0].value, ast.Constant)}
        said = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and id(n) not in docs and "this theme" in n.value.lower()]
        assert not said, (py, said)
    assert 'const ED_WORDS = { "lab-lights": "Lights", "lab-fx": "Effects"' in (STATIC / "home.js").read_text(encoding="utf-8")


def test_a_board_rigtheme_draws_on_offers_the_stream_effects(owner, home):
    """2026-12-21, the Trofeo PC: its build says the board runs its own effects (a Gigabyte B550M), so the app listed
    only the board's six, though the board takes a color per light, its parts are mapped and RigTheme drew Stream on
    it all evening. The owner: "add the stream effect, i dont see it as a choice under effects right now"."""
    modes = [{"name": n, "color": n != "Random", "speed": True}
             for n in ("Static", "Breathing", "Flashing", "Color Cycle", "Double Flash", "Random")]
    paths.write_json(home / "build.json", {"lighting": {"board_effects": True}})
    paths.write_json(home / "status.json", {"board_modes": modes, "board_direct": True})
    paths.write_json(home / "state.json", {**paths.get_state(), "own_parts": [
        {"id": "fans", "kind": "fan", "device": "B550M", "zone": "D_LED1", "start": 0, "leds": 12, "name": "Case fans"}]})
    st = owner.call("/api/state")[1]
    assert st["board_only"] is False
    assert {"stream", "stream2", "streamout"} <= set(st["choices"])
    assert [m["name"] for m in st["board_modes"]] == ["Flashing", "Double Flash", "Random"]   # after RigTheme's own
    assert not any(t["light"]["effect"].startswith("board:") for t in st["themes"])        # styles as RigTheme names them
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    assert "const only = st.board_only ?? modes.length > 0;" in js
    # a board RigTheme cannot draw on (no color per light): the board's own effects only, as before
    paths.write_json(home / "status.json", {"board_modes": modes, "board_direct": False})
    st = owner.call("/api/state")[1]
    assert st["board_only"] is True and len(st["board_modes"]) == 6
    # with nothing mapped too (no light map, no parts): since 2026-12-22 RigTheme draws every effect along the
    # headers as they are. A lights-only B550M DS3H showed only the board's effects; the owner: "we need to make sure
    # all the features we add work with a screen or without".
    paths.write_json(home / "status.json", {"board_modes": modes, "board_direct": True})
    paths.write_json(home / "state.json", {**paths.get_state(), "own_parts": []})
    st = owner.call("/api/state")[1]
    from rigtheme.lighting import CHOICES
    assert st["board_only"] is False and set(st["choices"]) == set(CHOICES)


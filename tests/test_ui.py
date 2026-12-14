"""Named layouts, owner settings in the agent, and the local server behind Studio and Home."""
from __future__ import annotations

import json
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
    assert main(["install", "midnight-pop"]) == 0 and main(["use", "midnight-pop"]) == 0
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


def test_the_screen_follows_the_owners_readouts_without_restarting(home):
    from rigtheme.agent import Agent
    from rigtheme.cli import main
    assert main(["install", "midnight-pop"]) == 0 and main(["use", "midnight-pop"]) == 0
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
def studio():
    c = Client("studio")
    yield c
    c.close()


@pytest.fixture
def owner(home):
    from rigtheme.cli import main
    assert main(["install", "glacier-frost", "sakura-drift"]) == 0 and main(["use", "glacier-frost"]) == 0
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
    assert st["screen_brightness"] == 100 and st["lights_on"] is False and st["active_theme"] == "sakura-drift"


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


def test_live_stream_sends_jpeg_frames(owner):
    with urllib.request.urlopen(owner.base + "/api/stream/glacier-frost?w=96&h=192&fps=20", timeout=10) as r:
        assert r.headers["Content-Type"].startswith("multipart/x-mixed-replace")
        chunk = r.read(6000)
    assert chunk.count(b"--frame") >= 1 and b"\xff\xd8" in chunk
    with urllib.request.urlopen(owner.base + "/api/lights/glacier-frost?fans=6&strip=4", timeout=10) as r:
        line = r.readline()
    msg = json.loads(line[6:])
    assert len(msg["fans"]) == 6 and len(msg["strip"]) == 4 and msg["fans"][0].startswith("#")
    time.sleep(0.3)
    assert owner.app.streams == 0                                                       # the stream ended with its reader


def test_studio_edit_save_duplicate_and_remove(studio, home):
    st = studio.call("/api/state")[1]
    assert st["mode"] == "studio" and len(st["themes"]) == len(list(REPO_THEMES.iterdir()))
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
    assert load_theme(REPO_THEMES / "glacier-frost").screen["overlay"]["layout"] == "gauges"   # the starter is untouched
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
    assert {"#FFFFFF", "#1438FF", "rainbow"} <= colours and all(c["name"] for c in st["palette"])     # every look's colour, installed or not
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
    for query, body, why in (("name=X&file=virus.exe&color=%23FFFFFF", b"MZ" * 40, "not a video or picture"),
                             ("name=X&file=a.png&color=red", _png(), "light colour"),
                             ("name=X&file=a.png&color=%23FFFFFF", b"not a picture at all", "could not be read")):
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
            ("glacier-frost", {"text": "red"}, "colour"),
            ("glacier-frost", {"dials": "#12345"}, "colour"),
            ("glacier-frost", {"background": {"type": "image", "file": "assets/own-0123abcd.jpg"}}, "not in this theme"),     # another theme's file
            ("glacier-frost", {"background": {"type": "image", "file": "../sakura-drift/assets/own-0123abcd.jpg"}}, "not in this theme"),
            ("glacier-frost", {"background": {"type": "video", "file": "theme.json"}}, "not in this theme"),
            ("no-such-theme", {"name": "X"}, "not on this PC"),
            ("../glacier-frost", {"name": "X"}, "not on this PC")):
        for preview in (True, False):
            got = owner.call("/api/theme/edit", {"id": theme_id, "change": change, "preview": preview})[1]
            assert got["ok"] is False and why in got["errors"][0], (theme_id, change, got)
    job = _finished(owner, owner.call("/api/theme/media?id=glacier-frost&file=virus.exe", b"MZ" * 40)[1])
    assert job["state"] == "error" and "not a video or picture" in job["log"]
    job = _finished(owner, owner.call("/api/theme/media?id=nope&file=a.png", _png())[1])
    assert job["state"] == "error" and "not on this PC" in job["log"]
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
    with urllib.request.urlopen(owner.base + "/api/lights/glacier-frost?fans=6&strip=4&e=board%3AWave&s=70", timeout=10) as r:
        msg = json.loads(r.readline()[6:])
    assert len(msg["fans"]) == 6 and len(msg["strip"]) == 4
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

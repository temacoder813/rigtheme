"""Tests that run with no hardware.

They prove the code matches the published protocol notes and that themes,
rendering, lighting, the agent and the library work together. They cannot
prove a real panel accepts the bytes: that needs `rigtheme probe` on a build.
"""
import io
import json
import os
import struct
import threading
import time
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from rigtheme import hub as hubmod
from rigtheme import paths
from rigtheme.devices import classify, cougar, hongtai
from rigtheme.devices.sim import FakeCougarTransport, FakeHongtaiPort, SimDevice
from rigtheme.hubclient import Hub, HubError
from rigtheme.lighting import LightingRunner, SimLighting, render_effect, zone_spec
from rigtheme.render import Compositor, encode_jpeg, render_overlay, screen_colors
from rigtheme.sensors import demo_values, parse_lhm
from rigtheme.theme import Theme, ThemeError, bundle, list_themes, load_theme, sha256, unbundle, validate

REPO = Path(__file__).resolve().parent.parent
THEMES = REPO / "themes"
SIZES = [(480, 960), (960, 480), (1920, 462), (720, 720), (320, 320)]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    paths.ensure_home()
    return tmp_path / "home"


# ---------------- Jungle Leopard (Hongtai) protocol ----------------
def test_hongtai_command_frame_matches_reference_layout():
    f = hongtai.build_frame(0x11)
    assert f[:5] == bytes([0x55, 0xAA, 0x07, 0x00, 0x11])
    assert struct.unpack("<H", f[5:])[0] == (0x55 + 0xAA + 0x07 + 0x11) & 0xFFFF
    f = hongtai.build_frame(0x03, bytes([80]))
    assert len(f) == 8 and f[2] == 8 and f[5] == 80
    assert hongtai.parse_frame(f) == (0x03, bytes([80]))
    assert hongtai.parse_frame(f[:-1] + bytes([f[-1] ^ 1])) is None      # a corrupted frame is rejected


def test_hongtai_image_envelope_checksum_covers_length():
    jpeg = b"\xFF\xD8" + bytes(range(200)) + b"\xFF\xD9"
    env = hongtai.image_envelope(jpeg)
    assert struct.unpack("<I", env[:4])[0] == len(jpeg)
    assert env[4:-2] == jpeg
    assert struct.unpack("<H", env[-2:])[0] == sum(env[:-2]) & 0xFFFF


@pytest.mark.parametrize("quirks", [{}, {"terminator": True, "keepalive_each": True}])
def test_hongtai_driver_against_fake_panel(quirks):
    port = FakeHongtaiPort(480, 960)
    dev = hongtai.HongtaiDevice(port, quirks=quirks)
    info = dev.open()
    assert (info.width, info.height, info.serial, info.firmware) == (480, 960, "SIM0001", "Ver3.1")
    dev.set_brightness(70)
    for i in range(3):
        dev.send_frame(Image.new("RGB", (480, 960), (40 * i, 120, 200)))
    dev.close()
    assert port.bad == 0
    assert len(port.images) == 3
    assert port.last_image().size == (480, 960)
    cmds = [c for c, _ in port.commands]
    assert cmds[0] == hongtai.CMD_GET_INFO and hongtai.CMD_LIVE in cmds and cmds[-1] == hongtai.CMD_CLOSE
    assert (hongtai.CMD_SET_LIGHT, bytes([70])) in port.commands
    assert port.closed


def test_hongtai_keepalive_resent_when_due():
    port = FakeHongtaiPort()
    dev = hongtai.HongtaiDevice(port, quirks={"keepalive_seconds": 0.0})
    dev.open()
    before = sum(1 for c, _ in port.commands if c == hongtai.CMD_LIVE)
    dev.send_frame(Image.new("RGB", (480, 960)))
    assert sum(1 for c, _ in port.commands if c == hongtai.CMD_LIVE) == before + 1


def test_jpeg_is_baseline_420_and_under_cap():
    img = Image.effect_noise((480, 960), 90).convert("RGB")        # worst case: pure noise
    data = encode_jpeg(img, 64 * 1024)
    assert len(data) <= hongtai.MAX_JPEG
    i = data.find(b"\xFF\xC0")                                     # SOF0 = baseline
    assert i > 0 and b"\xFF\xC2" not in data[:i + 4]
    ncomp = data[i + 9]
    assert ncomp == 3 and data[i + 11] == 0x22                     # luma sampled 2x2 = 4:2:0


# ---------------- Cougar protocol ----------------
def test_cougar_control_frame_layout_and_escaping():
    rep = cougar.build_control(1, "POST", "brightness 1", {"value": 75}, now_ms=1769170957389)
    assert len(rep) == 1024 and rep[0] == 0x5A
    end = rep.find(b"\x5A", 3)
    inner = cougar.unescape(rep[3:end])
    content, chk = inner[:-1], inner[-1]
    assert struct.unpack(">H", rep[1:3])[0] == len(content) + 5
    assert chk == (sum(rep[1:3]) + sum(content)) & 0xFF
    assert content == (b"POST brightness 1\r\nSeqNumber=1\r\nDate=1769170957389\r\nContentType=json\r\n"
                       b"ContentLength=12\r\n\r\n{\"value\":75}")
    assert rep[end + 1:] == b"\x00" * (1024 - end - 1)
    raw = bytes([0x5A, 0x5B, 0x01, 0x5B, 0x5A, 0x02])
    assert b"\x5A" not in cougar.escape(raw)
    assert cougar.unescape(cougar.escape(raw)) == raw


def test_cougar_file_reports_layout():
    data = bytes(i % 251 for i in range(2500))
    reps = cougar.file_reports(data, cougar.FILE_PNG, 7)
    assert len(reps) == 3 and all(len(r) == 1024 for r in reps)
    prefix, length, file_no, total, index, ftype = struct.unpack_from(">BHBHHB", reps[1], 0)
    assert (prefix, file_no, total, index, ftype) == (0x5C, 7, 3, 1, cougar.FILE_PNG)
    assert length == 24 + 1000 - 3
    assert reps[1][24:1024] == data[1000:2000]
    assert b"".join(r[24:struct.unpack_from(">H", r, 1)[0] + 3] for r in reps) == data


def test_cougar_driver_against_fake_panel(tmp_path):
    t = FakeCougarTransport()
    dev = cougar.CougarDevice(t, pid=0x0126)
    info = dev.open()
    assert (info.width, info.height) == (1920, 462)
    assert info.serial == "SIMZ[0001"                 # Z and [ survive the escaping round trip
    assert info.firmware == "V1.0.5"
    png = tmp_path / "bg.png"
    Image.new("RGB", (1920, 462), (10, 20, 30)).save(png)
    dev.set_background(png, "image")
    dev.set_overlay(Image.new("RGBA", (1920, 462), (0, 0, 0, 0)))
    dev.set_brightness(60)
    dev.close()
    names = sorted(t.files)
    assert sorted(n[-4:] for n in names) == [".osd", ".png"]
    assert t.files[[n for n in names if n.endswith(".png")][0]] == png.read_bytes()
    assert {"method": "POST", "command": "brightness 1", "body": {"value": 60}} in t.requests
    assert t.closed


def test_cougar_skips_stale_replies_and_marks_video_as_type_zero(tmp_path):
    """Seen on a real CFV235: old replies sit in the pipe, and video is file type 0."""
    t = FakeCougarTransport()
    dev = cougar.CougarDevice(t, pid=0x0126)
    dev.open()
    t._reply(40, None)                                # a reply to nothing we asked: must be ignored
    t._reply(41, {"state": "fail"})
    seen = []
    real_write = t.write
    t.write = lambda rep: (seen.append(rep[8]) if rep[0] == 0x5C else None, real_write(rep))[1]
    mp4 = tmp_path / "loop.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(3000))
    dev.set_background(mp4, "video")
    assert set(seen) == {cougar.FILE_MP4} and cougar.FILE_MP4 == 0
    assert [n for n in t.files if n.endswith(".mp4")]


def test_cougar_refuses_a_file_that_could_lock_the_panel(tmp_path):
    t = FakeCougarTransport()
    dev = cougar.CougarDevice(t, pid=0x0126)
    dev.open()
    big = tmp_path / "big.mp4"
    big.write_bytes(bytes(cougar.MAX_FILE + 1))
    with pytest.raises(cougar.DeviceError, match="too large"):
        dev.set_background(big, "video")
    assert not [r for r in t.requests if r["command"] == "transport 1"]


def test_cougar_reports_a_silent_panel(monkeypatch):
    t = FakeCougarTransport()
    dev = cougar.CougarDevice(t, pid=0x0126)
    dev.open()
    monkeypatch.setattr(t, "_reply", lambda *a, **k: None)      # the panel goes quiet
    monkeypatch.setattr(cougar.time, "sleep", lambda s: None)
    clock = iter(range(0, 100000))
    monkeypatch.setattr(cougar.time, "monotonic", lambda: next(clock) * 0.5)
    with pytest.raises(cougar.DeviceError, match="did not answer"):
        dev.set_overlay(Image.new("RGBA", (1920, 462), (0, 0, 0, 0)))


def test_usb_ids_map_to_drivers():
    assert classify(0x33C3, 0x7788)["driver"] == "hongtai"
    assert classify(0x33C3, 0x7800)["driver"] == "hongtai"
    assert classify(0x1D6B, 0x0126)["driver"] == "cougar"
    assert classify(0x1F3A, 0x0007)["driver"] is None            # recognised, honestly unsupported
    assert classify(0x1532, 0x0088) is None                      # a Razer mouse is not an LCD


def test_custom_device_file_adds_a_panel(home):
    (home / "devices.json").write_text(json.dumps(
        [{"vid": "ABCD", "pid": "0001", "driver": "hongtai", "quirks": {"terminator": True}, "name": "Off-brand"}]))
    c = classify(0xABCD, 0x0001)
    assert c == {"driver": "hongtai", "name": "Off-brand", "quirks": {"terminator": True}}


# ---------------- Themes ----------------
def test_starter_themes_are_valid():
    themes = list_themes(THEMES)
    assert len(themes) == 43          # 13 generated starters + 30 footage themes
    assert all("white-build" in t.data["tags"] for t in themes if "footage" not in t.data["tags"])   # the starters


@pytest.mark.parametrize("size", SIZES)
def test_every_starter_theme_renders_on_every_screen_shape(size):
    from rigtheme import paths
    ffmpeg = paths.find_ffmpeg()
    for t in list_themes(THEMES):
        if t.screen["background"]["type"] == "video" and not ffmpeg:
            continue                                  # footage themes need ffmpeg to decode
        comp = Compositor(t, *size, ffmpeg=ffmpeg)
        a = comp.frame(0.0, demo_values(0))
        b = comp.frame(3.7, demo_values(3.7))
        comp.close()
        assert a.size == size and a.mode == "RGB"
        assert len(a.getcolors(1 << 24) or range(99)) > 8, f"{t.id} rendered blank at {size}"
        assert a.tobytes() != b.tobytes() or t.id == "midnight-pop", f"{t.id} does not animate at {size}"


def test_generated_backgrounds_loop_seamlessly():
    t = load_theme(THEMES / "soft-aurora")
    comp = Compositor(t.without_overlay(), 240, 480)
    loop = t.screen["background"]["params"]["loop_seconds"]
    assert comp.frame(0.0, {}).tobytes() == comp.frame(loop, {}).tobytes()


def test_missing_sensor_prints_dashes_not_a_crash():
    t = load_theme(THEMES / "midnight-pop")
    img = render_overlay(t, 480, 960, {"cpu_temp": None})
    assert img.mode == "RGBA" and img.getbbox() is not None


def test_overlay_is_transparent_where_empty():
    t = load_theme(THEMES / "midnight-pop")
    assert render_overlay(t, 480, 960, demo_values()).getpixel((2, 2))[3] == 0


def test_validation_catches_bad_themes():
    good = json.loads((THEMES / "glacier-frost" / "theme.json").read_text(encoding="utf-8"))
    assert validate(good) == []
    assert validate({**good, "id": "Bad Id"})
    assert validate({**good, "lighting": {"effect": "disco"}})
    assert validate({**good, "screen": {"background": {"type": "video", "file": "../../secret.mp4"}}})
    with pytest.raises(ThemeError):
        Theme({**good, "schema": 99})


def test_bundle_is_repeatable_and_round_trips(tmp_path):
    src = THEMES / "sakura-drift"
    a, b = bundle(src), bundle(src)
    assert sha256(a) == sha256(b)
    t = unbundle(a, tmp_path / "out")
    assert t.id == "sakura-drift" and (tmp_path / "out" / "sakura-drift" / "theme.json").is_file()


def test_unbundle_refuses_path_escape(tmp_path):
    good = (THEMES / "sakura-drift" / "theme.json").read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("theme.json", good)
        z.writestr("../evil.txt", "x")
    with pytest.raises(ThemeError):
        unbundle(buf.getvalue(), tmp_path / "out")
    assert not (tmp_path / "evil.txt").exists()


# ---------------- Lighting ----------------
@pytest.mark.parametrize("effect", ["static", "breathing", "gradient", "wave", "chase", "sparkle", "screen", "off"])
def test_effects_give_valid_colours(effect):
    spec = {"effect": effect, "colors": ["#FFE3EC", "#FF9EC0", "#FF6FA3"], "speed": 0.4}
    for t in (0.0, 1.3, 77.7):
        out = render_effect(spec, 37, t, screen=[(255, 0, 0), (0, 255, 0), (0, 0, 255)])
        assert len(out) == 37
        assert all(len(c) == 3 and all(isinstance(v, int) and 0 <= v <= 255 for v in c) for c in out)
    assert render_effect(spec, 0, 0.0) == []


def test_static_is_one_colour_and_brightness_scales():
    assert set(render_effect({"effect": "static", "colors": ["#804020"]}, 5, 9.0)) == {(128, 64, 32)}
    assert set(render_effect({"effect": "static", "colors": ["#804020"], "brightness": 0.5}, 5, 9.0)) == {(64, 32, 16)}


def test_zone_overrides_and_runner_writes_only_on_change():
    lighting = {"effect": "static", "colors": ["#FFFFFF"],
                "zones": {"strip": {"effect": "chase", "colors": ["#00E5FF", "#7A5CFF"]}}}
    assert zone_spec(lighting, "fans")["effect"] == "static"
    assert zone_spec(lighting, "strip")["effect"] == "chase"
    backend = SimLighting()
    run = LightingRunner(backend)
    profile = {"white_balance": [1.0, 0.5, 0.5],
               "zones": [{"device": "Sim Board", "zone": "ARGB 1", "role": "fans", "leds": 30},
                         {"device": "Sim Board", "zone": "ARGB 2", "role": "strip", "leds": 60}]}
    run.set_theme(lighting, profile)
    run.step(0.0)
    run.step(0.5)
    assert len(backend.sent[0]) == 30                       # resized to the profile's LED count
    assert set(backend.sent[0]) == {(255, 128, 128)}        # white balance applied
    assert backend.writes == 3                              # static fans written once, chase strip twice


def test_screen_colours_follow_the_picture():
    img = Image.new("RGB", (100, 400))
    img.paste((255, 0, 0), (0, 0, 100, 200))
    img.paste((0, 0, 255), (0, 200, 100, 400))
    cols = screen_colors(img, 4)
    assert cols[0] == (255, 0, 0) and cols[-1] == (0, 0, 255)


def test_lhm_cpu_temperature_parsing():
    tree = {"Text": "Sensor", "Children": [{"Text": "PC", "Children": [
        {"Text": "Intel Core i9", "ImageURL": "images_icon/cpu.png", "Children": [
            {"Text": "Temperatures", "Children": [
                {"Text": "Core Max", "Value": "71,0 °C"}, {"Text": "CPU Package", "Value": "68.5 °C"}]}]},
        {"Text": "NVIDIA", "ImageURL": "images_icon/nvidia.png", "Children": [
            {"Text": "GPU Core", "Value": "55.0 °C"}]}]}]}
    assert parse_lhm(tree) == 68.5
    assert parse_lhm({"Text": "x"}) is None


# ---------------- Library (hub) ----------------
@pytest.fixture
def library(tmp_path):
    server = hubmod.serve(tmp_path / "hub", "127.0.0.1", 0, token="s3cret")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_library_push_pull_and_versions(library, tmp_path):
    hub = Hub(library, token="s3cret")
    assert hub.health()["ok"]
    got = hub.push(THEMES / "glacier-frost")
    assert got["version"] == 1
    assert hub.push(THEMES / "glacier-frost")["sha256"] == got["sha256"]      # pushing again is harmless
    assert [t["id"] for t in hub.themes()] == ["glacier-frost"]
    pulled = hub.pull("glacier-frost", tmp_path / "bench")
    assert bundle(pulled.root) == bundle(THEMES / "glacier-frost")           # byte-identical on the new PC

    edited = tmp_path / "edit" / "glacier-frost"
    edited.parent.mkdir()
    import shutil
    shutil.copytree(THEMES / "glacier-frost", edited)
    data = json.loads((edited / "theme.json").read_text(encoding="utf-8"))
    data["name"] = "Glacier Frost II"
    (edited / "theme.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(HubError, match="raise the version"):
        hub.push(edited)                                                      # same version, new content: refused
    data["version"] = 2
    (edited / "theme.json").write_text(json.dumps(data), encoding="utf-8")
    assert hub.push(edited)["version"] == 2

    rec = hub.record_build("GAMINGPC-1234", {"theme": "glacier-frost"})
    assert rec["serial"] == "GAMINGPC-1234"


def test_library_requires_token_for_writes_and_rejects_bad_bundles(library):
    with pytest.raises(HubError, match="X-RigTheme-Token"):
        Hub(library, token="").push(THEMES / "glacier-frost")
    with pytest.raises(HubError):
        Hub(library, token="s3cret").pull("no-such-theme")
    from rigtheme.hubclient import _call
    with pytest.raises(HubError, match="zip"):
        _call("PUT", f"{library}/api/themes/x1/bundle", b"not a zip", "s3cret")


def test_library_answers_private_addresses_only():
    assert hubmod.is_local("10.0.0.48") and hubmod.is_local("192.168.1.5") and hubmod.is_local("127.0.0.1")
    assert hubmod.is_local("fe80::1%eth0") and hubmod.is_local("::ffff:10.0.0.3")
    assert not hubmod.is_local("8.8.8.8") and not hubmod.is_local("2606:4700::1111")


# ---------------- Agent, end to end with simulated hardware ----------------
def test_agent_shows_theme_and_switches_live(home):
    from rigtheme.agent import Agent
    from rigtheme.cli import main
    assert main(["install", "--all"]) == 0
    assert main(["use", "soft-aurora"]) == 0                 # a screen-synced theme
    agent = Agent(sim_screens=[(240, 480), (480, 116)], sim_lighting=True, preview_dir=home / "preview")
    th = threading.Thread(target=agent.run, kwargs={"duration": 6.0})
    th.start()
    time.sleep(2.5)
    assert agent.theme.id == "soft-aurora"
    assert len(agent.runners) == 2 and all(r.frames > 5 for r in agent.runners.values())
    assert agent.lighting.backend.sent and agent.lighting.screen is not None   # lights follow the screen
    main(["use", "midnight-pop"])
    time.sleep(2.5)
    assert agent.theme.id == "midnight-pop"
    assert set(agent.lighting.backend.sent[0]) == {(255, 255, 255)}            # static white fans
    th.join(timeout=15)
    assert not th.is_alive()
    assert all(r.error is None for r in agent.runners.values())
    assert (home / "preview" / "sim0" / "preview.png").is_file()


# ---------------------------------------------------------------- snowfall: one sequence for screen and lights
SNOW = {"effect": "snowfall", "colors": ["#FFFFFF", "#DCE8FF"], "speed": 0.45, "loop_seconds": 24, "pulse_seconds": 4}


def _bright(px):
    return sum(px)


def test_snowfall_strip_streaks_fall_from_first_led_to_last_and_loop_exactly():
    from rigtheme.lighting import render_effect, zone_spec
    spec = zone_spec(SNOW, "strip")
    n = 40
    assert render_effect(spec, n, 3.21) == render_effect(spec, n, 3.21 + 24)          # repeats with the video
    heads = []
    for step in range(40):                                                           # follow the brightest LED
        frame = render_effect(spec, n, 5.0 + step * 0.05)
        heads.append(max(range(n), key=lambda i: _bright(frame[i])))
    moves = [b - a for a, b in zip(heads, heads[1:]) if b != a]
    assert sum(1 for m in moves if m > 0) > sum(1 for m in moves if m < 0) * 3       # heads travel towards the last LED
    frames = [render_effect(spec, n, t * 0.1) for t in range(240)]
    assert max(_bright(px) for f in frames for px in f) > 600                         # flakes are bright white
    assert min(_bright(px) for f in frames for px in f) < 90                          # the guide between them is dim
    for f in frames[::20]:
        for r, g, b in f:
            assert abs(r - g) <= 40 and b >= r - 2                                    # white to cool white, never coloured


def test_snowfall_fans_pulse_together_on_the_shared_beat():
    from rigtheme.lighting import render_effect, zone_spec
    from rigtheme.render import pulse_shape
    spec = zone_spec(SNOW, "fans")
    n = 24
    assert render_effect(spec, n, 1.0) == render_effect(spec, n, 25.0)
    level = lambda t: sum(_bright(px) for px in render_effect(spec, n, t)) / n
    peak, low = level(0.72), level(3.9)                                               # 24 s loop, a pulse every 4 s
    assert peak > low * 2.2
    assert abs(level(0.72) - level(4.72)) < 2 and abs(level(0.72) - level(20.72)) < 2  # same pulse every beat
    frame = render_effect(spec, n, 0.72)
    assert max(map(_bright, frame)) - min(map(_bright, frame)) < 130                  # the whole ring swells, no chase
    assert pulse_shape(0.18) > 0.99 and pulse_shape(0.95) < 0.05


def test_snow_video_swells_on_the_same_beat_as_the_fans():
    from rigtheme.render import GeneratedBackground
    bg = GeneratedBackground({"generator": "snow", "params": {"colors": ["#3F5876", "#AFC3D8"], "loop_seconds": 24,
                                                               "pulse_seconds": 4, "swell": 0.10}}, 192, 46)
    mean = lambda t: sum(bg.frame(t).resize((1, 1)).getpixel((0, 0)))
    assert mean(0.72) > mean(3.9) + 12                                                # brighter at the pulse peak
    assert abs(mean(0.72) - mean(24.72)) <= 1                                         # and it loops


def test_snow_flakes_make_whole_trips_per_loop():
    from rigtheme.render import GeneratedBackground
    params = {"colors": ["#3F5876", "#AFC3D8"], "loop_seconds": 24,
              "particles": {"count": 60, "color": "#FFFFFFF0", "size": 0.012, "fall_seconds": [7, 3.5]}}
    bg = GeneratedBackground({"generator": "snow", "params": params}, 192, 46)
    laps = bg.particles["laps"]
    assert laps.min() >= 3 and laps.max() <= 7                                        # 24 s loop: 3.5 to 7 s per fall
    assert bg.frame(2.0).tobytes() == bg.frame(26.0).tobytes()


def test_strimer_lanes_get_their_own_flakes_and_follow_serpentine_wiring():
    from rigtheme.lighting import lane_colors, render_effect, zone_spec
    spec = zone_spec(SNOW, "strip")
    out = lane_colors(spec, 60, 6, 7.3)                                               # six light guides of ten LEDs
    assert len(out) == 60
    lanes = [out[i * 10:(i + 1) * 10] for i in range(6)]
    for k, lane in enumerate(lanes):
        want = render_effect({**spec, "seed": k}, 10, 7.3)
        assert lane == (want[::-1] if k % 2 else want)                                # odd guides run backwards
    assert len({tuple(render_effect({**spec, "seed": k}, 10, 7.3)) for k in range(6)}) > 1   # not six copies
    assert lane_colors(spec, 60, 6, 7.3, serpentine=False)[10:20] == render_effect({**spec, "seed": 1}, 10, 7.3)
    assert lane_colors(spec, 40, 1, 7.3) == render_effect(spec, 40, 7.3)


def test_lights_restart_their_clock_with_the_screen_and_use_lanes_from_the_build_profile():
    from rigtheme.lighting import LightingRunner, SimLighting, lane_colors, zone_spec
    sim = SimLighting([{"device": "Board", "zone": "ARGB 1", "leds": 24}, {"device": "Board", "zone": "ARGB 2", "leds": 60}])
    run = LightingRunner(sim, log=lambda m: None)
    profile = {"zones": [{"device": "Board", "zone": "ARGB 1", "role": "fans", "leds": 24},
                         {"device": "Board", "zone": "ARGB 2", "role": "strip", "leds": 60, "lanes": 6}]}
    run.set_theme(SNOW, profile)
    before = run.epoch
    run.sync()
    assert run.epoch >= before
    run.step(7.3)
    assert sim.sent[1] == lane_colors({**zone_spec(SNOW, "strip"), "seed": 1}, 60, 6, 7.3)
    assert len(sim.sent[0]) == 24


def test_snowfall_theme_ships_valid_and_lights_follow_the_video_loop():
    from rigtheme.theme import load_theme
    t = load_theme(Path(__file__).resolve().parent.parent / "themes" / "snowfall")
    assert t.lighting["effect"] == "snowfall"
    assert t.screen["background"]["generator"] == "snow"
    assert t.screen["background"]["params"]["pulse_seconds"] == t.lighting["pulse_seconds"]


def test_identify_paints_each_zone_its_own_colour_then_gives_the_theme_back():
    from rigtheme.lighting import IDENT, LightingRunner, SimLighting
    sim = SimLighting([{"device": "Board", "zone": "ARGB 1", "leds": 24}, {"device": "Board", "zone": "ARGB 2", "leds": 60}])
    run = LightingRunner(sim, log=lambda m: None)
    run.set_theme({"effect": "static", "colors": ["#FFFFFF"]}, {})
    run.step(0.0)
    assert sim.sent[0] == [(255, 255, 255)] * 24
    run.identify = True
    run.step(2.0)                                            # halfway through the 4 s sweep
    for i in (0, 1):
        base = tuple(round(c * 0.3) for c in IDENT[i][1])
        n = len(sim.sent[i])
        assert sim.sent[i].count(base) >= n - 2 and (255, 255, 255) in sim.sent[i]
        assert sim.sent[i].index((255, 255, 255)) in (n // 2 - 1, n // 2)   # the dot is halfway along
    assert sim.sent[0][0] != sim.sent[1][0]
    run.identify = False
    run.step(3.0)
    assert sim.sent[0] == [(255, 255, 255)] * 24


def test_snowfall_theme_is_strictly_monochrome():
    """The owner's references are all-white builds with black-and-white screens and pure white light."""
    from rigtheme.render import rgb
    from rigtheme.theme import load_theme
    t = load_theme(Path(__file__).resolve().parent.parent / "themes" / "snowfall")
    params = t.screen["background"]["params"]
    for c in params["colors"] + [params["particles"]["color"][:7]] + t.lighting["colors"]:
        r, g, b = rgb(c[:7])
        assert max(r, g, b) - min(r, g, b) <= 12, c


def test_baked_video_is_squeezed_under_the_panel_limit(tmp_path):
    from rigtheme import paths
    from rigtheme.render import bake_mp4
    from rigtheme.theme import load_theme
    ffmpeg = paths.find_ffmpeg()
    if not ffmpeg:
        pytest.skip("no ffmpeg on this PC")
    t = load_theme(Path(__file__).resolve().parent.parent / "themes" / "snowfall")
    free = bake_mp4(t, 480, 116, tmp_path / "free.mp4", ffmpeg, seconds=4)
    limit = free.stat().st_size // 2
    small = bake_mp4(t, 480, 116, tmp_path / "small.mp4", ffmpeg, seconds=4, max_bytes=limit)
    assert small.stat().st_size <= limit
    assert small.read_bytes()[4:8] == b"ftyp"


def test_filmed_light_test_has_markers_one_zone_at_a_time_and_a_ruler():
    from rigtheme.lighting import IDENT, test_colors, test_seconds
    W, OFF = (255, 255, 255), (0, 0, 0)
    assert test_seconds(4) == 3 + 12 + 8 * 4 + 2
    assert test_colors(1, 30, 0.2, 4) == [W] * 30 and test_colors(1, 30, 0.7, 4) == [OFF] * 30      # start flashes
    ident = test_colors(2, 30, 5.0, 4)
    assert ident.count(tuple(round(c * 0.3) for c in IDENT[2][1])) >= 28                            # own colour
    assert test_colors(0, 30, 16.0, 4) == [W] * 30 and test_colors(1, 30, 16.0, 4) == [OFF] * 30    # zone 0 alone
    assert test_colors(0, 30, 24.0, 4) == [OFF] * 30 and test_colors(1, 30, 24.0, 4) == [W] * 30    # then zone 1
    ruler = test_colors(1, 35, 28.0, 4)
    assert ruler[0] == W and ruler[1:10] == [(255, 0, 0)] * 9 and ruler[10:20] == [(0, 255, 0)] * 10
    assert ruler[20:30] == [(0, 0, 255)] * 10 and ruler[30:] == [(255, 0, 0)] * 5
    assert test_colors(3, 30, 47.2, 4) == [W] * 30                                                  # end flashes
    assert test_colors(0, 30, 49.0, 4) is None and test_colors(0, 30, -1.0, 4) is None


def test_light_test_runs_through_the_runner_and_hands_back_to_the_theme(monkeypatch):
    from rigtheme import lighting
    from rigtheme.lighting import LightingRunner, SimLighting
    sim = SimLighting([{"device": "Board", "zone": "A", "leds": 12}, {"device": "Board", "zone": "B", "leds": 12}])
    run = LightingRunner(sim, log=lambda m: None)
    run.set_theme({"effect": "static", "colors": ["#102030"]}, {})
    now = [1000.0]
    monkeypatch.setattr(lighting.time, "time", lambda: now[0])
    run.test_at = 1005.0
    run.step(0.0)
    assert sim.sent[0] == [(16, 32, 48)] * 12                       # armed: the theme still shows
    now[0] = 1005.2
    run.step(0.0)
    assert sim.sent[0] == [(255, 255, 255)] * 12                    # first flash
    now[0] = 1005.0 + 3 + 12 + 1
    run.step(0.0)
    assert sim.sent[0] == [(255, 255, 255)] * 12 and sim.sent[1] == [(0, 0, 0)] * 12
    now[0] = 1005.0 + lighting.test_seconds(2) + 0.1
    run.step(0.0)
    assert run.test_at == 0.0 and sim.sent[1] == [(16, 32, 48)] * 12


def test_agent_arms_the_light_test_once_and_never_replays_an_old_one(home):
    import time as _time
    from rigtheme import paths
    from rigtheme.agent import Agent
    agent = Agent(sim_screens=[(480, 116)], sim_lighting=True, preview_dir=home / "preview")
    paths.write_json(paths.home() / "state.json", {"light_test": _time.time() - 300})
    agent.apply_settings()
    assert agent.lighting.test_at == 0.0                    # a request from before a restart stays dead
    when = _time.time() + 5
    paths.write_json(paths.home() / "state.json", {"light_test": when})
    agent.apply_settings()
    assert agent.lighting.test_at == when
    agent.lighting.test_at = 0.0                            # the runner clears it when the sequence ends
    agent.apply_settings()
    agent.apply_settings(force=True)
    assert agent.lighting.test_at == 0.0                    # and nothing arms it again


def test_crop_focus_moves_the_window_and_is_validated():
    from PIL import Image
    from rigtheme.render import ImageBackground, fill_filter
    from rigtheme.theme import validate
    assert fill_filter(1920, 462, 24) .endswith("crop=1920:462:(iw-1920)*0.5:(ih-462)*0.5,fps=24")
    assert "(ih-462)*0.4" in fill_filter(1920, 462, 24, (0.5, 0.4))
    src = Image.new("RGB", (100, 300), (0, 0, 0))
    src.paste((255, 255, 255), (0, 0, 100, 100))                     # white top third
    path = Path(__import__("tempfile").mkdtemp()) / "p.png"
    src.save(path)
    assert ImageBackground(path, 100, 100, (0.5, 0.0)).frame(0).getpixel((50, 50)) == (255, 255, 255)
    assert ImageBackground(path, 100, 100, (0.5, 1.0)).frame(0).getpixel((50, 50)) == (0, 0, 0)
    base = {"schema": 1, "id": "x-y", "name": "X", "screen": {"background": {"type": "video", "file": "a.mp4"}},
            "lighting": {"effect": "static", "colors": ["#FFFFFF"]}}
    assert validate(base) == []
    base["screen"]["background"]["focus"] = [0.5, 1.4]
    assert any("focus" in e for e in validate(base))


def test_snowfall_forest_theme_loops_with_its_lights():
    from rigtheme.render import snow_pulses
    from rigtheme.theme import load_theme
    t = load_theme(THEMES / "snowfall-forest")
    bg = t.screen["background"]
    assert bg["type"] == "video" and t.asset(bg["file"]).is_file()
    assert t.lighting == {"effect": "static", "colors": ["#FFFFFF"], "speed": 0.5}   # steady white, strimers running
    loop = bg["params"]["loop_seconds"]
    assert loop / snow_pulses(loop, 4) == 4                          # the snowfall effect still fits whole pulses in a loop


def test_video_loop_tool_builds_a_seamless_graph():
    import importlib.util
    spec = importlib.util.spec_from_file_location("mvl", THEMES.parent / "tools" / "make_video_loop.py")
    mvl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mvl)
    g = mvl.loop_filter(4, 12, 1.5, 24, True, 1.18, -0.1, 0.05, 4)
    assert "trim=start=4:duration=13.5" in g                         # the loop plus the tail that hides the join
    assert "[tail][head]xfade=transition=fade:duration=1.5:offset=0[blend]" in g
    assert "[blend][body]concat=n=2" in g and "hue=s=0" in g and "mod(t/4,1)" in g


# ---------------- Weather and the clock + GPU layout ----------------
def _fake_nws(calls):
    def get(url, timeout=10.0):
        calls.append(url)
        if "/points/" in url:
            return {"properties": {"forecastHourly": "H", "forecast": "D",
                                   "relativeLocation": {"properties": {"city": "Linn", "state": "KS"}}}}
        if url == "H":
            return {"properties": {"periods": [{"isDaytime": False, "temperature": 28, "temperatureUnit": "F",
                                                "shortForecast": "Slight Chance Light Snow then Mostly Cloudy"}]}}
        return {"properties": {"periods": [{"isDaytime": False, "temperature": 21},
                                           {"isDaytime": True, "temperature": {"value": 37}}]}}
    return get


def test_weather_reads_the_national_weather_service():
    from rigtheme.weather import icon_for, read_nws, short_text
    calls = []
    v, grid = read_nws(39.74561, -97.08921, "F", _fake_nws(calls))
    assert calls[0] == "https://api.weather.gov/points/39.7456,-97.0892"       # four decimals, as the service asks
    assert v == {"weather_temp": 28, "weather_text": "Light Snow", "weather_icon": "snow", "weather_hi": 37,
                 "weather_lo": 21, "weather_place": "Linn, KS"}
    calls.clear()
    c, _ = read_nws(39.7456, -97.0892, "C", _fake_nws(calls), grid)
    assert len(calls) == 2 and c["weather_temp"] == -2 and c["weather_hi"] == 3  # the place lookup is not repeated
    assert icon_for("Mostly Clear", False) == "partly-night" and icon_for("Sunny") == "clear-day"
    assert icon_for("Showers And Thunderstorms") == "storm" and icon_for("Patchy Fog") == "fog"
    assert short_text("Mostly Cloudy") == "Mostly Cloudy" and len(short_text("Chance Rain And Snow Showers Likely")) <= 20


def test_weather_follows_the_saved_place_and_hides_when_there_is_none(home):
    from rigtheme import paths
    from rigtheme.weather import Weather
    calls = []
    w = Weather(get=_fake_nws(calls))
    w.poll(now=1000.0)
    assert w.values["weather_temp"] is None and not calls                       # no place: nothing is asked
    paths.write_json(paths.home() / "state.json", {"weather": {"lat": 39.7456, "lon": -97.0892, "place": "Home"}})
    w.poll(now=1001.0)
    assert w.values["weather_temp"] == 28 and w.values["weather_place"] == "Home"
    n = len(calls)
    w.poll(now=1100.0)
    assert len(calls) == n                                                      # not asked again before it is due
    paths.write_json(paths.home() / "state.json", {})
    w.poll(now=1200.0)
    assert w.values["weather_temp"] is None


def _luminance(rgb):
    import numpy as np
    c = np.asarray(rgb, dtype=float) / 255
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return lin @ np.array([0.2126, 0.7152, 0.0722])


def test_gpu_layout_keeps_text_readable_over_the_forest_video():
    """No dark wash: every readout carries a dark rim, and white needs 4.5:1 against that rim on the real video."""
    import numpy as np
    from rigtheme import paths
    from rigtheme.render import render_overlay
    ffmpeg = paths.find_ffmpeg()
    if not ffmpeg:
        pytest.skip("no ffmpeg on this PC")
    t = load_theme(THEMES / "snowfall-forest")
    assert t.screen["overlay"]["layout"] == "gpu"
    w, h = 1920, 462
    assert not [wd for wd in t.widgets(w, h) if wd["type"] in ("scrim", "card")]
    over = render_overlay(t, w, h, demo_values(0), now=1797000000)
    px = np.asarray(over)
    rim = (px[..., 3] > 150) & (px[..., :3].max(axis=2) == 0)          # the rim: dark, nearly solid
    core = (px[..., 3] == 255) & (px[..., :3].min(axis=2) == 255)      # the white of the digits
    assert rim.sum() > 5000 and core.sum() > 5000
    comp = Compositor(t.without_overlay(), w, h, ffmpeg=ffmpeg)
    worst = 99.0
    for _ in range(0, 96, 8):                                  # frames across the first four seconds (one pulse)
        for _skip in range(8):
            frame = comp.frame(0.0, {})
        img = frame.convert("RGBA")
        img.alpha_composite(over)
        lum = _luminance(np.asarray(img.convert("RGB")))
        worst = min(worst, 1.05 / (np.percentile(lum[rim], 99.5) + 0.05))
    comp.close()
    assert worst >= 4.5, f"contrast only {worst:.1f}:1"


def test_gpu_layout_draws_on_every_shape_and_hides_weather_without_a_forecast():
    import io
    from rigtheme.render import render_overlay
    t = load_theme(THEMES / "snowfall-forest")
    for size in ((1920, 462), (480, 800), (480, 480)):
        kinds = [wd["type"] for wd in t.widgets(*size)]
        assert "gauge" in kinds and "icon" in kinds and kinds.count("bar") == 3
    full = render_overlay(t, 1920, 462, demo_values(0), now=1797000000)
    v = {**demo_values(0), "weather_temp": None, "weather_hi": None, "gpu_name": None}
    bare = render_overlay(t, 1920, 462, v, now=1797000000)
    box = (60, 320, 560, 440)                                  # the weather row
    assert full.crop(box).getbbox() is not None
    a, b = full.crop(box).split()[3], bare.crop(box).split()[3]
    assert a.tobytes() != b.tobytes()
    assert set(bare.crop(box).convert("RGB").tobytes()) == {0}          # nothing is left there
    buf = io.BytesIO()
    full.save(buf, "PNG", compress_level=3)
    assert buf.tell() < 160_000                                # the panel takes it over USB every few seconds (about 100 KB went in 0.1 s on the bench)


def test_gauge_arc_grows_with_the_reading():
    from rigtheme.render import render_overlay
    t = load_theme(THEMES / "snowfall-forest")
    only = [wd for wd in t.widgets(1920, 462) if wd["type"] == "gauge"]
    t.widgets = lambda *_: only
    def lit(load):
        img = render_overlay(t, 1920, 462, {"gpu_load": load})
        return sum(1 for a in img.split()[3].tobytes() if a > 200)
    assert lit(10) < lit(50) < lit(95)


def test_clock_formats_without_leading_zeros():
    import time as _time
    from rigtheme.render import _strftime
    tm = _time.struct_time((2026, 12, 5, 16, 4, 0, 5, 339, 0))
    assert _strftime("%-I:%M", tm) == "4:04" and _strftime("%A, %B %-d", tm) == "Saturday, December 5"
    assert _strftime("%-I", _time.struct_time((2026, 12, 5, 0, 4, 0, 5, 339, 0))) == "12"


def test_short_gpu_name():
    from rigtheme.sensors import short_gpu_name
    assert short_gpu_name(b"NVIDIA GeForce RTX 5060 Ti") == "RTX 5060 Ti"
    assert short_gpu_name("AMD Radeon RX 9070 XT") == "RX 9070 XT"


def test_lights_on_hold_send_nothing_and_come_back(home):
    import time as _time
    from rigtheme import paths
    from rigtheme.agent import Agent
    from rigtheme.lighting import LightingRunner, SimLighting
    sim = SimLighting()
    runner = LightingRunner(sim, fps=200, log=lambda m: None)
    runner.set_theme({"effect": "static", "colors": ["#FFFFFF"]})
    runner.hold = True
    runner.start()
    _time.sleep(0.3)
    assert sim.writes == 0 and not runner.connected         # hands off: nothing was sent
    runner.hold = False
    deadline = _time.time() + 3
    while sim.writes == 0 and _time.time() < deadline:
        _time.sleep(0.05)
    runner.stop()
    assert sim.writes > 0                                   # and the theme returns when the hold ends
    agent = Agent(sim_screens=[(480, 116)], sim_lighting=True, preview_dir=home / "preview")
    paths.write_json(paths.home() / "state.json", {"lights_hold": True})
    agent.apply_settings()
    assert agent.lighting.hold is True


def test_revive_never_starts_a_second_openrgb(home, monkeypatch, tmp_path):
    import sys as _sys
    from rigtheme import agent as agent_mod
    a = agent_mod.Agent(sim_screens=[(480, 116)], sim_lighting=True, preview_dir=home / "preview")
    a.simulated = False
    a.lighting.connected = False
    exe_dir = tmp_path / "app"
    (exe_dir / "OpenRGB").mkdir(parents=True)
    (exe_dir / "OpenRGB" / "OpenRGB.exe").write_bytes(b"")
    monkeypatch.setattr(_sys, "executable", str(exe_dir / "rigtheme.exe"))
    started = []
    monkeypatch.setattr(agent_mod.subprocess, "run", lambda *k, **kw: started.append(k) or type("R", (), {"returncode": 0})())
    monkeypatch.setattr(agent_mod.subprocess, "Popen", lambda *k, **kw: started.append(k))
    monkeypatch.setattr(agent_mod, "_openrgb_running", lambda: True)
    a._revive_lighting(wait=0, every=0)
    a._revive_lighting(wait=0, every=0)
    assert started == []                                    # running but silent: left alone
    monkeypatch.setattr(agent_mod, "_openrgb_running", lambda: False)
    a._revive_lighting(wait=0, every=0)
    assert len(started) == 1                                # really gone: started once, through its task
    a.lighting.hold = True
    a._revive_lighting(wait=0, every=0)
    assert len(started) == 1                                # on hold: nothing to revive


def test_board_that_only_runs_its_own_effects_gets_one_command_per_change():
    from rigtheme.lighting import board_plan
    snow = {"effect": "snowfall", "colors": ["#FFFFFF", "#F4F7FF"], "speed": 0.45}
    assert board_plan(snow) == ("Cram", (255, 255, 255), 0.45)                 # anything that moves -> the lit one
    assert board_plan(snow, board_map={"snowfall": "Scan"})[0] == "Scan"       # a build can choose another
    assert board_plan({"effect": "breathing", "colors": ["#FF0000"], "brightness": 0.5})[:2] == ("Breathing", (128, 0, 0))
    assert board_plan({**snow, "board": {"effect": "Stack", "speed": 0.9}}) == ("Stack", (255, 255, 255), 0.9)
    sim = SimLighting()
    runner = LightingRunner(sim, fps=200, log=lambda m: None)
    runner.set_theme(snow, {"board_effects": True})
    for t in (0.0, 0.1, 0.2):
        runner.step(t)
    assert sim.board == [("Cram", (255, 255, 255), 0.45)] and sim.writes == 0    # sent once, no per-light frames
    runner.set_theme({"effect": "static", "colors": ["#00FF00"]}, {"board_effects": True})
    runner.step(0.3)
    assert sim.board[-1][:2] == ("Static", (0, 255, 0)) and len(sim.board) == 2
    runner.start()                                                              # a live runner connects without Direct mode
    deadline = time.time() + 3
    while not runner.connected and time.time() < deadline:
        time.sleep(0.05)
    runner.stop()
    assert sim.direct is False


def test_background_zoom_moves_in_before_the_crop_and_is_validated():
    from rigtheme.render import ImageBackground, fill_filter
    from rigtheme.theme import validate
    assert fill_filter(1920, 462, 24, (1.0, 0.5), 1.5).startswith("scale=2880:692:force_original_aspect_ratio=increase,crop=1920:462:")
    assert fill_filter(1920, 462, 24, (0.5, 0.5), 1.0).startswith("scale=1920:462:")
    src = Image.new("RGB", (400, 100), (0, 0, 0))
    src.paste((255, 255, 255), (300, 0, 400, 100))                   # white right quarter
    buf = io.BytesIO(); src.save(buf, "PNG"); buf.seek(0)
    plain = ImageBackground(buf, 400, 100).img
    buf.seek(0)
    close = ImageBackground(buf, 400, 100, (1.0, 0.5), 2.0).img       # right half, twice the size
    assert plain.getpixel((250, 50)) == (0, 0, 0) and close.getpixel((250, 50)) == (255, 255, 255)
    theme = json.loads((Path(__file__).resolve().parent.parent / "themes" / "dragon-oath" / "theme.json").read_text("utf-8"))
    theme["screen"]["background"]["zoom"] = 9
    assert any("zoom" in e for e in validate(theme))


def test_outline_style_drops_the_dark_wash_and_rims_the_readouts():
    from rigtheme.layouts import expand
    from rigtheme.render import outlined
    base = {"layout": "gpu", "scrim": "#000000A8", "shadow": "#000000B0"}
    for shape in ("wide", "tall", "square"):
        assert any(w["type"] in ("scrim", "card") for w in expand(base, shape))
        rimmed = expand({**base, "outline": "#000000D0"}, shape)
        assert not any(w["type"] in ("scrim", "card") for w in rimmed)          # no wash anywhere
        assert not any("shadow" in w for w in rimmed)
    dot = Image.new("RGBA", (21, 21), (0, 0, 0, 0))
    dot.putpixel((10, 10), (255, 255, 255, 255))
    out = outlined(dot, (0, 0, 0, 208), 2)
    assert out.getpixel((10, 10)) == (255, 255, 255, 255)                      # the shape itself is untouched
    r, g, b, a = out.getpixel((12, 10))
    assert (r, g, b) == (0, 0, 0) and a > 120                                  # a dark rim right beside it
    assert out.getpixel((18, 10))[3] == 0                                      # and nothing further out
    theme = load_theme(THEMES / "ocean-worlds")
    assert theme.screen["brightness"] == 100
    over = render_overlay(theme, 1920, 462, demo_values(0))
    assert over.getpixel((960, 230))[3] == 0                                   # the middle of the picture is clear
    assert over.getpixel((700, 30))[3] == 0                                    # so is what used to be under the wash


def test_meadow_rolls_green_swells_and_never_goes_dark():
    from rigtheme.lighting import board_plan, render_effect
    spec = {"effect": "meadow", "colors": ["#2BD437", "#B6FF6A"], "speed": 0.25}
    a, b = render_effect(spec, 40, 0.0), render_effect(spec, 40, 3.0)
    assert a != b                                                # it moves
    for frame in (a, b):
        assert len(set(frame)) > 10                              # a swell, not a flat colour
        assert all(g > r and g > bl and g >= 90 for r, g, bl in frame)   # always green, never dark
    assert not validate({**load_theme(THEMES / "ufo-city").data})
    name, color, speed = board_plan(spec)
    assert name == "Cram" and color == (43, 212, 55) and speed == 0.25


def test_colour_looks_and_the_rotation_timer(tmp_path, monkeypatch):
    from rigtheme import looks, paths
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path))
    paths.ensure_home()
    for tid in ("ufo-city", "snowfall-forest"):                          # prism-eye is not installed on this PC
        (paths.themes_dir() / tid).mkdir(parents=True)
        (paths.themes_dir() / tid / "theme.json").write_text("{}", encoding="utf-8")
    rows = looks.looks()
    assert [r["id"] for r in rows] == ["green", "white"]                 # only looks whose theme is here
    assert rows[0]["themes"] == ["ufo-city"] and rows[0]["theme"] == "ufo-city"      # moon-cave is not installed here
    assert [r["id"] for r in looks.DEFAULT_LOOKS[:3]] == ["green", "rich-green", "white"]     # the two greens side by side
    assert [(r["id"], r["themes"][0]) for r in looks.DEFAULT_LOOKS[3:]] == [("cyan", "prism-eye"), ("blue", "hyperspace"),
                                                                           ("gold", "amber-nebula"), ("pink", "pink-bokeh"),
                                                                           ("rich-pink", "pink-nebula"), ("rgb", "glow-bloom")]
    assert looks.DEFAULT_LOOKS[2]["themes"][:3] == ["dragon-oath", "dragon-summit", "ink-dragons"]   # white leads with the dragons
    assert looks.rotation() == {"on": False, "seconds": 60}
    assert looks.set_rotation(True, 3)["seconds"] == looks.MIN_SECONDS   # never faster than the screen can load
    looks.set_rotation(seconds=60)
    paths.set_active_theme("ufo-city")
    assert looks.rotation()["on"] is True                                # choosing a theme keeps the rotation

    r = looks.Rotator()
    assert r.tick(0.0) is None                                           # first sight: start counting
    assert r.tick(59.0) is None
    assert r.tick(60.0) == "snowfall-forest"
    paths.set_active_theme("snowfall-forest")
    assert r.tick(60.3) is None                                          # the change restarts the timer
    assert r.tick(119.0) is None
    assert r.tick(120.5) == "ufo-city"                                   # and it wraps round
    paths.set_active_theme("ocean-worlds")                               # the owner picks something else by hand
    assert r.tick(130.0) is None
    assert r.tick(191.0) == "ufo-city"                                   # a full interval later: back to the first look
    looks.set_rotation(False)
    assert r.tick(400.0) is None and r.tick(900.0) is None               # off means off
    assert looks.next_theme("ufo-city", [rows[0]]) is None               # one look only: nothing to rotate to

    # A colour can hold several screens: the rotation visits each, and pressing the colour again steps on.
    for tid in ("hyperspace", "moon-tide"):
        (paths.themes_dir() / tid).mkdir(parents=True)
        (paths.themes_dir() / tid / "theme.json").write_text("{}", encoding="utf-8")
    rows = looks.looks()
    blue = rows[-1]
    assert blue["id"] == "blue" and blue["themes"] == ["hyperspace", "moon-tide"]        # blade-gaze is not installed
    assert looks.next_theme("snowfall-forest", rows) == "hyperspace"
    assert looks.next_theme("hyperspace", rows) == "moon-tide"
    assert looks.next_theme("moon-tide", rows) == "ufo-city"
    assert looks.pick(blue, "ufo-city") == "hyperspace"
    assert looks.pick(blue, "hyperspace") == "moon-tide" and looks.pick(blue, "moon-tide") == "hyperspace"

    # The owner chooses each colour's screens: one taken out is passed over by the rotation and by the colour button.
    assert rows[0]["rotating"] == ["ufo-city"] and blue["rotating"] == blue["themes"]    # all in until they say so
    assert looks.set_in_rotation("hyperspace", False) == ["hyperspace"]
    rows = looks.looks()
    blue = rows[-1]
    assert blue["themes"] == ["hyperspace", "moon-tide"] and blue["rotating"] == ["moon-tide"]
    assert looks.next_theme("snowfall-forest", rows) == "moon-tide"      # hyperspace is passed over
    assert looks.next_theme("hyperspace", rows) == "moon-tide"           # from a screen that is out: on to the next one in
    assert looks.next_theme("moon-tide", rows) == "ufo-city"
    assert looks.pick(blue, "ufo-city") == "moon-tide" and looks.pick(blue, "hyperspace") == "moon-tide"
    looks.set_in_rotation("moon-tide", False)                            # a colour with nothing left drops out of the rotation
    rows = looks.looks()
    assert rows[-1]["rotating"] == [] and looks.next_theme("snowfall-forest", rows) == "ufo-city"
    assert looks.pick(rows[-1], "ufo-city") == "hyperspace"              # ... but its button still shows a screen
    r2 = looks.Rotator()
    looks.set_rotation(True, 12)
    paths.set_active_theme("ufo-city")
    assert r2.tick(0.0) is None and r2.tick(12.5) == "snowfall-forest"
    paths.set_active_theme("snowfall-forest")
    assert r2.tick(13.0) is None and r2.tick(26.0) == "ufo-city"         # the agent's timer never lands on blue now
    assert looks.set_in_rotation("hyperspace", True) == ["moon-tide"]
    assert looks.next_theme("snowfall-forest", looks.looks()) == "hyperspace"
    for tid in ("ufo-city", "snowfall-forest", "hyperspace"):            # everything out: the rotation stays put
        looks.set_in_rotation(tid, False)
    assert looks.next_theme("ufo-city", looks.looks()) is None


def test_a_save_waits_out_a_program_that_is_reading_the_file(tmp_path):
    """Windows refuses to swap a file in while another program has it open. The agent reads state.json every
    second, so a save must wait that out, not fail (found 2026-12-12: 23 saves in a row, the sixth was refused)."""
    import threading
    from rigtheme import paths
    target = tmp_path / "state.json"
    paths.write_json(target, {"n": 0})
    held = open(target, "rb")                       # the agent, reading
    threading.Timer(0.4, held.close).start()
    began = time.monotonic()
    paths.write_json(target, {"n": 1})              # refused until the reader lets go
    assert paths.read_json(target, {}) == {"n": 1}
    if os.name == "nt":
        assert time.monotonic() - began > 0.3


def test_quick_presses_do_not_lose_each_other():
    """Two screens pressed in quick succession in the app are two requests at once; both must be kept."""
    from rigtheme import looks, paths
    names = [f"screen-{i}" for i in range(24)]
    threads = [threading.Thread(target=looks.set_in_rotation, args=(n, False)) for n in names]
    threads += [threading.Thread(target=paths.set_active_theme, args=("ufo-city",)),
                threading.Thread(target=looks.set_rotation, args=(True, 12))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    state = paths.get_state()
    assert sorted(state["rotation_skip"]) == sorted(names)
    assert state["active_theme"] == "ufo-city" and state["rotate"] == {"on": True, "seconds": 12}
    assert not (paths.home() / "state.lock").exists()                    # nothing left behind
    (paths.home() / "state.lock").write_text("", encoding="utf-8")       # a lock left by a crash, long ago
    os.utime(paths.home() / "state.lock", (time.time() - 60, time.time() - 60))
    began = time.monotonic()
    looks.set_in_rotation("screen-0", True)
    assert time.monotonic() - began < 1.0 and "screen-0" not in paths.get_state()["rotation_skip"]


def test_the_clock_and_gauge_stand_out_inside_the_themes_own_colour():
    """The owner's rule (2026-12-12): on the GPU screen the clock and the gauges stand out from the picture
    without leaving the theme's colour ("like black on white"): a deep shade of it, edged in a pale tint."""
    import colorsys
    from rigtheme import looks
    from rigtheme.layouts import DARK, expand, tones

    def hsv(c):
        return colorsys.rgb_to_hsv(*(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)))

    def lum(c):
        lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
               for v in (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    def near(h1, h2):
        return min(abs(h1 - h2), 1 - abs(h1 - h2))

    for name in ("#FFFFFF", "rainbow", "#F0F0F0"):
        assert tones(name) == {"ink": DARK, "paper": "#FFFFFF", "fill": "#FFFFFF"}       # black on white
    assert tones(None) is None and tones("nope") is None
    for name in ("#2BD437", "#1E6BFF", "#0020FF", "#FFC800", "#FF2A2A", "#B400FF"):
        t = tones(name)
        h = hsv(name)[0]
        assert near(hsv(t["ink"])[0], h) < 0.06 and near(hsv(t["paper"])[0], h) < 0.02, (name, t)   # the theme's own colour
        assert near(hsv(t["fill"])[0], h) < 0.02, (name, t)
        assert hsv(t["ink"])[1] > 0.8 and lum(t["ink"]) < 0.07, (name, t)               # a deep shade, not black
        assert lum(t["paper"]) > 0.8, (name, t)                                         # a pale tint, nearly white
        assert (lum(t["paper"]) + 0.05) / (lum(t["ink"]) + 0.05) > 7, (name, t)         # ink on paper reads like print
        assert (lum(t["fill"]) + 0.05) / (lum(t["ink"]) + 0.05) > 3, (name, t)          # the filling shows in the dial

    seen = {}
    for row in looks.DEFAULT_LOOKS:                                     # every screen of every look follows the rule
        for tid in row["themes"]:
            theme = load_theme(THEMES / tid)
            want = tones(theme.key_color())
            for size in ((1920, 462), (480, 960), (480, 480)):
                ws = theme.widgets(*size)
                clock = next(w for w in ws if w["type"] == "clock")
                ring = next(w for w in ws if w["type"] == "gauge" and w.get("parts") == "ring")
                marks = next(w for w in ws if w["type"] == "gauge" and w.get("parts") == "ticks")
                bars = [w for w in ws if w["type"] == "bar"]
                assert clock["color"] == want["ink"] and clock.get("suffix_color", want["ink"]) == want["ink"], tid
                assert clock["rim"][:7] == want["paper"] and ring["rim"][:7] == want["paper"], tid
                # The dial's body is solid ink, so it shows at 0 %; the reading fills it with the bright tint.
                assert ring["track"] == want["ink"] and ring["color"] == want["fill"] and 0.3 < ring["inset"] < 0.8, tid
                assert "rim" not in marks                                # the tick marks keep the dark edge
                assert len(bars) == 3 and all(b["track"] == want["ink"] and b["color"] == want["fill"] for b in bars), tid
            seen[row["id"]] = want["ink"]
    assert seen["white"] == DARK and seen["rgb"] == DARK
    assert len({seen[k] for k in ("green", "rich-green", "cyan", "blue", "gold")}) == 5    # each colour has its own ink
    # Light green and rich green: the same videos, a different green on the lights, and named so in the app.
    by = {r["id"]: r for r in looks.DEFAULT_LOOKS}
    assert (by["green"]["name"], by["rich-green"]["name"]) == ("Light green", "Rich green")
    for light, rich in zip(by["green"]["themes"], by["rich-green"]["themes"]):
        a, b = load_theme(THEMES / light), load_theme(THEMES / rich)
        assert a.data["screen"]["background"] == b.data["screen"]["background"]
        assert (THEMES / light / a.data["screen"]["background"]["file"]).read_bytes() == \
               (THEMES / rich / b.data["screen"]["background"]["file"]).read_bytes()
        assert a.data["name"].endswith(", light green") and b.data["name"].endswith(", rich green")
        ra, ga, ba = (int(a.key_color()[i:i + 2], 16) for i in (1, 3, 5))
        rb, gb, bb = (int(b.key_color()[i:i + 2], 16) for i in (1, 3, 5))
        assert rb == 0 and bb < ba and gb > 180 and ra > 0              # rich: no red in it, less blue, still bright

    def at(over, x0, x1, y0, y1):
        return [over.getpixel((x, y)) for x in range(x0, x1, 2) for y in range(y0, y1, 2)]

    def like(p, c, slack=36):
        return p[3] > 200 and all(abs(p[i] - int(c[1 + 2 * i:3 + 2 * i], 16)) <= slack for i in range(3))

    theme = load_theme(THEMES / "hyperspace")
    t = tones(theme.key_color())
    clock = at(render_overlay(theme, 1920, 462, demo_values(0), now=1_800_000_000), 60, 520, 60, 230)
    assert any(like(p, t["ink"]) for p in clock) and any(like(p, t["paper"]) for p in clock)   # navy digits, pale edge
    # The dial: all ink with a pale edge and no filling at 0 %, mostly filling at 100 %.
    empty = at(render_overlay(theme, 1920, 462, {**demo_values(0), "gpu_load": 0}), 1240, 1590, 60, 420)
    full = at(render_overlay(theme, 1920, 462, {**demo_values(0), "gpu_load": 100}), 1240, 1590, 60, 420)
    half = at(render_overlay(theme, 1920, 462, {**demo_values(0), "gpu_load": 50}), 1240, 1590, 60, 420)
    ink0, ink50, ink100 = (sum(like(p, t["ink"]) for p in px) for px in (empty, half, full))
    fill0, fill50, fill100 = (sum(like(p, t["fill"], 24) for p in px) for px in (empty, half, full))
    assert ink0 > 2000 and fill0 == 0                                   # visible when empty: the whole ring, in ink
    assert any(like(p, t["paper"]) for p in empty)
    assert 0 < fill50 < fill100 and 0.35 < fill50 / fill100 < 0.65      # it fills in step with the reading
    assert ink0 > ink50 > ink100 > 300                                  # ... and the body still frames it when full
    # The rule follows the colour the lights really show: the owner's own choice wins over the theme's.
    theme.data["key_color"] = "#2BD437"
    assert next(w for w in theme.widgets(1920, 462) if w["type"] == "clock")["color"] == tones("#2BD437")["ink"]
    # A theme can opt out; the other layouts keep their colours.
    base = {"layout": "gpu", "text": "#FFFFFF", "accent": "#8FA8FF", "outline": "#000000D0"}
    off = expand({**base, "contrast": "off"}, "wide", "#0020FF")
    assert next(w for w in off if w["type"] == "clock")["color"] == "#FFFFFF"
    assert [w["color"] for w in off if w["type"] == "gauge"] == ["#8FA8FF"] and not any(w.get("rim") for w in off)
    plain = expand({"layout": "gauges", "text": "#FFFFFF", "accent": "#8FA8FF"}, "wide", "#0020FF")
    assert next(w for w in plain if w["type"] == "clock")["color"] == "#FFFFFF"


def _levels(frame, full):
    return [max(c) / max(full) for c in frame]


def test_owner_effects_stay_bright_and_keep_moving():
    from rigtheme.lighting import lane_colors
    full = (40, 200, 60)
    hexc = "#28C83C"
    times = [i * 0.05 for i in range(400)]                       # 20 seconds
    for effect in ("breathing", "pulse", "rotate"):
        spec = {"effect": effect, "colors": [hexc], "speed": 0.5, "_role": "fans"}
        frames = [render_effect(spec, 12, t) for t in times]
        per_light = [[_levels(f, full)[i] for f in frames] for i in range(12)]
        for levels in per_light:
            assert sum(v > 0.9 for v in levels) / len(levels) > 0.5      # most of the time at full
            assert min(levels) > 0.05 and min(levels) < 0.5               # the dip is clear, and never black
        assert len({tuple(f) for f in frames}) > 20                       # always moving
    ring = render_effect({"effect": "rotate", "colors": [hexc], "speed": 0.5}, 12, 1.0)
    assert len(set(ring)) > 2 and max(ring) == full                       # a dip on a lit ring, not a flat colour
    slow = {"effect": "breathing", "colors": [hexc], "speed": 0.0}
    fast = {"effect": "breathing", "colors": [hexc], "speed": 1.0}
    assert render_effect(slow, 4, 0.6) == [full] * 4 and render_effect(fast, 4, 0.6)[0] != full   # speed is real

    still = {"effect": "static", "colors": [hexc], "speed": 0.5}
    assert all(render_effect({**still, "_role": "fans"}, 12, t) == [full] * 12 for t in times)   # fans hold steady
    for t in times:                                              # a lit cable of three guides
        frame = lane_colors({**still, "_role": "strip"}, 60, 3, t)
        lanes = [_levels(frame[k * 20:(k + 1) * 20], full) for k in range(3)]
        assert min(min(lane) for lane in lanes) > 0.05           # never black
        assert all(max(lane) > 0.9 for lane in lanes)            # and every guide keeps a lit stretch
    assert lanes[0] != lanes[1] != lanes[2]                      # the guides run a little apart


def test_each_style_has_its_own_slow_strimer_effect():
    """2026-12-12: the cables looked hurried and the same in every style. Wide dimmed areas, moving slowly;
    a different picture per style; and in the breathing style the cable breathes with the fans."""
    full, hexc = (40, 200, 60), "#28C83C"
    times = [i * 0.1 for i in range(600)]                        # one minute, ten looks a second
    seen = {}
    for effect in ("breathing", "pulse", "static", "rotate"):
        spec = {"effect": effect, "colors": [hexc], "speed": 0.5}
        strip = [_levels(render_effect({**spec, "_role": "strip"}, 30, t), full) for t in times]
        fans = [_levels(render_effect({**spec, "_role": "fans"}, 30, t), full) for t in times]
        seen[effect] = tuple(tuple(round(v, 2) for v in f) for f in strip)
        assert min(min(f) for f in strip) > 0.05                 # never black
        assert len(set(seen[effect])) > (10 if effect == "breathing" else 40)    # always moving
        if effect == "breathing":
            assert strip == fans                                 # one breath, cable and fans together
            continue
        dim = [sum(v < 0.5 for v in f) / 30 for f in strip]
        assert max(dim) >= 0.3                                   # a large dimmed area ...
        assert sum(d >= 0.2 for d in dim) / len(dim) > 0.5       # ... there most of the time
        jump = max(abs(a - b) for f0, f1 in zip(strip, strip[1:]) for a, b in zip(f0, f1))
        assert jump < 0.2                                        # slow: no light changes much in a tenth of a second
        centre = [sum(i for i, v in enumerate(f) if v < 0.5) / max(1, sum(v < 0.5 for v in f)) for f in strip]
        still_dim = [abs(a - b) for a, b, d0, d1 in zip(centre, centre[1:], dim, dim[1:]) if d0 > 0.15 and d1 > 0.15]
        assert sorted(still_dim)[len(still_dim) // 2] < 1.0      # the area moves under 10 lights a second
        if effect == "pulse":
            assert all(max(f) > 0.9 for f in strip)              # the cable does not flicker with the beat, and is never all dim
    assert len(set(seen.values())) == 4                          # four different pictures
    off = {"effect": "static", "colors": [hexc], "speed": 0.5, "_role": "strip", "sweep": False}
    assert render_effect(off, 30, 3.0) == [full] * 30            # a theme can still ask for a cable that holds still


def test_owner_effect_and_speed_sit_on_top_of_any_theme():
    from rigtheme.lighting import board_plan, with_choice
    theme = {"effect": "snowfall", "colors": ["#FFFFFF", "#F4F7FF"], "speed": 0.45, "min": 0.07,
             "zones": {"strip": {"effect": "chase"}}, "board": {"effect": "Scan", "speed": 0.9}}
    assert with_choice(theme) == theme                                   # nothing chosen: the theme's own
    got = with_choice(theme, "rotate", 0.8)
    assert (got["effect"], got["speed"], got["colors"]) == ("rotate", 0.8, theme["colors"])
    assert "zones" not in got and "board" not in got and "min" not in got
    assert board_plan(got) == ("Cram", (255, 255, 255), 0.8)
    assert with_choice(theme, None, 0.2)["effect"] == "snowfall" and with_choice(theme, None, 0.2)["speed"] == 0.2
    assert board_plan(with_choice(theme, None, 0.2))[2] == 0.2           # the slider also drives a board effect
    assert with_choice(theme, "disco")["effect"] == "snowfall"           # unknown names change nothing


def test_whole_board_frames_go_out_as_one_write():
    sim = SimLighting()
    runner = LightingRunner(sim, fps=30, log=lambda m: None)
    runner.set_theme({"effect": "rotate", "colors": ["#FFFFFF"], "speed": 0.5}, {"frames": "device", "fps": 10})
    runner.step(0.0)
    runner.step(0.5)
    assert sim.frames == 2 and sim.writes == 0 and set(sim.sent) == {0, 1}   # both zones in each frame, no zone writes
    assert runner.rate == 10
    runner.set_theme({"effect": "static", "colors": ["#FFFFFF"]}, {"frames": "device"})
    for t in (1.0, 1.1, 1.2):
        runner.step(t)
    assert sim.frames == 3                                               # a steady look is written once


def test_a_board_that_exchanges_red_and_green_gets_them_sent_exchanged():
    # ASRock B860, 2026-12-12: driven light by light it showed green as pink and pink as teal after a restart.
    from rigtheme.lighting import reorder
    assert reorder([(10, 200, 30)], "grb") == [(200, 10, 30)] and reorder([(1, 2, 3)], "rgb") == [(1, 2, 3)]
    assert reorder([(1, 2, 3)], "nonsense") == [(1, 2, 3)]                 # an unknown order changes nothing
    zones = [{"device": "Mouse", "zone": "Logo", "leds": 1}, {"device": "Board", "zone": "A", "leds": 4},
             {"device": "Board", "zone": "B", "leds": 4}]
    profile = {"frames": "device", "order": "grb", "zones": [
        {"device": "Board", "zone": "A", "leds": 4, "role": "fans"},
        {"device": "Board", "zone": "B", "leds": 4, "role": "fans", "order": "rgb"}]}      # one header says otherwise
    sim = SimLighting(zones)
    runner = LightingRunner(sim, fps=30, log=lambda m: None)
    runner.set_theme({"effect": "static", "colors": ["#0AC81E"]}, profile)
    runner.step(0.0)
    assert sim.sent[1][0] == (200, 10, 30) and sim.sent[2][0] == (10, 200, 30)
    assert 0 not in sim.sent                                                # the mouse is not in the profile: left alone
    runner.identify = True                                                  # the bench aids go through the same last step
    runner.step(1.0)
    r, g, b = sim.sent[1][0]
    from rigtheme.lighting import identify_colors
    assert (g, r, b) == identify_colors(1, 4, 1.0)[0]


class _Cooler:
    """Stands in for Windows: one cooler program, its log, its USB screen."""

    def __init__(self, tmp_path):
        self.exe = tmp_path / "Cooler.exe"
        self.exe.write_bytes(b"x")
        self.log = tmp_path / "main.log"
        self.installed, self.alive, self.plugged, self.stops, self.starts = True, True, True, 0, []
        self.c = {"id": "aio", "name": "Maker App", "what": "AIO screen", "log": str(self.log),
                  "ok": r"HID usb device\[[^\]]*\]: \S+ ok", "lost": r"HID device not found|Cannot write to hid device"}

    def say(self, *lines, age=0.0):
        import os as _os
        with self.log.open("a", encoding="utf-8") as f:
            f.writelines(f"[2026-12-12 09:25:17.473] {ln}\n" for ln in lines)
        _os.utime(self.log, (time.time() - age, time.time() - age))

    def command(self, c):
        return (self.exe, "-autoRun") if self.installed else None

    def running(self, exe):
        return [1] if self.alive else []

    def log_path(self, c):
        return self.log

    def plugged_in(self, c):
        return self.plugged

    def stop(self, exe):
        self.stops += 1
        self.alive = False

    def start(self, exe, args):
        self.starts.append((exe, args))
        self.alive = True


def test_the_cooler_programs_state_is_read_from_its_own_log(tmp_path):
    """The AIO screen is run by its maker's program; RigTheme reads that program's last word about the screen."""
    from rigtheme import companions
    w = _Cooler(tmp_path)
    assert companions.check(w.c, w)["state"] == "running"            # no word yet
    w.say("[info]  HID usb device[ENERGLO]: 1FB8686A05A6 ok")
    assert companions.check(w.c, w)["state"] == "ok"
    w.say("[error] HID usb device update fail: Cannot write to hid device", "[error] HID device not found")
    st = companions.check(w.c, w)
    assert st["state"] == "lost" and "not found" in st["detail"]
    w.plugged = False
    assert companions.check(w.c, w)["state"] == "unplugged"
    w.plugged = True
    w.say("[info]  HID usb device[ENERGLO]: 1FB8686A05A6 ok")
    assert companions.check(w.c, w)["state"] == "ok"                 # it found the screen again
    w.alive = False
    assert companions.check(w.c, w)["state"] == "closed"
    w.installed = False
    assert companions.check(w.c, w)["state"] == "absent"
    assert companions._split('"C:\\Some Folder\\App.exe" -autoRun') == ("C:\\Some Folder\\App.exe", "-autoRun")
    assert companions._split("C:\\MasterCraft\\MasterCraft.exe -autoRun") == ("C:\\MasterCraft\\MasterCraft.exe", "-autoRun")


def test_a_cooler_program_that_lost_its_screen_is_restarted(tmp_path):
    """2026-12-12: a driver install restarted the USB devices, MasterCraft gave up and the AIO screen went dark."""
    from rigtheme import companions
    w, said, now = _Cooler(tmp_path), [], [1000.0]
    guard = companions.Guard(said.append, known=[w.c], probe=w, clock=lambda: now[0], every=10)

    def tick(seconds=10.0):
        now[0] += seconds
        guard.tick()

    w.say("[info]  HID usb device[ENERGLO]: 1FB8686A05A6 ok")
    tick()
    assert not w.starts and guard.report() == [{"id": "aio", "name": "Maker App", "what": "AIO screen", "state": "ok"}]
    w.say("[error] Cannot write to hid device", "[error] HID device not found", age=5)
    tick()
    assert not w.starts                                              # it gets a moment to find the screen itself
    w.say(age=30)
    tick()
    assert w.stops == 1 and w.starts == [(w.exe, "-autoRun")]        # restarted the way Windows starts it
    assert any("restarting it" in m for m in said)
    tick()
    tick()
    assert len(w.starts) == 1                                        # not again while the first restart settles
    w.say("[info]  HID usb device[ENERGLO]: 1FB8686A05A6 ok")
    tick()
    assert guard.report()[0]["state"] == "ok" and len(w.starts) == 1

    # A screen that is unplugged is not a reason to restart anything, and a program the owner closed stays closed.
    w.say("[error] HID device not found", age=60)
    w.plugged = False
    tick(200)
    assert len(w.starts) == 1
    w.plugged, w.alive = True, False
    tick(200)
    assert len(w.starts) == 1 and guard.report()[0]["state"] == "closed"

    # A fault a restart does not mend: three tries in an hour, then it is left alone.
    w.alive = True
    for _ in range(8):
        tick(130)
    assert len(w.starts) == 3 and any("left alone" in m for m in said)     # the first one counts


def test_a_restart_that_left_the_cooler_program_closed_is_finished(tmp_path):
    from rigtheme import companions
    w, now = _Cooler(tmp_path), [0.0]
    w.start = lambda exe, args: w.starts.append((exe, args))        # the start does not take the first time
    guard = companions.Guard(lambda m: None, known=[w.c], probe=w, clock=lambda: now[0], every=10)
    w.say("[error] HID device not found", age=60)
    for _ in range(4):
        now[0] += 10
        guard.tick()
    assert w.stops == 1 and len(w.starts) >= 2                       # stopped once, started until it runs


def test_lights_start_over_when_the_lighting_devices_change():
    """A mouse plugged in lands in front of the motherboard in OpenRGB's list: the agent must notice and rebuild."""
    from rigtheme.lighting import LightingRunner

    class Server:
        direct = True

        def __init__(self):
            self.connects, self.closed, self.order, self.sent, self.moved = 0, 0, ["board"], [], False

        def connect(self):
            self.connects += 1
            self.live = list(self.order)

        def changed(self):
            return self.live != self.order

        def zones(self):
            return [{"device": d, "zone": "z", "leds": 2} for d in self.live]

        def set_zone(self, index, colors):
            self.sent.append(self.live[index])

        def resize(self, index, leds):
            pass

        def close(self):
            self.closed += 1

    import rigtheme.lighting as L
    server, said = Server(), []
    old, L.DEVICE_CHECK_SECONDS = L.DEVICE_CHECK_SECONDS, 0.02
    try:
        runner = LightingRunner(server, fps=200, log=said.append)
        runner.set_theme({"effect": "rotate", "colors": ["#FF0000"], "speed": 1.0},
                         {"zones": [{"device": "board", "zone": "z", "leds": 2, "role": "fans"}]})
        runner.start()
        time.sleep(0.25)
        server.order = ["mouse", "board"]                  # OpenRGB scanned again
        time.sleep(0.2)
        server.sent.clear()
        time.sleep(0.3)
        runner.stop()
    finally:
        L.DEVICE_CHECK_SECONDS = old
    assert server.connects == 2 and any("devices changed" in m for m in said)
    assert server.sent and set(server.sent) == {"board"}           # never the mouse


def test_the_owner_can_choose_the_light_colour_per_theme(home):
    from rigtheme import looks
    from rigtheme.lighting import render_effect, with_choice
    base = {"effect": "static", "colors": ["#FFFFFF"], "speed": 0.4, "zones": {"strip": {"colors": ["#00FF00"]}}}
    blue = with_choice(base, color="#1E6BFF")
    assert render_effect(blue, 4, 0.0) == [(30, 107, 255)] * 4 and "colors" not in blue["zones"]["strip"]
    cycle = with_choice(base, "breathing", 0.5, "rainbow")
    assert cycle["hue_cycle"] == 12 and render_effect({**cycle, "hue_spread": 0}, 2, 0.0) == [(255, 0, 0)] * 2
    back = with_choice({**base, "hue_cycle": 12}, color="#FFFFFF")
    assert "hue_cycle" not in back                                                           # a plain colour ends the cycle
    assert looks.set_style("hidden-cove", color="#1e6bff") == {"color": "#1E6BFF"}
    assert looks.set_style("hidden-cove", "pulse", 70) == {"color": "#1E6BFF", "effect": "pulse", "speed": 70}
    assert looks.set_style("hidden-cove", color="rainbow")["color"] == "rainbow"
    assert "color" not in looks.set_style("hidden-cove", color="not a colour")              # anything else: the theme's own
    assert looks.styles()["hidden-cove"] == {"effect": "pulse", "speed": 70}


def test_rgb_colour_cycle_sits_on_top_of_every_style():
    from rigtheme.lighting import board_plan, render_effect, with_choice
    from rigtheme.theme import validate
    base = {"effect": "static", "colors": ["#FFFFFF"], "speed": 0.4, "hue_cycle": 12}
    assert render_effect({**base, "hue_spread": 0}, 8, 0.0) == [(255, 0, 0)] * 8             # starts on red
    assert render_effect({**base, "hue_spread": 0}, 8, 4.0) == [(0, 255, 0)] * 8             # a third round: green
    assert render_effect({**base, "hue_spread": 0}, 8, 8.0) == [(0, 0, 255)] * 8             # two thirds: blue
    assert render_effect({**base, "hue_spread": 0}, 8, 12.0) == [(255, 0, 0)] * 8            # and round again
    spread = render_effect(base, 8, 0.0)
    assert len(set(spread)) == 8 and all(max(px) == 255 for px in spread)                    # a slice of the wheel, full bright
    for fx in ("breathing", "pulse", "rotate", "static"):
        frames = [render_effect(with_choice(base, fx, 0.5), 8, k * 0.25) for k in range(48)]
        assert len({px for f in frames for px in f}) > 20                                      # the colour keeps moving
        assert all(min(px) == 0 for f in frames for px in f)                                   # always a pure colour, never white
    assert board_plan(base)[0] == "Spectrum"                                                 # boards with only their own effects
    assert validate({**json.loads((THEMES / "glow-bloom" / "theme.json").read_text("utf-8"))}) == []
    bad = json.loads((THEMES / "glow-bloom" / "theme.json").read_text("utf-8"))
    bad["lighting"]["hue_cycle"] = 0
    assert any("hue_cycle" in e for e in validate(bad))


def test_an_asrock_board_gets_whole_board_frames_without_a_profile():
    zones = [{"device": "ASRock B860 Challenger WiFi White", "zone": "Addressable Header 1", "leds": 20}]
    sim = SimLighting(zones)
    runner = LightingRunner(sim, fps=30, log=lambda m: None)
    runner.set_theme({"effect": "rotate", "colors": ["#FFFFFF"], "speed": 0.5}, {})
    runner.step(0.0)
    assert sim.frames == 1 and sim.writes == 0 and runner.rate == 12
    sim = SimLighting(zones)
    runner = LightingRunner(sim, fps=30, log=lambda m: None)
    runner.set_theme({"effect": "rotate", "colors": ["#FFFFFF"], "speed": 0.5}, {"frames": "zone"})
    runner.step(0.0)
    assert sim.writes == 1 and runner.rate == 30                         # a profile can still say otherwise
    other = LightingRunner(SimLighting(), fps=30, log=lambda m: None)
    other.set_theme({"effect": "static", "colors": ["#FFFFFF"]}, {})
    other.step(0.0)
    assert not other.whole_frames and other.rate == 30                   # other boards are untouched


def test_the_bench_light_map_drives_fans_and_cables_apart():
    prof = json.loads((THEMES.parent / "deploy" / "builds" / "cougar-cfv235-asrock-b860.json").read_text("utf-8"))["lighting"]
    sim = SimLighting([{"device": z["device"], "zone": z["zone"], "leds": z["leds"]} for z in prof["zones"]])
    runner = LightingRunner(sim, log=lambda m: None)
    runner.set_theme({"effect": "static", "colors": ["#FFFFFF"], "speed": 0.4}, {**prof, "white_balance": [1, 1, 1]})
    dimmed = set()
    for k in range(40):
        runner.step(k * 0.05)
        h3 = sim.sent[3]
        assert all(px == (255, 255, 255) for px in h3[:8] + h3[27:36])    # fans and the bar's tail stay steady
        assert all(px == (0, 0, 0) for px in h3[36:])                     # nothing is wired past light 35
        dimmed |= {i for i, px in enumerate(h3) if px != (255, 255, 255) and i < 36}
    assert dimmed and dimmed <= set(range(8, 27))                         # only the cables move, lights 8-26


def test_lights_wait_for_the_screen_on_a_new_look(home):
    from rigtheme.agent import Agent
    for tid in ("ufo-city", "blade-gaze"):
        (paths.themes_dir() / tid).mkdir(parents=True)
        data = json.loads((THEMES / tid / "theme.json").read_text(encoding="utf-8"))
        data["screen"]["background"] = {"type": "generated", "generator": "solid", "params": {"color": "#000000"}}
        (paths.themes_dir() / tid / "theme.json").write_text(json.dumps(data), encoding="utf-8")
    paths.set_active_theme("ufo-city")
    a = Agent(sim_screens=[(480, 116)], sim_lighting=True, preview_dir=home / "preview")
    a.reload_theme()
    green = a.lighting.lighting["colors"]
    assert green == ["#2BD437"]                                          # first start: nothing to wait for

    class Panel:                                                         # a screen that is still loading
        shown = -1

        def is_alive(self):
            return True

    a.runners["lcd"] = panel = Panel()
    paths.set_active_theme("blade-gaze")
    a.reload_theme()
    a.sync_lights()
    assert a.theme.id == "blade-gaze" and a.lighting.lighting["colors"] == green   # screen first, lights held
    from rigtheme import looks
    looks.set_style("ufo-city", speed=80)
    looks.set_style("blade-gaze", "breathing", 20)
    a.apply_settings()
    assert a.lighting.lighting["colors"] == green and a.lighting.lighting["speed"] == 0.8   # a slider does not jump the gun
    panel.shown = a.generation
    a.sync_lights()
    assert a.lighting.lighting["colors"] == ["#0020FF"]                  # the picture is up: lights follow
    assert (a.lighting.lighting["effect"], a.lighting.lighting["speed"]) == ("breathing", 0.2)   # each look keeps its own style
    assert looks.set_style("blade-gaze", "") == {"speed": 20}            # hand the effect back to the theme
    a.apply_settings()
    assert a.lighting.lighting["effect"] == "rotate"

    st = paths.get_state()
    st["lights_delay"] = 5
    paths.write_json(paths.home() / "state.json", st)
    paths.set_active_theme("ufo-city")
    a.reload_theme()
    panel.shown = a.generation
    a.sync_lights()
    assert a.lighting.lighting["colors"] == ["#0020FF"]                  # the extra wait is honoured
    a._ready_at -= 5
    a.sync_lights()
    assert a.lighting.lighting["colors"] == green
    del a.runners["lcd"]
    paths.set_active_theme("blade-gaze")
    a.reload_theme()
    a._ready_at = None
    st["lights_delay"] = 0
    a.lights_delay = 0.0
    a.sync_lights()
    assert a.lighting.lighting["colors"] == ["#0020FF"]                  # no screen at all: straight away


def test_a_header_can_be_split_into_fans_and_a_strimer():
    sim = SimLighting([{"device": "B", "zone": "H1", "leds": 60}])
    runner = LightingRunner(sim, fps=30, log=lambda m: None)
    profile = {"zones": [{"device": "B", "zone": "H1", "leds": 60, "parts": [
        {"role": "fans", "start": 0, "leds": 24, "lanes": 2}, {"role": "strip", "start": 24, "leds": 30, "lanes": 3}]}]}
    for effect in ("static", "breathing", "pulse", "rotate"):
        runner.set_theme({"effect": effect, "colors": ["#FFFFFF"], "speed": 0.5}, profile)
        shaped = 0
        for i in range(160):
            runner.step(i * 0.05)
            frame = sim.sent[0]
            assert len(frame) == 60 and frame[54:] == [(0, 0, 0)] * 6        # lights no part claims stay dark
            cable = frame[24:54]
            shaped += len(set(cable)) > 1
            if effect == "static":
                assert frame[:24] == [(255, 255, 255)] * 24                  # the fans hold steady meanwhile
            if effect == "breathing":
                assert set(cable) == set(frame[:24]) and len(set(cable)) == 1   # the cable breathes with the fans
        assert effect == "breathing" or shaped > 80, effect                  # in the other styles the cable has its own picture


# ---------------- a board that runs only its own effects, offered by name (Gigabyte, lights only) ----------------
def test_owner_can_pick_the_boards_own_effect_by_name_and_off_is_black():
    from rigtheme.lighting import board_plan, board_preview, render_effect, with_choice
    gb = {"hue_cycle": "Color Cycle", "pulse": "Double Flash", "snowfall": "Breathing", "off": "Static"}
    theme = {"effect": "snowfall", "colors": ["#FFFFFF"], "speed": 0.4}
    assert board_plan(theme, board_map=gb) == ("Breathing", (255, 255, 255), 0.4)
    assert board_plan({**theme, "hue_cycle": 12}, board_map=gb)[0] == "Color Cycle"
    assert board_plan({**theme, "hue_cycle": 12})[0] == "Spectrum"                    # ASRock's name stays the default
    chosen = with_choice(theme, "board:Wave 2", 0.9, "#00FF00")
    assert chosen["effect"] == "board:Wave 2"
    assert board_plan(chosen, board_map=gb) == ("Wave 2", (0, 255, 0), 0.9)            # the owner's pick wins the map
    assert board_plan({"effect": "off", "colors": ["#FFFFFF"]}, board_map=gb) == ("Static", (0, 0, 0), 0.0)
    assert board_plan({"effect": "off"})[:2] == ("Off", (0, 0, 0))
    assert with_choice(theme, "board:")["effect"] == "board:"                          # odd, but harmless: Static
    for name in ("Static", "Breathing", "Flashing", "Double Flash", "Color Cycle", "Wave", "Wave 3", "Random", "Cram", "Unknown"):
        spec = {"effect": "board:" + name, "colors": ["#3366FF"], "speed": 0.5}
        assert not str(board_preview(spec)["effect"]).startswith("board:")
        frames = [render_effect(spec, 12, t) for t in (0.0, 0.7, 1.9)]
        assert all(len(f) == 12 and all(len(c) == 3 for c in f) for f in frames)
    assert render_effect({"effect": "board:Static", "colors": ["#3366FF"]}, 3, 1.0) == [(0x33, 0x66, 0xFF)] * 3


def test_mode_with_its_own_colour_gets_the_colour_and_modes_are_listed_for_the_app():
    from openrgb.utils import DeviceType, ModeColors, RGBColor
    from rigtheme.lighting import OpenRGBLighting

    class Mode:
        def __init__(self, name, cm, colors=None, speed=None, lo=None, hi=None, cmin=None, cmax=None):
            self.name, self.color_mode, self.colors, self.speed = name, cm, colors, speed
            self.speed_min, self.speed_max, self.colors_min, self.colors_max = lo, hi, cmin, cmax

    class Dev:
        def __init__(self, kind, modes):
            self.type, self.modes, self.sent, self.painted = kind, modes, [], []
        def set_mode(self, m):
            self.sent.append((m.name, list(m.colors or []), m.speed))
        def set_color(self, c):
            self.painted.append(c)

    gb = Dev(DeviceType.MOTHERBOARD, [
        Mode("Direct", ModeColors.PER_LED),
        Mode("Static", ModeColors.MODE_SPECIFIC, [RGBColor(255, 0, 0)], cmin=1, cmax=1),
        Mode("Breathing", ModeColors.MODE_SPECIFIC, [RGBColor(255, 0, 0)], 4, 9, 0, 1, 1),
        Mode("Color Cycle", ModeColors.NONE, None, 4, 9, 0),
        Mode("Random", ModeColors.NONE)])
    mouse = Dev(DeviceType.MOUSE, [Mode("Static", ModeColors.PER_LED, None)])
    lights = OpenRGBLighting()
    lights.client = type("C", (), {"devices": [mouse, gb]})()
    lights.board_effect("Breathing", (0, 0, 255), 1.0)
    assert gb.sent[0] == ("Static", [RGBColor(0, 0, 255)], None)                       # its own colour, not red
    assert gb.sent[1] == ("Breathing", [RGBColor(0, 0, 255)], 0)                       # fastest: Gigabyte counts down
    assert mouse.sent == [("Static", [], None)] and mouse.painted == [RGBColor(0, 0, 255)]
    assert lights.board_modes() == [{"name": "Static", "color": True, "speed": False},
                                    {"name": "Breathing", "color": True, "speed": True},
                                    {"name": "Color Cycle", "color": False, "speed": True},
                                    {"name": "Random", "color": False, "speed": False}]


def test_runner_reads_the_boards_effects_and_sizes_empty_headers_when_it_connects():
    def zones():
        return [{"device": "Z790 UD AC", "zone": "D_LED1", "leds": 0}, {"device": "Z790 UD AC", "zone": "LED_C1", "leds": 1},
                {"device": "Z790 UD AC", "zone": "D_LED2", "leds": 0}, {"device": "Z790 UD AC", "zone": "Spare", "leds": 0, "single": True}]
    for profile, want in (({"board_effects": True}, 120), ({"board_effects": True, "header_leds": 200}, 200),
                          ({"board_effects": True, "header_leds": 0}, 0),
                          ({}, 120),                 # no light map on this PC: what RigTheme finds, it lights (2026-12-14)
                          ({"zones": [{"device": "Z790 UD AC", "zone": "LED_C1", "leds": 1}]}, 0)):   # a light map's counts stand
        sim, said = SimLighting(zones()), []
        runner = LightingRunner(sim, fps=50, log=said.append)
        runner.set_theme({"effect": "static", "colors": ["#FFFFFF"]}, profile)
        runner.start()
        try:
            deadline = time.time() + 3
            while not runner.connected and time.time() < deadline:
                time.sleep(0.05)
            time.sleep(0.2)
            assert [z["leds"] for z in sim.zones()] == [want, 1, want, 0], profile
            assert [m["name"] for m in runner.modes] == (["Static", "Breathing", "Color Cycle"] if profile.get("board_effects") else [])
            assert any("D_LED1, Z790 UD AC D_LED2 had no lights set" in m for m in said) == bool(want)
        finally:
            runner.stop()


def test_openrgb_sizes_only_addressable_headers_with_no_lights():
    from openrgb.utils import ZoneType
    from rigtheme.lighting import OpenRGBLighting

    class Zone:
        def __init__(self, name, kind, leds, top=1024):
            self.name, self.type, self.leds, self.top, self.asked = name, kind, [None] * leds, top, None
        def resize(self, n):
            self.asked = n
            if n <= self.top:                        # OpenRGB ignores a size outside the zone's range
                self.leds = [None] * n

    dev = type("Dev", (), {"name": "B650 AORUS ELITE AX"})()
    zs = [Zone("D_LED1", ZoneType.LINEAR, 0), Zone("D_LED2", ZoneType.LINEAR, 0, top=60),
          Zone("LED_C1", ZoneType.SINGLE, 0), Zone("Strip", ZoneType.LINEAR, 40)]
    lights = OpenRGBLighting()
    lights._flat = [(dev, z) for z in zs]
    assert lights.size_headers(120) == ["B650 AORUS ELITE AX D_LED1"]
    assert [len(z.leds) for z in zs] == [120, 0, 0, 40] and [z.asked for z in zs] == [120, 120, None, None]


def test_the_installer_restarts_the_lighting_server_after_sign_in():
    # ASRock B860, 2026-12-12: after every restart of the PC the lights showed red and green exchanged until the
    # lighting server was restarted once. The wake task does that restart; it must also run after sign-in, and
    # the bench check must fail on a PC where it does not.
    root = Path(__file__).resolve().parent.parent
    inst = (root / "phase2" / "install_rigtheme.ps1").read_text("utf-8")
    assert "$afterSignIn = New-ScheduledTaskTrigger -AtLogOn" in inst and "$afterSignIn.Delay = 'PT30S'" in inst
    assert "-TaskName 'RigTheme-Wake' -Force -Trigger @($onWake, $afterSignIn)" in inst
    check = (root / "tools" / "bench_check.ps1").read_text("utf-8")
    assert "MSFT_TaskLogonTrigger" in check and "restarts after sign-in" in check


def test_plain_white_after_sign_in_until_the_lighting_server_restarts():
    # ASRock B860, 2026-12-12: for the first ~50 s after sign-in the board shows red and green exchanged.
    logs = []
    profile = {"frames": "device", "boot_settle": 75}

    def runner_for(age, prof=profile):
        sim = SimLighting()
        r = LightingRunner(sim, fps=30, log=logs.append)
        r.server_age = lambda: age
        r.set_theme({"effect": "static", "colors": ["#00C81E"]}, prof)
        r._on_connect()
        r.step(0.0)
        return sim, r

    sim, runner = runner_for(5.0)                       # the server started with Windows a moment ago
    r, g, b = sim.sent[0][0]
    assert r == g and r > b > 0                         # no hue that an exchange of red and green could change
    runner._dirty = True                                # what a new connection does
    runner._on_connect()                                # the wake task restarted the server
    runner.step(1.0)
    assert sim.sent[0][0] == (0, 200, 30)
    assert any("theme colours from now on" in m for m in logs)

    sim, runner = runner_for(5.0)                       # the restart never comes: the limit ends it
    runner._settle_until = time.monotonic() - 1
    runner.step(1.0)
    runner.step(2.0)
    assert sim.sent[0][0] == (0, 200, 30)

    sim, _ = runner_for(4000.0)                         # RigTheme restarted in the middle of a session
    assert sim.sent[0][0] == (0, 200, 30)
    sim, _ = runner_for(None)                           # cannot tell: leave the colours alone
    assert sim.sent[0][0] == (0, 200, 30)
    sim, _ = runner_for(5.0, {"frames": "device"})      # a board that does not ask for it
    assert sim.sent[0][0] == (0, 200, 30)

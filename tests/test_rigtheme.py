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
SAMPLES = Path(__file__).resolve().parent / "themes"      # made-here themes RigTheme no longer ships, kept as test samples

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


def test_an_unknown_screen_is_named_by_its_maker_and_ids_and_never_opened(home):
    """2026-12-20: a Thermalright Trofeo 360 screen (USB 0416:5302) was on but "not detected": RigTheme had no row
    for it and said only "No known LCD panel". Now the USB devices of makers that ship PC screens are named."""
    from types import SimpleNamespace
    from rigtheme import devices
    rows = [{"DeviceID": "USB\\VID_0416&PID_5302\\USBDISPLAY", "Name": "USB Composite Device", "Service": "usbccgp", "PNPClass": "USB", "Status": "OK"},
            {"DeviceID": "USB\\VID_0416&PID_5302&MI_01\\7&2F8", "Name": "WinUsb Device", "Service": "WINUSB", "PNPClass": "USBDevice", "Status": "OK"},
            {"DeviceID": "HID\\VID_0416&PID_5302&MI_00\\8&166", "Name": "HID-compliant vendor-defined device", "Service": "", "PNPClass": "HIDClass", "Status": "OK"},
            {"DeviceID": "USB\\VID_1532&PID_0088\\5&1", "Name": "Razer Basilisk Ultimate", "Service": "usbccgp", "PNPClass": "USB", "Status": "OK"},
            {"DeviceID": "USB\\VID_33C3&PID_7788\\6&2", "Name": "USB Serial Device", "Service": "usbser", "PNPClass": "Ports", "Status": "OK"},
            {"DeviceID": "USB\\ROOT_HUB30\\4&1", "Name": "USB Root Hub", "Service": "USBHUB3", "PNPClass": "USB", "Status": "OK"}]
    usb = devices.usb_devices(run=lambda *a, **k: SimpleNamespace(stdout=json.dumps(rows)))
    trofeo = next(d for d in usb if (d["vid"], d["pid"]) == (0x0416, 0x5302))
    assert len(usb) == 3 and "WINUSB" in trofeo["service"] and "WinUsb Device" in trofeo["name"]     # one row, its interfaces folded in
    maybe = devices.maybe_screens([d for d in usb if (d["vid"], d["pid"]) != (0x0416, 0x5302) or not devices.classify(0x0416, 0x5302)])
    assert all(d["vid"] != 0x1532 for d in maybe)                            # a mouse maker is no screen maker
    assert all(devices.classify(d["vid"], d["pid"]) is None for d in maybe)  # a screen with a row is not "maybe"
    assert devices.usb_devices(run=lambda *a, **k: SimpleNamespace(stdout="not json")) == []
    # a maker's device with no row is reported with its maker
    assert devices.maybe_screens([{"vid": 0x0416, "pid": 0x9999, "name": "x", "service": "", "kind": "", "status": "OK"}])[0]["maker"].endswith("(Thermalright screens)")


def test_every_screen_row_names_a_driver_that_exists():
    from rigtheme import devices
    for s in devices.SCREENS:
        assert s.driver is None or s.driver in devices.DRIVERS, s
        assert s.maker and s.name and (s.pid_last is None or s.pid_last >= s.pid)


# ---------------- Themes ----------------
def test_starter_themes_are_valid():
    themes = list_themes(THEMES)
    # 61 footage themes + 4 that pair a board with a card ("duo", lights-only PCs). The made-here themes were all
    # retired on 2026-12-21 (the owner: "remove all of them"); they are test samples now (tests/themes).
    assert len(themes) == 65
    assert all({"footage", "duo"} & set(t.data["tags"]) for t in themes)
    assert all("lights-only" in t.data["tags"] for t in themes if "duo" in t.data["tags"])     # never on a screen PC
    retired = json.loads((REPO / "phase2" / "retired_themes.json").read_text(encoding="utf-8"))["themes"]
    assert not {t.id for t in themes} & set(retired)                                           # a retired one is gone
    assert {t.id for t in list_themes(SAMPLES)} == set(retired)                                # and kept as a sample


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
    t = load_theme(SAMPLES / "soft-aurora")
    comp = Compositor(t.without_overlay(), 240, 480)
    loop = t.screen["background"]["params"]["loop_seconds"]
    assert comp.frame(0.0, {}).tobytes() == comp.frame(loop, {}).tobytes()


def test_missing_sensor_prints_dashes_not_a_crash():
    t = load_theme(SAMPLES / "midnight-pop")
    img = render_overlay(t, 480, 960, {"cpu_temp": None})
    assert img.mode == "RGBA" and img.getbbox() is not None


def test_overlay_is_transparent_where_empty():
    t = load_theme(SAMPLES / "midnight-pop")
    assert render_overlay(t, 480, 960, demo_values()).getpixel((2, 2))[3] == 0


def test_validation_catches_bad_themes():
    good = json.loads((SAMPLES / "glacier-frost" / "theme.json").read_text(encoding="utf-8"))
    assert validate(good) == []
    assert validate({**good, "id": "Bad Id"})
    assert validate({**good, "lighting": {"effect": "disco"}})
    assert validate({**good, "screen": {"background": {"type": "video", "file": "../../secret.mp4"}}})
    with pytest.raises(ThemeError):
        Theme({**good, "schema": 99})


def test_bundle_is_repeatable_and_round_trips(tmp_path):
    src = SAMPLES / "sakura-drift"
    a, b = bundle(src), bundle(src)
    assert sha256(a) == sha256(b)
    t = unbundle(a, tmp_path / "out")
    assert t.id == "sakura-drift" and (tmp_path / "out" / "sakura-drift" / "theme.json").is_file()


def test_unbundle_refuses_path_escape(tmp_path):
    good = (SAMPLES / "sakura-drift" / "theme.json").read_bytes()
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
    got = hub.push(SAMPLES / "glacier-frost")
    assert got["version"] == 1
    assert hub.push(SAMPLES / "glacier-frost")["sha256"] == got["sha256"]      # pushing again is harmless
    assert [t["id"] for t in hub.themes()] == ["glacier-frost"]
    pulled = hub.pull("glacier-frost", tmp_path / "bench")
    assert bundle(pulled.root) == bundle(SAMPLES / "glacier-frost")           # byte-identical on the new PC

    edited = tmp_path / "edit" / "glacier-frost"
    edited.parent.mkdir()
    import shutil
    shutil.copytree(SAMPLES / "glacier-frost", edited)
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
        Hub(library, token="").push(SAMPLES / "glacier-frost")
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
    assert main(["install", str(SAMPLES / "soft-aurora"), str(SAMPLES / "midnight-pop")]) == 0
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
    t = load_theme(SAMPLES / "snowfall")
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
    t = load_theme(SAMPLES / "snowfall")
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
    t = load_theme(SAMPLES / "snowfall")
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
                                                "shortForecast": "Slight Chance Light Snow then Mostly Cloudy",
                                                "windSpeed": "5 to 10 mph"}]}}
        return {"properties": {"periods": [{"isDaytime": False, "temperature": 21},
                                           {"isDaytime": True, "temperature": {"value": 37}}]}}
    return get


def test_weather_reads_the_national_weather_service():
    from rigtheme.weather import icon_for, read_nws, short_text
    calls = []
    v, grid = read_nws(39.74561, -97.08921, "F", _fake_nws(calls))
    assert calls[0] == "https://api.weather.gov/points/39.7456,-97.0892"       # four decimals, as the service asks
    assert v == {"weather_temp": 28, "weather_text": "Light Snow", "weather_icon": "snow", "weather_hi": 37,
                 "weather_lo": 21, "weather_place": "Linn, KS", "weather_wind": "5\u201310", "weather_wind_unit": "mph"}
    calls.clear()
    c, _ = read_nws(39.7456, -97.0892, "C", _fake_nws(calls), grid)
    assert len(calls) == 2 and c["weather_temp"] == -2 and c["weather_hi"] == 3  # the place lookup is not repeated
    assert (c["weather_wind"], c["weather_wind_unit"]) == ("8\u201316", "km/h")       # a Celsius place: km/h
    assert icon_for("Mostly Clear", False) == "partly-night" and icon_for("Sunny") == "clear-day"
    assert icon_for("Showers And Thunderstorms") == "storm" and icon_for("Patchy Fog") == "fog"
    assert short_text("Mostly Cloudy") == "Mostly Cloudy"
    assert short_text("Chance Rain And Snow Showers Likely") == "Rain And Snow Showers"


# Real NWS hourly shortForecast phrases: the judge's (JUDGE-WX C_real_nws, G_icon_text_mismatch) and more of the
# service's own forms. What the screen shows, and the picture beside it.
NWS_PHRASES = {
    "Chance Light Rain And Patchy Fog": ("Light Rain", "rain"),
    "Isolated Showers And Thunderstorms": ("Showers And Thunderstorms", "storm"),
    "Freezing Rain And Sleet Likely": ("Freezing Rain And Sleet", "snow"),
    "Slight Chance Light Freezing Drizzle": ("Light Freezing Drizzle", "snow"),
    "Heavy Snow And Areas Of Blowing Snow": ("Heavy Snow", "snow"),
    "Patchy Freezing Drizzle And Patchy Freezing Fog": ("Freezing Drizzle", "snow"),
    "Mostly Sunny then Slight Chance Showers And Thunderstorms": ("Mostly Sunny", "partly-day"),
    "Light Rain Likely then Chance Light Snow": ("Light Rain", "rain"),
    "Severe Thunderstorms Possible": ("Severe Thunderstorms", "storm"),
    "Blowing Dust": ("Blowing Dust", "fog"),
    "Tropical Storm Conditions Possible": ("Tropical Storm Conditions", "storm"),
    "Hurricane Conditions Likely": ("Hurricane Conditions", "storm"),
    "Patchy Blowing Snow": ("Blowing Snow", "snow"),
    "Slight Chance Snow Showers then Sunny": ("Snow Showers", "snow"),
    "Rain And Snow Showers Likely then Snow Showers": ("Rain And Snow Showers", "snow"),
    "Chance Showers And Thunderstorms": ("Showers And Thunderstorms", "storm"),
    "Slight Chance Rain Showers then Mostly Cloudy": ("Rain Showers", "rain"),
    "Areas Of Smoke": ("Smoke", "fog"),
    "Haze": ("Haze", "fog"),
    "Patchy Fog": ("Fog", "fog"),
    "Wintry Mix Likely": ("Wintry Mix", "snow"),
    "Isolated Rain Showers And Patchy Fog": ("Rain Showers", "rain"),
    "Light Snow And Patchy Blowing Snow": ("Light Snow", "snow"),
    "Chance Rain And Freezing Rain": ("Rain And Freezing Rain", "snow"),
    "Slight Chance Of Hail": ("Hail", "storm"),
    "Tornado Watch": ("Tornado Watch", "storm"),
    "Partly Sunny": ("Partly Sunny", "partly-day"),
    "Mostly Cloudy": ("Mostly Cloudy", "cloud"),
    "Sunny": ("Sunny", "clear-day"),
    "Windy": ("Windy", "cloud"),
}


@pytest.mark.parametrize("raw", list(NWS_PHRASES))
def test_weather_shortens_a_real_forecast_by_its_meaning(raw):
    """JUDGE-WX B1 and M1: the first clause, without "Chance", "Patchy", "Likely", never ending on a word that
    needs another ("Light Rain And"), and a picture that agrees with the words shown."""
    from rigtheme.weather import icon_for, short_text
    shown, icon = NWS_PHRASES[raw]
    assert short_text(raw) == shown
    assert shown.split()[-1].lower() not in {"and", "or", "of", "then", "with", "in", "light", "heavy", "freezing",
                                              "chance", "slight", "patchy", "areas", "likely", "possible"}
    assert len(shown) <= 26 and "then" not in shown.split()
    assert icon_for(shown) == icon and icon_for(raw) == icon                      # from the words shown, or the whole


def test_weather_icons_never_show_sun_for_weather_they_do_not_know():
    from rigtheme.weather import icon_for
    for text in ("Hurricane Warning", "Tropical Storm", "Hail", "Blizzard", "Ice Pellets", "Blowing Sand", "Volcanic Ash",
                 "Dense Smoke", "Windy", "Breezy", "Cold", "", None):
        assert not icon_for(text).startswith("clear"), text
    assert icon_for("Mostly Clear", False) == "partly-night" and icon_for("Clear", False) == "clear-night"
    assert icon_for("Hot") == "clear-day" and icon_for("Fair") == "clear-day"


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
    assert w.values["weather_temp"] is None and w.values["weather_town"] is None


def test_weather_names_the_town_before_the_first_forecast_and_waits_again_when_it_is_old(home):
    """JUDGE-WX M4: a place set shows its town (and a dash) while no forecast is in, rather than no panel at all."""
    from rigtheme import paths, weather
    calls, down = [], {"hourly": True}
    ok = _fake_nws(calls)

    def get(url, timeout=10.0):
        if url == "H" and down["hourly"]:
            raise OSError("the service is down")
        return ok(url, timeout)

    w = weather.Weather(get=get)
    paths.write_json(paths.home() / "state.json", {"weather": {"lat": 39.7456, "lon": -97.0892, "place": "Richland, GA"}})
    w.poll(now=1000.0)
    assert w.values["weather_town"] == "Richland" and w.values["weather_place"] == "Richland, GA"
    assert w.values["weather_unit"] == "F" and w.values["weather_temp"] is None and w.values["weather_icon"] is None
    # no saved name: the service's own name for the point, from the first lookup, even with no forecast yet
    w2 = weather.Weather(get=get)
    paths.write_json(paths.home() / "state.json", {"weather": {"lat": 39.7456, "lon": -97.0892, "unit": "c"}})
    w2.poll(now=1000.0)
    assert w2.values["weather_town"] == "Linn" and w2.values["weather_unit"] == "C" and w2.values["weather_temp"] is None
    # a forecast comes; the service then fails: the last one stays until it is too old, then back to waiting
    down["hourly"] = False
    w2.poll(now=1200.0)
    assert w2.values["weather_temp"] == -2 and w2.values["weather_town"] == "Linn"
    down["hourly"] = True
    w2.poll(now=1200.0 + weather.REFRESH)
    assert w2.values["weather_temp"] == -2                                       # kept while it is fresh enough
    w2.poll(now=1200.0 + weather.STALE + 1)
    assert w2.values["weather_temp"] is None and w2.values["weather_text"] is None
    assert w2.values["weather_town"] == "Linn" and w2.values["weather_unit"] == "C"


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
    own = {"board_effects": True, "step_cycle": False}      # the board's own effects (else one clock steps it: test_one_clock)
    runner.set_theme(snow, own)
    for t in (0.0, 0.1, 0.2):
        runner.step(t)
    assert sim.board == [("Cram", (255, 255, 255), 0.45)] and sim.writes == 0    # sent once, no per-light frames
    runner.set_theme({"effect": "static", "colors": ["#00FF00"]}, own)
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
    assert fill_filter(1920, 462, 24, (1.0, 0.5), 1.5).startswith("scale=2880:692:force_original_aspect_ratio=increase:flags=area,crop=1920:462:")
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
                                                                           ("red", "skull-emblem-red"), ("orange", "sunset-shore"), ("purple", "amethyst-glow"),
                                                                           ("gold", "gold-vortex"), ("yellow", "amber-gems-yellow"), ("pink", "pink-bokeh"),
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

    # A colour can hold several screens: pressing the colour again steps on. The rotation changes colour at
    # every step (owner, 2026-12-16) and shows one screen per colour per visit: see test_rotation_colours.py.
    for tid in ("hyperspace", "moon-tide"):
        (paths.themes_dir() / tid).mkdir(parents=True)
        (paths.themes_dir() / tid / "theme.json").write_text("{}", encoding="utf-8")
    rows = looks.looks()
    blue = rows[-1]
    assert blue["id"] == "blue" and blue["themes"] == ["hyperspace", "moon-tide"]        # blade-gaze is not installed
    assert looks.next_theme("snowfall-forest", rows) == "hyperspace"
    assert looks.next_theme("hyperspace", rows) == "ufo-city"            # on to the next colour, not blue's second screen
    assert looks.next_theme("moon-tide", rows) == "ufo-city"
    assert looks.next_theme("snowfall-forest", rows, {"blue": "hyperspace"}) == "moon-tide"    # blue's turn again: its other screen
    assert looks.pick(blue, "ufo-city") == "hyperspace"
    assert looks.pick(blue, "hyperspace") == "moon-tide" and looks.pick(blue, "moon-tide") == "hyperspace"

    # The owner chooses each colour's screens: one taken out is passed over by the rotation and by the colour button.
    assert rows[0]["rotating"] == ["ufo-city"] and blue["rotating"] == blue["themes"]    # all in until they say so
    assert looks.set_in_rotation("hyperspace", False) == ["hyperspace"]
    rows = looks.looks()
    blue = rows[-1]
    assert blue["themes"] == ["hyperspace", "moon-tide"] and blue["rotating"] == ["moon-tide"]
    assert looks.next_theme("snowfall-forest", rows) == "moon-tide"      # hyperspace is passed over
    assert looks.next_theme("hyperspace", rows) == "ufo-city"            # from a screen that is out: on to the next colour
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
    from rigtheme.layouts import DARK, expand, gauge_colors, tones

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
                # The dial's body is solid ink, so it shows at 0 %; the reading fills it in the maker's colour.
                fill = gauge_colors(theme.key_color())[ring["source"][:3]]
                assert ring["track"] == want["ink"] and ring["color"] == fill and 0.3 < ring["inset"] < 0.8, tid
                assert "rim" not in marks                                # the tick marks keep the dark edge
                assert len(bars) == 3 and all(b["track"] == want["ink"] and b["color"] == fill for b in bars), tid
            seen[row["id"]] = want["ink"]
    assert seen["white"] == DARK and seen["rgb"] == DARK
    # Since 2026-12-21 the readouts take their colour from the picture ("guauge colors should go with the
    # picture"): light and rich green share their videos, so they share an ink; the other colours still differ.
    assert len({seen[k] for k in ("green", "cyan", "blue", "gold")}) == 4 and seen["rich-green"] == seen["green"]
    # Light green and rich green: the same videos, a different green on the lights, and named so in the app.
    by = {r["id"]: r for r in looks.DEFAULT_LOOKS}
    assert (by["green"]["name"], by["rich-green"]["name"]) == ("Light green", "Emerald green")
    for light, rich in zip(by["green"]["themes"][:2], by["rich-green"]["themes"][:2]):   # the shared videos lead
        a, b = load_theme(THEMES / light), load_theme(THEMES / rich)
        assert a.data["screen"]["background"] == b.data["screen"]["background"]
        assert (THEMES / light / a.data["screen"]["background"]["file"]).read_bytes() == \
               (THEMES / rich / b.data["screen"]["background"]["file"]).read_bytes()
        assert a.data["name"].endswith(", light green") and b.data["name"].endswith(", emerald green")    # his word, 12-21
        ra, ga, ba = (int(a.light_color()[i:i + 2], 16) for i in (1, 3, 5))     # the lights still differ
        rb, gb, bb = (int(b.light_color()[i:i + 2], 16) for i in (1, 3, 5))
        assert rb == 0 and bb < ba and gb > 150 and ra > 0              # emerald (#009E10, his pick): no red, less blue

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
    fill0, fill50, fill100 = (sum(like(p, gauge_colors(theme.key_color())["gpu"], 24) for p in px) for px in (empty, half, full))
    assert ink0 > 2000 and fill0 == 0                                   # visible when empty: the whole ring, in ink
    assert any(like(p, t["paper"]) for p in empty)
    assert 0 < fill50 < fill100 and 0.35 < fill50 / fill100 < 0.65      # it fills in step with the reading
    assert ink0 > ink50 > ink100 > 300                                  # ... and the body still frames it when full
    # The rule follows the picture, not the lights (2026-12-21): the owner's own light colour leaves it be.
    theme.data["key_color"] = "#2BD437"
    assert next(w for w in theme.widgets(1920, 462) if w["type"] == "clock")["color"] == t["ink"]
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
    assert green == ["#19E62E"]                                          # first start: nothing to wait for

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
    assert a.lighting.lighting["colors"] == ["#0004FF"]                  # the picture is up: lights follow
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
    assert a.lighting.lighting["colors"] == ["#0004FF"]                  # the extra wait is honoured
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
    assert a.lighting.lighting["colors"] == ["#0004FF"]                  # no screen at all: straight away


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
    assert lights.board_modes() == [{"name": "Static", "color": True, "colors": 1, "speed": False},
                                    {"name": "Breathing", "color": True, "colors": 1, "speed": True},
                                    {"name": "Color Cycle", "color": False, "colors": 0, "speed": True},
                                    {"name": "Random", "color": False, "colors": 0, "speed": False}]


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


# ---------------- a part with light effects of its own: a graphics card, memory (2026-12-14) ----------------
CARD = {"Card": {"direct": True, "modes": [{"name": "Breathing", "color": True, "colors": 2, "speed": True},
                                           {"name": "Color Cycle", "color": True, "colors": 7, "speed": True},
                                           {"name": "Rainbow Wave", "color": False, "colors": 0, "speed": True}]}}


def card_rig():
    return SimLighting([{"device": "Board", "zone": "D_LED1", "leds": 12},
                        {"device": "Card", "zone": "Front Logo", "leds": 1, "type": "GPU"},
                        {"device": "Card", "zone": "Back Logo", "leds": 1, "type": "GPU"},
                        {"device": "Card", "zone": "Header", "leds": 1, "type": "GPU"}], own=CARD)


def test_one_colour_becomes_several_for_an_effect_that_takes_several():
    from rigtheme.lighting import RAINBOW, companions, fit_colors, look_colors
    blue = (0, 0, 255)
    three = fit_colors([blue], 2, 7)
    assert three[0] == blue and len(three) == 3 and len(set(three)) == 3      # identical colours show no movement
    assert all(c[2] == 255 for c in three)                                    # neighbours of blue, not other colours
    assert fit_colors([blue], 1, 2) == [blue]                                 # an effect happy with one keeps one
    assert fit_colors([(1, 1, 1)] * 9, 2, 7) == [(1, 1, 1)] * 7
    assert fit_colors([(255, 0, 0), blue], 3, 7) == [(255, 0, 0), blue, (255, 0, 0)]
    white = companions((255, 255, 255), 3)
    assert white[0] == white[2] == (255, 255, 255) and max(white[1]) < 100    # white has no neighbours: it dims
    assert look_colors({"colors": ["#FF0000", "#0000FF", "#FF0000"]}) == [(255, 0, 0), blue]
    assert look_colors({"colors": ["#FF0000"], "hue_cycle": 12}) == RAINBOW   # the RGB look: the whole wheel
    assert look_colors({"colors": ["#FF0000"]}, ["#00FF00", "#0000FF"]) == [(0, 255, 0), blue]
    assert look_colors({"colors": ["#FF0000"]}, ["rainbow"]) == RAINBOW


def test_a_cards_own_effect_runs_on_the_card_alone_and_the_rest_carries_on():
    sim, said = card_rig(), []
    OWN_EFFECTS = {"board_effects": True, "step_cycle": False}   # the board's own effects, not the one clock
    runner = LightingRunner(sim, fps=30, log=said.append)
    runner.set_theme({"effect": "breathing", "colors": ["#0000FF"], "speed": 0.4, "brightness": 0.5}, OWN_EFFECTS)
    runner._read_devices()
    assert [d["board"] for d in runner.devices] == [True, False]
    runner.step(0.0)
    assert sim.board == [("Breathing", (0, 0, 128), 0.4)] and sim.device_log == []     # no style: as before
    runner.device_styles = {"Card": {"effect": "own:color cycle", "speed": 80}}
    runner.step(0.1)
    runner.step(0.2)
    assert sim.device_log == [("Card", "Color Cycle", [(0, 0, 255)], 0.8, 0.5)]        # once, in the look's colour
    assert len(sim.board) == 2 and sim.skipped == {"Card"}                             # the board effect leaves it out
    runner.device_styles = {"Card": {"effect": "own:Color Cycle", "colors": ["#FF0000", "#00FF00"]}}
    runner.step(0.3)
    assert sim.device_log[-1] == ("Card", "Color Cycle", [(255, 0, 0), (0, 255, 0)], 0.55, 0.5)   # no speed set: the maker's pace
    runner.set_theme({"effect": "off"}, OWN_EFFECTS)                       # the power button reaches it too
    runner.step(0.4)
    assert sim.device_log[-1] == ("Card", "dark")
    runner.set_theme({"effect": "breathing", "colors": ["#0000FF"]}, OWN_EFFECTS)
    runner.device_styles = {"Card": {"effect": "own:No Such Effect"}}                  # not one of its effects: with the rest
    before = len(sim.board)
    runner.step(0.5)
    assert len(sim.board) == before + 1 and sim.skipped == set()
    assert any("does what the other lights do again" in m for m in said)
    runner.device_styles = {"Board": {"effect": "own:Breathing"}}                      # the motherboard never takes one
    runner.step(0.6)
    assert sim.skipped == set()


def test_rigtheme_draws_its_own_patterns_on_a_card_that_takes_a_colour_per_light():
    sim = card_rig()
    runner = LightingRunner(sim, fps=30, log=lambda m: None)
    runner.set_theme({"effect": "board:Breathing", "colors": ["#00FF00"]}, {"board_effects": True})
    runner._read_devices()
    runner.device_styles = {"Card": {"effect": "draw:static", "colors": ["#FF0000"]}}
    runner.step(0.0)
    assert ("Card", "direct") in sim.device_log
    assert sim.sent == {1: [(255, 0, 0)], 2: [(255, 0, 0)], 3: [(255, 0, 0)]}          # its three lights, not the board's
    writes = sim.writes
    runner._dev_next = 0.0
    runner.step(1.0)
    assert sim.writes == writes                                                        # a steady colour is written once
    runner.device_styles = {"Card": {"effect": "draw:rotate"}}                         # one run across all its lights
    runner._dev_next = 0.0
    runner.step(2.0)
    assert len({sim.sent[i][0] for i in (1, 2, 3)}) > 1 and all(c[0] == 0 and c[2] == 0 for i in (1, 2, 3) for c in sim.sent[i])
    # A PC whose lights RigTheme draws itself: the card's zones leave the plan while it runs its own effect.
    sim = card_rig()
    runner = LightingRunner(sim, fps=30, log=lambda m: None)
    runner.set_theme({"effect": "static", "colors": ["#FFFFFF"]}, {})
    runner._read_devices()
    runner.device_styles = {"Card": {"effect": "own:Rainbow Wave"}}
    runner.step(0.0)
    assert set(sim.sent) == {0} and sim.device_log == [("Card", "Rainbow Wave", [(255, 255, 255)], 0.55, 1.0)]
    runner.device_styles = {}
    runner.step(0.1)
    assert set(sim.sent) == {0, 1, 2, 3} and sim.device_log[-1] == ("Card", "direct")  # handed back: drawn again


def test_openrgb_gives_a_cards_effect_its_colours_speed_and_brightness():
    from openrgb.utils import DeviceType, ModeColors, RGBColor
    from rigtheme.lighting import OpenRGBLighting

    class Mode:
        def __init__(self, name, cm, colors=None, cmin=None, cmax=None, speed=None, lo=None, hi=None, bright=None):
            self.name, self.color_mode, self.colors, self.colors_min, self.colors_max = name, cm, colors, cmin, cmax
            self.speed, self.speed_min, self.speed_max = speed, lo, hi
            self.brightness, self.brightness_min, self.brightness_max = bright, (None if bright is None else 0), (None if bright is None else 255)

    class Zone:
        def __init__(self, name):
            self.name, self.leds, self.type = name, [None], None

    class Dev:
        def __init__(self, name, kind, modes, zones=3):
            self.name, self.type, self.modes, self.zones = name, kind, modes, [Zone(f"z{i}") for i in range(zones)]
            self.leds, self.sent, self.painted = [None] * zones, [], []
        def set_mode(self, m):
            m = next(x for x in self.modes if x.name.lower() == m.lower()) if isinstance(m, str) else m
            self.sent.append((m.name, list(m.colors or []), m.speed, m.brightness))
        def set_color(self, c):
            self.painted.append([c] * len(self.leds))
        def set_colors(self, cs):
            self.painted.append(list(cs))

    black = [RGBColor(0, 0, 0)] * 2
    card = Dev("EVGA Card", DeviceType.GPU, [
        Mode("Off", ModeColors.NONE), Mode("Direct", ModeColors.PER_LED, bright=255),
        Mode("Breathing", ModeColors.MODE_SPECIFIC, [RGBColor(9, 9, 9)], 1, 2, 12400, 20000, 1000, 255),
        Mode("Color Cycle", ModeColors.MODE_SPECIFIC, list(black), 2, 7, 5000, 20000, 1000, 255),
        Mode("Wave", ModeColors.PER_LED, None, None, None, 40, 328, 10, 255),
        Mode("Star", ModeColors.NONE, None, None, None, 2000, 10000, 500, 255)])
    twin = Dev("EVGA Card", DeviceType.GPU, [Mode("Static", ModeColors.PER_LED)])
    lights = OpenRGBLighting()
    lights.client = type("C", (), {"devices": [card, twin]})()
    rows = lights.devices()
    assert [d["key"] for d in rows] == ["EVGA Card", "EVGA Card #2"] and rows[0]["direct"] and not rows[1]["direct"]
    assert rows[0]["zones"] == [[0, 1], [1, 1], [2, 1]] and rows[1]["zones"] == [[3, 1], [4, 1], [5, 1]]
    assert [(m["name"], m["colors"]) for m in rows[0]["modes"]] == [("Breathing", 2), ("Color Cycle", 7), ("Wave", 3), ("Star", 0)]
    blue = (0, 0, 255)
    lights.device_effect("EVGA Card", "color cycle", [blue], 1.0, 0.5)
    name, colors, speed, bright = card.sent[-1]
    assert (name, speed, bright) == ("Color Cycle", 1000, 128)                 # fastest, and half as bright
    assert len(colors) == 3 and len({(c.red, c.green, c.blue) for c in colors}) == 3 and colors[0] == RGBColor(*blue)   # not three times one blue
    lights.device_effect("EVGA Card", "Breathing", [blue], 0.0, 1.0)
    assert card.sent[-1] == ("Breathing", [RGBColor(*blue)], 20000, 255)
    lights.device_effect("EVGA Card", "Wave", [(255, 0, 0), blue], 0.5, 1.0)   # it shows the lights' own colours
    assert card.painted[-1] == [RGBColor(255, 0, 0), RGBColor(*blue), RGBColor(255, 0, 0)]
    with pytest.raises(ValueError):
        lights.device_effect("EVGA Card", "Nope", [blue], 0.5)
    lights.device_dark("EVGA Card")
    assert card.sent[-1][0] == "Off"
    lights.device_direct("EVGA Card")
    assert card.sent[-1][0] == "Direct" and twin.sent == []
    # A board effect the card does not have: it holds the colour under per-light control (it has no Static).
    card.sent.clear(); card.painted.clear()
    lights.board_effect("Double Flash", (10, 20, 30), 0.5)
    assert [s[0] for s in card.sent] == ["Direct"] and card.painted[-1] == [RGBColor(10, 20, 30)] * 3
    card.sent.clear()
    lights.board_effect("Color Cycle", (10, 20, 30), 0.5, palette=[(255, 0, 0), (0, 255, 0)])
    assert card.sent == [("Color Cycle", [RGBColor(255, 0, 0), RGBColor(0, 255, 0)], 4472, 128)]    # straight to the effect
    card.sent.clear()
    lights.board_effect("Star", (10, 20, 30), 0.5, skip={"EVGA Card"})
    assert card.sent == [] and twin.sent[-1][0] == "Static"


def test_the_owner_s_style_for_a_part_is_kept_and_checked():
    from rigtheme import looks
    assert looks.set_device_style("EVGA Card", "own:Rainbow Wave", 70, ["#ff0000", "junk", "#00FF00"]) == \
        {"effect": "own:Rainbow Wave", "speed": 70, "colors": ["#FF0000", "#00FF00"]}
    assert looks.set_device_style("EVGA Card", colors=["#112233", "rainbow"])["colors"] == ["rainbow"]
    assert looks.set_device_style("EVGA Card", "draw:pulse", colors=[]) == {"effect": "draw:pulse", "speed": 70}
    assert "effect" not in looks.set_device_style("EVGA Card", "own:<script>")          # not an effect's name
    assert "effect" not in looks.set_device_style("EVGA Card", "draw:snowfall")         # not one of the four
    assert looks.set_device_style("EVGA Card", "own:Star")["effect"] == "own:Star"
    assert looks.set_device_style("EVGA Card", "") == {"speed": 70}                     # back with the rest
    assert looks.device_styles() == {"EVGA Card": {"speed": 70}}
    with pytest.raises(ValueError):
        looks.set_device_style("", "own:Star")


def test_a_board_that_names_its_effects_differently_runs_the_one_of_the_same_family():
    from openrgb.utils import DeviceType, ModeColors, RGBColor
    from rigtheme.lighting import OpenRGBLighting, like_effect
    b450 = ["Direct", "Pulse", "Flashing", "Color Cycle", "Digital Wave", "Digital A"]
    assert like_effect("Breathing", b450) == "Pulse" and like_effect("double flash", b450) == "Flashing"
    assert like_effect("Spectrum", b450) == "Color Cycle" and like_effect("COLOR CYCLE", b450) == "Color Cycle"
    assert like_effect("Wave", b450) == "Digital Wave" and like_effect("Star", b450) is None
    assert like_effect("Breathing", ["Pulse", "Breathing"]) == "Breathing"            # its own name always wins
    assert like_effect("Static", b450) is None and like_effect("", b450) is None

    class Mode:
        def __init__(self, name, speed=None, lo=None, hi=None):
            self.name, self.color_mode, self.colors, self.colors_min, self.colors_max = name, ModeColors.PER_LED, None, None, None
            self.speed, self.speed_min, self.speed_max = speed, lo, hi

    class Dev:
        def __init__(self):
            self.name, self.type, self.sent, self.painted = "B450 AORUS PRO WIFI-CF", DeviceType.MOTHERBOARD, [], []
            self.modes = [Mode("Direct"), Mode("Pulse", 2, 4, 1), Mode("Flashing", 2, 1, 4), Mode("Color Cycle", 2, 4, 1)]
        def set_mode(self, m):
            self.sent.append((m.name, m.speed))
        def set_color(self, c):
            self.painted.append(c)
            self.sent.append("colour")

    board = Dev()
    lights = OpenRGBLighting()
    lights.client = type("C", (), {"devices": [board]})()
    lights.board_effect("Breathing", (0, 32, 255), 1.0)
    # Its Pulse, and the colour once more AFTER it: this board starts an effect only when colours arrive under it.
    assert board.sent == [("Direct", None), "colour", ("Pulse", 1), "colour"] and board.painted == [RGBColor(0, 32, 255)] * 2
    board.sent.clear()
    lights.board_effect("Color Cycle", (255, 255, 255), 0.0)
    assert board.sent[-2:] == [("Color Cycle", 4), "colour"]
    board.sent.clear()
    lights.board_effect("Static", (9, 9, 9), 0.5)                                    # no Static here: held under per-light control
    assert board.sent == [("Direct", None), "colour"] and board.painted[-1] == RGBColor(9, 9, 9)


def test_a_slider_in_the_middle_gives_about_the_pace_the_maker_gave_an_effect():
    from rigtheme.lighting import DEVICE_PACE, mode_speed
    assert mode_speed(20000, 1000, 0.0) == 20000 and mode_speed(20000, 1000, 1.0) == 1000
    assert 3500 < mode_speed(20000, 1000, DEVICE_PACE) < 5500                 # an EVGA card's own default is 5000
    assert 35 < mode_speed(328, 10, DEVICE_PACE) < 60                         # its Wave and Color Stack: 40
    assert 1500 < mode_speed(10000, 500, DEVICE_PACE) < 2500                  # its Star: 2000
    assert mode_speed(20000, 1000, 0.4) < 7000                                # a look's usual speed: was 12400
    assert [mode_speed(9, 0, s) for s in (0.0, 0.5, 1.0)] == [9, 4, 0]        # short scales: steps, as before
    assert [mode_speed(4, 1, s) for s in (0.0, 1.0)] == [4, 1] and mode_speed(1, 4, 1.0) == 4
    assert mode_speed(20000, 1000, 7) == 1000 and mode_speed(20000, 1000, -1) == 20000


def test_the_rgb_colour_cycle_wins_over_a_board_effect_that_shows_one_colour():
    from rigtheme.lighting import board_plan, with_choice
    rgb_look = {"effect": "static", "colors": ["#FFFFFF"], "speed": 0.4, "hue_cycle": 12}
    bmap = {"hue_cycle": "Color Cycle", "static": "Static"}
    assert board_plan(rgb_look, board_map=bmap)[0] == "Color Cycle"
    for one in ("board:Pulse", "board:Breathing", "board:Static", "board:Flashing", "board:Double Flash"):
        assert board_plan(with_choice(rgb_look, one), board_map=bmap)[0] == "Color Cycle", one   # was: that effect, in white
    # Gigabyte's "Digital" effects only move on strips plugged into the headers: the board's own lights stayed white
    assert board_plan(with_choice(rgb_look, "board:Digital Wave"), board_map=bmap)[0] == "Color Cycle"
    assert board_plan(with_choice(rgb_look, "board:Wave"), board_map=bmap)[0] == "Wave"                   # moves by itself
    assert board_plan(with_choice({"effect": "static", "colors": ["#00FF00"]}, "board:Digital Wave"), board_map=bmap)[0] == "Digital Wave"
    assert board_plan(with_choice(rgb_look, "board:Pulse", color="#FF0000"), board_map=bmap)[:2] == ("Pulse", (255, 0, 0))


def test_a_look_can_put_a_part_on_the_effect_it_does_best():
    from rigtheme.lighting import part_style
    card = {"key": "Card", "type": "GPU", "direct": True, "modes": CARD["Card"]["modes"]}
    look = {"effect": "breathing", "colors": ["#FF3C00"], "speed": 0.4,
            "parts": {"gpu": {"effect": ["Color Stack", "color cycle", "Breathing"], "colors": ["#FF0000", "#FFC800"], "speed": 0.7}}}
    assert part_style(look, card) == {"effect": "own:Color Cycle", "speed": 70, "colors": ["#FF0000", "#FFC800"]}
    assert part_style({"parts": {"gpu": {"effect": "Spectrum"}}}, card) == {"effect": "own:Color Cycle"}     # a relative
    assert part_style({"parts": {"gpu": {"effect": ["Spectrum", "Rainbow Wave"]}}}, card)["effect"] == "own:Rainbow Wave"  # its own name first
    assert part_style({"parts": {"gpu": {"effect": ["Star", "draw:rotate"]}}}, card) == {"effect": "draw:rotate"}
    assert part_style({"parts": {"gpu": {"effect": "Star"}}}, card) is None                   # none of them: with the rest
    assert part_style({"parts": {"dram": {"effect": "Breathing"}}}, card) is None             # another kind of part
    assert part_style(look, {**card, "board": True}) is None and part_style({"parts": 7}, card) is None

    sim, said = card_rig(), []
    OWN_EFFECTS = {"board_effects": True, "step_cycle": False}   # the board's own effects, not the one clock
    runner = LightingRunner(sim, fps=30, log=said.append)
    runner.set_theme({**look, "board": {"effect": "Breathing", "color": "#FF3C00"}}, OWN_EFFECTS)
    runner._read_devices()
    runner.step(0.0)
    assert sim.device_log == [("Card", "Color Cycle", [(255, 0, 0), (255, 200, 0)], 0.7, 1.0)]     # the look's wish, nobody chose
    assert sim.board[-1][:2] == ("Breathing", (255, 60, 0)) and sim.skipped == {"Card"}
    runner.device_styles = {"Card": {"speed": 20}}                                    # the owner's speed on the look's effect
    runner.step(0.1)
    assert sim.device_log[-1] == ("Card", "Color Cycle", [(255, 0, 0), (255, 200, 0)], 0.2, 1.0)
    runner.device_styles = {"Card": {"effect": "own:Rainbow Wave"}}                   # the owner's own choice wins
    runner.step(0.2)
    assert sim.device_log[-1][:2] == ("Card", "Rainbow Wave")
    runner.device_styles = {"Card": {"effect": "own:No Such Effect"}}                 # one the card cannot do: the look's
    runner.step(0.3)
    assert sim.device_log[-1][:2] == ("Card", "Color Cycle")
    runner.set_theme({"effect": "breathing", "colors": ["#0000FF"]}, OWN_EFFECTS)   # a look with no wish
    runner.device_styles = {}
    runner.step(0.4)
    assert sim.skipped == set() and any("does what the other lights do again" in m for m in said)


def test_a_build_brings_looks_of_its_own_and_the_paired_themes_are_whole(home):
    import json
    from rigtheme import looks, paths
    from rigtheme.lighting import part_style
    from rigtheme.theme import load_theme
    build = json.loads((REPO / "deploy" / "builds" / "gigabyte-lights-only.json").read_text(encoding="utf-8"))
    (paths.home() / "build.json").write_text(json.dumps(build), encoding="utf-8")
    usual = {r["id"] for r in looks.DEFAULT_LOOKS}
    have = {t for r in looks.DEFAULT_LOOKS for t in r["themes"]} | {t for r in build["looks"] for t in r["themes"]}
    rows = looks.looks(have)
    assert [r["id"] for r in rows if r["id"] not in usual] == ["duo-rainbow", "duo-ember", "duo-glacier", "duo-nebula"]
    assert len({r["id"] for r in rows}) == len(rows)
    (paths.home() / "build.json").write_text(json.dumps({**build, "looks": build["looks"] * 2 + ["junk", {"name": "no id"}]}), encoding="utf-8")
    assert len(looks.looks(have)) == len(rows)                                        # twice, or broken: once, or left out
    evga = {"key": "EVGA", "type": "GPU", "direct": True,
            "modes": [{"name": n} for n in ("Breathing", "Spectrum Cycle", "Color Cycle", "Rainbow Wave", "Wave", "Star", "Color Stack")]}
    best = {}
    for r in build["looks"]:
        t = load_theme(REPO / "themes" / r["themes"][0])                              # valid, with a background of its own
        best[t.id] = part_style(t.lighting, evga)["effect"]
    assert best == {"duo-rainbow": "own:Rainbow Wave", "duo-ember": "own:Color Stack", "duo-glacier": "own:Wave",
                    "duo-nebula": "own:Color Cycle"}


def test_the_owner_s_style_for_a_part_belongs_to_one_look(home):
    from rigtheme import looks, paths
    with paths.changing_state() as st:
        st["active_theme"] = "glow-bloom"
        st["device_styles"] = {"Card": {"effect": "own:Breathing"}}                   # the one-for-every-look style of 12-14
    assert looks.device_styles() == {}                                                # no longer read
    looks.set_device_style("Card", "own:Color Cycle", 18)
    assert "device_styles" not in paths.get_state()
    assert looks.device_styles() == {"Card": {"effect": "own:Color Cycle", "speed": 18}}
    with paths.changing_state() as st:
        st["active_theme"] = "duo-rainbow"
    assert looks.device_styles() == {}                                                # another look: the card is the look's again
    assert looks.device_styles(theme_id="glow-bloom")["Card"]["speed"] == 18
    looks.set_device_style("Card", "own:Star", theme_id="duo-ember")
    assert looks.device_styles() == {} and looks.device_styles(theme_id="duo-ember") == {"Card": {"effect": "own:Star"}}
    looks.set_device_style("Card", "", theme_id="duo-ember")
    assert set(paths.get_state()["part_styles"]) == {"glow-bloom"}                    # nothing left for that look: no row


def test_a_card_keeps_the_boards_pace_in_the_same_effect():
    from openrgb.utils import DeviceType, ModeColors, RGBColor
    from rigtheme.lighting import OpenRGBLighting, round_ms

    class Mode:
        def __init__(self, name, speed, lo, hi, own=False):
            self.name, self.speed, self.speed_min, self.speed_max = name, speed, lo, hi
            self.color_mode = ModeColors.MODE_SPECIFIC if own else ModeColors.PER_LED
            self.colors, self.colors_min, self.colors_max = ([RGBColor(0, 0, 0)] * 2, 2, 7) if own else (None, None, None)

    class Dev:
        def __init__(self, name, kind, about, modes):
            self.name, self.type, self.modes, self.sent = name, kind, modes, []
            self.metadata = type("M", (), {"description": about})()
        def set_mode(self, m):
            self.sent.append((m.name, m.speed))
        def set_color(self, c):
            pass

    def rig(about="RGB Fusion 2 SMBus"):
        card = Dev("Card", DeviceType.GPU, "EVGA Ampere RGB GPU Device", [Mode("Color Cycle", 5000, 20000, 1000, True)])
        board = Dev("Board", DeviceType.MOTHERBOARD, about, [Mode("Direct", None, None, None), Mode("Color Cycle", 2, 4, 1)])
        lights = OpenRGBLighting()
        lights.client = type("C", (), {"devices": [card, board]})()               # the card listed first: the board still leads
        return lights, card, board

    lights, card, board = rig()
    lights.board_effect("Color Cycle", (255, 255, 255), 0.4, palette=[(255, 0, 0), (0, 255, 0), (0, 0, 255)])
    assert board.sent[-1] == ("Color Cycle", 3) and card.sent == [("Color Cycle", 16128)]     # 3 x 5.376 s a round on both
    lights.board_effect("Color Cycle", (255, 255, 255), 1.0)
    assert board.sent[-1] == ("Color Cycle", 1) and card.sent[-1] == ("Color Cycle", 5376)
    lights.board_effect("Color Cycle", (255, 255, 255), 0.0)
    assert card.sent[-1] == ("Color Cycle", 20000)                                    # 21.5 s: as slow as the card goes
    lights, card, board = rig("some other controller")                               # a board whose pace is not known
    lights.board_effect("Color Cycle", (255, 255, 255), 0.4)
    assert card.sent == [("Color Cycle", 6034)]                                       # its own scale, as before
    assert round_ms(card, card.modes[0]) == 6034 and round_ms(board, board.modes[1]) is None
    assert round_ms(board, board.modes[0]) is None


def test_the_colour_cycle_is_drawn_on_board_and_card_together_on_a_small_rig():
    board = {"direct": True, "modes": [{"name": "Pulse", "color": True, "colors": 1, "speed": True}]}
    def rig(profile, look, own_board=board, steady=False):
        sim = SimLighting([{"device": "Board", "zone": "CPU", "leds": 1}, {"device": "Board", "zone": "Logo", "leds": 1},
                           {"device": "Card", "zone": "Front Logo", "leds": 1, "type": "GPU"},
                           {"device": "Card", "zone": "Back Logo", "leds": 1, "type": "GPU"}], own={**CARD, "Board": own_board})
        if not steady:                       # the B450 AORUS's SMBus chip has no Static: nothing to step it with
            sim.modes = [dict(m) for m in own_board["modes"]]
        runner = LightingRunner(sim, fps=30)
        runner.set_theme(look, profile)
        runner._read_devices()
        return sim, runner
    build = {"board_effects": True, "draw_cycle_up_to": 40, "draw_fps": 10, "board_map": {"hue_cycle": "Color Cycle"}}
    rgb_look = {"effect": "static", "colors": ["#FFFFFF"], "speed": 0.4, "hue_cycle": 12}

    sim, runner = rig(build, rgb_look)
    assert runner.drawn and not runner.board_effects and runner.whole_frames and runner.rate == 10
    runner.step(0.0)
    first = dict(sim.sent)
    assert sim.board == [] and len(first) == 4 and len({tuple(c) for c in first.values()}) == 1   # one colour on every light
    runner.step(3.0)                                                                  # a quarter of the way round, all at once
    assert len({tuple(c) for c in sim.sent.values()}) == 1 and sim.sent[0] != first[0]
    runner.set_theme({**rgb_look, "parts": {"gpu": {"effect": "Rainbow Wave"}}}, build)   # the card on its own effect
    runner.step(4.0)
    assert sim.device_log[-1][:2] == ("Card", "Rainbow Wave") and runner.drawn

    for look in ({"effect": "breathing", "colors": ["#0000FF"]},                      # not the colour cycle
                 {**rgb_look, "effect": "board:Pulse"},                               # the owner chose a board effect
                 {"effect": "off"}):
        sim, runner = rig(build, look)
        assert not runner.drawn and runner.board_effects
        runner.step(0.0)
        assert sim.board and not sim.sent
    for profile, own in (({**build, "draw_cycle_up_to": 3}, board),                    # more lights than that
                         ({k: v for k, v in build.items() if k != "draw_cycle_up_to"}, board),   # a build that does not ask
                         (build, {"direct": False, "modes": board["modes"]})):         # a board with no colour per light
        # Not drawn light by light, so stepped: RigTheme's clock sets one steady colour on every device (2026-12-21)
        sim, runner = rig(profile, rgb_look, own, steady=True)
        assert not runner.drawn and runner.stepped and not runner.board_effects
        runner.step(0.0)
        assert sim.board == [] and len(sim.steady) == 1
        sim, runner = rig({**profile, "step_cycle": False}, rgb_look, own, steady=True)   # a build that keeps the board's own
        assert not runner.drawn and not runner.stepped and runner.board_effects
        runner.step(0.0)
        assert sim.board[-1][0] == "Color Cycle"
    assert not rig({"draw_cycle_up_to": 40}, rgb_look)[1].drawn                       # a build drawn light by light anyway


def test_memory_sticks_change_with_a_usb_board_whose_headers_are_long():
    """2026-12-21, the Trofeo PC: G.Skill Trident Z RGB (two sticks on the SMBus) with a B550M whose RGB Fusion 2
    chip is on USB and whose two headers were given 120 lights each. The 245 lights were over the build's
    draw_cycle_up_to, so the board ran its own Color Cycle and each stick its own Spectrum Cycle: the owner saw
    the memory "sluggish" and out of step. Only the slow SMBus lights count now, so one clock drives all of them.
    Later that day, drawn light by light, the sticks still lagged "behind the rest of the colors" (each part showed
    its own slice of the colour wheel): the colour cycle is now one colour on every light, stepped (test_one_clock)."""
    dram = {"direct": True, "modes": [{"name": "Spectrum Cycle", "color": False, "colors": 0, "speed": True}]}
    board = {"direct": True, "modes": [{"name": "Color Cycle", "color": False, "colors": 0, "speed": True}]}
    def rig(stick_leds=5, board_slow=False):
        zones = [{"device": "B550M", "zone": "D_LED1", "leds": 120, "slow": board_slow},
                 {"device": "B550M", "zone": "D_LED2", "leds": 120, "slow": board_slow},
                 {"device": "B550M", "zone": "Logo", "leds": 5, "slow": board_slow},
                 {"device": "ENE DRAM", "zone": "DRAM", "leds": stick_leds, "type": "DRAM"},
                 {"device": "ENE DRAM #2", "zone": "DRAM", "leds": stick_leds, "type": "DRAM"}]
        sim = SimLighting(zones, own={"B550M": board, "ENE DRAM": dram, "ENE DRAM #2": dram})
        runner = LightingRunner(sim, fps=30)
        runner.set_theme({"effect": "static", "colors": ["#FFFFFF"], "speed": 0.4, "hue_cycle": 12},
                         {"board_effects": True, "draw_cycle_up_to": 40, "draw_fps": 10, "board_map": {"hue_cycle": "Color Cycle"}})
        runner._read_devices()
        return sim, runner
    sim, runner = rig()
    assert runner.stepped and not runner.drawn and not runner.board_effects   # one clock for the board and both sticks
    runner.step(2.0)
    assert sim.board == [] and not sim.sent
    assert len(set(sim.steady_frames[-1].values())) == 1 and len(sim.steady_frames[-1]) == 3   # one colour, at once
    before = sim.steady_frames[-1]["ENE DRAM"]
    runner._step_next = 0.0
    runner.step(5.0)
    assert sim.steady_frames[-1]["ENE DRAM"] == sim.steady_frames[-1]["B550M"] != before        # and moves on with the board
    assert runner._small                                               # it could be drawn: a rainbow along the lights is
    assert not rig(stick_leds=25)[1].drawn                             # 50 lights on the SMBus: too many to draw
    assert not rig(board_slow=True)[1].drawn                           # a board on the SMBus counts as before


def test_a_board_without_a_colour_per_light_is_stepped_with_the_memory_on_one_clock(monkeypatch):
    """2026-12-21, the Trofeo PC: a Gigabyte B550M (RGB Fusion 2 on USB, no Direct) and two G.Skill sticks. The
    owner saw the memory out of step with "the rest of the machine" in the colour cycle. RigTheme now steps every
    device through the cycle on its own clock, a few colours a second, all at once; other looks stay the board's."""
    from rigtheme import lighting as L
    clock = [100.0]
    monkeypatch.setattr(L.time, "monotonic", lambda: clock[0])
    dram = {"direct": True, "modes": [{"name": "Static", "color": True, "colors": 1, "speed": False},
                                      {"name": "Spectrum Cycle", "color": False, "colors": 0, "speed": True}]}
    sim = SimLighting([{"device": "B550M", "zone": "D_LED1", "leds": 120, "slow": False},
                       {"device": "ENE DRAM", "zone": "DRAM", "leds": 5, "type": "DRAM"},
                       {"device": "ENE DRAM #2", "zone": "DRAM", "leds": 5, "type": "DRAM"}],
                      own={"B550M": {"direct": False, "modes": []}, "ENE DRAM": dram, "ENE DRAM #2": dram})
    runner = LightingRunner(sim, fps=30)
    build = {"board_effects": True, "draw_cycle_up_to": 40, "board_map": {"hue_cycle": "Color Cycle", "breathing": "Breathing"}}
    runner.set_theme({"effect": "static", "colors": ["#FFFFFF"], "speed": 0.4, "hue_cycle": 12}, build)
    runner._read_devices()
    assert runner.stepped and not runner.drawn and not runner.board_effects
    seen = []
    for i in range(12):                                   # 2.4 s at 5 colours a second
        runner.step(i * 0.2)
        clock[0] += 0.2
        seen.append(sim.steady[-1][0])
    assert sim.board == [] and len(sim.steady) == 12 and len(set(seen)) == 12      # a new colour every step, one for all
    clock[0] -= 0.18                                      # 0.02 s after the last step
    runner.step(2.42)                                     # too soon for the next step (20 a second): nothing is written
    assert len(sim.steady) == 12
    runner.set_theme({"effect": "breathing", "colors": ["#0000FF"]}, build)          # breathing is on the one clock too
    assert runner.stepped and not runner.board_effects
    clock[0] += 0.2
    runner.step(3.0)
    assert sim.board == [] and len(sim.steady) == 13
    runner.set_theme({"effect": "breathing", "colors": ["#0000FF"]}, {**build, "step_cycle": False})   # the board's own
    assert not runner.stepped and runner.board_effects
    runner.step(3.2)
    assert sim.board[-1][0] == "Breathing"


def test_colour_cycle_and_rainbow_bring_their_own_colours():
    from rigtheme import looks
    from rigtheme.lighting import BOARD_EFFECTS, CHOICES, board_plan, device_choice, like_effect, with_choice
    assert CHOICES[-5:] == ("cycle", "rainbow", "stream", "stream2", "streamout")
    blue = {"effect": "static", "colors": ["#0000FF"], "speed": 0.5}
    a, b = render_effect({**blue, "effect": "cycle"}, 12, 0.0), render_effect({**blue, "effect": "cycle"}, 12, 5.0)
    assert len(set(a)) == 1 and len(set(b)) == 1 and a != b and a[0] != (0, 0, 255)     # all lights one colour, moving on
    assert all(max(px) == 255 and min(px) == 0 for px in a + b)                        # pure colours of the wheel
    wheel = render_effect({**blue, "effect": "rainbow"}, 12, 0.0)
    assert len(set(wheel)) == 12 and wheel[0] == (255, 0, 0)                           # the whole wheel along the part
    later = render_effect({**blue, "effect": "rainbow"}, 12, 1.0)
    assert later != wheel and len(set(later)) == 12                                    # travelling
    lanes = [render_effect({**blue, "effect": "rainbow", "_role": "strip", "_lane": k, "_lanes": 4}, 10, 0.0) for k in range(4)]
    assert len({tuple(l) for l in lanes}) == 4                                         # guides a little apart: a slant
    assert all(max(px) == 255 for l in lanes for px in l)                              # a lit cable shows it undimmed
    # the RGB colour cycle of a look is not laid over them a second time; brightness still dims them
    assert render_effect({**blue, "effect": "rainbow", "hue_cycle": 12}, 12, 3.0) == render_effect({**blue, "effect": "rainbow"}, 12, 3.0)
    assert max(max(px) for px in render_effect({**blue, "effect": "cycle", "brightness": 0.5}, 4, 0.0)) == 128
    for name in ("cycle", "rainbow"):
        assert with_choice(blue, name)["effect"] == name and looks.set_style("t-" + name, name)["effect"] == name
        assert device_choice({"effect": "draw:" + name}, {"direct": True}) == ("draw", name)
    # on a board that runs its own effects: its colour cycle and its rainbow, by whatever name it has for them
    assert (BOARD_EFFECTS["cycle"], BOARD_EFFECTS["rainbow"]) == ("Spectrum Cycle", "Rainbow Wave")
    assert board_plan(with_choice(blue, "cycle"))[0] == "Spectrum Cycle"
    assert like_effect("Spectrum Cycle", ["Pulse", "Color Cycle"]) == "Color Cycle"
    assert like_effect("Rainbow Wave", ["Static", "Wave"]) == "Wave"


def test_each_look_keeps_its_own_brightness_and_the_agent_follows_it(home):
    from types import SimpleNamespace
    from rigtheme import agent as agent_mod, looks
    full = {}
    for tid in ("ufo-city", "hyperspace"):
        (paths.themes_dir() / tid).mkdir(parents=True)
        data = json.loads((THEMES / tid / "theme.json").read_text(encoding="utf-8"))
        data["screen"]["background"] = {"type": "generated", "generator": "solid", "params": {"color": "#000000"}}
        data["screen"]["brightness"] = 90
        (paths.themes_dir() / tid / "theme.json").write_text(json.dumps(data), encoding="utf-8")
        full[tid] = float(data["lighting"].get("brightness", 1.0))
    paths.set_active_theme("ufo-city")
    # nothing set anywhere: 100, the panel's most, whatever the theme says (the owner, 2026-12-21: "lets make sure
    # the default is 100 and the screen runs at 100 when that is the setting")
    assert looks.levels() == {"screen": 100, "light": 100}
    paths.write_json(paths.home() / "state.json", {**paths.get_state(), "screen_brightness": 85, "light_brightness": 60})
    assert looks.levels() == {"screen": 85, "light": 60}                 # the PC-wide levels, until a look has its own

    assert looks.set_levels("ufo-city", screen=30, light=250) == {"screen": 30, "light": 100}    # clamped
    assert looks.set_levels("hyperspace", light="40") == {"light": 40}
    assert looks.set_levels("ufo-city", screen="bright") == {"screen": 30, "light": 100}        # no number: left as it is
    assert looks.set_levels("", screen=5) == {}
    assert looks.levels() == {"screen": 30, "light": 100}
    assert looks.levels(theme_id="hyperspace") == {"screen": 85, "light": 40}
    st = paths.get_state()
    assert (st["screen_brightness"], st["light_brightness"]) == (85, 60)  # the PC-wide ones stay as the starting level
    assert st["theme_levels"] == {"ufo-city": {"screen": 30, "light": 100}, "hyperspace": {"light": 40}}

    def lights():
        return a.lighting.lighting["brightness"]

    a = agent_mod.Agent(sim_screens=[(480, 116)], sim_lighting=True, preview_dir=home / "preview")
    a.reload_theme()
    green = a.theme
    assert a.screen_brightness == 30 and lights() == pytest.approx(full["ufo-city"])

    paths.set_active_theme("hyperspace")                                 # the owner picks another look
    a.reload_theme()
    assert a.screen_brightness == 85                                     # the screen's level changes with the picture
    assert lights() == pytest.approx(full["ufo-city"])                   # the lights keep theirs until they follow
    a.sync_lights()
    assert lights() == pytest.approx(full["hyperspace"] * 0.4)

    class Screen:
        def __init__(self):
            self.sent = []

        def set_brightness(self, percent):
            self.sent.append(percent)

    old, new = (SimpleNamespace(agent=a, device=Screen()) for _ in range(2))
    agent_mod.DeviceRunner._apply_brightness(old, green)                 # a panel still showing the look before
    agent_mod.DeviceRunner._apply_brightness(new, a.theme)
    assert (old.device.sent, new.device.sent) == ([30], [85])            # each picture at its own brightness

    looks.set_levels("hyperspace", screen=10, light=80)                  # a lever moves: no theme change needed
    a.apply_settings()
    assert a.screen_brightness == 10 and lights() == pytest.approx(full["hyperspace"] * 0.8)
    agent_mod.DeviceRunner._apply_brightness(new, a.theme)
    agent_mod.DeviceRunner._apply_brightness(new, a.theme)
    assert new.device.sent == [85, 10]                                   # sent once, when it changes
    assert looks.set_levels("hyperspace", screen="", light="") == {}     # handed back to the PC-wide levels
    assert "hyperspace" not in paths.get_state()["theme_levels"]
    a.apply_settings()
    assert a.screen_brightness == 85 and lights() == pytest.approx(full["hyperspace"] * 0.6)

    # The rotation steps on: it never changes the brightness (owner, 2026-12-16). The look it lands on keeps
    # the levels that were showing, not its own 30 / 100; those count again once rotation is off.
    looks.set_rotation(True, looks.MIN_SECONDS)
    a.rotate()
    a.rotator._since -= 10000
    a.rotate()
    assert paths.get_state()["active_theme"] == "ufo-city"
    a.reload_theme()
    a.sync_lights()
    assert a.screen_brightness == 85 and lights() == pytest.approx(full["ufo-city"] * 0.6)
    looks.set_rotation(False)
    a.apply_settings()
    assert a.screen_brightness == 30 and lights() == pytest.approx(full["ufo-city"])

    st = paths.get_state()                                               # a PC where the owner never set a level
    st.pop("screen_brightness")
    st.pop("theme_levels")
    paths.write_json(paths.home() / "state.json", st)
    a.apply_settings()
    agent_mod.DeviceRunner._apply_brightness(new, a.theme)
    # 100, the panel's most, not the theme's 90 (the owner, 2026-12-21: "the default is 100")
    assert a.screen_brightness == 100 and new.device.sent[-1] == 100


# ---------------- "Add a lit part": the owner's own fans, cables and strips ----------------
COUGAR_BOARD = "ASRock B860 Challenger WiFi White"


def _own(zone, start, leds, kind="fan", pid="p1", **more):
    return {"id": pid, "kind": kind, "device": COUGAR_BOARD, "zone": zone, "start": start, "leds": leds, "lanes": 1,
            "reverse": False, "serpentine": False, "name": "New part", **more}


def test_a_part_on_no_header_can_be_lit_by_a_controller_of_its_own(home):
    """Owner, 2026-12-20, on a case whose hub takes no signal from the board: "lets just adjust to this
    case/motherboard situation and make sure rigtheme is flexible in that regard going forward". A loose part
    may be marked self_lit; a part on a header RigTheme drives may not; the mark never reaches the lights."""
    from rigtheme import looks
    from rigtheme.lighting import with_own_parts
    fan = looks.add_part({"kind": "fan", "self_lit": True})
    strip = looks.add_part({"kind": "strip"})
    assert (fan["self_lit"], fan["device"], fan["zone"], strip["self_lit"]) == (True, "", "", False)
    assert [p["self_lit"] for p in looks.own_parts()] == [True, False]
    with pytest.raises(ValueError, match="run by RigTheme"):
        looks.add_part({"kind": "fan", "device": "Board", "zone": "ARGB 1", "leds": 12, "self_lit": True})
    on = looks.add_part({"kind": "fan", "device": "Board", "zone": "ARGB 1", "leds": 12})
    with pytest.raises(ValueError, match="run by RigTheme"):
        looks.set_self_lit(on["id"], True)
    assert looks.set_self_lit(on["id"], False) is True and looks.set_self_lit("nope", True) is False
    assert looks.set_self_lit(strip["id"], True) is True and looks.set_self_lit(fan["id"], False) is True
    assert [p["self_lit"] for p in looks.own_parts()] == [False, True, False]
    # a row stored before the mark existed reads as not marked; a marked row on a header is not sound and is left out
    st = paths.get_state()
    for row in st["own_parts"]:
        row.pop("self_lit")
    st["own_parts"].append({"id": "bad1", "kind": "fan", "device": "Board", "zone": "ARGB 1", "leds": 8, "self_lit": True})
    paths.write_json(paths.home() / "state.json", st)
    assert [(p["id"], p["self_lit"]) for p in looks.own_parts()] == [(fan["id"], False), (strip["id"], False), (on["id"], False)]
    # the lights are driven from the map alone: a loose part, marked or not, changes nothing in it
    looks.set_self_lit(fan["id"], True)
    lit = {"zones": [{"device": "Board", "zone": "ARGB 2", "leds": 30, "role": "fans"}]}
    only_loose = [p for p in looks.own_parts() if not p["zone"]]
    assert with_own_parts(lit, only_loose) == lit


def test_the_owner_adds_a_lit_part_and_takes_it_away_again(home):
    from rigtheme import looks
    assert looks.own_parts() == []
    fan = looks.add_part({"kind": "fan", "device": "Board", "zone": "ARGB 1", "start": "3", "leds": 16.4, "lanes": 5,
                          "serpentine": True, "name": "  Top   fan  "})
    assert fan == {"id": fan["id"], "kind": "fan", "device": "Board", "zone": "ARGB 1", "start": 3, "leds": 16,
                   "lanes": 1, "fans": 1, "ring": 0, "reverse": False, "serpentine": False, "name": "Top fan", "self_lit": False, "outside": False}     # a fan is one ring
    cable = looks.add_part({"kind": "gpu_strimer", "device": "Board", "zone": "ARGB 1", "start": 20, "leds": 5000, "lanes": 40,
                            "reverse": 1, "name": "x" * 90})
    assert (cable["leds"], cable["lanes"], cable["reverse"], cable["serpentine"], len(cable["name"])) == (1980, 12, True, True, 40)
    assert cable["id"] != fan["id"] and [p["id"] for p in looks.own_parts()] == [fan["id"], cable["id"]]
    for bad in ({"kind": "lamp", "device": "Board", "zone": "ARGB 1", "leds": 4}, {"kind": "fan", "zone": "ARGB 1", "leds": 4},
                {"kind": "fan", "device": "Board", "zone": "", "leds": 4}, {"kind": "strip", "device": "Board", "zone": "ARGB 1"}):
        with pytest.raises(ValueError):
            looks.add_part(bad)
    st = paths.get_state()                                               # what is stored is read strictly
    st["own_parts"] += [{"id": "bad id!", **{k: v for k, v in fan.items() if k != "id"}}, {"id": "zz", "kind": "lamp"}, "junk",
                        dict(fan)]                                       # the same id twice
    paths.write_json(paths.home() / "state.json", st)
    assert [p["id"] for p in looks.own_parts()] == [fan["id"], cable["id"]]
    assert looks.remove_part(fan["id"]) is True and looks.remove_part(fan["id"]) is False
    assert looks.own_parts() == [cable]
    for _ in range(looks.MOST_PARTS - 1):
        looks.add_part({"kind": "strip", "device": "Board", "zone": "ARGB 2", "leds": 4})
    with pytest.raises(ValueError):
        looks.add_part({"kind": "strip", "device": "Board", "zone": "ARGB 2", "leds": 4})
    assert len(looks.own_parts()) == looks.MOST_PARTS


def test_own_parts_are_merged_into_the_light_map_without_changing_it():
    from rigtheme.lighting import with_own_parts, zone_parts
    lit = json.loads((REPO / "deploy" / "builds" / "cougar-cfv235-asrock-b860.json").read_text(encoding="utf-8"))["lighting"]
    before = json.dumps(lit, sort_keys=True)
    by_zone = lambda out: {z["zone"]: z for z in out["zones"]}
    assert with_own_parts(lit, []) is lit and with_own_parts({"board_effects": True}, [_own("H", 0, 8)]) == {"board_effects": True}

    # a plug on the hub that repeats header 3's signal: nothing to drive anew, only a picture of it
    hub = with_own_parts(lit, [_own("Addressable Header 3/Audio", 0, 8)])
    assert hub["zones"] == lit["zones"] and len(hub["picture"]) == len(lit["picture"]) + 1
    assert hub["picture"][-1] == {"kind": "fan", "zone": "Addressable Header 3/Audio", "start": 0, "leds": 8, "lanes": 1,
                                  "fans": 1, "reverse": False, "serpentine": False, "name": "New part", "device": COUGAR_BOARD, "id": "p1"}

    # past the case bar on header 2, which the map already splits into parts: appended
    more = by_zone(with_own_parts(lit, [_own("Addressable Header 2", 32, 16)]))["Addressable Header 2"]
    assert more["leds"] == 100 and more["parts"][:-1] == by_zone(lit)["Addressable Header 2"]["parts"]
    assert more["parts"][-1] == {"role": "fans", "start": 32, "leds": 16, "lanes": 1, "serpentine": False, "reverse": False, "own": "p1"}

    # header 1 is driven whole: it becomes one part of its old length, the new one after it, and the header grows
    grown = by_zone(with_own_parts(lit, [_own("Addressable Header 1", 100, 20, "board_strimer", lanes=2, serpentine=True)]))["Addressable Header 1"]
    assert (grown["leds"], grown["span"]) == (120, 100)
    assert zone_parts(grown, 120) == [
        {"start": 0, "leds": 100, "role": "fans", "lanes": 5, "serpentine": False, "reverse": False},
        {"start": 100, "leds": 20, "role": "strip", "lanes": 2, "serpentine": True, "reverse": False, "own": "p1"}]
    assert zone_parts(by_zone(lit)["Addressable Header 1"], 100) == zone_parts(grown, 120)[:1]     # the old lights as before

    # a header the map does not know: a row of its own; a second part on it joins; one inside them is a picture only
    new = with_own_parts(lit, [_own("Addressable Header 9", 4, 12), _own("Addressable Header 9", 0, 30, "strip", "p2"),
                               _own("Addressable Header 9", 6, 4, pid="p3")])
    row = new["zones"][-1]
    assert (row["device"], row["zone"], row["leds"], row["reverse"]) == (COUGAR_BOARD, "Addressable Header 9", 30, False)
    assert [(p["own"], p["role"], p["start"], p["leds"]) for p in row["parts"]] == [("p1", "fans", 4, 12), ("p2", "strip", 0, 30)]
    assert [r["id"] for r in new["picture"][-3:]] == ["p1", "p2", "p3"] and "unmapped" not in new
    # a header the map skips is the same: the part alone
    skipping = {"zones": [{"device": COUGAR_BOARD, "zone": "H", "leds": 60, "role": "skip", "order": "grb"}]}
    assert with_own_parts(skipping, [_own("H", 0, 8)])["zones"] == [
        {"device": COUGAR_BOARD, "zone": "H", "order": "grb", "leds": 8, "role": "fans", "reverse": False,
         "parts": [{"role": "fans", "start": 0, "leds": 8, "lanes": 1, "serpentine": False, "reverse": False, "own": "p1"}]}]
    # a PC with no map drives every header whole: one own part switches nothing off, on the other headers or its own
    whole = {"role": "fans", "start": 0, "lanes": 1}
    fan = {"role": "fans", "start": 2, "leds": 8, "lanes": 1, "serpentine": False, "reverse": False, "own": "p1"}
    bare = with_own_parts({}, [_own("H", 2, 8), _own("H", 4, 3, pid="p2")])          # the second lies inside the first
    assert bare == {"unmapped": "fans", "zones": [{"device": COUGAR_BOARD, "zone": "H", "role": "fans", "reverse": False,
                                                   "least": 10, "parts": [whole, fan]}]}   # no length of its own, no picture
    assert zone_parts(bare["zones"][0], 60)[0] == {"start": 0, "leds": 60, "role": "fans", "lanes": 1, "serpentine": False,
                                                   "reverse": False}             # the header whole, as with no row at all
    sized = with_own_parts({}, [_own("H", 2, 8), _own("G", 0, 30, "strip", "p2")], {(COUGAR_BOARD, "H"): 60, (COUGAR_BOARD, "G"): 24})
    assert [(z["zone"], z["leds"], z["least"]) for z in sized["zones"]] == [("H", 60, 10), ("G", 30, 30)]   # for the picture
    assert json.dumps(lit, sort_keys=True) == before                     # the builder's map is as it was


def test_the_runner_drives_an_own_part_where_the_owner_counted_it():
    from rigtheme.lighting import with_own_parts
    red = (255, 0, 0)
    look = {"effect": "static", "colors": ["#FF0000"], "zones": {"strip": {"colors": ["#0000FF"]}}}
    blue = lambda colors: bool(colors) and all(c[2] > 0 and c[:2] == (0, 0) for c in colors)     # a strip: the strip's colour
    zones = [{"device": "Board", "zone": "A", "leds": 10, "max": 40}, {"device": "Board", "zone": "B", "leds": 6},
             {"device": "Board", "zone": "C", "leds": 5}]
    lit = {"zones": [{"device": "Board", "zone": "A", "leds": 10, "role": "fans", "reverse": True,
                      "parts": [{"role": "fans", "start": 0, "leds": 4}]},
                     {"device": "Board", "zone": "B", "leds": 6, "role": "fans"}]}
    part = {"id": "p1", "kind": "strip", "device": "Board", "zone": "A", "start": 12, "leds": 3, "lanes": 1,
            "reverse": False, "serpentine": False, "name": ""}
    sim = SimLighting([dict(z) for z in zones])
    runner = LightingRunner(sim, log=lambda *_: None)
    runner.set_theme(look, lit)
    runner.step(0.0)
    off = (0, 0, 0)
    assert sim.sent[0] == [off] * 6 + [red] * 4 and 2 not in sent_keys(sim)    # mirrored by the header; C is left alone
    runner.set_theme(look, with_own_parts(lit, [part]))
    runner.step(0.0)
    assert sim.zones()[0]["leds"] == 15                                  # the header grew to reach the part
    assert sim.sent[0][:12] == [off] * 6 + [red] * 4 + [off] * 2         # the old lights where they were
    assert len(sim.sent[0]) == 15 and blue(sim.sent[0][12:])             # the part at 12, not mirrored with them
    assert [h for h in runner.headers if h["zone"] == "A"] == [
        {"device": "Board", "zone": "A", "leds": 15, "max": 40, "mapped": 15, "fixed": False}]
    runner.set_theme(look, lit)                                          # the part is taken away again
    runner.step(0.0)
    assert sim.zones()[0]["leds"] == 10 and sim.sent[0] == [off] * 6 + [red] * 4

    # on a header the map leaves alone: driven while the part is there, dark once it is gone
    lone = {**part, "zone": "C", "start": 0, "leds": 5, "kind": "fan"}
    runner.set_theme(look, with_own_parts(lit, [lone]))
    runner.step(0.0)
    assert sim.sent[2] == [red] * 5
    runner.set_theme(look, lit)
    runner.step(0.0)
    assert sim.sent[2] == [off] * 5

    # a PC with no light map: the other headers stay driven whole, and so does the part's own header round the part
    sim = SimLighting([dict(z) for z in zones])
    runner = LightingRunner(sim, log=lambda *_: None)
    runner.set_theme(look, {})
    runner.step(0.0)
    assert (sim.sent[0], sim.sent[1], sim.sent[2]) == ([red] * 10, [red] * 6, [red] * 5)
    runner.set_theme(look, with_own_parts({}, [{**part, "start": 2, "leds": 4}]))
    runner.step(0.0)
    assert sim.zones()[0]["leds"] == 10 and getattr(sim, "resized", []) == []       # its length is left as it is
    assert sim.sent[0][:2] == [red] * 2 and blue(sim.sent[0][2:6]) and sim.sent[0][6:] == [red] * 4
    assert (sim.sent[1], sim.sent[2]) == ([red] * 6, [red] * 5)
    assert [h["mapped"] for h in runner.headers] == [10, 6, 5]
    runner.set_theme(look, with_own_parts({}, [{**part, "start": 8, "leds": 6}, {**part, "id": "p2", "zone": "C", "start": 3, "leds": 400}]))
    runner.step(0.0)
    assert sim.zones()[0]["leds"] == 14 and sim.sent[0][:8] == [red] * 8 and blue(sim.sent[0][8:])   # longer only to reach the part
    assert sim.zones()[2]["leds"] == 120 and sim.sent[2][:3] == [red] * 3 and blue(sim.sent[2][3:])  # never past what it allows


def sent_keys(sim):
    return set(sim.sent)


def test_the_lights_of_add_a_lit_part_show_the_owner_and_the_film_what_they_need():
    from rigtheme.lighting import (FILM_END, FILM_FLASH, FILM_GAP, FILM_STEP, film_seconds, lane_order, read_walk,
                                   walk_colors)
    key = {(255, 255, 255): "W", (255, 0, 0): "R", (0, 0, 0): ".", (31, 31, 31): "d"}
    show = lambda mode, t, n=12, start=3, leds=6, lanes=1, reverse=False, snake=False: "".join(
        key[c] for c in walk_colors(mode, n, start, leds, lanes, reverse, snake, t))
    assert show("header", 0.0) == "WWWWWW......"                         # how far the header reaches: from its first light
    assert show("count", 0.0) == "...WWWWWR..."                          # the part, its last light red
    assert show("count", 0.0, n=7) == "...WWWW"                          # a part past the header's end: no false end mark
    assert [show("dot", t) for t in (0.0, 0.5, 2.9)] == ["...Wddddd...", "...dWdddd...", "...dddddW..."]
    assert show("dot", 0.0, reverse=True) == "...dddddW..."              # the way the part would be driven
    assert lane_order(10, 3, False, True) == [0, 1, 2, 3, 6, 5, 4, 7, 8, 9]   # light guides folded back and forth
    assert [show("dot", t, lanes=2, snake=True) for t in (1.0, 1.5)] == ["...ddWddd...", "...dddddW..."]

    assert (FILM_FLASH, FILM_GAP, FILM_STEP, FILM_END) == (2.0, 1.0, 0.2, 1.0) and film_seconds(6) == pytest.approx(6.2)
    assert show("film", -0.5) == show("film", 2.5) == show("film", 4.5) == show("film", 6.3) == "............"
    assert show("film", 0.0) == show("film", 1.99) == show("film", 5.3) == show("film", 6.1) == "...WWWWWW..."
    lit = [show("film", 3.0 + FILM_STEP * i + 0.1, lanes=3, reverse=True, snake=True) for i in range(6)]
    assert lit == ["...W........", "....W.......", ".....W......", "......W.....", ".......W....", "........W..."]   # plain light order

    walk = {"device": "Board", "zone": "A", "mode": "film", "start": 3, "leds": 6, "at": 10.0, "until": 20.0}
    assert read_walk(walk) == {**walk, "lanes": 1, "reverse": False, "serpentine": False}
    for bad in (None, "film", {**walk, "mode": "disco"}, {**walk, "zone": ""}, {**walk, "until": "soon"},
                {k: v for k, v in walk.items() if k != "leds"}):
        assert read_walk(bad) is None


def test_a_walk_darkens_everything_else_and_ends_by_itself(home, monkeypatch):
    from rigtheme import agent as agent_mod, lighting as lighting_mod, looks
    clock = [1000.0]
    monkeypatch.setattr(lighting_mod.time, "time", lambda: clock[0])
    off, white, red = (0, 0, 0), (255, 255, 255), (255, 0, 0)
    paths.write_json(paths.home() / "build.json", {"lighting": {"zones": [
        {"device": "Board", "zone": "A", "leds": 10, "role": "fans"}, {"device": "Board", "zone": "B", "leds": 6, "role": "fans"}]}})
    a = agent_mod.Agent(sim_screens=[(480, 116)], sim_lighting=True, preview_dir=home / "preview")
    sim, logs = a.lighting.backend, []
    a.lighting.log = logs.append
    sim._zones = [{"device": "Board", "zone": "A", "leds": 10, "max": 30}, {"device": "Board", "zone": "B", "leds": 6},
                  {"device": "Board", "zone": "Logo", "leds": 2, "single": True},
                  {"device": "Card", "zone": "Bar", "leds": 3, "single": True, "type": "GPU"}]
    sim.own = {"Card": {"direct": True, "modes": [{"name": "Rainbow", "color": False, "speed": True}]}}
    a.reload_theme()
    a.lighting._read_devices()
    looks.set_device_style("Card", "own:Rainbow", theme_id=a.theme.id)   # a part running an effect of its own
    a.apply_settings()
    a.lighting.step(0.0)
    a._status = None
    a.write_status()
    status = paths.read_json(paths.home() / "status.json", {})
    assert status["headers"] == [                                        # what the wizard offers: the headers as they are
        {"device": "Board", "zone": "A", "leds": 10, "max": 30, "mapped": 10, "fixed": False},
        {"device": "Board", "zone": "B", "leds": 6, "max": 120, "mapped": 6, "fixed": False}]
    theme_a = list(sim.sent[0])
    assert any(c != off for c in theme_a) and sim.device_log[-1][:2] == ("Card", "Rainbow")

    def walk(**more):
        st = paths.get_state()
        st["light_walk"] = {"device": "Board", "zone": "A", "mode": "count", "start": 8, "leds": 6, "lanes": 1,
                            "reverse": False, "serpentine": False, "at": clock[0], "until": clock[0] + 5, **more}
        paths.write_json(paths.home() / "state.json", st)
        a.apply_settings()
        a.lighting.step(0.0)

    looks.set_levels(a.theme.id, light=0)                                # the levers and the switch do not dim the walk
    paths.write_json(paths.home() / "state.json", {**paths.get_state(), "lights_on": False})
    walk()
    assert sim.zones()[0]["leds"] == 14                                  # long enough for the part while it runs
    assert sim.sent[0] == [off] * 8 + [white] * 5 + [red]
    assert sim.sent[1] == [off] * 6 and sim.device_log[-1] == ("Card", "dark")     # everything else is dark
    writes = sim.writes
    a.lighting.step(0.0)
    assert sim.writes == writes                                          # a steady walk is written once
    walk(start=0, leds=200, mode="header")
    assert sim.zones()[0]["leds"] == 30 and sim.sent[0] == [white] * 30  # never past what the header allows

    clock[0] += 5.1                                                      # the window closed: nobody moved "until" on
    a.apply_settings()
    a.lighting.step(0.0)
    assert sim.zones()[0]["leds"] == 10 and sim.sent[0] == [off] * 10    # its mapped length again; the lights are switched off
    paths.write_json(paths.home() / "state.json", {**paths.get_state(), "lights_on": True})
    looks.set_levels(a.theme.id, light="")
    a.apply_settings()
    a.lighting.step(0.0)
    assert sim.sent[0] == theme_a and sim.device_log[-1][:2] == ("Card", "Rainbow")   # the look is back, the card too
    assert sum("part being added" in line for line in logs) == 1 and any("back to the look" in line for line in logs)

    walk(until=clock[0] + 10 ** 6)                                       # a far-off "until" is not believed for long
    assert sim.sent[0][8:] == [white] * 5 + [red]
    clock[0] += lighting_mod.WALK_MOST + 1
    a.lighting.step(0.0)
    assert sim.sent[0] == theme_a
    walk(zone="No such header")                                          # a header this PC does not have: nothing goes dark
    assert sim.sent[0] == theme_a

    part = looks.add_part({"kind": "fan", "device": "Board", "zone": "A", "start": 10, "leds": 8})
    a.apply_settings()                                                   # noticed like a change of the light map
    a.lighting.step(0.0)
    assert sim.zones()[0]["leds"] == 18 and all(c != off for c in sim.sent[0])
    a.write_status()
    assert paths.read_json(paths.home() / "status.json", {})["headers"][0] == {
        "device": "Board", "zone": "A", "leds": 18, "max": 30, "mapped": 18, "fixed": False}
    looks.remove_part(part["id"])
    a.apply_settings()
    a.lighting.step(0.0)
    assert sim.zones()[0]["leds"] == 10


def test_a_part_on_no_header_is_kept_for_the_picture_and_parts_can_be_renamed(home):
    from rigtheme import looks
    from rigtheme.lighting import with_own_parts
    # a board that runs its own effects: RigTheme cannot count lights there, the part has no header and no place
    fan = looks.add_part({"kind": "fan", "name": "Front  fan 1"})
    cable = looks.add_part({"kind": "gpu_strimer", "device": "", "zone": None, "start": 7, "leds": 30, "lanes": 3})
    strip = looks.add_part({"kind": "strip", "leds": 44, "lanes": 2, "name": "Desk"})
    kept = lambda p: {k: p[k] for k in ("device", "zone", "start", "leds", "lanes", "serpentine", "name")}
    assert kept(fan) == {"device": "", "zone": "", "start": 0, "leds": 12, "lanes": 1, "serpentine": False, "name": "Front fan 1"}
    assert kept(cable) == {"device": "", "zone": "", "start": 0, "leds": 30, "lanes": 3, "serpentine": True, "name": ""}
    assert kept(strip) == {"device": "", "zone": "", "start": 0, "leds": 44, "lanes": 2, "serpentine": True, "name": "Desk"}
    assert looks.add_part({"kind": "gpu_strimer", "leds": 18})["lanes"] == 1   # a count that was given: nothing is made up round it
    assert looks.add_part({"kind": "gpu_strimer", "lanes": 5})["leds"] == 108
    for half in ({"kind": "fan", "device": "Board"}, {"kind": "fan", "zone": "ARGB 1"}, {"kind": "fan", "leds": "many"}):
        with pytest.raises(ValueError):                                  # a header without its device, or the other way round
            looks.add_part(half)
    assert [p["id"] for p in looks.own_parts()][:3] == [fan["id"], cable["id"], strip["id"]]   # read back as stored

    assert looks.rename_part(cable["id"], "  GPU   cable " + "x" * 60) is True
    rows = looks.own_parts()
    assert rows[1]["id"] == cable["id"] and rows[1]["name"] == ("GPU cable " + "x" * 60)[:40]   # same id, same place
    assert {k: v for k, v in rows[1].items() if k != "name"} == {k: v for k, v in cable.items() if k != "name"}
    assert looks.rename_part(fan["id"], "") is True and looks.own_parts()[0]["name"] == ""
    assert looks.rename_part("nope", "x") is False

    # loose parts never reach the light map, whatever kind of map it is
    lit = json.loads((REPO / "deploy" / "builds" / "cougar-cfv235-asrock-b860.json").read_text(encoding="utf-8"))["lighting"]
    loose = looks.own_parts()
    for each in (lit, {}, {"board_effects": True}):
        assert with_own_parts(each, loose) is each
    real = _own("Addressable Header 2", 32, 16)
    assert with_own_parts(lit, loose + [real]) == with_own_parts(lit, [real])
    assert with_own_parts({}, loose + [real]) == with_own_parts({}, [real])


def test_a_cooler_and_two_sorts_of_strimer_are_parts_of_their_own(home):
    from rigtheme import looks
    from rigtheme.lighting import with_own_parts, zone_parts
    assert looks.PART_KINDS == ("fan", "cooler", "gpu_strimer", "board_strimer", "strip")
    def shape(**row):
        kept = looks.add_part(row)
        return tuple(kept[k] for k in ("kind", "leds", "lanes", "serpentine"))

    # on a board that runs its own effects only the kind is known: a usual size of each for the picture
    assert shape(kind="fan") == ("fan", 12, 1, False)
    assert shape(kind="cooler") == ("cooler", 16, 1, False)
    assert shape(kind="gpu_strimer") == ("gpu_strimer", 108, 4, True)
    assert shape(kind="board_strimer") == ("board_strimer", 120, 6, True)
    assert shape(kind="strip") == ("strip", 20, 1, False)
    # a cooler is a ring of light, as a fan is: one ring, never folded
    assert shape(kind="cooler", leds=36, lanes=3, serpentine=True) == ("cooler", 36, 1, False)
    assert shape(kind="fan", lanes=3) == ("fan", 12, 1, False)
    # "cable" is what a strimer was called before the two sorts were told apart: still read, by its name
    assert looks.part_kind("cable") == looks.part_kind("cable", "Graphics card cable") == "gpu_strimer"
    assert looks.part_kind("cable", "24-pin cable") == looks.part_kind("cable", "Motherboard strimer") == "board_strimer"
    assert looks.part_kind("strip") == "strip" and looks.part_kind("lamp") is None and looks.part_kind(None) is None
    assert shape(kind="cable", name="24-pin cable", leds=13) == ("board_strimer", 13, 1, False)
    st = paths.get_state()                                               # a row saved under the old word
    st["own_parts"] = [{"id": "old1", "kind": "cable", "device": "Board", "zone": "A", "start": 8, "leds": 19, "lanes": 1,
                        "reverse": True, "serpentine": False, "name": "Graphics card cable"}]
    paths.write_json(paths.home() / "state.json", st)
    assert [(p["id"], p["kind"], p["start"], p["leds"], p["reverse"]) for p in looks.own_parts()] == [("old1", "gpu_strimer", 8, 19, True)]
    with pytest.raises(ValueError):
        looks.add_part({"kind": "lamp"})

    # in the light map: a cooler is driven as a fan is; strimers as strips
    part = lambda kind, zone, **more: {"id": kind, "kind": kind, "device": "Board", "zone": zone, "start": 0, "leds": 36,
                                       "lanes": 1 if kind == "cooler" else 3, "reverse": False,
                                       "serpentine": kind != "cooler", "name": "", **more}
    out = with_own_parts({"zones": [{"device": "Board", "zone": "Z", "leds": 4, "role": "fans"}], "picture": []},
                         [part("cooler", "A"), part("gpu_strimer", "B"), part("board_strimer", "C")])
    rows = {z["zone"]: zone_parts(z, 36)[0] for z in out["zones"][1:]}
    assert [(rows[z]["role"], rows[z]["lanes"], rows[z]["serpentine"]) for z in "ABC"] == [("fans", 1, False), ("strip", 3, True),
                                                                                       ("strip", 3, True)]
    assert [r["kind"] for r in out["picture"]] == ["cooler", "gpu_strimer", "board_strimer"]   # the picture is told which


def test_the_weather_panel_names_the_town_alone():
    """The owner, 2026-12-21: "its not telling me what locale the weather is for", then "no st, just town"."""
    from rigtheme.layouts import expand
    from rigtheme.weather import town
    assert town("Richland, GA") == "Richland" and town("Linn") == "Linn" and town(None) == "" and town("") == ""
    t = load_theme(THEMES / "storm-coast-green")
    t.data["readouts"] = ["time", "weather", "gpu", "cpu"]
    pieces = [p for w in t.widgets(1280, 480) if w.get("type") == "strip" for g in w["groups"] for p in g["pieces"]
              if "{weather_town}" in str(p.get("text"))]
    # the strip (2026-12-21): the one piece that gives way when the strip is full, a little smaller, then cut
    assert len(pieces) == 1 and pieces[0]["when"] == "weather_town" and pieces[0]["give"]
    assert pieces[0]["floor"] < pieces[0]["size"] and "{weather_place}" not in str(t.widgets(1280, 480))


def test_state_saved_with_a_bom_is_still_read(tmp_path):
    """2026-12-21: a state.json saved by Windows PowerShell 5.1 starts with a BOM; reading it as empty wiped it."""
    from rigtheme import paths
    f = tmp_path / "state.json"
    f.write_bytes(b"\xef\xbb\xbf" + b'{"active_theme": "kaleidoscope", "panel_opacity": 75}')
    assert paths.read_json(f, {}) == {"active_theme": "kaleidoscope", "panel_opacity": 75}

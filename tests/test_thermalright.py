import time
from pathlib import Path
"""The Thermalright USBDISPLAY driver (USB 0416:5302, Trofeo Vision 360), against a stand-in for the screen.

Owner, 2026-12-20: "the screen is on, but is not detected by rightheme. Identify why its not detected, fix, and
implement a more generic solution that will be compatible with multiple vendors". The bytes checked here are
the ones the open-source projects (thermalright-trcc-linux, lcd-possible) send to a Trofeo Vision 360.
"""
import io
import struct

import pytest
from PIL import Image

from rigtheme import devices
from rigtheme import paths


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    paths.ensure_home()
    return tmp_path / "home"
from rigtheme.devices import thermalright as tr


def reply(pm=128, sub=1, serial=bytes(range(16)), lead=b""):
    r = bytearray(512)
    r[0:4] = tr.MAGIC
    r[4], r[5], r[12] = sub, pm, 0x01
    if serial:
        r[16] = 0x10
        r[20:36] = serial
    return lead + bytes(r)


class Screen:
    """Answers the handshake (once it has been sent) and keeps every report it was given."""

    def __init__(self, answer):
        self.answer, self.sent, self.asked, self.closed = answer, [], False, False

    def write(self, chunk):
        assert len(chunk) == 512
        self.sent.append(bytes(chunk))
        if chunk == tr.init_packet():
            self.asked = True

    def read(self, timeout_ms):
        if self.asked and self.answer:
            self.asked = False
            return self.answer
        return b""

    def close(self):
        self.closed = True


def opened(answer=None):
    s = Screen(reply() if answer is None else answer)
    dev = tr.ThermalrightDevice(s, pause=lambda t: None)
    return dev, s


def test_the_trofeo_says_what_it_is_and_gets_pictures_in_the_documented_format():
    dev, s = opened()
    info = dev.open()
    assert (info.name, info.width, info.height) == ("Thermalright Trofeo Vision 360 LCD", 1280, 480)
    assert info.serial == bytes(range(16)).hex().upper() and info.firmware == "model 128 variant 1"
    assert s.sent == [tr.init_packet()] and s.sent[0][:20] == bytes.fromhex("DADBDCDD 0000000000000000 01000000 00000000")
    s.sent.clear()
    dev.send_frame(Image.new("RGB", (640, 240), (0, 128, 128)))          # any size: it is scaled to the screen
    data = b"".join(s.sent)
    assert all(len(c) == 512 for c in s.sent) and len(data) % 512 == 0
    assert data[:16] == bytes.fromhex("DADBDCDD 02000000 0005E001 02000000")   # 1280 x 480, JPEG
    n = struct.unpack_from("<I", data, 16)[0]
    jpeg = data[20:20 + n]
    assert jpeg[:2] == b"\xFF\xD8" and jpeg[-2:] == b"\xFF\xD9" and set(data[20 + n:]) <= {0}
    assert Image.open(io.BytesIO(jpeg)).size == (1280, 480)


def test_a_screen_that_hands_the_report_id_back_is_read_alike():
    dev, _ = opened(reply(lead=b"\x00"))
    assert dev.open().width == 1280


@pytest.mark.parametrize("answer, why", [(reply(pm=36), "model 36"), (reply(sub=2), "variant 2")])
def test_a_model_rigtheme_does_not_know_is_left_alone(answer, why):
    """0416:5302 is also a 320x240 and a 240x240 screen, whose picture format the projects disagree on."""
    dev, s = opened(answer)
    with pytest.raises(devices.DeviceError, match=why):
        dev.open()
    assert s.sent == [tr.init_packet()]                                  # the handshake only: no picture


def test_a_screen_that_does_not_answer_is_asked_three_times_then_given_up():
    dev, s = opened(b"")
    with pytest.raises(devices.DeviceError, match="did not answer"):
        dev.open()
    assert s.sent == [tr.init_packet()] * 3
    assert tr.parse_reply(b"\xDA\xDB\xDC\xDD" + bytes(16)) is None         # byte 12 must be 01


def test_brightness_is_applied_to_the_picture_and_big_pictures_stay_under_the_limit():
    dev, s = opened()
    dev.open()
    dev.set_brightness(50)
    s.sent.clear()
    dev.send_frame(Image.new("RGB", (1280, 480), (200, 200, 200)))
    data = b"".join(s.sent)
    px = Image.open(io.BytesIO(data[20:20 + struct.unpack_from("<I", data, 16)[0]])).getpixel((640, 240))
    assert all(95 <= v <= 105 for v in px)
    noise = Image.effect_noise((1280, 480), 120).convert("RGB")
    assert len(tr.encode(noise)) <= tr.MAX_JPEG


def test_the_trofeo_is_in_the_screen_table_with_its_driver():
    c = devices.classify(0x0416, 0x5302)
    assert c["driver"] == "thermalright" and devices.DRIVERS["thermalright"]["bus"] == "hid"
    assert devices.classify(0x0416, 0x5408)["driver"] is None            # the 9.16 screen: known, not built yet
    assert devices.maybe_screens([{"vid": 0x0416, "pid": 0x5302, "name": "", "service": "", "kind": "", "status": "OK"}]) == []


def test_a_pc_installed_as_lights_only_shows_its_screen_once_the_agent_opens_one(home):
    from rigtheme import hardware
    prof = {"lights_only": True}
    assert hardware.lights_only(prof) is True
    paths.write_json(home / hardware.NOTE, {"screen_seen": True})
    assert hardware.lights_only(prof) is False
    paths.write_json(home / hardware.NOTE, {"screen_seen": False})
    assert hardware.lights_only({}) is True


def test_a_screen_that_wants_its_picture_turned_gets_a_480_by_1280_jpeg_in_the_same_header():
    s = Screen(reply())
    dev = tr.ThermalrightDevice(s, quirks={"turned": True}, pause=lambda t: None)
    dev.open()
    s.sent.clear()
    dev.send_frame(Image.new("RGB", (1280, 480), (0, 128, 128)))
    data = b"".join(s.sent)
    assert data[:16] == bytes.fromhex("DADBDCDD 02000000 0005E001 02000000")
    assert Image.open(io.BytesIO(data[20:20 + struct.unpack_from("<I", data, 16)[0]])).size == (480, 1280)


def test_probe_keep_saves_the_variant_the_owner_saw_right_for_this_screen(monkeypatch, capsys):
    from rigtheme import cli, devices, paths
    cand = {"vid": 0x0416, "pid": 0x5302, "driver": "thermalright", "name": "Trofeo", "address": b"x", "quirks": {}}
    monkeypatch.setattr(devices, "detect", lambda: [cand])
    monkeypatch.setattr(devices, "open_device", lambda c: (_ for _ in ()).throw(AssertionError("nothing is opened")))
    assert cli.main(["probe", "--keep", "b"]) == 0
    assert devices.classify(0x0416, 0x5302)["quirks"] == {"turned": True}
    assert cli.main(["probe", "--keep", "A"]) == 0
    assert devices.classify(0x0416, 0x5302)["quirks"] == {"turned": False}
    assert len(paths.read_json(paths.home() / "devices.json", [])) == 1


def test_a_video_keeps_its_speed_on_a_screen_slower_than_the_theme():
    from rigtheme.render import VideoBackground

    class Pipe:
        def __init__(self):
            self.n = 0
        def read(self, size):
            self.n += 1
            return bytes([self.n % 256]) * size

    v = VideoBackground(Path("x.mp4"), 2, 1, 60.0, "ffmpeg")
    v._start = lambda: setattr(v, "proc", type("P", (), {"stdout": Pipe()})())
    v.frame(0.0)
    assert v.frame(0.5).getpixel((0, 0))[0] == 31            # frame 30 (0-based) after half a second at 60 fps
    assert v.frame(0.5 + 1 / 60).getpixel((0, 0))[0] == 32   # on time: no skip
    v.frame(60.0)
    assert v.read < 200                                       # a long stall skips at most two seconds at once


def test_the_pacer_lowers_jpeg_quality_on_a_slow_link_and_raises_it_again_with_room():
    from rigtheme.devices.base import JpegPacer
    p = JpegPacer(24.0)
    assert p.pick() == (95, 0)
    for _ in range(4):
        p.took(0.2)                       # 5 pictures a second against 24 wanted
    assert p.step == 4
    for _ in range(4):
        p.took(0.01)
    assert p.step == 4                    # not yet: five in a row with room before going sharper
    p.took(0.01)
    assert p.step == 3
    for _ in range(100):
        p.took(1.0)
    assert p.pick() == JpegPacer.LADDER[-1]


def test_a_slow_screen_gets_smaller_pictures():
    s = Screen(reply())
    clock = [0.0]
    dev = tr.ThermalrightDevice(s, pause=lambda t: None)
    dev.open()
    real = s.write
    def slow(chunk):
        clock[0] += 0.002                 # 2 ms a report: a slow link
        real(chunk)
    s.write = slow
    tr.time.monotonic, keep = (lambda: clock[0]), tr.time.monotonic
    try:
        img = Image.effect_noise((1280, 480), 90).convert("RGB")
        sizes = []
        for _ in range(6):
            s.sent.clear()
            dev.send_frame(img)
            sizes.append(len(b"".join(s.sent)))
    finally:
        tr.time.monotonic = keep
    assert sizes[-1] < sizes[0]


def test_a_live_screen_never_waits_for_its_readouts(monkeypatch):
    from rigtheme import render
    calls = []
    def slow_overlay(theme, w, h, values):
        calls.append(values.get("n"))
        time.sleep(0.2)
        return Image.new("RGBA", (w, h), (0, 0, 0, 0))
    monkeypatch.setattr(render, "render_overlay", slow_overlay)
    comp = render.Compositor.__new__(render.Compositor)
    comp.theme, comp.w, comp.h, comp.overlay_interval, comp.live = None, 4, 2, 0.5, True
    comp._overlay, comp._overlay_at, comp._drawing = None, -1e9, None
    comp.overlay({"n": 1}, 0.0)                    # the first one is drawn in turn: there is nothing to show yet
    began = time.monotonic()
    comp.overlay({"n": 2}, 1.0)                    # due again: drawn on the side, the old one is used now
    assert time.monotonic() - began < 0.1
    comp._drawing.join()
    assert calls == [1, 2]


def test_a_screen_slower_than_its_theme_is_sent_pictures_on_an_even_beat():
    from types import SimpleNamespace
    from rigtheme.agent import DeviceRunner as W
    from rigtheme.devices.base import JpegPacer
    logged = []
    dev = SimpleNamespace(info=SimpleNamespace(name="Trofeo"), pacer=JpegPacer(24))
    w = W.__new__(W)
    w.device = dev
    w.agent = SimpleNamespace(log=SimpleNamespace(info=lambda *a: logged.append(a[0] % a[1:])))
    assert w._settle(24.0, 23.0) == 24.0 and not logged          # keeps up: nothing changes
    assert w._settle(24.0, 16.4) == 15.0                         # takes 16: 15 a second, evenly
    assert dev.pacer.fps == 15.0 and "evenly at 15" in logged[0]
    assert w._settle(24.0, 3.0) == 8.0                           # never slower than 8


def test_a_theme_for_fast_screens_only_is_left_out_of_a_slow_link(tmp_path, monkeypatch):
    """The owner, 2026-12-21, of the fish-school clip: "only high refresh rate screens"."""
    from rigtheme.theme import load_theme
    from rigtheme.weight import heavy
    from rigtheme.devices.thermalright import ThermalrightDevice
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path))
    root = Path(__file__).resolve().parent.parent / "themes"
    ts = [load_theme(root / t) for t in ("fish-school-green", "fish-school-rich-green", "fish-school-cyan")]
    assert all(t.screen.get("fast_screens_only") for t in ts)
    assert heavy(ts, 1280, 480, ThermalrightDevice.link_bytes, None) == sorted(t.id for t in ts)
    assert heavy(ts, 1280, 480, 0, None) == []                     # a screen that plays its own video shows them


def test_themes_too_heavy_for_the_trofeo_link_are_left_out(tmp_path, monkeypatch):
    """His film (2026-12-20): Gold Vortex ran smoothly, Hyperspace was steppy. He asked to hide the heavy ones."""
    import json
    import pytest
    from rigtheme import paths, looks
    from rigtheme.theme import load_theme
    from rigtheme.weight import LEAST, heavy, too_heavy
    from rigtheme.devices.thermalright import ThermalrightDevice
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path))
    ff = paths.find_ffmpeg()
    if not ff:
        pytest.skip("needs ffmpeg")
    root = Path(__file__).resolve().parent.parent / "themes"
    ts = [load_theme(root / t) for t in ("gold-vortex", "hyperspace", "dragon-summit")]
    ts.insert(2, load_theme(root.parent / "tests" / "themes" / "glacier-frost"))   # a drawn background: never weighed
    assert heavy(ts, 1280, 480, ThermalrightDevice.link_bytes, ff) == ["dragon-summit"]   # his eye decides
    monkeypatch.setattr("rigtheme.weight.HIDE_BY_MEASURE", True)
    found = heavy(ts, 1280, 480, ThermalrightDevice.link_bytes, ff)
    store = json.loads((tmp_path / "cache" / "weights.json").read_text())
    assert len(store) == 2                                         # weighed: videos only, kept for next time
    rate = {k.split("|")[0]: ThermalrightDevice.link_bytes / v for k, v in store.items()}
    assert rate["hyperspace"] < rate["gold-vortex"]                # the star streaks weigh more than the smooth vortex
    # The measure hides exactly what falls under the line. Since the readouts moved onto flat panels (2026-12-21)
    # they weigh far less, and Hyperspace reaches about 17.6 a second, over the 16 his film set with the old
    # readouts; a line between the two still finds the steppy one and keeps the smooth one.
    assert found == sorted({"dragon-summit"} | {t for t, r in rate.items() if r < LEAST})
    monkeypatch.setattr("rigtheme.weight.LEAST", (rate["hyperspace"] + rate["gold-vortex"]) / 2)
    found = heavy(ts, 1280, 480, ThermalrightDevice.link_bytes, ff)
    assert found == ["dragon-summit", "hyperspace"]                # with the measure on, it finds the steppy one
    assert heavy(ts, 1280, 480, 0, ff) == []                       # a screen without a slow link keeps them all
    (tmp_path / "status.json").write_text(json.dumps({"screens": [{"heavy": found}]}))
    assert too_heavy() == {"dragon-summit", "hyperspace"}

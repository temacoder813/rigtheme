"""RigTheme's own driver for the MSI MEG X570 ACE's light controller (USB 1462:7C35), the owner's PC, 2026-12-23
("Yes, build it"): OpenRGB 1.1 could not put the board on Direct and blanked the Corsair fans when it did. The
driver changes only its zones' bytes in feature report 0x52, never saves, writes only on a change, and OpenRGB's
own copy of the board is never written."""
from __future__ import annotations

import sys
import types

import pytest
from openrgb.utils import DeviceType, ModeColors, RGBColor, ZoneType

from rigtheme import lighting as L
from rigtheme import msi_hid
from rigtheme.lighting import LightingRunner, OpenRGBLighting

BOARD = "MSI MEG X570 ACE (MS-7C35)"
WHERE = r"HID: \\?\HID#VID_1462&PID_7C35&MI_00#7&1b2c3d4e&0&0000#{4d1e55b2-f16f-11cf-88cb-001111000030}"
START = bytes([0x52]) + bytes((7 * i + 3) % 256 for i in range(1, 185))       # what the board holds before


class FakeHid:
    def __init__(self, report=START, take=True):
        self.report, self.take, self.sent, self.closed = bytes(report), take, [], False

    def open_path(self, path):
        pass

    def get_feature_report(self, rid, n):
        assert (rid, n) == (0x52, 185)
        return list(self.report)

    def send_feature_report(self, data):
        self.sent.append(bytes(data))
        return len(data) if self.take else -1

    def close(self):
        self.closed = True


@pytest.fixture
def board_hid(monkeypatch):
    dev = FakeHid()
    fake = types.SimpleNamespace(enumerate=lambda vid, pid: [{"path": b"p1"}] if (vid, pid) == (0x1462, 0x7C35) else [],
                                 device=lambda: dev)
    monkeypatch.setitem(sys.modules, "hid", fake)
    return dev


class Mode:
    def __init__(self, name, cm=ModeColors.PER_LED):
        self.name, self.color_mode, self.colors = name, cm, None
        self.speed = self.speed_min = self.speed_max = self.colors_min = self.colors_max = None


class Zone:
    def __init__(self, dev, i, name, leds):
        self.dev, self.id, self.name, self.type = dev, i, name, ZoneType.SINGLE
        self.leds = [RGBColor(0, 0, 0)] * leds

    def set_colors(self, colors, fast=False):
        self.dev.calls.append(("zone", self.name, list(colors)))

    def resize(self, n):
        self.dev.calls.append(("resize", self.name, n))


class Dev:
    """An OpenRGB device; records every call made to it."""

    def __init__(self, name, kind, where, zones, modes):
        self.name, self.type, self.calls = name, kind, []
        self.metadata = types.SimpleNamespace(location=where)
        self.zones = [Zone(self, i, z, n) for i, (z, n) in enumerate(zones)]
        self.modes = [Mode(m) for m in modes]

    def set_mode(self, m):
        self.calls.append(("mode", getattr(m, "name", m)))

    def set_colors(self, colors, fast=False):
        self.calls.append(("colors", list(colors)))

    def set_color(self, c, fast=False):
        self.calls.append(("color", c))


def _client(monkeypatch):
    msi = Dev(BOARD, DeviceType.MOTHERBOARD, WHERE,
              [("JRGB1", 1), ("JPIPE1", 1), ("JRAINBOW1", 0), ("JRAINBOW2", 0), ("JCORSAIR", 0)],
              ["Direct", "Static", "Rainbow wave"])
    mouse = Dev("Logitech G502", DeviceType.MOUSE, r"HID: \\?\HID#VID_046D&PID_C08B", [("Logo", 1)], ["Direct"])
    client = types.SimpleNamespace(devices=[mouse, msi], comms=types.SimpleNamespace(requestDeviceNum=lambda: None),
                                   disconnect=lambda: None)
    import openrgb
    monkeypatch.setattr(openrgb, "OpenRGBClient", lambda *a, **k: client)
    return client, msi, mouse


def _zone(packet, name):
    start, count = msi_hid.ZONES[name]
    return packet[start:start + 10 + (1 if count else 0)]


# ---------------- the report ----------------
def test_a_zones_bytes_are_steady_colour_twice_and_a_count_on_the_headers_with_a_length():
    assert msi_hid.zone_bytes((255, 16, 1), False) == bytes([1, 255, 16, 1, 0x28, 255, 16, 1, 0x80, 0])
    assert msi_hid.zone_bytes((255, 16, 1), True) == bytes([1, 255, 16, 1, 0x28, 255, 16, 1, 0x80, 0, 0x64])
    assert msi_hid.zone_bytes((255, 255, 161), True, clear_low_bit=True)[1:4] == bytes([254, 254, 160])
    # every zone in its own place: none runs into the next, and none reaches the save byte
    ends = sorted((s, s + 10 + c) for s, c in msi_hid.ZONES.values())
    assert all(a[1] <= b[0] for a, b in zip(ends, ends[1:])) and ends[-1][1] < msi_hid.SAVE_BYTE


def test_only_the_zones_bytes_change_nothing_is_saved_and_a_colour_is_sent_once(board_hid):
    board, why = msi_hid.open_board(BOARD, {})
    assert why == "" and [z.name for z in board.zones] == list(msi_hid.ZONES)
    board.set_color(RGBColor(0, 200, 40))
    assert len(board_hid.sent) == 1
    packet = board_hid.sent[0]
    assert len(packet) == 185 and packet[0] == 0x52 and packet[msi_hid.SAVE_BYTE] == 0
    mine = {i for s, c in msi_hid.ZONES.values() for i in range(s, s + 10 + c)} | {msi_hid.SAVE_BYTE}
    assert all(packet[i] == START[i] for i in range(185) if i not in mine)                 # the rest as the board had it
    assert all(_zone(packet, z)[:10] == bytes([1, 0, 200, 40, 0x28, 0, 200, 40, 0x80, 0]) for z in msi_hid.ZONES)
    board.set_color(RGBColor(0, 200, 40))
    board.set_colors([RGBColor(0, 200, 40)] * 5)
    assert len(board_hid.sent) == 1                                                           # no change, nothing sent
    board.set_colors([RGBColor(255, 0, 0), RGBColor(0, 0, 255)])                              # one a zone, in order
    last = board_hid.sent[-1]
    assert _zone(last, "JRGB1")[1:4] == bytes([255, 0, 0]) and _zone(last, "PIPE1")[1:4] == bytes([0, 0, 255])
    assert _zone(last, "JCORSAIR")[1:4] == bytes([0, 200, 40])


def test_the_corsair_low_bit_is_a_setting_off_unless_listed(board_hid):
    board, _ = msi_hid.open_board(BOARD, {"clear_low_bit": ["JCORSAIR"]})
    board.set_color(RGBColor(255, 255, 255))
    p = board_hid.sent[-1]
    assert _zone(p, "JCORSAIR")[1:4] == bytes([254, 254, 254]) and _zone(p, "JRAINBOW2")[1:4] == bytes([255, 255, 255])


def test_writes_are_held_to_a_modest_rate(board_hid, monkeypatch):
    now, slept = {"t": 50.0}, []
    monkeypatch.setattr(msi_hid.time, "monotonic", lambda: now["t"])
    monkeypatch.setattr(msi_hid.time, "sleep", lambda s: (slept.append(s), now.__setitem__("t", now["t"] + s)))
    board, _ = msi_hid.open_board(BOARD, {})
    for v in range(1, 6):
        board.set_color(RGBColor(v, 0, 0))
    assert len(board_hid.sent) == 5 and len(slept) == 4 and all(abs(s - 1 / msi_hid.MAX_WRITES) < 1e-9 for s in slept)


def test_a_board_that_does_not_answer_or_is_turned_off_is_left_to_openrgb(monkeypatch):
    short = FakeHid(report=bytes([0x52, 1, 2]))
    monkeypatch.setitem(sys.modules, "hid", types.SimpleNamespace(enumerate=lambda v, p: [{"path": b"p"}], device=lambda: short))
    board, why = msi_hid.open_board(BOARD, {})
    assert board is None and "did not answer" in why and short.closed
    assert msi_hid.open_board(BOARD, {"off": True})[0] is None


# ---------------- in RigTheme's lighting ----------------
def test_openrgbs_copy_of_the_board_is_never_written(board_hid, monkeypatch):
    client, msi, mouse = _client(monkeypatch)
    lights = OpenRGBLighting()
    lights.connect()
    assert msi.calls == [] and mouse.calls == [("mode", "direct")]                    # Direct only where OpenRGB drives
    assert [d["device"] for d in lights.devices()] == ["Logitech G502", BOARD]
    row = lights.devices()[1]
    assert row["type"] == "MOTHERBOARD" and row["direct"] and row["lights"] == 5 and not row["slow"]
    assert [z["zone"] for z in lights.zones()][1:] == list(msi_hid.ZONES)
    assert lights.notes == [f"{BOARD}: driven by RigTheme over HID (one colour a header), not through OpenRGB"]
    lights.set_frame({1: [(9, 9, 9)], 5: [(255, 0, 0)]})                             # PIPE1 is zone 1 of the board
    lights.steady_color((0, 0, 255))
    lights.set_zone(3, [(0, 255, 0)])
    lights.board_effect("Static", (10, 20, 30), 0.5)
    assert msi.calls == [] and board_hid.sent                                          # all of it went over HID
    assert _zone(board_hid.sent[-1], "JRAINBOW1")[1:4] == bytes([10, 20, 30])
    lights.close()
    assert board_hid.closed


def test_off_in_the_build_leaves_the_board_to_openrgb(board_hid, monkeypatch):
    client, msi, mouse = _client(monkeypatch)
    lights = OpenRGBLighting()
    lights.native_cfg = {"off": True}
    lights.connect()
    assert ("mode", "direct") in msi.calls and board_hid.sent == []
    assert "OpenRGB drives the board" in lights.notes[0]


def test_a_light_map_drives_the_board_and_leaves_the_mouse_alone(board_hid, monkeypatch):
    client, msi, mouse = _client(monkeypatch)
    lights = OpenRGBLighting()
    said = []
    profile = {"zones": [{"device": BOARD, "zone": z, "leds": 1, "role": "fans", "reverse": False}
                         for z in ("JRAINBOW2", "JCORSAIR")], "msi_7c35": {"clear_low_bit": ["JCORSAIR"]}}
    runner = LightingRunner(lights, fps=30, log=said.append)
    runner.set_theme({"effect": "static", "colors": ["#FF0000"]}, profile)
    lights.native_cfg = runner.profile.get("msi_7c35")
    lights.connect()
    runner._read_devices()
    for i in range(40):
        runner.step(i / 30)
    p = board_hid.sent[-1]
    assert _zone(p, "JRAINBOW2")[1:4] == bytes([255, 0, 0]) and _zone(p, "JCORSAIR")[1:4] == bytes([254, 0, 0])
    assert _zone(p, "JRGB1") == _zone(START, "JRGB1")                                 # not on the map: as it was
    assert [c for c in mouse.calls if c[0] != "mode"] == [] and msi.calls == []

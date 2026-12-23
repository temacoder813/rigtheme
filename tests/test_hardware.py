"""What the PC has: its screen and its light devices, found rather than listed by hand."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from rigtheme import hardware, paths
from rigtheme.lighting import HEADER_LEDS, LightingRunner, SimLighting
SAMPLES = Path(__file__).resolve().parent / "themes"      # made-here themes RigTheme no longer ships, kept as test samples

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def _pc() -> SimLighting:
    """A PC as the lighting server reports one: a board with a fixed zone, a full header and an empty one,
    two memory sticks, a hub on USB, and a mouse on the desk."""
    return SimLighting([
        {"device": "Gigabyte Z790 UD AC", "zone": "Motherboard", "leds": 1, "single": True},
        {"device": "Gigabyte Z790 UD AC", "zone": "D_LED1", "leds": 0},
        {"device": "Gigabyte Z790 UD AC", "zone": "D_LED2", "leds": 36},
        {"device": "G.Skill Trident Z5", "zone": "DRAM", "leds": 8, "type": "DRAM", "single": True},
        {"device": "Lian Li Uni Hub", "zone": "Channel 1", "leds": 48, "type": "LEDSTRIP"},
        {"device": "Logitech G502", "zone": "Logo", "leds": 1, "type": "MOUSE", "single": True},
    ])


def test_every_light_device_is_found_and_named_for_what_it_is():
    backend = _pc()
    found = hardware.lights(backend)
    assert backend.direct is False                                       # looking switches no device to per-light control
    assert found["server"] is True and [(d["device"], d["kind"], d["inside"]) for d in found["devices"]] == [
        ("Gigabyte Z790 UD AC", "motherboard", True), ("G.Skill Trident Z5", "memory", True),
        ("Lian Li Uni Hub", "light strip or hub", True), ("Logitech G502", "mouse", False)]
    board = found["devices"][0]["zones"]
    assert [(z["zone"], z["leds"], z["header"]) for z in board] == [("Motherboard", 1, False), ("D_LED1", 0, True), ("D_LED2", 36, True)]
    s = hardware.survey(backend)
    assert s["light_devices"] == 3 and s["has_screen"] is False and s["screens"] == []       # the mouse is not "in the PC"
    text = hardware.describe(s)
    assert "Screen: none that RigTheme knows" in text and "Lights: 4 device(s) found" in text
    assert "D_LED1: a light header set to 0 lights; RigTheme gives it 120" in text and "Logitech G502 (mouse, on the desk)" in text
    assert "what is plugged into a light header" in text                 # said plainly: no program can see that
    assert hardware.kind("SOMETHING NEW") == ("light device", True) and hardware.kind(None) == ("light device", True)


def test_a_lighting_server_that_has_just_started_is_asked_until_its_answer_settles():
    class Slow:
        direct = True

        def __init__(self):
            self.asked, self.closed = 0, 0
            self.grows = [ConnectionRefusedError(), [], [{"device": "Board", "type": "MOTHERBOARD", "zones": []}]]

        def connect(self):
            self.asked += 1
            step = self.grows[min(self.asked - 1, len(self.grows) - 1)]
            if isinstance(step, Exception):
                raise step
            self.now = step

        def inventory(self):
            return self.now + ([{"device": "Memory", "type": "DRAM", "zones": []}] if self.asked >= 4 else [])

        def close(self):
            self.closed += 1
    slow = Slow()
    found = hardware.lights(slow, wait=60, pause=lambda s: None)
    assert [d["device"] for d in found["devices"]] == ["Board", "Memory"] and slow.asked == 6     # the same answer three times running
    # no server at all: said so, nothing found, no error raised
    class Gone(Slow):
        def connect(self):
            raise ConnectionRefusedError()
    none = hardware.lights(Gone())
    assert none == {"server": False, "error": "ConnectionRefusedError", "devices": []}
    assert "the lighting server is not answering" in hardware.describe({"board": {"maker": "", "model": ""}, "screens": [], "lights": none})


def test_screens_are_listed_with_whether_rigtheme_can_run_them():
    rows = hardware.screens([{"name": "Cougar CFV235 case LCD", "vid": 0x1D6B, "pid": 0x0126, "driver": "cougar", "address": b"x"},
                             {"name": "Astroshel 320x320 LCD", "vid": 0x1F3A, "pid": 0x0007, "driver": None, "address": b"y"}])
    assert rows == [{"name": "Cougar CFV235 case LCD", "usb": "1D6B:0126", "driver": "cougar", "ready": True},
                    {"name": "Astroshel 320x320 LCD", "usb": "1F3A:0007", "driver": None, "ready": False}]
    text = hardware.describe({"board": {"maker": "ASRock", "model": "B860"}, "screens": rows, "lights": {"server": True, "error": "", "devices": []}})
    assert "Motherboard: ASRock B860" in text and "RigTheme runs it" in text and "no driver for it yet" in text
    assert "found no light device" in text


def test_a_pc_with_no_screen_shows_the_lights_only_and_a_screen_once_seen_stays(home):
    said = []
    lighting = LightingRunner(_pc(), log=said.append)
    w = hardware.Watch(log=said.append)
    assert not hardware.no_screen() and not hardware.lights_only({})     # no note yet: the app shows the screen as usual
    w.update([], lighting, now=w.started + 30)
    assert hardware.note().get("screen_seen") is None and not hardware.no_screen()        # too early to say
    w.update([], lighting, now=w.started + 61)
    assert hardware.no_screen() and hardware.lights_only({}) and any("no RigTheme screen" in m for m in said)
    stamp = (home / "hardware.json").stat().st_mtime_ns
    w.update([], lighting, now=w.started + 90)
    assert (home / "hardware.json").stat().st_mtime_ns == stamp          # written only when something changes
    w.update([{"name": "Cougar CFV235 case LCD", "size": [1920, 480]}], lighting, now=w.started + 120)
    assert not hardware.no_screen() and any("a screen was found" in m for m in said)
    w.update([], lighting, now=w.started + 500)                          # a loose cable: still a PC with a screen
    assert hardware.note()["screen_seen"] is True and not hardware.lights_only({})
    again = hardware.Watch()                                             # and after a restart of the agent
    again.update([], lighting, now=again.started + 600)
    assert hardware.note()["screen_seen"] is True
    # a light map that says "lights only" yields to a screen the agent has opened: the screen is driven anyway, and
    # a PC installed before its screen was known (Thermalright Trofeo, 2026-12-20) shows it after the update
    assert not hardware.lights_only({"lights_only": True})


def test_the_agents_note_lists_the_lights_it_found_and_the_headers_it_gave_a_length(home):
    said = []
    r = LightingRunner(_pc(), log=said.append)
    r.set_theme({"effect": "static", "colors": ["#00C81E"]}, {})         # no light map on this PC
    r._survey()
    assert r.sized == ["Gigabyte Z790 UD AC D_LED1"] and any("found Gigabyte Z790 UD AC; G.Skill Trident Z5" in m for m in said)
    r.step(0.0)
    driven = {z["index"]: z["leds"] for z in r._plan}
    assert driven == {0: 1, 1: HEADER_LEDS, 2: 36, 3: 8, 4: 48, 5: 1}    # everything found is driven, the empty header too
    assert len(r.backend.sent[1]) == HEADER_LEDS
    hardware.Watch().update([{"name": "Cougar CFV235 case LCD", "size": [1920, 480]}], r)
    note = json.loads((home / "hardware.json").read_text(encoding="utf-8"))
    assert note["lights"]["sized"] == ["Gigabyte Z790 UD AC D_LED1"] and [d["kind"] for d in note["lights"]["devices"]] == [
        "motherboard", "memory", "light strip or hub", "mouse"]
    # a light map of this PC's zones is left exactly as the bench set it: no header is given a length
    mapped = LightingRunner(_pc(), log=said.append)
    mapped.set_theme({"effect": "static", "colors": ["#00C81E"]},
                     {"zones": [{"device": "Gigabyte Z790 UD AC", "zone": "D_LED2", "leds": 36, "role": "fans"}]})
    mapped._survey()
    mapped.step(0.0)
    assert mapped.sized == [] and [z["index"] for z in mapped._plan] == [2] and len(mapped.found) == 4


def test_owner_app_follows_what_was_found(home):
    from rigtheme.cli import main
    from test_ui import Client
    assert main(["install", str(SAMPLES / "glacier-frost")]) == 0 and main(["use", "glacier-frost"]) == 0
    owner = Client("home")
    try:
        assert owner.call("/api/state")[1]["lights_only"] is False
        paths.write_json(home / "hardware.json", {"screen_seen": False})
        assert owner.call("/api/state")[1]["lights_only"] is True
        paths.write_json(home / "hardware.json", {"screen_seen": True})
        assert owner.call("/api/state")[1]["lights_only"] is False
    finally:
        owner.close()


def test_the_installer_can_ask_what_lights_a_pc_has():
    inst = (REPO / "phase2" / "install_rigtheme.ps1").read_text("utf-8")
    assert "[switch]$AutoLights" in inst and "& $probe hardware --json --wait 75" in inst
    # asked before anything is installed, of a lighting server it starts and stops by its own process id
    assert inst.index("& $probe hardware --json") < inst.index("# Stop an earlier copy so its files can be replaced.")
    assert "Stop-Process -Id $asker.Id" in inst and "Where-Object { $_.inside }" in inst
    # lights found: installed with or without a screen; none found: as before
    assert "-and -not $picked -and -not $foundLights) {" in inst
    assert 'elseif ($foundLights) { Write-Host "light map: found by RigTheme itself' in inst
    assert "elseif ($LightsOnlyWithMap -or $AutoLights) {" in inst
    assert """'{"screen_seen": false}'""" in inst
    spec = (REPO / "phase2" / "rigtheme.spec").read_text("utf-8")
    assert "rigtheme.hardware" in spec and "rigtheme._update_feed" in spec


def test_windows_dynamic_lighting_is_turned_off_only_for_devices_rigtheme_drives():
    from rigtheme import winlighting

    class Reg:
        def __init__(self):
            self.on = {"HID#VID_048D&PID_5711&MI_00#8&1f&0&0000#{4d1e55b2}": True,     # the board: RigTheme drives it
                       "HID#VID_046D&PID_C33F&MI_01#9&aa&0&0000#{4d1e55b2}": True,     # a keyboard: Windows keeps it
                       "HID#VID_0B05&PID_19AF&MI_02#7&bb&0&0000#{4d1e55b2}": False}    # already off: left alone
        def keys(self):
            return list(self.on)
        def enabled(self, key):
            return self.on[key]
        def disable(self, key):
            self.on[key] = False

    reg = Reg()
    drives = ["HID: \\\\?\\hid#vid_048d&pid_5711&mi_00#8&1f1de452&0&0000#{4d1e55b2}", "I2C: PIIX4 #0, 0x58",
              "HID: \\\\?\\hid#vid_0b05&pid_19af&mi_02"]
    changed = winlighting.release(drives, reg)
    assert changed == ["HID#VID_048D&PID_5711&MI_00#8&1f&0&0000#{4d1e55b2}"]
    assert reg.on["HID#VID_046D&PID_C33F&MI_01#9&aa&0&0000#{4d1e55b2}"] is True
    assert winlighting.release(drives, reg) == []                       # once off, nothing more to do
    assert winlighting.release(["I2C: PIIX4 #0, 0x58"], reg) == []      # no USB device: nothing to look up


class _LightingReg:
    """Windows' Dynamic Lighting keys as a test sets them (HKCU\\Software\\Microsoft\\Lighting)."""

    def __init__(self, on, providers=("WindowsLighting",), refuse=False):
        self.on, self._providers, self.refuse, self.writes = dict(on), list(providers), refuse, 0

    def keys(self):
        return list(self.on)

    def enabled(self, key):
        return self.on[key]

    def disable(self, key):
        self.writes += 1
        if self.refuse:
            raise PermissionError("Access is denied")
        self.on[key] = False

    def providers(self):
        return list(self._providers)


BOARD_KEY = "HID#VID_048D&PID_5711&MI_00#8&1f&0&0000#{4d1e55b2}"
BOARD_AT = "HID: \\\\?\\hid#vid_048d&pid_5711&mi_01#8&1f1de452&0&0000#{4d1e55b2}"   # OpenRGB uses MI_01


def test_windows_dynamic_lighting_check_says_how_each_driven_device_stands():
    from rigtheme import winlighting
    held = _LightingReg({BOARD_KEY: True})
    got = winlighting.check([BOARD_AT], held)
    assert got["devices"] == [{"key": BOARD_KEY, "ids": "048D:5711", "state": "released"}] and not held.on[BOARD_KEY]
    assert winlighting.check([BOARD_AT], held)["devices"][0]["state"] == "already off"
    # A driven device Windows keeps no entry for (the Z790's 048D:5702 on a PC where it is not a lamp array)
    got = winlighting.check([BOARD_AT, "HID: \\\\?\\hid#vid_048d&pid_5702&col01"], held)
    assert got["missing"] == ["048D:5702"]
    # Windows refuses the write: said, not swallowed
    refused = _LightingReg({BOARD_KEY: True}, refuse=True)
    got = winlighting.check([BOARD_AT], refused)
    assert got["devices"][0]["state"].startswith("write refused") and refused.on[BOARD_KEY]
    assert winlighting.release([BOARD_AT], refused) == []
    # A bench test that keeps Windows' hold: looked at, never written
    bench = _LightingReg({BOARD_KEY: True})
    assert winlighting.check([BOARD_AT], bench, release=False)["devices"][0]["state"] == "held"
    assert bench.writes == 0 and bench.on[BOARD_KEY]
    # Another program set up to paint the lights through Windows (Gigabyte's, left by its Control Center)
    gcc = _LightingReg({BOARD_KEY: False}, providers=["WindowsLighting", "65d483df-x_1mmjbktjj1mkp"])
    assert winlighting.check([BOARD_AT], gcc)["providers"] == ["65d483df-x_1mmjbktjj1mkp"]


def _run_board_with_windows(monkeypatch, reg, profile=None, seconds=0.6):
    from rigtheme import winlighting
    from rigtheme.lighting import LightingRunner
    monkeypatch.setattr(winlighting, "_Registry", lambda: reg)
    monkeypatch.setattr(winlighting.sys, "platform", "win32")

    class Board:
        direct = True

        def __init__(self):
            self.connects, self.closed, self.sent = 0, 0, []

        def connect(self):
            self.connects += 1

        def locations(self):
            return [BOARD_AT]

        def zones(self):
            return [{"device": "B550M", "zone": "z", "leds": 2}]

        def set_zone(self, index, colors):
            self.sent.append(self.connects)

        def resize(self, index, leds):
            pass

        def close(self):
            self.closed += 1

    board, said = Board(), []
    runner = LightingRunner(board, fps=100, log=said.append)
    runner.set_theme({"effect": "static", "colors": ["#FF0000"], "speed": 1.0},
                     dict({"zones": [{"device": "B550M", "zone": "z", "leds": 2, "role": "fans"}]}, **(profile or {})))
    runner.start()
    time.sleep(seconds)
    runner.stop()
    return board, said, runner


def test_the_lights_connect_again_after_windows_lets_go(monkeypatch):
    """CUSTOMPC-3429, 2026-12-22: the release and the first colours went out in the same second. Now the agent
    waits and connects afresh, and only then sends colours."""
    reg = _LightingReg({BOARD_KEY: True})
    board, said, runner = _run_board_with_windows(monkeypatch, reg, seconds=2.8)
    assert not reg.on[BOARD_KEY] and board.connects == 2 and board.closed >= 1
    assert board.sent and set(board.sent) == {2}                  # nothing sent on the connection Windows still held
    assert any("turned off for 048D:5711" in m for m in said) and any("connecting again in 2 s" in m for m in said)
    assert runner.windows_lighting["devices"] == [{"ids": "048D:5711", "state": "already off"}]


def test_windows_lighting_already_off_needs_no_second_connection(monkeypatch):
    board, said, runner = _run_board_with_windows(monkeypatch, _LightingReg({BOARD_KEY: False}))
    assert board.connects == 1 and board.sent
    assert any("048D:5711: already off" in m for m in said)


def test_a_refused_write_is_logged_and_the_lights_still_run(monkeypatch):
    board, said, runner = _run_board_with_windows(monkeypatch, _LightingReg({BOARD_KEY: True}, refuse=True))
    assert board.connects == 1 and board.sent
    assert any("write refused" in m for m in said)
    assert runner.windows_lighting["devices"][0]["state"].startswith("write refused")


def test_a_bench_profile_can_keep_windows_lighting(monkeypatch):
    reg = _LightingReg({BOARD_KEY: True}, providers=["WindowsLighting", "65d483df-x_1mmjbktjj1mkp"])
    board, said, runner = _run_board_with_windows(monkeypatch, reg, {"keep_windows_lighting": True})
    assert reg.on[BOARD_KEY] and reg.writes == 0 and board.connects == 1
    assert any("still holds 048D:5711" in m for m in said)
    assert any("65d483df-x_1mmjbktjj1mkp. Remove it" in m for m in said)
    assert runner.windows_lighting["kept"] is True

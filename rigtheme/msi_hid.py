"""The MSI MEG X570 ACE's light controller (USB 1462:7C35), driven by RigTheme itself over HID.

Why (2026-12-23, the owner's PC: MSI MEG X570 ACE, firmware AP 0.10 / LD 1.5, on OpenRGB 1.1):
- OpenRGB refuses to put it on Direct (its Direct mode wants brightness 10, the client sends 0), so it stays on
  the board's own Rainbow wave;
- on Direct, OpenRGB sends the JCORSAIR header with no lights and no custom-colour flag, so the Corsair fans go
  dark, and every Direct write sends that again;
- on Static, JCORSAIR keeps the board's own count of 10 lights and the ARGB headers only their first light.
The owner: "Yes, build it".

What it does: reads the board's feature report 0x52 (185 bytes) once, changes only the bytes of its five zones and
writes the report back with byte 184 = 0, so nothing is ever saved on the board. One colour a header, written only
when it changes, at most MAX_WRITES a second. To the rest of RigTheme it looks like the device OpenRGB lists (same
name, a Direct and a Static mode, one light a zone), so light maps and every effect work on it unchanged; OpenRGB's
own copy of the board is never written (see OpenRGBLighting).

The build profile ("lighting" in build.json) can set, under "msi_7c35":
- "off": true: leave the board to OpenRGB, as before;
- "clear_low_bit": ["JCORSAIR"]: zones whose colour values get their lowest bit cleared (value & 0xFE). On this
  board's JCORSAIR full colours looked shifted (255 red showed orange), as if the data came one bit late; clearing
  the low bit gives clean colours at about half brightness. Not confirmed by eye yet, so off unless listed.
"""
from __future__ import annotations

import re
import time

VID, PID = 0x1462, 0x7C35
REPORT_ID, REPORT_LEN = 0x52, 185
SAVE_BYTE = 184                     # 0: the board keeps the colours until power-off, nothing is saved
# zone name: (first byte in the report, its own light count byte follows the ten colour bytes)
ZONES = {"JRGB1": (1, False), "PIPE1": (11, False), "JRAINBOW1": (31, True), "JRAINBOW2": (42, True),
         "JCORSAIR": (53, True)}
LIGHT_COUNT = 0x64                  # the count byte the board took for the ARGB and Corsair headers (100)
MAX_WRITES = 20                     # a second, at most
LOCATION = re.compile(r"vid_1462&pid_7c35", re.I)


def zone_bytes(color, count: bool, clear_low_bit: bool = False) -> bytes:
    """One zone's bytes: steady (01), the colour, 28, the colour again, 80 00, and on the headers with a length
    the light count."""
    r, g, b = (int(max(0, min(255, c))) & (0xFE if clear_low_bit else 0xFF) for c in color[:3])
    out = bytes([0x01, r, g, b, 0x28, r, g, b, 0x80, 0x00])
    return out + bytes([LIGHT_COUNT]) if count else out


def is_this_board(dev) -> bool:
    """An OpenRGB device that is this board's light controller (its location is the USB device path)."""
    meta = getattr(dev, "metadata", None)
    where = str(getattr(meta, "location", "") or getattr(dev, "location", "") or "")
    return bool(LOCATION.search(where))


class _Mode:
    def __init__(self, name: str):
        from openrgb.utils import ModeColors
        self.name, self.color_mode, self.colors = name, ModeColors.PER_LED, None
        self.speed = self.speed_min = self.speed_max = self.colors_min = self.colors_max = None


class _Zone:
    def __init__(self, board: "MsiBoard", index: int, name: str):
        from openrgb.utils import RGBColor, ZoneType
        self.board, self.id, self.name, self.type = board, index, name, ZoneType.SINGLE
        self.leds = [RGBColor(0, 0, 0)]

    def resize(self, leds: int) -> None:          # one colour a header: nothing to resize
        pass

    def set_colors(self, colors, fast: bool = False) -> None:
        if colors:
            self.board._set({self.name: colors[0]})

    def set_color(self, color, fast: bool = False) -> None:
        self.board._set({self.name: color})


class MsiBoard:
    """Stands in for OpenRGB's device for this board: the attributes and calls OpenRGBLighting uses."""

    def __init__(self, hid_dev, name: str, clear_low_bit=(), meta=None):
        from openrgb.utils import DeviceType
        self.dev, self.name, self.type = hid_dev, name, DeviceType.MOTHERBOARD
        self.metadata = type("Meta", (), {"location": "HID: 1462:7C35 (RigTheme's own driver)"})()
        self.modes = [_Mode("Direct"), _Mode("Static")]
        self.zones = [_Zone(self, i, z) for i, z in enumerate(ZONES)]
        self._by_name = {z.name: z for z in self.zones}
        self.clear = {str(z).upper() for z in clear_low_bit or ()}
        self.colors = {z: None for z in ZONES}
        self.writes, self._last = 0, 0.0
        report = bytes(hid_dev.get_feature_report(REPORT_ID, REPORT_LEN) or b"")
        if len(report) < REPORT_LEN or report[0] != REPORT_ID:
            raise OSError(f"the board answered {len(report)} bytes for report 0x52, not {REPORT_LEN}")
        self.report = bytearray(report[:REPORT_LEN])
        self.sent = bytes(self.report)

    # -- what OpenRGBLighting calls --
    def set_mode(self, mode) -> None:             # Direct and Static are the same here: one colour a header
        pass

    def set_colors(self, colors, fast: bool = False) -> None:
        """Every light of the device in order: one a zone."""
        self._set({z.name: c for z, c in zip(self.zones, colors or [])})

    def set_color(self, color, fast: bool = False) -> None:
        self._set({z.name: color for z in self.zones})

    # -- the report --
    def _set(self, colors: dict) -> None:
        for name, c in colors.items():
            if name not in ZONES:
                continue
            rgb = (c.red, c.green, c.blue) if hasattr(c, "red") else tuple(c)[:3]
            self.colors[name] = rgb
            start, count = ZONES[name]
            part = zone_bytes(rgb, count, name in self.clear)
            self.report[start:start + len(part)] = part
            self._by_name[name].leds[0] = c
        self.report[SAVE_BYTE] = 0
        self._write()

    def _write(self) -> None:
        packet = bytes(self.report)
        if packet == self.sent:
            return                                # nothing changed: nothing sent
        wait = self._last + 1.0 / MAX_WRITES - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        if self.dev.send_feature_report(packet) < 0:
            raise OSError("the board did not take report 0x52")
        self.sent, self._last, self.writes = packet, time.monotonic(), self.writes + 1

    def close(self) -> None:
        try:
            self.dev.close()
        except Exception:
            pass


def open_board(name: str, cfg: dict | None = None, hid_module=None):
    """This board's controller, opened over HID, or (None, why) when it cannot be."""
    cfg = cfg if isinstance(cfg, dict) else {}
    if cfg.get("off"):
        return None, "RigTheme's own MSI driver is off in the build; OpenRGB drives the board"
    try:
        hid = hid_module
        if hid is None:
            import hid
        paths = [d.get("path") for d in hid.enumerate(VID, PID) if d.get("path")]
    except Exception as e:
        return None, f"could not list the MSI light controller ({e})"
    why = "the MSI light controller 1462:7C35 is not on USB"
    for path in paths:
        dev = hid.device()
        try:
            dev.open_path(path)
            return MsiBoard(dev, name, cfg.get("clear_low_bit") or ()), ""
        except Exception as e:
            why = f"the MSI light controller did not answer ({e})"
            try:
                dev.close()
            except Exception:
                pass
    return None, why

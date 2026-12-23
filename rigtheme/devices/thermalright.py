"""Thermalright LCD screens on USB HID: the "USBDISPLAY" family, USB 0416:5302 (Trofeo Vision 360 and others).

One USB id covers several screens (1280x480, 320x240, 240x240), so the screen is never guessed: it says
what it is in its answer to the handshake, and RigTheme drives only the models whose picture format three
open-source projects agree on (Lexonight1/thermalright-trcc-linux, ported from the vendor's USBLCDNEW.dll;
rejeb/thermalright-lcd-control; DevPossible/lcd-possible). Any other answer: the screen is left alone.

Over the wire (TRCC hid_lcd.py; byte-identical in LCDPossible's TrofeoVisionProtocol.cs for JPEG):
  handshake  512 bytes: DA DB DC DD, 8 x 00, 01 00 00 00, then zeros. The reply (512 bytes) starts DA DB DC DD,
             byte 12 is 01; byte 5 is the model ("PM"), byte 4 the variant ("SUB"); when byte 16 is 10 the
             serial is bytes 20..35.
  picture    20-byte header DA DB DC DD 02 00 00 00, width u16 LE, height u16 LE, 02 00 00 00, JPEG length
             u32 LE; then the JPEG; zero-padded to a multiple of 512 and written as 512-byte HID output
             reports (report id 0). One big write leaves the screen on its boot logo (TRCC #150). No reply.
  limits     the firmware drops a JPEG over 450,000 bytes without a word. There is no brightness command:
             brightness is applied to the picture. The screen wants a picture at least every second or so;
             the stream runner sends one every frame anyway.
The stock Windows HID driver is enough (no Zadig, no WinUSB step), with hidapi as for the Cougar screens.
"""
from __future__ import annotations

import io
import os
import struct
import sys
import time

from PIL import Image, ImageEnhance

from .base import DeviceError, DeviceInfo, JpegPacer, LcdDevice

MAGIC = b"\xDA\xDB\xDC\xDD"
REPORT = 512
MAX_JPEG = 450_000
# Model byte (PM) -> (name, width, height). Only JPEG models whose format the three projects agree on.
MODELS = {128: ("Thermalright Trofeo Vision 360 LCD", 1280, 480),
          68: ("Thermalright 1280x480 LCD", 1280, 480)}
# turned: the JPEG holds the picture turned a quarter clockwise (480x1280) inside the same 1280x480 header. Two
# Trofeo Vision 360 units with the same firmware (4.07, model 128, variant 1) differ here: one drew the plain
# landscape picture (TRCC #346, rejeb #55), one only the turned one (TRCC #268, commit 771ed92). Unsettled, so a
# quirk, chosen per screen by `rigtheme probe`.
DEFAULT_QUIRKS = {"tries": 3, "reply_seconds": 5.0, "turned": False}


def init_packet() -> bytes:
    return (MAGIC + b"\x00" * 8 + b"\x01\x00\x00\x00" + b"\x00" * 4).ljust(REPORT, b"\x00")


def parse_reply(raw: bytes) -> dict | None:
    """{"pm", "sub", "serial"} from the screen's answer to the handshake, or None if it is not one."""
    raw = bytes(raw or b"")
    if raw[:1] == b"\x00" and raw[1:5] == MAGIC:          # a host that hands the report id back
        raw = raw[1:]
    if len(raw) < 20 or raw[:4] != MAGIC or raw[12] != 0x01:
        return None
    serial = raw[20:36].hex().upper() if len(raw) >= 36 and raw[16] == 0x10 else ""
    return {"pm": raw[5], "sub": raw[4], "serial": serial}


def frame_bytes(jpeg: bytes, width: int, height: int) -> bytes:
    """Header + JPEG, zero-padded to whole 512-byte reports."""
    if jpeg[:2] != b"\xFF\xD8":
        raise DeviceError("not a JPEG")
    head = MAGIC + b"\x02\x00\x00\x00" + struct.pack("<HH", width, height) + b"\x02\x00\x00\x00" + struct.pack("<I", len(jpeg))
    data = head + jpeg
    return data.ljust(-(-len(data) // REPORT) * REPORT, b"\x00")


def encode(img: Image.Image, limit: int = MAX_JPEG, pacer: JpegPacer | None = None) -> bytes:
    """Baseline JPEG under the firmware's limit, at the pacer's quality (4:4:4 quality 95 without one), stepping
    down while it is too large."""
    img = img.convert("RGB")
    pacer = pacer or JpegPacer()
    while True:
        q, sub = pacer.pick()
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, subsampling=sub, optimize=False, progressive=False)
        if buf.tell() <= limit:
            return buf.getvalue()
        if not pacer.lower():
            raise DeviceError("picture does not fit the screen's 450 KB limit")


_DIM: dict[float, list[int]] = {}


def dim_table(level: float) -> list[int]:
    """What ImageEnhance.Brightness(img).enhance(level) makes of each of the 256 channel values.

    2026-12-21 performance review: Brightness blends the picture with black for every picture (3 ms at 1280x480
    on the test PC); a lookup table (img.point) gives the same in a fraction of that. The table is read off
    Brightness itself, run once on the 256 values, so it matches PIL's own rounding exactly whatever it is."""
    table = _DIM.get(level)
    if table is None:
        ramp = Image.frombytes("L", (256, 1), bytes(range(256)))
        table = list(ImageEnhance.Brightness(ramp).enhance(level).tobytes())
        if len(_DIM) > 64:
            _DIM.clear()
        _DIM[level] = table
    return table


def _trace(msg: str) -> None:
    """Step by step on stderr when RIGTHEME_TRACE is set (a first test on a new screen)."""
    if os.environ.get("RIGTHEME_TRACE"):
        print(f"{time.strftime('%H:%M:%S')} thermalright: {msg}", file=sys.stderr, flush=True)


class HidReports:
    """hidapi on one HID interface; writes are output reports with report id 0."""

    def __init__(self, path: bytes):
        import hid
        _trace("opening the HID interface")
        self.dev = hid.device()
        self.dev.open_path(path)
        _trace("opened")

    def write(self, chunk: bytes) -> None:
        if self.dev.write(b"\x00" + chunk) < 0:
            raise DeviceError("USB write to the Thermalright screen failed")

    def read(self, timeout_ms: int) -> bytes:
        # hidapi's read with a timeout of 0 waits for ever (hid_read, not hid_read_timeout): 1 ms is the shortest
        # look. Until 2026-12-20 a look of 0 after each picture hung the Trofeo test after its first picture.
        return bytes(self.dev.read(REPORT + 1, max(1, int(timeout_ms))) or b"")

    def close(self) -> None:
        self.dev.close()


class ThermalrightDevice(LcdDevice):
    mode = "stream"
    max_fps = 30.0
    # Bytes a second the screen takes over USB, readouts included: 59 KB pictures went 17.9 times a second and
    # 69 KB ones 17.5 (Trofeo Vision 360, 2026-12-20 log). weight.py leaves out themes too heavy for it.
    link_bytes = 1_150_000

    def __init__(self, transport, vid: int = 0x0416, pid: int = 0x5302, quirks: dict | None = None,
                 address: str = "", pause=time.sleep):
        self.t = transport
        self.quirks = {**DEFAULT_QUIRKS, **(quirks or {})}
        self.info = DeviceInfo("thermalright", "Thermalright LCD", 0, 0, vid, pid, address)
        self.level = 1.0
        self._pause = pause
        self.heard: list[str] = []
        self.pacer = JpegPacer(self.max_fps)  # the agent sets pacer.fps to the theme's rate
        self.sent = 0        # what the screen sent back while taking pictures (first bytes, a few kinds)

    def _handshake(self) -> dict:
        tries = max(1, int(self.quirks["tries"]))
        for attempt in range(tries):
            early = self.t.read(50)                         # a reply the screen sent by itself, or nothing
            _trace(f"before the handshake the screen had sent: {bytes(early[:24]).hex() or 'nothing'}")
            self._pause(0.05)
            _trace("sending the handshake")
            self.t.write(init_packet())
            _trace("handshake sent, waiting for the answer")
            self._pause(0.2)
            raw = self.t.read(int(float(self.quirks["reply_seconds"]) * 1000))
            _trace(f"answer: {bytes(raw[:24]).hex() or 'none'}")
            reply = parse_reply(raw)
            if reply:
                return reply
            if attempt + 1 < tries:
                self._pause(0.5)
        raise DeviceError("the Thermalright screen did not answer the handshake (unplug it for 5 s, then plug it in)")

    def open(self) -> DeviceInfo:
        reply = self._handshake()
        model = MODELS.get(reply["pm"])
        if model is None:
            raise DeviceError(f"this Thermalright screen reports model {reply['pm']} (variant {reply['sub']}), which "
                              "RigTheme does not know yet; nothing was sent to it")
        if reply["sub"] == 2:
            raise DeviceError(f"this {model[0]} reports variant 2, which takes its picture turned a quarter; "
                              "not tested yet, so nothing was sent to it")
        self.info.name, self.info.width, self.info.height = model
        self.info.serial = reply["serial"]
        self.info.firmware = f"model {reply['pm']} variant {reply['sub']}"
        self.info.extra = {**reply, "heard": self.heard}
        return self.info

    def set_brightness(self, percent: int) -> None:
        self.level = max(0, min(100, int(percent))) / 100.0

    def send_frame(self, img: Image.Image) -> None:
        w, h = self.info.width, self.info.height
        if img.size != (w, h):
            img = img.resize((w, h), Image.Resampling.BILINEAR)
        img = img.convert("RGB")
        if self.level < 0.999:
            img = img.point(dim_table(self.level) * 3)
        if self.quirks.get("turned"):
            img = img.rotate(-90, expand=True)                  # a quarter clockwise: 480 x 1280
        began = time.monotonic()
        data = frame_bytes(encode(img, pacer=self.pacer), w, h)
        first = not getattr(self, "_traced", False)
        if first:
            _trace(f"first picture: {len(data)} bytes in {len(data) // REPORT} reports")
        for i in range(0, len(data), REPORT):
            self.t.write(data[i:i + REPORT])
            if first and i == 0:
                _trace("first report of the first picture taken")
        if first:
            self._traced = True
            _trace("first picture sent")
        self._pause(0.001)
        self.pacer.took(time.monotonic() - began)
        self.sent += 1
        if self.sent <= 50:                                     # the first pictures: anything the screen says back
            back = self.t.read(1)                               # 1 ms: only what is already there
            if back and len(self.heard) < 8 and back[:24].hex() not in self.heard:
                self.heard.append(back[:24].hex())

    def close(self) -> None:
        try:
            self.t.close()
        except Exception:
            pass

"""Jungle Leopard pump screens (Hongtai reference firmware), USB 33C3:7788.

The panel is a USB serial port. Commands are small framed packets; pictures
are JPEGs in a length + checksum envelope. Protocol from two independent
public write-ups (InfoPanel JL-PROTOCOL.md and KruxSYS docs/protocol.md,
both recovered from the vendor app). They differ on two details, which are
exposed here as quirks until a real panel settles them:

  terminator       InfoPanel writes FF D9 FF D9 after each picture; KruxSYS
                   (verified on firmware 3.1) does not mention it.
  keepalive_each   InfoPanel sends the 0x11 keep-alive before every picture;
                   KruxSYS sends it on a timer.

NOT YET RUN AGAINST REAL HARDWARE. Firmware-flash (0x0C) and set-serial
(0x23) are deliberately not implemented: one bad byte there bricks a panel.
"""
from __future__ import annotations

import json
import struct
import time

from PIL import Image

from ..render import encode_jpeg
from .base import DeviceError, DeviceInfo, LcdDevice

MAGIC = b"\x55\xAA"
CMD_SET_LIGHT, CMD_GET_INFO, CMD_LIVE, CMD_CLOSE = 0x03, 0x06, 0x11, 0x21
PIPELINE_RESET = b"\xFF\xD9\xFF\xD9\x00\x00\x00\x00"
TERMINATOR = b"\xFF\xD9\xFF\xD9"
BAUD = 2_000_000          # advisory on a USB serial port, but it is what the vendor app sets
MAX_JPEG = 80 * 1024
TARGET_JPEG = 64 * 1024   # leave headroom under the hard limit
DEFAULT_QUIRKS = {"terminator": False, "keepalive_each": False, "keepalive_seconds": 1.0}


def build_frame(cmd: int, payload: bytes = b"") -> bytes:
    """55 AA | total length u16 LE | cmd | payload | sum of all earlier bytes u16 LE."""
    body = MAGIC + struct.pack("<H", len(payload) + 7) + bytes([cmd]) + payload
    return body + struct.pack("<H", sum(body) & 0xFFFF)


def parse_frame(buf: bytes) -> tuple[int, bytes] | None:
    """Return (cmd, payload) from one device frame, or None if it is not a whole valid frame."""
    if len(buf) < 7 or buf[:2] != MAGIC:
        return None
    total = struct.unpack_from("<H", buf, 2)[0]
    if total < 7 or len(buf) < total:
        return None
    if sum(buf[:total - 2]) & 0xFFFF != struct.unpack_from("<H", buf, total - 2)[0]:
        return None
    return buf[4], bytes(buf[5:total - 2])


def image_envelope(jpeg: bytes) -> bytes:
    """length u32 LE | JPEG | sum(length bytes + JPEG) u16 LE. No magic, no command byte."""
    head = struct.pack("<I", len(jpeg))
    return head + jpeg + struct.pack("<H", (sum(head) + sum(jpeg)) & 0xFFFF)


class HongtaiDevice(LcdDevice):
    mode = "stream"
    max_fps = 30.0

    def __init__(self, port, vid: int = 0x33C3, pid: int = 0x7788, quirks: dict | None = None,
                 address: str = ""):
        """port: an open serial-like object with write(), read(n) and a timeout."""
        self.port = port
        self.quirks = {**DEFAULT_QUIRKS, **(quirks or {})}
        self.info = DeviceInfo("hongtai", "Jungle Leopard LCD", 480, 960, vid, pid, address)
        self._last_live = 0.0

    @classmethod
    def from_com_port(cls, com: str, **kw) -> "HongtaiDevice":
        import serial
        port = serial.Serial(com, BAUD, timeout=2.0, write_timeout=5.0)   # DTR and RTS asserted by default
        return cls(port, address=com, **kw)

    def _read_frame(self) -> tuple[int, bytes] | None:
        deadline = time.monotonic() + 2.5
        buf = bytearray()
        while time.monotonic() < deadline:
            chunk = self.port.read(1 if len(buf) < 4 else max(1, struct.unpack_from("<H", buf, 2)[0] - len(buf)))
            if not chunk:
                return None
            buf += chunk
            while buf and buf[0] != 0x55:      # resync to the magic
                del buf[0]
            if len(buf) >= 4:
                total = struct.unpack_from("<H", buf, 2)[0]
                if total < 7 or total > 65535:
                    return None
                if len(buf) >= total:
                    return parse_frame(bytes(buf[:total]))
        return None

    def open(self) -> DeviceInfo:
        time.sleep(0.2)
        self.port.write(PIPELINE_RESET)        # flush any half-sent picture
        time.sleep(0.2)
        if hasattr(self.port, "reset_input_buffer"):
            self.port.reset_input_buffer()
        self.port.write(build_frame(CMD_GET_INFO))
        reply = self._read_frame()
        if not reply:
            raise DeviceError("panel did not answer the device-info request")
        try:
            meta = json.loads(reply[1].decode("utf-8", "replace").strip("\x00 \r\n"))
        except ValueError as e:
            raise DeviceError("panel device-info reply was not JSON") from e
        if meta.get("status", 200) != 200:
            raise DeviceError(f"panel reported status {meta.get('status')}")
        if not (meta.get("width") and meta.get("height")):
            raise DeviceError("panel did not report a screen size")
        self.info.width, self.info.height = int(meta["width"]), int(meta["height"])
        self.info.serial = str(meta.get("uid", ""))
        self.info.firmware = str(meta.get("version", ""))
        self.info.name = f"Jungle Leopard LCD ({meta.get('model', 'unknown model')})"
        self.info.extra = meta
        self.keepalive()
        return self.info

    def keepalive(self) -> None:
        self.port.write(build_frame(CMD_LIVE))
        self._last_live = time.monotonic()

    def set_brightness(self, percent: int) -> None:
        self.port.write(build_frame(CMD_SET_LIGHT, bytes([max(0, min(100, int(percent)))])))

    def send_frame(self, img: Image.Image) -> None:
        if img.size != (self.info.width, self.info.height):
            img = img.resize((self.info.width, self.info.height), Image.Resampling.BILINEAR)
        jpeg = encode_jpeg(img.convert("RGB"), TARGET_JPEG)
        if len(jpeg) > MAX_JPEG:
            raise DeviceError("frame does not fit the panel's 80 KB limit even at lowest quality")
        if self.quirks["keepalive_each"] or time.monotonic() - self._last_live >= self.quirks["keepalive_seconds"]:
            self.keepalive()
        self.port.write(image_envelope(jpeg))
        if self.quirks["terminator"]:
            self.port.write(TERMINATOR)

    def close(self) -> None:
        try:
            self.port.write(build_frame(CMD_CLOSE))
        except Exception:
            pass
        try:
            self.port.close()
        except Exception:
            pass

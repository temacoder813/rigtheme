"""Cougar LCD panels (CFV235 case screen 1D6B:0126, Poseidon Vistek Pro 1D6B:0110).

The panel is a small Linux computer on a USB HID link (1024-byte reports).
It stores a background file (PNG or MP4) and plays it by itself; live data
arrives as a transparent PNG "OSD" layer drawn on top. Control messages
look like tiny HTTP requests inside a 5A ... 5A frame.

Protocol from public write-ups (AiroPi reverse notes, cougarLCD.cpp
docs/PROTOCOL.md, crtormo's CFV235 measurements, purrlcd, aio-cooler-screen).
Run against a real CFV235 (firmware V1.0.5) on 2026-12-11: connect, still
upload, overlay upload, brightness and keepalive all answer as written here.

What the real panel taught us:
- it answers EVERY control message (also power and brightness) with
  "1 200" and AckNumber = our SeqNumber + 1, so replies are matched by that
  number; an unmatched reply is an old one and is skipped;
- after the last data report it sends one "1 200" with AckNumber=0;
- while asleep (60 s without traffic) it reports brightness 0;
- video is file type 0 (type 3 in one early note was a guess);
- files over roughly 5 MB can lock the panel up, so they are refused here.
`video_upload` stays a quirk: turn it off and the panel gets a still.
"""
from __future__ import annotations

import io
import json
import struct
import time
from pathlib import Path

from PIL import Image

from .base import DeviceError, DeviceInfo, LcdDevice

REPORT = 1024
FILE_OSD, FILE_PNG, FILE_MP4 = 0x01, 0x02, 0x00
MAX_FILE = 5_000_000
EXT = {FILE_OSD: ".osd", FILE_PNG: ".png", FILE_MP4: ".mp4"}
CHUNK = REPORT - 24
KNOWN = {0x0126: ("Cougar CFV235 LCD", 1920, 462), 0x0110: ("Cougar Poseidon Vistek Pro LCD", 720, 720)}
DEFAULT_QUIRKS = {"video_upload": True, "overlay_seconds": 2.0, "keepalive_seconds": 20.0}


def escape(data: bytes) -> bytes:
    """5A marks a frame edge, so inside a frame 5A becomes 5B 01 and 5B becomes 5B 02."""
    return data.replace(b"\x5B", b"\x5B\x02").replace(b"\x5A", b"\x5B\x01")


def unescape(data: bytes) -> bytes:
    return data.replace(b"\x5B\x01", b"\x5A").replace(b"\x5B\x02", b"\x5B")


def build_control(seq: int, method: str, command: str, body: dict | None = None, now_ms: int | None = None) -> bytes:
    """One padded 1024-byte control report."""
    headers = [f"SeqNumber={seq}", f"Date={int(time.time() * 1000) if now_ms is None else now_ms}"]
    data = b""
    if body is not None:
        data = json.dumps(body, separators=(",", ":")).encode()
        headers += ["ContentType=json", f"ContentLength={len(data)}"]
    content = f"{method} {command}\r\n".encode() + "\r\n".join(headers).encode() + b"\r\n\r\n" + data
    length = struct.pack(">H", len(content) + 5)          # decoded size: 5A + len(2) + content + checksum + 5A
    checksum = bytes([(sum(length) + sum(content)) & 0xFF])
    frame = b"\x5A" + length + escape(content + checksum) + b"\x5A"
    if len(frame) > REPORT:
        raise DeviceError("control message does not fit one report")
    return frame.ljust(REPORT, b"\x00")


def parse_response(report: bytes) -> dict | None:
    """Decode a device reply into {status, headers, body}. None if it is not a control frame."""
    if not report:
        return None
    if report[0] == 0x00 and len(report) > 1 and report[1] == 0x5A:   # some hosts prepend the report id
        report = report[1:]
    if report[0] != 0x5A or len(report) < 6:
        return None
    end = report.find(b"\x5A", 3)
    if end < 0:
        return None
    inner = unescape(bytes(report[3:end]))
    if not inner:
        return None
    content = inner[:-1]
    head, _, body = content.partition(b"\r\n\r\n")
    lines = head.decode("ascii", "replace").split("\r\n")
    first = lines[0].split()
    out = {"status": int(first[1]) if len(first) > 1 and first[1].isdigit() else 0, "headers": {}, "body": None}
    for ln in lines[1:]:
        k, _, v = ln.partition("=")
        out["headers"][k.strip()] = v.strip()
    if body.strip(b"\x00 "):
        try:
            out["body"] = json.loads(body.decode("utf-8", "replace").strip("\x00 "))
        except ValueError:
            out["body"] = body.decode("utf-8", "replace")
    return out


def file_reports(data: bytes, file_type: int, file_no: int) -> list[bytes]:
    """Split a file into 1024-byte media reports: 24-byte header + up to 1000 bytes."""
    total = max(1, -(-len(data) // CHUNK))
    out = []
    for i in range(total):
        chunk = data[i * CHUNK:(i + 1) * CHUNK]
        header = struct.pack(">BHBHHB15x", 0x5C, 24 + len(chunk) - 3, file_no & 0xFF, total, i, file_type)
        out.append((header + chunk).ljust(REPORT, b"\x00"))
    return out


class HidTransport:
    def __init__(self, path: bytes):
        import hid
        self.dev = hid.device()
        self.dev.open_path(path)

    def write(self, report: bytes) -> None:
        if self.dev.write(b"\x00" + report) < 0:      # leading byte is the (unnumbered) report id
            raise DeviceError("USB write to the Cougar panel failed")

    def read(self, timeout_ms: int = 1500) -> bytes:
        return bytes(self.dev.read(REPORT + 1, timeout_ms) or b"")

    def close(self) -> None:
        self.dev.close()


class CougarDevice(LcdDevice):
    mode = "upload"
    max_fps = 0.5      # overlay refreshes, not video frames
    max_file = MAX_FILE

    def __init__(self, transport, vid: int = 0x1D6B, pid: int = 0x0126, quirks: dict | None = None,
                 address: str = ""):
        self.t = transport
        self.quirks = {**DEFAULT_QUIRKS, **(quirks or {})}
        name, w, h = KNOWN.get(pid, ("Cougar LCD", 1920, 462))
        w, h = self.quirks.get("width", w), self.quirks.get("height", h)
        self.info = DeviceInfo("cougar", name, int(w), int(h), vid, pid, address)
        self._seq = 0
        self._file_no = 0

    def _read_reply(self, ack: int, timeout: float) -> dict | None:
        """Wait for the reply carrying this AckNumber; older replies still in the pipe are dropped."""
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return None
            raw = self.t.read(max(1, int(left * 1000)))
            if not raw:
                time.sleep(0.005)
                continue
            resp = parse_response(raw)
            if resp is not None and resp["headers"].get("AckNumber") == str(ack):
                return resp

    def _request(self, method: str, command: str, body: dict | None = None, timeout: float = 3.0) -> dict | None:
        self._seq += 1
        self.t.write(build_control(self._seq, method, command, body))
        return self._read_reply(self._seq + 1, timeout)

    def open(self) -> DeviceInfo:
        resp = self._request("POST", "conn 1")
        if not resp or resp["status"] != 200:
            raise DeviceError("Cougar panel did not accept the connection request")
        meta = resp["body"] if isinstance(resp["body"], dict) else {}
        self.info.serial = str(meta.get("sn", ""))
        self.info.firmware = str((meta.get("version") or {}).get("firmware", ""))
        self.info.extra = meta
        self.keepalive()
        return self.info

    def keepalive(self) -> None:
        # The panel sleeps after about 60 s without traffic; a resume is the lightest known message.
        if self._request("POST", "power 1", {"event": "resume"}, timeout=2.0) is None:
            raise DeviceError("Cougar panel stopped answering")

    def set_brightness(self, percent: int) -> None:
        self._request("POST", "brightness 1", {"value": max(0, min(100, int(percent)))}, timeout=2.0)

    @staticmethod
    def _ok(resp: dict | None) -> bool:
        return bool(resp) and resp["status"] == 200 and (
            not isinstance(resp["body"], dict) or resp["body"].get("state") in (None, "success"))

    def _send_file(self, data: bytes, file_type: int) -> None:
        if len(data) > MAX_FILE:
            raise DeviceError(f"file of {len(data) // 1000} kB is too large for a Cougar panel (limit {MAX_FILE // 1000} kB)")
        self._file_no = (self._file_no + 1) % 256
        name = time.strftime("%Y-%m-%d_%H-%M-%S") + f"-{int(time.time() * 1000) % 1000:03d}" + EXT[file_type]
        slow = 5.0 + len(data) / 1e6
        resp = None
        for attempt in range(3):                 # a panel still digesting a cut-off upload stays silent for a few seconds
            resp = self._request("POST", "transport 1", {"type": "media", "fileSize": len(data), "fileName": name}, timeout=4.0)
            if self._ok(resp):
                break
            time.sleep(1.5)
        else:
            why = "did not answer" if resp is None else f"refused (status {resp['status']}, {resp['body']})"
            raise DeviceError(f"Cougar panel {why} the upload of {name}")
        for rep in file_reports(data, file_type, self._file_no):
            self.t.write(rep)
        if not self._ok(self._read_reply(0, slow)):
            raise DeviceError(f"Cougar panel did not acknowledge the data of {name}")
        if not self._ok(self._request("POST", "transported 1", {"md5": "todo", "fileName": name}, timeout=slow)):
            raise DeviceError(f"Cougar panel did not confirm {name}")

    def set_background(self, path, kind: str) -> None:
        data = Path(path).read_bytes()
        self._send_file(data, FILE_MP4 if kind == "video" else FILE_PNG)

    def set_overlay(self, img: Image.Image) -> None:
        if img.size != (self.info.width, self.info.height):
            img = img.resize((self.info.width, self.info.height), Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        img.convert("RGBA").save(buf, "PNG", compress_level=3)
        self._send_file(buf.getvalue(), FILE_OSD)

    def close(self) -> None:
        try:
            self.t.close()
        except Exception:
            pass

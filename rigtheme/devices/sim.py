"""Stand-ins for hardware: a preview "screen" and protocol-level fake panels.

The fake panels speak the real wire protocol from the device side, so the
drivers are exercised byte for byte without a cooler on the bench. They
prove the code matches the published protocol notes; they cannot prove the
notes match the firmware. Only a real panel does that.
"""
from __future__ import annotations

import io
import json
import struct
import time
from pathlib import Path

from PIL import Image

from . import cougar, hongtai
from .base import DeviceInfo, LcdDevice


class SimDevice(LcdDevice):
    """A pretend stream panel that writes what it would show to preview.png."""
    mode = "stream"

    def __init__(self, width: int, height: int, out_dir: Path | None = None, max_fps: float = 30.0):
        self.info = DeviceInfo("sim", f"Simulated {width}x{height} screen", width, height, address="sim")
        self.out_dir = Path(out_dir) if out_dir else None
        self.max_fps = max_fps
        self.frames = 0
        self.last: Image.Image | None = None
        self._saved_at = 0.0

    def open(self) -> DeviceInfo:
        if self.out_dir:
            self.out_dir.mkdir(parents=True, exist_ok=True)
        return self.info

    def send_frame(self, img: Image.Image) -> None:
        self.frames += 1
        self.last = img
        if self.out_dir and time.monotonic() - self._saved_at > 0.5:
            tmp = self.out_dir / "preview.tmp.png"
            img.save(tmp)
            tmp.replace(self.out_dir / "preview.png")
            self._saved_at = time.monotonic()


class FakeHongtaiPort:
    """Device side of the Jungle Leopard serial protocol."""

    def __init__(self, width: int = 480, height: int = 960, firmware: str = "Ver3.1"):
        self.meta = {"status": 200, "uid": "SIM0001", "model": "SIM-ST7701S-4.0inch", "version": firmware,
                     "width": width, "height": height, "angle": 0, "region": "sim"}
        self._in = bytearray()
        self._out = bytearray()
        self.commands: list[tuple[int, bytes]] = []
        self.images: list[bytes] = []
        self.bad = 0
        self.closed = False

    def write(self, data: bytes) -> int:
        self._in += data
        self._parse()
        return len(data)

    def _parse(self) -> None:
        b = self._in
        while b:
            if b[:2] == b"\x55\xAA":
                if len(b) < 4:
                    return
                total = struct.unpack_from("<H", b, 2)[0]
                if len(b) < total:
                    return
                parsed = hongtai.parse_frame(bytes(b[:total]))
                del b[:total]
                if parsed is None:
                    self.bad += 1
                    continue
                self.commands.append(parsed)
                if parsed[0] == hongtai.CMD_GET_INFO:
                    self._out += hongtai.build_frame(hongtai.CMD_GET_INFO, json.dumps(self.meta).encode())
            elif b[:4] == b"\xFF\xD9\xFF\xD9":           # reset or terminator
                del b[:8 if b[4:8] == b"\x00\x00\x00\x00" else 4]
            else:                                         # picture envelope
                if len(b) < 4:
                    return
                size = struct.unpack_from("<I", b, 0)[0]
                if size > hongtai.MAX_JPEG:
                    self.bad += 1
                    del b[:1]
                    continue
                if len(b) < size + 6:
                    return
                jpeg = bytes(b[4:4 + size])
                good = (sum(b[:4 + size]) & 0xFFFF) == struct.unpack_from("<H", b, 4 + size)[0]
                del b[:size + 6]
                if good and jpeg[:2] == b"\xFF\xD8":
                    self.images.append(jpeg)
                else:
                    self.bad += 1

    def read(self, n: int = 1) -> bytes:
        out = bytes(self._out[:n])
        del self._out[:n]
        return out

    def reset_input_buffer(self) -> None:
        self._out.clear()

    def close(self) -> None:
        self.closed = True

    def last_image(self) -> Image.Image | None:
        return Image.open(io.BytesIO(self.images[-1])) if self.images else None


class FakeCougarTransport:
    """Device side of the Cougar HID protocol."""

    def __init__(self):
        self._replies: list[bytes] = []
        self.requests: list[dict] = []
        self.files: dict[str, bytes] = {}
        self._pending: dict | None = None
        self._chunks: dict[int, bytes] = {}
        self.closed = False

    def _reply(self, seq: int, body: dict | None) -> None:
        data = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
        head = f"1 200\r\nAckNumber={seq + 1}"
        if body is not None:
            head += f"\r\nContentType=json\r\nContentLength={len(data)}"
        content = head.encode() + b"\r\n\r\n" + data
        length = struct.pack(">H", len(content) + 5)
        chk = bytes([(sum(length) + sum(content)) & 0xFF])
        self._replies.append((b"\x5A" + length + cougar.escape(content + chk) + b"\x5A").ljust(cougar.REPORT, b"\x00"))

    def write(self, report: bytes) -> None:
        assert len(report) == cougar.REPORT, "Cougar reports are exactly 1024 bytes"
        if report[0] == 0x5C:
            _, length, _file_no, total, index, ftype = struct.unpack_from(">BHBHHB", report, 0)
            self._chunks[index] = report[24:length + 3]
            if len(self._chunks) == total and self._pending:
                self._pending["data"] = b"".join(self._chunks[i] for i in range(total))
                self._pending["type"] = ftype
                self._chunks = {}
                self._reply(-1, None)                 # the real panel: "1 200" with AckNumber=0, no body
            return
        end = report.find(b"\x5A", 3)
        inner = cougar.unescape(report[3:end])
        content, chk = inner[:-1], inner[-1]
        assert (sum(report[1:3]) + sum(content)) & 0xFF == chk, "bad control checksum"
        assert struct.unpack(">H", report[1:3])[0] == len(content) + 5, "bad control length"
        head, _, body = content.partition(b"\r\n\r\n")
        lines = head.decode().split("\r\n")
        method, command = lines[0].split(" ", 1)
        headers = dict(ln.split("=", 1) for ln in lines[1:])
        js = json.loads(body) if body else None
        seq = int(headers["SeqNumber"])
        self.requests.append({"method": method, "command": command, "body": js})
        if command == "conn 1":
            self._reply(seq, {"OS": "Linux", "version": {"app": "V1.0.5", "firmware": "V1.0.5", "sdk": "V1.2.7", "hardware": "V2.0"},
                              "space": 79456, "brightness": 100, "degree": 270, "sn": "SIMZ[0001", "osdState": 1, "mode": 0,
                              "logo": 2, "timeout": 60, "bootFinish": 1, "background": sorted(self.files)[-1:]})
        elif command in ("power 1", "brightness 1"):
            self._reply(seq, None)
        elif command == "transport 1":
            self._pending = {"name": js["fileName"], "size": js["fileSize"]}
            self._reply(seq, {"state": "success", "blockMaxSize": 1024})
        elif command == "transported 1":
            p = self._pending or {}
            ok = p.get("name") == js["fileName"] and len(p.get("data", b"")) == p.get("size")
            if ok:
                self.files[p["name"]] = p["data"]
            self._pending = None
            self._reply(seq, {"state": "success" if ok else "fail"})

    def read(self, timeout_ms: int = 0) -> bytes:
        return self._replies.pop(0) if self._replies else b""

    def close(self) -> None:
        self.closed = True

"""What every LCD driver looks like to the rest of the app.

There are two kinds of panel, and the difference shapes everything upstream:

* stream panels (Jungle Leopard) are dumb displays. The PC sends every
  frame, so the PC composites background + overlay and keeps sending.
* upload panels (Cougar) are small computers. They store a background
  file and play it themselves; the PC only refreshes a transparent overlay.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PIL import Image


@dataclass
class DeviceInfo:
    driver: str
    name: str
    width: int
    height: int
    vid: int = 0
    pid: int = 0
    address: str = ""          # COM port or HID path
    serial: str = ""
    firmware: str = ""
    verified: bool = False     # True only once this driver has been proven on real hardware
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"driver": self.driver, "name": self.name, "width": self.width, "height": self.height,
                "vid": f"{self.vid:04X}", "pid": f"{self.pid:04X}", "address": self.address,
                "serial": self.serial, "firmware": self.firmware, "verified": self.verified}


class DeviceError(RuntimeError):
    pass


class LcdDevice:
    mode = "stream"            # or "upload"
    max_fps = 30.0
    info: DeviceInfo

    def open(self) -> DeviceInfo:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def set_brightness(self, percent: int) -> None:
        pass

    def keepalive(self) -> None:
        pass

    # stream panels
    def send_frame(self, img: Image.Image) -> None:
        raise NotImplementedError

    # upload panels
    def set_background(self, path, kind: str) -> None:
        raise NotImplementedError

    def set_overlay(self, img: Image.Image) -> None:
        raise NotImplementedError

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


class JpegPacer:
    """Picks the JPEG quality for a screen fed pictures over a slow link, so the theme keeps its frame rate.

    A screen that takes JPEG over USB (Thermalright) is limited by bytes, not by pictures: at full quality one
    1280x480 video frame was 175 KB, and the Trofeo Vision 360 took 5 pictures a second (2026-12-20). The pacer
    times each picture and steps down a ladder of qualities while pictures take longer than the frame rate
    allows, and back up when there is room, so stills and slow pictures stay sharp. Any stream driver can use it:
    `q, sub = pacer.pick()` before encoding, `pacer.took(seconds)` after sending.
    """

    LADDER = ((95, 0), (90, 0), (85, 2), (80, 2), (75, 2), (70, 2), (65, 2), (60, 2), (55, 2), (50, 2))
    # The floor is 50: at 40 a smooth theme showed blocks (Trofeo, 16 pictures a second, 2026-12-20).

    def __init__(self, fps: float = 24.0):
        self.fps = fps
        self.step = 0
        self._room = 0               # pictures in a row with room to spare

    def pick(self) -> tuple[int, int]:
        """(quality, chroma subsampling: 0 is 4:4:4, 2 is 4:2:0)."""
        return self.LADDER[self.step]

    def lower(self) -> bool:
        """One step down (a picture too large for the screen); False at the bottom."""
        if self.step + 1 >= len(self.LADDER):
            return False
        self.step += 1
        return True

    def took(self, seconds: float) -> None:
        budget = 1.0 / max(1.0, float(self.fps))
        if seconds > budget * 1.05:
            self._room = 0
            self.lower()
        elif seconds < budget * 0.6 and self.step > 0:
            self._room += 1
            if self._room >= 5:      # a few in a row before going sharper again: no flicker between two steps
                self._room = 0
                self.step -= 1
        else:
            self._room = 0

"""Finding LCD screens on USB and opening the right driver for each.

Every screen RigTheme knows is one row of SCREENS below: maker, model, USB ids, how it is reached
(serial port, HID) and which driver speaks its protocol. A screen from a new maker that reuses a protocol
RigTheme already speaks needs one row here, or, on one PC, a row in devices.json in the RigTheme folder:
  [{"vid": "33C3", "pid": "7795", "driver": "hongtai", "quirks": {"terminator": true}}]
A new protocol is one small driver module (see base.LcdDevice) plus its entry in DRIVERS.

A USB device whose maker is one that ships PC screens (MAKERS) but that matches no row is not opened: it is
reported, with its ids, so the cause of "my screen is not found" can be read straight from `rigtheme detect`.
Nothing is ever sent to a device that has no row and a driver: a guessed command can brick a screen.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass

from .. import paths
from .base import DeviceError, DeviceInfo, LcdDevice


@dataclass(frozen=True)
class Screen:
    maker: str
    name: str
    vid: int
    pid: int
    pid_last: int | None = None     # a range of product ids, all the same protocol
    driver: str | None = None       # None: known to be a screen, no driver yet (it is reported, never opened)
    note: str = ""

    def matches(self, vid: int, pid: int) -> bool:
        return vid == self.vid and self.pid <= pid <= (self.pid_last if self.pid_last is not None else self.pid)


SCREENS = [
    Screen("Jungle Leopard", "Jungle Leopard pump LCD (Hongtai reference)", 0x33C3, 0x7788, driver="hongtai"),
    Screen("Jungle Leopard", "Jungle Leopard / Hongtai OEM LCD", 0x33C3, 0x7791, 0x7810, driver="hongtai"),
    Screen("Cougar", "Cougar CFV235 case LCD", 0x1D6B, 0x0126, driver="cougar"),
    Screen("Cougar", "Cougar Poseidon Vistek Pro LCD", 0x1D6B, 0x0110, driver="cougar"),
    Screen("Jungle Leopard", "Jungle Leopard Astroshel 320x320 LCD", 0x1F3A, 0x0007,
           note="H.264 protocol, not built yet"),
    # One id for several Thermalright screens: the driver asks the screen which it is and drives only the
    # models it knows (the Trofeo Vision 360, 1280x480), leaving the others alone.
    Screen("Thermalright", "Thermalright LCD (USBDISPLAY: Trofeo Vision 360 and others)", 0x0416, 0x5302,
           driver="thermalright"),
    Screen("Thermalright", "Thermalright Trofeo Vision 9.16 LCD", 0x0416, 0x5408, note="USB bulk protocol, not built yet"),
    Screen("Thermalright", "Thermalright LCD (USB bulk)", 0x87AD, 0x70DB, note="USB bulk protocol, not built yet"),
]

# How each driver reaches its screen, and where its code lives (imported only when a screen needs it).
DRIVERS = {
    "hongtai": {"bus": "serial", "module": "hongtai"},
    "cougar": {"bus": "hid", "module": "cougar"},
    "thermalright": {"bus": "hid", "module": "thermalright"},
}

# USB vendor ids of the makers whose chips sit in budget PC screens. A device with one of these ids that has
# no row in SCREENS is shown as "may be a screen" (other devices of these makers exist, so it is only a hint).
MAKERS = {
    0x33C3: "Hongtai (Jungle Leopard screens)",
    0x1F3A: "Allwinner (Jungle Leopard Astroshel screens)",
    0x0416: "Winbond / Nuvoton (Thermalright screens)",
    0x0418: "Thermalright screens",
    0x87AD: "Thermalright screens",
    0x87CD: "Thermalright screens",
    0x0402: "ALi (Thermalright screens)",
}

# Aliases from older settings files.
SERIAL_DRIVERS = {k for k, v in DRIVERS.items() if v["bus"] == "serial"}
HID_DRIVERS = {k for k, v in DRIVERS.items() if v["bus"] == "hid"}
KNOWN = [(s.vid, s.pid, s.pid_last if s.pid_last is not None else s.pid, s.driver, s.name) for s in SCREENS]


def _custom() -> list[dict]:
    out = []
    for row in paths.read_json(paths.home() / "devices.json", []):
        try:
            out.append({"vid": int(str(row["vid"]), 16), "pid": int(str(row["pid"]), 16),
                        "driver": row["driver"], "quirks": row.get("quirks") or {},
                        "name": row.get("name", "Custom LCD")})
        except (KeyError, ValueError, TypeError):
            continue
    return out


def remember(vid: int, pid: int, driver: str, name: str, quirks: dict) -> None:
    """Keep this PC's settings for one screen (its row in devices.json, replacing any it had)."""
    path = paths.home() / "devices.json"
    key = (f"{vid:04X}", f"{pid:04X}")
    rows = [r for r in paths.read_json(path, []) if (str(r.get("vid")).upper(), str(r.get("pid")).upper()) != key]
    rows.append({"vid": key[0], "pid": key[1], "driver": driver, "name": name, "quirks": quirks})
    paths.write_json(path, rows)


def classify(vid: int, pid: int) -> dict | None:
    """What RigTheme knows about this USB device: {"driver", "name", "quirks"}, or None if it is no screen."""
    for row in _custom():
        if (row["vid"], row["pid"]) == (vid, pid):
            return {"driver": row["driver"], "name": row["name"], "quirks": row["quirks"]}
    for s in SCREENS:
        if s.matches(vid, pid):
            return {"driver": s.driver, "name": s.name, "quirks": {}}
    return None


def _bus(driver: str | None) -> str | None:
    return (DRIVERS.get(driver) or {}).get("bus")


def detect() -> list[dict]:
    """Every recognised screen plugged in right now (also those with no driver yet: "driver" is None)."""
    found = []
    try:
        from serial.tools import list_ports
        for p in list_ports.comports():
            if p.vid is None:
                continue
            c = classify(p.vid, p.pid)
            if c and _bus(c["driver"]) in ("serial", None):
                found.append({**c, "vid": p.vid, "pid": p.pid, "address": p.device, "bus": "serial"})
    except ImportError:
        pass
    try:
        import hid
        seen = {(c["vid"], c["pid"]) for c in found if c["driver"] is None}
        rows = sorted(hid.enumerate(), key=lambda d: d.get("usage_page") != 0xFF00)   # vendor page first
        for d in rows:
            c = classify(d["vendor_id"], d["product_id"])
            key = (d["vendor_id"], d["product_id"], d.get("serial_number"))
            if not c or key in seen or (d["vendor_id"], d["product_id"]) in seen:
                continue
            if _bus(c["driver"]) == "hid" or c["driver"] is None:
                seen.add(key)
                found.append({**c, "vid": d["vendor_id"], "pid": d["product_id"], "address": d["path"], "bus": "hid"})
    except ImportError:
        pass
    return found


_ID = re.compile(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", re.I)


def usb_devices(run=subprocess.run) -> list[dict]:
    """Every USB device Windows sees now, whatever its driver: [{"vid", "pid", "name", "service", "kind",
    "status"}], one row per device (its interfaces folded in). Only reads Windows' own device list."""
    cmd = ("Get-CimInstance Win32_PnPEntity -Filter \"DeviceID LIKE 'USB%' OR DeviceID LIKE 'HID%'\" | "
           "Select-Object DeviceID,Name,Service,PNPClass,Status | ConvertTo-Json -Compress")
    try:
        out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True, text=True,
                  timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        rows = json.loads(out or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    rows = [rows] if isinstance(rows, dict) else rows
    devs: dict[tuple[int, int], dict] = {}
    for r in rows:
        m = _ID.search(str(r.get("DeviceID") or ""))
        if not m:
            continue
        key = (int(m.group(1), 16), int(m.group(2), 16))
        d = devs.setdefault(key, {"vid": key[0], "pid": key[1], "names": [], "services": [], "kinds": [], "status": ""})
        for field, col in (("names", "Name"), ("services", "Service"), ("kinds", "PNPClass")):
            v = str(r.get(col) or "").strip()
            if v and v not in d[field]:
                d[field].append(v)
        if str(r.get("Status") or "") not in ("", "OK"):
            d["status"] = str(r.get("Status"))
    return [{"vid": d["vid"], "pid": d["pid"], "name": "; ".join(d["names"]), "service": ", ".join(d["services"]),
             "kind": ", ".join(d["kinds"]), "status": d["status"] or "OK"} for d in devs.values()]


def maybe_screens(usb: list[dict] | None = None) -> list[dict]:
    """USB devices from a maker of PC screens that RigTheme has no row for: the likely cause of a screen
    that is on but not found. Each is reported with its ids and Windows' name for it; none is opened."""
    usb = usb_devices() if usb is None else usb
    out = []
    for d in usb:
        if d["vid"] in MAKERS and classify(d["vid"], d["pid"]) is None:
            out.append({**d, "maker": MAKERS[d["vid"]]})
    return out


def open_device(candidate: dict) -> LcdDevice:
    driver = candidate.get("driver")
    kw = {"vid": candidate["vid"], "pid": candidate["pid"], "quirks": candidate.get("quirks") or {}}
    addr = candidate.get("address")
    text = addr.decode("ascii", "replace") if isinstance(addr, bytes) else addr
    if driver == "hongtai":
        from .hongtai import HongtaiDevice
        dev = HongtaiDevice.from_com_port(addr, **kw)
    elif driver == "cougar":
        from .cougar import CougarDevice, HidTransport
        dev = CougarDevice(HidTransport(addr), address=text, **kw)
    elif driver == "thermalright":
        from .thermalright import HidReports, ThermalrightDevice
        dev = ThermalrightDevice(HidReports(addr), address=text, **kw)
    else:
        raise DeviceError(f"{candidate.get('name', 'This screen')} is recognised but has no driver yet")
    try:
        dev.open()
    except Exception:
        dev.close()
        raise
    return dev


__all__ = ["detect", "open_device", "classify", "usb_devices", "maybe_screens", "DeviceError", "DeviceInfo",
           "LcdDevice", "KNOWN", "SCREENS", "DRIVERS", "MAKERS"]

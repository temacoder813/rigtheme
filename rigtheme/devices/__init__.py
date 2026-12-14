"""Finding LCD panels on USB and opening the right driver for each.

Support for a new off-brand panel that reuses a known protocol needs no
code: add its USB ids to devices.json in the RigTheme folder, e.g.
  [{"vid": "33C3", "pid": "7795", "driver": "hongtai", "quirks": {"terminator": true}}]
"""
from __future__ import annotations

from .. import paths
from .base import DeviceError, DeviceInfo, LcdDevice

# (vid, first pid, last pid, driver or None, description)
KNOWN = [
    (0x33C3, 0x7788, 0x7788, "hongtai", "Jungle Leopard pump LCD (Hongtai reference)"),
    (0x33C3, 0x7791, 0x7810, "hongtai", "Jungle Leopard / Hongtai OEM LCD"),
    (0x1D6B, 0x0126, 0x0126, "cougar", "Cougar CFV235 case LCD"),
    (0x1D6B, 0x0110, 0x0110, "cougar", "Cougar Poseidon Vistek Pro LCD"),
    (0x1F3A, 0x0007, 0x0007, None, "Jungle Leopard Astroshel 320x320 LCD (H.264 protocol, not built yet)"),
]
SERIAL_DRIVERS = {"hongtai"}
HID_DRIVERS = {"cougar"}


def _custom() -> list[dict]:
    out = []
    for row in paths.read_json(paths.home() / "devices.json", []):
        try:
            out.append({"vid": int(str(row["vid"]), 16), "pid": int(str(row["pid"]), 16),
                        "driver": row["driver"], "quirks": row.get("quirks") or {},
                        "name": row.get("name", "Custom LCD")})
        except (KeyError, ValueError):
            continue
    return out


def classify(vid: int, pid: int) -> dict | None:
    for row in _custom():
        if (row["vid"], row["pid"]) == (vid, pid):
            return {"driver": row["driver"], "name": row["name"], "quirks": row["quirks"]}
    for v, lo, hi, driver, name in KNOWN:
        if v == vid and lo <= pid <= hi:
            return {"driver": driver, "name": name, "quirks": {}}
    return None


def detect() -> list[dict]:
    """List every recognised panel plugged in right now."""
    found = []
    try:
        from serial.tools import list_ports
        for p in list_ports.comports():
            if p.vid is None:
                continue
            c = classify(p.vid, p.pid)
            if c:
                found.append({**c, "vid": p.vid, "pid": p.pid, "address": p.device, "bus": "serial"})
    except ImportError:
        pass
    try:
        import hid
        seen = set()
        rows = sorted(hid.enumerate(), key=lambda d: d.get("usage_page") != 0xFF00)   # vendor page first
        for d in rows:
            c = classify(d["vendor_id"], d["product_id"])
            key = (d["vendor_id"], d["product_id"], d.get("serial_number"))
            if c and (c["driver"] in HID_DRIVERS or c["driver"] is None) and key not in seen:
                seen.add(key)
                found.append({**c, "vid": d["vendor_id"], "pid": d["product_id"], "address": d["path"], "bus": "hid"})
    except ImportError:
        pass
    return found


def open_device(candidate: dict) -> LcdDevice:
    driver = candidate.get("driver")
    kw = {"vid": candidate["vid"], "pid": candidate["pid"], "quirks": candidate.get("quirks") or {}}
    if driver == "hongtai":
        from .hongtai import HongtaiDevice
        dev = HongtaiDevice.from_com_port(candidate["address"], **kw)
    elif driver == "cougar":
        from .cougar import CougarDevice, HidTransport
        addr = candidate["address"]
        dev = CougarDevice(HidTransport(addr), address=addr.decode("ascii", "replace") if isinstance(addr, bytes) else addr, **kw)
    else:
        raise DeviceError(f"{candidate.get('name', 'This panel')} is recognised but has no driver yet")
    try:
        dev.open()
    except Exception:
        dev.close()
        raise
    return dev


__all__ = ["detect", "open_device", "classify", "DeviceError", "DeviceInfo", "LcdDevice", "KNOWN"]

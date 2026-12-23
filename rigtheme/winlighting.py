"""Windows 11 Dynamic Lighting and the light devices RigTheme drives.

Windows 11 takes every light device that speaks the HID lighting protocol (LampArray, usage page 0x59) and, while
"Dynamic Lighting" is on, paints it in the Windows accent colour. A motherboard's light controller can speak it:
on a Gigabyte B550M GAMING X WIFI6 (ITE 048D:5711, 2026-12-20) the board's headers went light blue (the default
accent, 0 120 212) as soon as Windows loaded and ignored every command OpenRGB sent, so the fans and the AIO never
followed RigTheme. Turning Dynamic Lighting off for that one device fixed it.

RigTheme releases from Windows each device it drives itself, and nothing else: a device is matched by its USB ids,
from the location OpenRGB reports (`HID: \\\\?\\hid#vid_048d&pid_5711&mi_00#...`) to the key Windows keeps for it under
HKCU\\Software\\Microsoft\\Lighting\\Devices. A keyboard or mouse RigTheme does not drive stays with Windows. The
setting is per user, so the agent (which runs as the signed-in owner) does it at every connection to OpenRGB.
"""

from __future__ import annotations

import re
import sys

DEVICES = r"Software\Microsoft\Lighting\Devices"
PROVIDERS = r"Software\Microsoft\Lighting\Providers"
_IDS = re.compile(r"vid_([0-9a-f]{4})&pid_([0-9a-f]{4})", re.I)


def usb_ids(text: str) -> tuple[str, str] | None:
    """("048D", "5711") from a device path or location, or None."""
    m = _IDS.search(str(text or ""))
    return (m.group(1).upper(), m.group(2).upper()) if m else None


class _Registry:
    """The owner's Dynamic Lighting device keys (HKEY_CURRENT_USER)."""

    def __init__(self):
        import winreg
        self.w = winreg

    def keys(self) -> list[str]:
        w = self.w
        try:
            with w.OpenKey(w.HKEY_CURRENT_USER, DEVICES) as k:
                out, i = [], 0
                while True:
                    try:
                        out.append(w.EnumKey(k, i))
                    except OSError:
                        return out
                    i += 1
        except OSError:
            return []

    def enabled(self, key: str) -> bool:
        w = self.w
        try:
            with w.OpenKey(w.HKEY_CURRENT_USER, DEVICES + "\\" + key) as k:
                return bool(w.QueryValueEx(k, "AmbientLightingEnabled")[0])
        except OSError:
            return True                      # no value of its own: Windows' general setting applies

    def disable(self, key: str) -> None:
        w = self.w
        with w.OpenKey(w.HKEY_CURRENT_USER, DEVICES + "\\" + key, 0, w.KEY_SET_VALUE) as k:
            w.SetValueEx(k, "AmbientLightingEnabled", 0, w.REG_DWORD, 0)

    def providers(self) -> list[str]:
        """The programs Windows lets paint the lights (its own is "WindowsLighting")."""
        w = self.w
        try:
            with w.OpenKey(w.HKEY_CURRENT_USER, PROVIDERS) as k:
                out, i = [], 0
                while True:
                    try:
                        out.append(str(w.EnumValue(k, i)[1]))
                    except OSError:
                        return out
                    i += 1
        except OSError:
            return []


def check(locations: list[str], registry=None, release: bool = True) -> dict:
    """How Windows Dynamic Lighting stands for the devices RigTheme drives (`locations`), turning it off for each one
    Windows still holds unless `release` is False (a bench test that wants Windows left as it is).

    Returns {"devices": [{"key", "ids", "state"}], "missing": ["048D:5711", ...], "providers": [...]}: state is
    "released", "already off", "held" (release False) or "write refused: <error>"; "missing" are driven USB devices
    Windows has no lighting entry for; "providers" are programs other than Windows' own that may paint the lights."""
    out = {"devices": [], "missing": [], "providers": []}
    wanted = {ids for ids in map(usb_ids, locations) if ids}
    if not wanted:
        return out
    if registry is None:
        if sys.platform != "win32":
            return out
        registry = _Registry()
    seen = set()
    for key in registry.keys():
        ids = usb_ids(key)
        if ids not in wanted:
            continue
        seen.add(ids)
        row = {"key": key, "ids": ":".join(ids)}
        if not registry.enabled(key):
            row["state"] = "already off"
        elif not release:
            row["state"] = "held"
        else:
            try:
                registry.disable(key)
                row["state"] = "released"
            except OSError as e:
                row["state"] = f"write refused: {e}"
        out["devices"].append(row)
    out["missing"] = sorted(":".join(i) for i in wanted - seen)
    providers = getattr(registry, "providers", None)
    out["providers"] = [p for p in (providers() if providers else []) if p and p != "WindowsLighting"]
    return out


def release(locations: list[str], registry=None) -> list[str]:
    """Turn Dynamic Lighting off for each Windows lighting device whose USB ids are among `locations` (the
    devices RigTheme drives). Returns the keys it changed; nothing off Windows."""
    return [d["key"] for d in check(locations, registry)["devices"] if d["state"] == "released"]

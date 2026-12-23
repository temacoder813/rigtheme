"""What this PC has that RigTheme can run: its screen, and every light device.

Screens are found on USB by their ids (devices/__init__.py). Lights are whatever the lighting server
(OpenRGB) reports: the motherboard and each of its light headers, memory, the graphics card, coolers, light
controllers and hubs on USB. RigTheme asks it; it does not probe the hardware itself.

Two things follow from what is found, with no light map made by hand:

  * no screen on this PC, ever: the owner's app shows the lights only (no screen picture, no themes strip);
  * a light header that reports no lights gets a length, so whatever is plugged into it lights up.

What cannot be found, on any PC: what is plugged into a light header, and how many lights it has. A header is
a plain data wire with nothing coming back. RigTheme gives an empty header a generous length (more lights
than a chain has does no harm); a light map made on the bench is still what sets the exact counts, the order
of the fans and the colour balance. A fan hub that needs its maker's own program is not seen either.

hardware.json in RigTheme's folder is the agent's note of all this, for the app and for the bench.
"""
from __future__ import annotations

import time

from . import devices, paths

NOTE = "hardware.json"
SETTLE = 60.0            # the agent has run this long with no screen before it says the PC has none
# Kinds of light device, in plain words. The first group sits inside the case; the second is on the desk.
INSIDE = {"MOTHERBOARD": "motherboard", "DRAM": "memory", "GPU": "graphics card", "COOLER": "cooler",
          "LEDSTRIP": "light strip or hub", "CASE": "case", "STORAGE": "drive", "LIGHT": "light", "UNKNOWN": "light device"}
DESK = {"KEYBOARD": "keyboard", "MOUSE": "mouse", "MOUSEMAT": "mouse mat", "HEADSET": "headset",
        "HEADSET_STAND": "headset stand", "GAMEPAD": "gamepad", "KEYPAD": "keypad", "MICROPHONE": "microphone",
        "SPEAKER": "speaker", "ACCESSORY": "accessory", "VIRTUAL": "virtual device"}


def kind(type_name: str) -> tuple[str, bool]:
    """(plain word, inside the case?) for the lighting server's device type."""
    t = str(type_name or "UNKNOWN").upper()
    return (INSIDE[t], True) if t in INSIDE else (DESK.get(t, "light device"), t not in DESK)


def screens(found: list[dict] | None = None) -> list[dict]:
    """Every RigTheme screen plugged in now: [{"name", "usb", "driver", "ready"}]."""
    rows = devices.detect() if found is None else found
    return [{"name": c["name"], "usb": f"{c['vid']:04X}:{c['pid']:04X}", "driver": c.get("driver"),
             "ready": bool(c.get("driver"))} for c in rows]


def board() -> dict:
    """The motherboard's maker and model, as Windows has them."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS") as k:
            def val(name):
                try:
                    return str(winreg.QueryValueEx(k, name)[0]).strip()
                except OSError:
                    return ""
            return {"maker": val("BaseBoardManufacturer"), "model": val("BaseBoardProduct")}
    except (ImportError, OSError):
        return {"maker": "", "model": ""}


def lights(backend, wait: float = 0.0, pause=time.sleep) -> dict:
    """Ask the lighting server what it found. The server needs some seconds after it starts to find
    everything, so with `wait` this keeps asking until the answer has stopped growing. Connecting this way
    changes nothing on any device."""
    backend.direct = False                       # look only: never switch a device to per-light control
    end = time.monotonic() + max(0.0, wait)
    last, same, error = None, 0, ""
    while True:
        try:
            backend.connect()
            found = backend.inventory()
            backend.close()
            same = same + 1 if found == last else 0
            last, error = found, ""
            if not wait or (found and same >= 2):
                break
        except Exception as e:
            error = f"{type(e).__name__}"
        if time.monotonic() >= end:
            break
        pause(2.0)
    rows = []
    for d in last or []:
        word, inside = kind(d.get("type"))
        rows.append({"device": d["device"], "kind": word, "inside": inside, "zones": d.get("zones", [])})
    return {"server": last is not None, "error": "" if last is not None else error, "devices": rows}


def survey(backend=None, wait: float = 0.0) -> dict:
    """Everything, in one answer (the `rigtheme hardware` command and the installer use it)."""
    if backend is None:
        from .lighting import OpenRGBLighting
        cfg = paths.load_config()
        backend = OpenRGBLighting(cfg["openrgb_host"], int(cfg["openrgb_port"]))
    found = lights(backend, wait)
    scr = screens()
    inside = [d for d in found["devices"] if d["inside"]]
    return {"board": board(), "screens": scr, "has_screen": any(s["ready"] for s in scr),
            "lights": found, "light_devices": len(inside),
            "header_leds": paths.read_json(paths.home() / "build.json", {}).get("lighting", {}).get("header_leds")}


def describe(s: dict, header_leds: int = 120) -> str:
    """The survey in words."""
    b = s["board"]
    out = [f"Motherboard: {(b['maker'] + ' ' + b['model']).strip() or 'not reported'}"]
    if s["screens"]:
        out += [f"Screen: {x['name']} (USB {x['usb']}), " + ("RigTheme runs it" if x["ready"] else "recognised, but RigTheme has no driver for it yet")
                for x in s["screens"]]
    else:
        out.append("Screen: none that RigTheme knows. On this PC RigTheme runs the lights only.")
    li = s["lights"]
    if not li["server"]:
        out.append("Lights: the lighting server is not answering, so nothing could be asked" + (f" ({li['error']})" if li["error"] else ""))
    elif not li["devices"]:
        out.append("Lights: the lighting server found no light device on this PC")
    else:
        out.append(f"Lights: {len(li['devices'])} device(s) found")
        for d in li["devices"]:
            out.append(f"  {d['device']} ({d['kind']}{'' if d['inside'] else ', on the desk'})")
            for z in d["zones"]:
                if z["leds"]:
                    out.append(f"    {z['zone']}: {z['leds']} light(s)")
                elif z.get("header"):
                    out.append(f"    {z['zone']}: a light header set to 0 lights; RigTheme gives it {header_leds} so what is plugged in lights up")
                else:
                    out.append(f"    {z['zone']}: no lights")
        out.append("Not something any program can see: what is plugged into a light header, and how many lights it has.")
    return "\n".join(out)


# ---------------------------------------------------------------- the agent's note
def note() -> dict:
    n = paths.read_json(paths.home() / NOTE, {})
    return n if isinstance(n, dict) else {}


def no_screen() -> bool:
    """True when the agent has run on this PC and never found a screen. Without the agent's note (a PC
    just installed, the bench, the tests) the answer is False: the app then shows the screen as usual."""
    return note().get("screen_seen") is False


def lights_only(profile: dict | None = None) -> bool:
    """The owner's app shows the lights only: the build profile says so, or no screen was ever found. A screen
    the agent has opened wins over the profile: a PC installed as lights-only because its screen was not yet
    known (a Thermalright Trofeo on 2026-12-20) shows its screen once an update brings the driver."""
    if note().get("screen_seen") is True:
        return False
    return bool((profile or {}).get("lights_only")) or no_screen()


class Watch:
    """Kept by the agent: notes what the PC has whenever that changes.

    "screen_seen" only ever goes from false to true. A screen that was there once stays "this PC has a
    screen" through a loose cable or a sleeping USB port; the app does not flip to lights-only and back.
    """

    def __init__(self, log=None):
        self.log = log or (lambda m: None)
        self.started = time.monotonic()
        self._last = None

    def update(self, screens_open: list[dict], lighting, now: float | None = None) -> dict:
        now = time.monotonic() if now is None else now
        before = note()
        seen = before.get("screen_seen")
        if screens_open:
            seen = True
        elif seen is None and now - self.started >= SETTLE:
            seen = False
        found = getattr(lighting, "found", None) or []
        rows = []
        for d in found:
            word, inside = kind(d.get("type"))
            rows.append({"device": d["device"], "kind": word, "inside": inside, "zones": d.get("zones", [])})
        new = {"screen_seen": seen, "screens": screens_open,
               "lights": {"connected": bool(getattr(lighting, "connected", False)), "devices": rows,
                          "sized": list(getattr(lighting, "sized", []) or [])}}
        if new != self._last:
            if self._last is not None or new != {k: before.get(k) for k in new}:
                try:
                    paths.write_json(paths.home() / NOTE, new)
                except OSError:
                    pass
            if before.get("screen_seen") is None and seen is False:
                self.log("hardware: no RigTheme screen on this PC; the app shows the lights only")
            if before.get("screen_seen") is False and seen:
                self.log("hardware: a screen was found; the app shows it from now on")
            self._last = new
        return new

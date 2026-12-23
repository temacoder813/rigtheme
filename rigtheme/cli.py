"""Command line for RigTheme. Run `python -m rigtheme --help`."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

from . import __version__, devices, paths
from .theme import ThemeError, list_themes, load_theme

REPO_THEMES = Path(__file__).resolve().parent.parent / "themes"


def _size(text: str) -> tuple[int, int]:
    w, _, h = text.lower().partition("x")
    return int(w), int(h)


def _find_theme(ref: str):
    p = Path(ref)
    for folder in (p, paths.themes_dir() / ref, REPO_THEMES / ref):
        if (folder / "theme.json").is_file():
            return load_theme(folder)
    raise ThemeError(f"no theme called {ref!r} (looked in {paths.themes_dir()} and {REPO_THEMES})")


def cmd_detect(a) -> int:
    found = devices.detect()
    if not found:
        print("No known LCD panel is plugged in.")
    for c in found:
        state = f"driver {c['driver']}" if c["driver"] else "recognised, no driver yet"
        where = c["address"].decode("ascii", "replace") if isinstance(c["address"], bytes) else c["address"]
        print(f"{c['name']}  USB {c['vid']:04X}:{c['pid']:04X}  on {where}  ({state})")
    # What else is on USB: a screen RigTheme has no row for is named here by its maker and ids (never opened).
    usb = devices.usb_devices() if (a.all or not found) else []
    for d in devices.maybe_screens(usb):
        print(f"may be a screen: {d['maker']}  USB {d['vid']:04X}:{d['pid']:04X}  {d['name']}  "
              f"(no row in RigTheme's screen table: not opened)")
    if a.all:
        print("every USB device:")
        for d in sorted(usb, key=lambda d: (d["vid"], d["pid"])):
            print(f"  {d['vid']:04X}:{d['pid']:04X}  {d['kind'] or '-'}  {d['service'] or '-'}  {d['status']}  {d['name']}")
    return 0


def cmd_hardware(a) -> int:
    """What this PC has that RigTheme can run: its screen and every light device the lighting server found."""
    from . import hardware
    found = hardware.survey(wait=a.wait)
    if a.json:
        print(json.dumps(found, indent=2))
    else:
        print(hardware.describe(found, int(found.get("header_leds") or 120)))
    return 0


def cmd_cooler(a) -> int:
    """The cooler programs RigTheme looks after: is each one still running its screen?"""
    from . import companions
    bad = 0
    for c in companions.KNOWN:
        st = companions.check(c)
        if st["state"] == "lost" and a.revive:
            print(f"{st['name']} ({st['what']}): lost its screen; restarting it")
            companions.revive(c)
            for _ in range(30):
                time.sleep(1)
                st = companions.check(c)
                if st["state"] == "ok":
                    break
        words = {"absent": "not installed", "closed": "installed, not running", "ok": "ok, running its screen",
                 "running": "running (it has said nothing about its screen yet)",
                 "lost": "LOST its screen and gave up", "unplugged": "lost its screen; the screen is not plugged in"}
        tail = f"  [{st['detail'][-70:]}]" if st["detail"] and st["state"] in ("lost", "unplugged") else ""
        print(f"{st['name']} ({st['what']}): {words[st['state']]}{tail}")
        bad += st["state"] in ("lost", "unplugged")
    return 1 if bad else 0


def cmd_bench_run(a) -> int:
    """Run a Python file with this program's own modules (the bench PC has no Python of its own)."""
    import runpy
    sys.argv = [a.script, *a.args]
    runpy.run_path(a.script, run_name="__main__")
    return 0


def _test_card(w: int, h: int, label: str) -> Image.Image:
    img = Image.new("RGB", (w, h), (10, 12, 16))
    d = ImageDraw.Draw(img)
    bars = [(255, 255, 255), (255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 229, 255), (255, 120, 190)]
    for i, c in enumerate(bars):
        if w >= h:
            d.rectangle([i * w // len(bars), 0, (i + 1) * w // len(bars), h // 4], fill=c)
        else:
            d.rectangle([0, i * h // len(bars) // 3, w, (i + 1) * h // len(bars) // 3], fill=c)
    d.rectangle([0, 0, w - 1, h - 1], outline=(255, 255, 0), width=3)
    from .render import load_font
    d.text((w / 2, h * 0.6), label, font=load_font("bold", min(w, h) * 0.16), fill=(255, 255, 255), anchor="mm")
    d.text((w / 2, h * 0.78), f"{w} x {h}", font=load_font("sans", min(w, h) * 0.08), fill=(160, 170, 180), anchor="mm")
    return img


# The forms a first test shows, per driver. `probe --keep <letter>` keeps the one the owner saw right.
PROBE_VARIANTS = {"hongtai": [("A", {"terminator": False, "keepalive_each": False}),
                              ("B", {"terminator": True, "keepalive_each": True})],
                  "cougar": [("A", {"video_upload": False})],
                  # A: the picture as it is. B: turned a quarter (480x1280 inside a 1280x480 header); some Trofeo
                  # Vision 360 units with the same firmware want one, some the other (A on the Trofeo test PC, 2026-12-20).
                  "thermalright": [("A", {"turned": False}), ("B", {"turned": True})]}


def cmd_probe(a) -> int:
    """First contact with a real panel: read its identity, then show labelled test cards."""
    found = [c for c in devices.detect() if c["driver"]]
    if not found:
        print("No supported LCD panel is plugged in. Run `rigtheme detect` to see what USB reports.")
        return 1
    variants = PROBE_VARIANTS
    if a.keep:                                   # the owner saw which card was right: keep it for this PC's screen
        kept = 0
        for cand in found:
            quirks = dict(variants.get(cand["driver"], [])).get(a.keep.upper())
            if quirks is None:
                print(f"{cand['name']}: has no variant {a.keep.upper()}")
                continue
            devices.remember(cand["vid"], cand["pid"], cand["driver"], cand["name"], {**cand.get("quirks", {}), **quirks})
            print(f"{cand['name']} (USB {cand['vid']:04X}:{cand['pid']:04X}): keeps variant {a.keep.upper()} {quirks}; "
                  "restart RigTheme (or the PC) to use it")
            kept += 1
        return 0 if kept else 1
    report = []
    for cand in found:
        for label, quirks in variants.get(cand["driver"], [("A", {})]):
            c = {**cand, "quirks": {**cand.get("quirks", {}), **quirks}}
            try:
                dev = devices.open_device(c)
            except Exception as e:
                print(f"{cand['name']}: could not open with variant {label}: {e}")
                report.append({"device": cand["name"], "variant": label, "opened": False, "error": str(e)})
                continue
            info = dev.info
            print(f"{info.name}: {info.width}x{info.height}, firmware {info.firmware or '?'}, variant {label} {quirks}")
            card = _test_card(info.width, info.height, f"VARIANT {label}")
            try:
                if dev.mode == "stream":
                    end = time.monotonic() + a.seconds
                    while time.monotonic() < end:
                        dev.send_frame(card)
                        time.sleep(0.1)
                else:
                    tmp = paths.ensure_home() / "probe.png"
                    card.save(tmp)
                    dev.set_background(tmp, "image")
                    time.sleep(a.seconds)
                report.append({"device": info.as_dict(), "variant": label, "quirks": quirks, "opened": True,
                               "meta": info.extra})
            except Exception as e:
                print(f"  variant {label} failed while sending: {e}")
                report.append({"device": info.as_dict(), "variant": label, "opened": True, "error": str(e)})
            finally:
                dev.close()
            time.sleep(1.0)
    out = paths.ensure_home() / "probe-report.json"
    paths.write_json(out, report)
    print(f"\nWhich VARIANT letter showed a clean, complete picture? Report saved to {out}")
    return 0


def cmd_themes(a) -> int:
    seen = set()
    for label, folder in (("installed", paths.themes_dir()), ("starter", REPO_THEMES)):
        for t in list_themes(folder):
            if t.id in seen:
                continue
            seen.add(t.id)
            active = "  <- active" if paths.get_state().get("active_theme") == t.id and label == "installed" else ""
            print(f"{t.id:28} v{t.version:<3} {label:10} {t.name}{active}")
    return 0


def cmd_validate(a) -> int:
    t = load_theme(a.folder)
    print(f"OK: {t.id} v{t.version} ({t.name})")
    return 0


def cmd_install(a) -> int:
    paths.ensure_home()
    refs = [t.id for t in list_themes(REPO_THEMES)] if a.all else a.theme
    for ref in refs:
        t = _find_theme(ref)
        dest = paths.themes_dir() / t.id
        if t.root.resolve() != dest.resolve():
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(t.root, dest)
        print(f"installed {t.id}")
    return 0


def cmd_use(a) -> int:
    t = _find_theme(a.theme)
    if not (paths.themes_dir() / t.id / "theme.json").is_file():
        a.all, a.theme = False, [a.theme]
        cmd_install(a)
    paths.set_active_theme(t.id)
    print(f"active theme is now {t.id}; a running agent switches within a second")
    return 0


def cmd_preview(a) -> int:
    from .render import Compositor
    from .sensors import demo_values
    t = _find_theme(a.theme)
    out = Path(a.out or (Path.cwd() / "preview" / t.id))
    out.mkdir(parents=True, exist_ok=True)
    ffmpeg = paths.find_ffmpeg()
    for w, h in a.size or [(480, 960), (960, 480), (1920, 462)]:
        comp = Compositor(t, w, h, ffmpeg)
        loop = float(((t.screen.get("background") or {}).get("params") or {}).get("loop_seconds", 8))
        for i in range(a.frames):
            tt = i * loop / a.frames
            path = out / f"{t.id}-{w}x{h}-{i}.png"
            comp._overlay = None
            comp.frame(tt, demo_values(tt)).save(path)
            print(path)
        comp.close()
    return 0


def cmd_bake(a) -> int:
    from .render import bake_mp4
    ffmpeg = paths.find_ffmpeg()
    if not ffmpeg:
        print("ffmpeg was not found; set \"ffmpeg\" in config.json")
        return 1
    t = _find_theme(a.theme)
    w, h = a.size
    print(bake_mp4(t, w, h, Path(a.out or f"{t.id}-{w}x{h}.mp4"), ffmpeg, a.seconds))
    return 0


def cmd_run(a) -> int:
    from .agent import Agent
    Agent(sim_screens=a.sim, sim_lighting=a.sim_lighting or bool(a.sim),
          preview_dir=Path(a.preview) if a.preview else None).run(a.seconds)
    return 0


def _header_test() -> int:
    """A short sequence to film: which header carries which lights, and does the board run its own effects.

    Needs the agent on hold (lights --hold on) so the two do not fight. Steady colours and the board's
    Breathing go through the board's own modes; the per-header colours through Direct (a colour per light)."""
    from .lighting import OpenRGBLighting
    if not paths.get_state().get("lights_hold"):
        print("put the lights on hold first: rigtheme lights --hold on")
        return 1
    cfg = paths.load_config()
    backend = OpenRGBLighting(cfg["openrgb_host"], int(cfg["openrgb_port"]))
    backend.direct = False                       # connecting must not switch the board to Direct
    backend.connect()
    say = lambda m: print(f"{time.strftime('%H:%M:%S')}  {m}", flush=True)
    say("devices: " + ", ".join(f"{z['device']} / {z['zone']} ({z['leds']})" for z in backend.zones()))
    for label, effect, color, wait in (("1. all WHITE, steady", "Static", (255, 255, 255), 6),
                                       ("2. all RED, steady", "Static", (255, 0, 0), 6),
                                       ("3. GREEN, the board's Breathing effect", "Breathing", (0, 255, 0), 10)):
        say(label)
        backend.board_effect(effect, color, 0.7)
        time.sleep(wait)
    say("4. each header its own colour: D_LED1 RED, D_LED2 BLUE, the board's small lights GREEN")
    from openrgb.utils import RGBColor
    pick = {"D_LED1": (255, 0, 0), "D_LED2": (0, 0, 255)}
    done = set()
    for dev, zone in backend._flat:
        if id(dev) not in done:
            dev.set_mode("direct")
            done.add(id(dev))
            time.sleep(0.2)
        zone.set_colors([RGBColor(*pick.get(zone.name, (0, 255, 0)))] * len(zone.leds))
    time.sleep(10)
    say("5. all OFF")
    for dev, zone in backend._flat:
        zone.set_colors([RGBColor(0, 0, 0)] * len(zone.leds))
    time.sleep(4)
    say("done: lights --hold off gives them back to the theme")
    return 0


def cmd_light_timing(a) -> int:
    """How long one colour write takes per device (lighting.write_timing). The lights go on hold while it runs,
    since two writers spoil both, and come back to the look afterwards unless they were on hold already."""
    import time
    from .lighting import light_timing
    state = paths.get_state()
    held = bool(state.get("lights_hold"))
    if not held:
        state["lights_hold"] = True
        paths.write_json(paths.home() / "state.json", state)
        time.sleep(3)                            # the agent sees the hold before the probe writes
    try:
        out = light_timing(a.host, a.port, a.writes, log=print)
        if a.json:
            print(json.dumps(out, indent=2, default=str))
    finally:
        if not held:
            state = paths.get_state()
            if state:                            # never write back a state that could not be read: it would wipe it
                state["lights_hold"] = False
                paths.write_json(paths.home() / "state.json", state)
    return 0


def cmd_lights(a) -> int:
    from .lighting import OpenRGBLighting
    if a.hold:                                   # before anything touches OpenRGB: connecting changes its mode
        state = paths.get_state()
        state["lights_hold"] = a.hold == "on"
        paths.write_json(paths.home() / "state.json", state)
        print("lights are " + ("on hold: RigTheme sends them nothing" if a.hold == "on" else "back under RigTheme"))
        return 0
    if a.header_test:
        return _header_test()
    if a.effect or a.speed is not None or a.delay is not None or a.color is not None or a.color2 is not None:
        from . import looks
        if a.delay is not None:
            state = paths.get_state()
            state["lights_delay"] = max(0.0, min(5.0, a.delay))
            paths.write_json(paths.home() / "state.json", state)
        tid = a.theme or paths.get_state().get("active_theme", "")
        row = looks.styles().get(tid, {})
        if a.effect or a.speed is not None or a.color is not None or a.color2 is not None:
            row = looks.set_style(tid, None if not a.effect else "" if a.effect == "theme" else a.effect, a.speed,
                                  None if a.color is None else "" if a.color == "theme" else a.color,
                                  None if a.color2 is None else "" if a.color2 == "theme" else a.color2)
        print(f"{tid}: style {row.get('effect') or 'as the theme came'}, speed {row.get('speed', 'as the theme came')}, "
              f"colour {row.get('color') or 'as the theme came'}"
              f"{', second colour ' + row['color2'] if row.get('color2') else ''}; "
              f"lights follow the screen after {float(paths.get_state().get('lights_delay', 0)):g} s")
        return 0
    cfg = paths.load_config()
    backend = OpenRGBLighting(cfg["openrgb_host"], int(cfg["openrgb_port"]))
    # Only listed here (identify and the test are the agent's): connecting must not switch a board to Direct.
    # Before 2026-12-22 it did, and a board that runs its own effects stayed dark until the next change of look.
    backend.direct = False
    try:
        backend.connect()
    except Exception as e:
        print(f"OpenRGB is not answering on {cfg['openrgb_host']}:{cfg['openrgb_port']} ({e}).\n"
              "Start OpenRGB with its SDK server enabled, then run this again.")
        return 1
    zones = backend.zones()
    from .lighting import IDENT
    for i, z in enumerate(zones):
        tag = f"  shows {IDENT[i % len(IDENT)][0]}" if a.identify == "on" else ""
        print(f"{i}: {z['device']} / {z['zone']}  ({z['leds']} LEDs){tag}")
    if a.test:
        from .lighting import test_seconds
        state = paths.get_state()
        state["light_test"] = time.time() + a.test_delay
        state["identify"] = False
        paths.write_json(paths.home() / "state.json", state)
        print(f"test sequence starts in {a.test_delay:g} s and runs {test_seconds(len(zones)):g} s: 3 white flashes, "
              f"each zone in its colour, then one zone at a time (white, then a 10-LED ruler), 2 white flashes")
    if a.identify:
        state = paths.get_state()
        state["identify"] = a.identify == "on"
        paths.write_json(paths.home() / "state.json", state)
        print("identify is " + ("ON: each zone shows its colour, with a white dot running from LED 0 to the end"
                                if a.identify == "on" else "off: theme colors sent to the lights again"))
    if a.write_profile:
        path = paths.ensure_home() / "build.json"
        prof = paths.read_json(path, {})
        prof.setdefault("lighting", {})["zones"] = [{**z, "role": "fans", "reverse": False} for z in zones]
        prof["lighting"].setdefault("white_balance", [1.0, 0.88, 0.72])
        paths.write_json(path, prof)
        print(f"wrote {path}: set each zone's role (fans or strip) and LED count")
    backend.close()
    return 0


def cmd_weather(a) -> int:
    """Set, clear or show the place the overlay's weather is for."""
    from .weather import read_nws
    state = paths.get_state()
    if a.off:
        state.pop("weather", None)
        paths.write_json(paths.home() / "state.json", state)
        print("weather is off")
        return 0
    if a.lat is not None and a.lon is not None:
        state["weather"] = {"lat": round(a.lat, 4), "lon": round(a.lon, 4), "unit": a.unit.upper(),
                            **({"place": a.place} if a.place else {})}
        paths.write_json(paths.home() / "state.json", state)
    w = state.get("weather")
    if not w:
        print("no place set. Use: rigtheme weather --lat 39.7456 --lon -97.0892 [--place NAME] [--unit F|C]")
        return 1
    try:
        v, _ = read_nws(float(w["lat"]), float(w["lon"]), w.get("unit", "F"))
    except Exception as e:
        print(f"place saved, but the forecast did not come ({e}). The US National Weather Service covers the US only.")
        return 1
    print(f"{w.get('place') or v['weather_place']}: {v['weather_temp']}°{w.get('unit', 'F')}, {v['weather_text']}, "
          f"high {v['weather_hi']}°, low {v['weather_lo']}°  (picture: {v['weather_icon']})")
    return 0


def cmd_hub(a) -> int:
    from .hubclient import Hub
    if a.action == "serve":
        from .hub import serve
        server = serve(Path(a.data), a.host, a.port, a.token)
        print(f"RigTheme library on http://{a.host}:{a.port}  data in {a.data}"
              + ("  (writes need the token)" if a.token else ""))
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    hub = Hub(a.url)
    if a.action == "list":
        for t in hub.themes():
            print(f"{t['id']:28} v{t['version']:<3} {t['size'] // 1024:>6} KB  {t['name']}")
    elif a.action == "pull":
        paths.ensure_home()
        for tid in ([t["id"] for t in hub.themes()] if a.all else a.theme):
            print(f"pulled {hub.pull(tid).id}")
    elif a.action == "push":
        for ref in ([t.id for t in list_themes(REPO_THEMES)] if a.all else a.theme):
            got = hub.push(_find_theme(ref).root)
            print(f"library has {got['id']} v{got['version']} ({got['sha256'][:12]})")
    elif a.action == "record":
        rec = {"theme": paths.get_state().get("active_theme", ""), "profile": paths.read_json(paths.home() / "build.json", {}),
               "screens": [{k: v for k, v in c.items() if k != "address"} for c in devices.detect()]}
        print(json.dumps(hub.record_build(a.serial, rec), indent=2)[:400])
    return 0


def cmd_snapshot(a) -> int:
    """The screen's picture as the agent draws it now (theme, the owner's readouts and colour, live readings), to a
    file: lets the builder see a customer's screen from a distance without a camera."""
    from . import layouts, looks
    from .render import Compositor
    from .sensors import Sensors
    st = paths.get_state()
    status = paths.read_json(paths.home() / "status.json", {})
    size = next((s.get("logical") for s in status.get("screens") or [] if s.get("logical")), None)
    w, h = (int(size[0]), int(size[1])) if size else (1280, 480)
    theme = load_theme(paths.themes_dir() / st.get("active_theme", "")) if st.get("active_theme") else list_themes(paths.themes_dir())[0]
    shown = layouts.chosen(st.get("readouts"))
    if shown is not None:
        theme.data["readouts"] = shown
    if layouts.opacity(st.get("panel_opacity")) is not None:
        theme.data["panel_opacity"] = layouts.opacity(st.get("panel_opacity"))
    own = (looks.styles(st).get(theme.id) or {}).get("color")
    if own:
        theme.data["key_color"] = own
    sensors = Sensors()
    sensors.read()
    time.sleep(1.0)
    values = sensors.read()
    # The agent has been reading for long: what is still missing after these two reads it has given up on.
    values["_gone"] = tuple(k for k in values if not k.startswith("_") and values[k] is None)
    try:
        from .weather import Weather
        wx = Weather()
        wx.poll()
        values.update({k: v for k, v in wx.values.items() if v is not None})
    except Exception:
        pass
    comp = Compositor(theme, w, h, paths.find_ffmpeg())
    try:
        comp.frame(float(a.at), values).save(a.out)
    finally:
        comp.close()
    print(f"{theme.id} at {w}x{h}, readouts {shown or 'the theme\'s own'}: {a.out}")
    return 0


def cmd_look(a) -> int:
    """Put on a colour look, or list them."""
    from . import looks
    rows = looks.looks()
    if not a.name and not (a.skip or a.keep):
        active = paths.get_state().get("active_theme", "")
        for r in rows:
            print(f"{r['id']:<8} {r['name']:<16} " + ", ".join(
                t + (" (not in the rotation)" if t not in r["rotating"] else "") + (" <- on now" if t == active else "")
                for t in r["themes"]))
        return 0
    if a.skip or a.keep:
        known = {t for r in rows for t in r["themes"]}
        for tid in (a.skip or []) + (a.keep or []):
            if tid not in known:
                print(f"{tid} is not a screen of any look on this PC")
                return 1
        out_of = looks.change_rotation(a.skip or [], a.keep or [])
        print("out of the rotation: " + (", ".join(out_of) or "nothing"))
        return 0
    row = next((r for r in rows if r["id"] == a.name.lower()), None)
    if not row:
        print(f"no look named {a.name}; this PC has: {', '.join(r['id'] for r in rows) or 'none'}")
        return 1
    tid = looks.pick(row, paths.get_state().get("active_theme", ""))
    paths.set_active_theme(tid)
    print(f"{row['name']} is on (theme {tid})")
    return 0


def cmd_rotate(a) -> int:
    """Switch between the colour looks on a timer."""
    from . import looks
    if a.action or a.seconds:
        rot = looks.set_rotation({"on": True, "off": False}.get(a.action), a.seconds)
    else:
        rot = looks.rotation()
    order = ", ".join(r["id"] for r in looks.looks()) or "no looks installed"
    print(f"rotation is {'on' if rot['on'] else 'off'}: {order}; every {rot['seconds']} seconds")
    return 0


def _part_line(part: dict) -> str:
    where = f"{part['device']} / {part['zone']}, lights {part['start']}..{part['start'] + part['leds'] - 1}" if part.get("zone") \
        else "lit by its own controller, not by RigTheme" if part.get("self_lit") else "follows the board"
    also = "".join(f", also {x}..{x + n - 1}" for x, n in part.get("also") or [])
    return f"  {part['id']}  {part['kind']:<13}  {part['name'] or '(no name)'}  [{where}{also}]"


def cmd_parts(a) -> int:
    """The lit parts this PC has (fans, a cooler, strimers, light strips), as the lights preview lists them. The builder
    fills the list in before the PC ships; the owner adds to it and changes it in the app. Same list, same checks."""
    from . import looks
    try:
        if a.action == "add":
            if not a.args:
                raise ValueError("say what it is: " + ", ".join(looks.PART_KINDS))
            row = {"kind": a.args[0], "name": a.name or ""}
            for key in ("device", "zone", "leds", "start", "lanes", "fans", "ring"):
                if getattr(a, key) is not None:
                    row[key] = getattr(a, key)
            if a.reverse:
                row["reverse"] = True
            if a.outside:
                row["outside"] = True
            if a.self_lit:
                row["self_lit"] = True
                looks._part(row)                     # a header and a controller of its own do not go together: said before anything is added
            for _ in range(max(1, min(looks.MOST_PARTS, a.count))):
                print("added" + _part_line(looks.add_part(dict(row))))
        elif a.action == "set":                      # the whole list at once: fan:4 cooler "strip=Under the shroud"
            rows = []
            for spec in a.args:
                kind, sep, rest = spec.partition("=")
                if sep:
                    rows.append({"kind": kind, "name": rest})
                    continue
                kind, sep, rest = spec.partition(":")
                if sep and not rest.isdigit():
                    raise ValueError(f"{spec}: after the colon comes how many, as in fan:4")
                rows += [{"kind": kind, "name": ""}] * (int(rest) if sep else 1)
            if not rows:
                raise ValueError("give the parts, as in: parts set fan:4 cooler")
            if len(rows) > looks.MOST_PARTS:
                raise ValueError(f"no more than {looks.MOST_PARTS} parts")
            for row in rows:                         # every row is checked before anything is taken away
                if looks.part_kind(row["kind"], row["name"]) is None:
                    raise ValueError(f"{row['kind']}: not a kind of part (" + ", ".join(looks.PART_KINDS) + ")")
            for part in looks.own_parts():
                looks.remove_part(part["id"])
            for row in rows:
                looks.add_part({**row, "self_lit": bool(a.self_lit)})
        elif a.action == "outside":                  # parts outside <id> ... [off]: lights on the outside of the case
            off = bool(a.args) and a.args[-1] == "off"
            named = a.args[:-1] if a.args and a.args[-1] in ("on", "off") else a.args
            if not named:
                raise ValueError("give the part's id (the first column of the list). Add off to take it back inside")
            for pid in named:
                if not looks.set_outside(pid, not off):
                    raise ValueError(f"no part with the id {pid}")
        elif a.action == "self-lit":                 # parts self-lit all | parts self-lit <id> ... [off]
            off = bool(a.args) and a.args[-1] == "off"
            named = a.args[:-1] if a.args and a.args[-1] in ("on", "off") else a.args
            if not named:
                raise ValueError("give the part's id (the first column of the list), or: all. Add off to hand it back to the board")
            ids = [part["id"] for part in looks.own_parts() if not part["zone"]] if named == ["all"] else named
            for pid in ids:
                if not looks.set_self_lit(pid, not off):
                    raise ValueError(f"no part with the id {pid}")
        elif a.action == "remove":
            if not a.args:
                raise ValueError("give the part's id (the first column of the list), or: all")
            ids = [part["id"] for part in looks.own_parts()] if a.args == ["all"] else a.args
            for pid in ids:
                if not looks.remove_part(pid):
                    raise ValueError(f"no part with the id {pid}")
        elif a.action == "also":                     # parts also <id> <first light>:<how many> ... | parts also <id> none
            if len(a.args) < 2:
                raise ValueError("give the part's id, then the other parts' lights it shows too, as in 0:20 (or none)")
            runs = []
            for spec in [] if a.args[1:] == ["none"] else a.args[1:]:
                first, sep, count = spec.partition(":")
                if not (sep and first.isdigit() and count.isdigit()):
                    raise ValueError(f"{spec}: give the first light and how many, as in 0:20")
                runs.append([int(first), int(count)])
            if not looks.set_also(a.args[0], runs):
                raise ValueError(f"no part with the id {a.args[0]}")
        elif a.action == "rename":
            if len(a.args) != 2:
                raise ValueError("give the part's id and its new name")
            if not looks.rename_part(a.args[0], a.args[1]):
                raise ValueError(f"no part with the id {a.args[0]}")
    except ValueError as e:
        print(f"parts: {e}", file=sys.stderr)
        return 1
    parts = looks.own_parts()
    tied = looks.shared(parts)
    print(f"{len(parts)} part(s) set for this PC" + (":" if parts else " (the app shows what the light map alone gives)"))
    for part in parts:
        print(_part_line(part) + (f"  (shares lights with {', '.join(tied[part['id']])}, not changed on its own)" if part["id"] in tied else ""))
    return 0


def cmd_ui(a) -> int:
    """Open Studio (builder) or Home (PC owner) in its own window."""
    from .ui import run
    return run(a.mode, port=a.port, window=not a.no_window, update_file=getattr(a, "update", None))


def cmd_update(a) -> int:
    """Update files: the builder makes and signs them, a PC checks and installs them (see update.py)."""
    from . import update
    frozen = getattr(sys, "frozen", False)
    repo = Path(__file__).resolve().parent.parent
    try:
        if a.action == "status":
            print(json.dumps({**update.status(), "installed": update.installed()}, indent=2))
            return 0
        if a.action == "look":                       # ask the builder's website now (the agent does this once a day)
            found = update.check_online()
            print(json.dumps(found, indent=2) if found else "this PC has the latest")
            return 0
        if a.action == "fetch":                      # fetch what the website names and leave it ready to install
            info = update.download()
            print(f"RigTheme {info['version']} (serial {info['serial']}) is ready to install")
            return 0
        if a.action in ("key", "pack", "host", "publish") and frozen:
            raise update.UpdateError("update files are made on the builder's PC, from the project folder")
        if a.action == "host":
            if not a.args:
                print(update.feed_url() or "no address set: RigTheme does not look for updates online")
                return 0
            update.write_feed_url("" if a.args[0] in ("none", "off") else a.args[0])
            print(f"address: {update.feed_url() or 'none'}\nIt takes effect in the next build of the program (payload or update file).")
            return 0
        if a.action == "publish":
            if not a.args:
                raise update.UpdateError("name the update file")
            site = Path(a.site or repo / "dist" / "updates" / "site")
            feed = update.publish(a.args[0], site)
            print(f"website folder ready: {site}\nPut everything in it at {(update.feed_url() or 'your update address').rsplit('/', 1)[0]}/ "
                  f"({feed.name} last). PCs see it within a day.")
            return 0
        if a.action == "key":
            path = update.make_key()
            print(f"signing key: {path}\nKeep a copy somewhere safe and never send it to anyone. PCs trust updates signed with it;\n"
                  "without it no PC already shipped can be updated. Its public half is now in rigtheme/_update_key.py.")
            return 0
        if a.action == "pack":
            app = None if a.no_app else Path(a.app or repo / "dist" / "RigThemeApp")
            if app:
                exe = app / "rigtheme.exe"
                if not exe.is_file():
                    raise update.UpdateError(f"no built program in {app} (phase2\\build_update.ps1 builds it; --no-app leaves it out)")
                import subprocess
                built = subprocess.run([str(exe), "--version"], capture_output=True, text=True).stdout.strip()
                if built != __version__:
                    raise update.UpdateError(f"the built program is {built or 'unreadable'} but the source is {__version__}: build it again")
            ids = [d.name for d in sorted(REPO_THEMES.iterdir()) if (d / "theme.json").is_file()] if a.all_themes else (a.themes or [])
            themes = [_find_theme(i).root for i in ids]
            stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime())
            out = Path(a.out or repo / "dist" / "updates" / f"RigTheme-update-{__version__}-{stamp}{update.SUFFIX}")
            man = update.pack(out, repo=repo, app=app, themes=themes, light_maps=Path(a.light_maps) if a.light_maps else None,
                              notes=a.notes or "", serial=int(stamp))
            info = update.summary(man)
            print(f"update ready: {out}  ({out.stat().st_size / 1e6:.1f} MB, RigTheme {info['version']}, serial {info['serial']}, "
                  f"carries: {', '.join(info['parts'])})")
            if a.site:
                update.publish(out, Path(a.site))
                print(f"website folder ready: {a.site}")
            return 0
        if a.action in ("check", "unpack", "install") and not a.args:
            raise update.UpdateError("name the update file")
        if a.action == "check":
            print(json.dumps(update.summary(update.check(a.args[0])), indent=2))
            return 0
        if a.action == "unpack":
            if len(a.args) != 2:
                raise update.UpdateError("usage: rigtheme update unpack FILE FOLDER [--newer]")
            man = update.unpack(a.args[0], a.args[1], only_newer=a.newer)
            print(f"unpacked RigTheme {man.get('version')} (serial {man['serial']}) into {a.args[1]}")
            return 0
        if a.action == "install":
            info = update.stage(a.args[0])
            print(f"RigTheme {info['version']} (serial {info['serial']}): {update.start()}")
            return 0
    except update.UpdateError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 2


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="rigtheme", description="LCD screens and ARGB lighting from one theme.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--home", help="use this folder for themes and settings instead of the PC-wide one")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("detect", help="list LCD panels plugged in (and USB devices that may be a screen RigTheme does not know)")
    s.add_argument("--all", action="store_true", help="also list every USB device Windows sees, with its ids")
    s.set_defaults(fn=cmd_detect)
    s = sub.add_parser("probe", help="first test on a real panel: show labelled test cards")
    s.add_argument("--seconds", type=float, default=5.0)
    s.add_argument("--keep", metavar="LETTER", help="keep the variant that showed a clean, complete picture for this "
                                                    "PC's screen (no test cards are shown)")
    s.set_defaults(fn=cmd_probe)
    sub.add_parser("themes", help="list themes").set_defaults(fn=cmd_themes)
    s = sub.add_parser("hardware", help="what this PC has: its screen, and every light device the lighting server found")
    s.add_argument("--json", action="store_true")
    s.add_argument("--wait", type=float, default=0.0, metavar="SECONDS",
                   help="keep asking a lighting server that has just started, until its answer stops growing")
    s.set_defaults(fn=cmd_hardware)
    s = sub.add_parser("cooler", help="is the cooler maker's program (the AIO screen) still running its screen?")
    s.add_argument("--revive", action="store_true", help="restart a program that lost its screen")
    s.set_defaults(fn=cmd_cooler)
    s = sub.add_parser("validate", help="check a theme folder")
    s.add_argument("folder")
    s.set_defaults(fn=cmd_validate)
    s = sub.add_parser("install", help="copy themes into this PC's RigTheme folder")
    s.add_argument("theme", nargs="*")
    s.add_argument("--all", action="store_true", help="install every starter theme")
    s.set_defaults(fn=cmd_install)
    s = sub.add_parser("use", help="make a theme the active one")
    s.add_argument("theme")
    s.set_defaults(fn=cmd_use)
    s = sub.add_parser("preview", help="render a theme to PNG files, no hardware needed")
    s.add_argument("theme")
    s.add_argument("--size", type=_size, action="append")
    s.add_argument("--frames", type=int, default=3)
    s.add_argument("--out")
    s.set_defaults(fn=cmd_preview)
    s = sub.add_parser("bake", help="render a theme background to a looping MP4")
    s.add_argument("theme")
    s.add_argument("--size", type=_size, required=True)
    s.add_argument("--seconds", type=float)
    s.add_argument("--out")
    s.set_defaults(fn=cmd_bake)
    s = sub.add_parser("run", help="run the agent (the always-on program)")
    s.add_argument("--sim", type=_size, action="append", help="pretend a WxH screen is attached")
    s.add_argument("--sim-lighting", action="store_true")
    s.add_argument("--preview", help="folder for simulated screens' preview.png")
    s.add_argument("--seconds", type=float)
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("snapshot", help="save the screen's picture as the agent draws it now")
    s.add_argument("--out", default="snapshot.png")
    s.add_argument("--at", default="2.0", help="seconds into the theme's video")
    s.set_defaults(fn=cmd_snapshot)
    s = sub.add_parser("look", help="put on a colour look (green, white, blue), or list them")
    s.add_argument("name", nargs="?")
    s.add_argument("--skip", nargs="+", metavar="THEME", help="take these screens out of the rotation")
    s.add_argument("--keep", nargs="+", metavar="THEME", help="put these screens back into the rotation")
    s.set_defaults(fn=cmd_look)
    s = sub.add_parser("rotate", help="switch between the colour looks on a timer")
    s.add_argument("action", nargs="?", choices=["on", "off"])
    s.add_argument("--seconds", type=int, help="how long each look stays (10 or more)")
    s.set_defaults(fn=cmd_rotate)
    s = sub.add_parser("parts", help="the lit parts this PC has (fans, a cooler, strimers, light strips), for the lights preview")
    s.add_argument("action", nargs="?", choices=["list", "add", "set", "remove", "rename", "self-lit", "outside", "also"], default="list")
    s.add_argument("args", nargs="*", help='add: fan | cooler | gpu_strimer | board_strimer | strip.  set: fan:4 cooler "strip=Under the shroud".  remove: an id, or all.  rename: id and name.  '
                                           'self-lit: ids, or all, then on (the default) or off.  outside: ids, then on or off.  '
                                           'also: id, then other parts\' lights it shows too through a splitter (0:20), or none')
    s.add_argument("--self-lit", action="store_true", help="add, set: these parts are lit by a controller of their own (a case hub with a button, a remote), "
                                                           "not by RigTheme: the app draws them gray instead of in the theme's color")
    s.add_argument("--name", help="add: what the owner sees, as in \"Rear fan\"")
    s.add_argument("--count", type=int, default=1, help="add: this many of them")
    s.add_argument("--device", help="add: the light device the header is on (a header whose lights are counted)")
    s.add_argument("--zone", help="add: the header")
    s.add_argument("--leds", type=int, help="add: how many lights the part has")
    s.add_argument("--start", type=int, help="add: its first light on the header, from 0")
    s.add_argument("--lanes", type=int, help="add: light guides of a strimer, or rings of a cooler")
    s.add_argument("--outside", action="store_true", help="add: its lights are on the outside of the case")
    s.add_argument("--ring", type=int, help="add: lights in one fan ring, where fans share one signal (a case hub)")
    s.add_argument("--fans", type=int, help="add: a group of fans that is one part (\"Bottom fans\": 3), sharing its lights")
    s.add_argument("--reverse", action="store_true", help="add: its lights run the other way")
    s.set_defaults(fn=cmd_parts)
    s = sub.add_parser("lights", help="list OpenRGB lighting zones")
    s.add_argument("--write-profile", action="store_true")
    s.set_defaults(fn=cmd_lights)
    w = sub.add_parser("weather", help="set or show the place the overlay's weather is for (United States)")
    w.add_argument("--lat", type=float)
    w.add_argument("--lon", type=float)
    w.add_argument("--place", help="name to show instead of the nearest town")
    w.add_argument("--unit", choices=["F", "C", "f", "c"], default="F")
    w.add_argument("--off", action="store_true")
    w.set_defaults(fn=cmd_weather)
    s.add_argument("--identify", choices=["on", "off"], help="paint every zone its own colour (the agent does it)")
    s.add_argument("--test", action="store_true", help="play the bench sequence made to be filmed")
    s.add_argument("--hold", choices=["on", "off"], help="on: the agent leaves the lights alone")
    s.add_argument("--header-test", action="store_true", help="with the lights on hold: steady white, red, the board's "
                                                               "Breathing, then each header its own colour (to film)")
    s.add_argument("--test-delay", type=float, default=5.0)
    s.add_argument("--effect", choices=["breathing", "pulse", "static", "rotate", "cycle", "rainbow", "stream", "stream2", "streamout", "theme"],
                   help="the owner's light style for one theme (theme: as it came)")
    s.add_argument("--theme", help="the theme the style is for (default: the active one)")
    s.add_argument("--speed", type=int, help="effect speed, 0 to 100")
    s.add_argument("--color", help="light colour for a theme: #RRGGBB, rainbow (the RGB cycle), or theme (its own)")
    s.add_argument("--color2", help="second light colour, for the two-colour effects: #RRGGBB, or theme (its own)")
    s.add_argument("--delay", type=float, help="extra seconds the lights wait after the screen on a new look")
    s.set_defaults(fn=cmd_lights)
    s = sub.add_parser("light-timing", help="time one colour write per lighting device (the lights hold meanwhile)")
    s.add_argument("--writes", type=int, default=20)
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=6742)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_light_timing)
    s = sub.add_parser("hub", help="the shared theme library")
    s.add_argument("action", choices=["serve", "list", "pull", "push", "record"])
    s.add_argument("theme", nargs="*")
    s.add_argument("--all", action="store_true")
    s.add_argument("--url")
    s.add_argument("--data", default="hub-data")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8796)
    s.add_argument("--token", default="")
    s.add_argument("--serial", default="")
    s.set_defaults(fn=cmd_hub)
    apps = [("home", "the PC owner's app: pick a theme, set brightness"), ("picker", "same as home")]
    if not getattr(sys, "frozen", False):          # the packaged customer copy has no Studio
        apps.insert(0, ("studio", "the builder's app: edit themes, set up a build, ship it"))
    for name, text in apps:
        s = sub.add_parser(name, help=text)
        s.add_argument("--port", type=int, default=0, help="fixed port (default: any free one)")
        s.add_argument("--no-window", action="store_true", help="serve only; open the printed address yourself")
        if name != "studio":
            s.add_argument("--update", metavar="FILE", help="open with this update file ready to install")
        s.set_defaults(fn=cmd_ui, mode="studio" if name == "studio" else "home")
    s = sub.add_parser("update", help="update files for PCs already with their owners: make, check, install")
    s.add_argument("action", choices=["status", "check", "unpack", "install", "pack", "key", "host", "publish", "look", "fetch"])
    s.add_argument("args", nargs="*", metavar="FILE [FOLDER]")
    s.add_argument("--newer", action="store_true", help="unpack: refuse a file this PC already has, or an older one")
    s.add_argument("--app", help="pack: the built program folder (default dist\\RigThemeApp)")
    s.add_argument("--no-app", action="store_true", help="pack: leave the program out (themes or light maps only)")
    s.add_argument("--themes", nargs="+", metavar="THEME", help="pack: themes to add or replace")
    s.add_argument("--all-themes", action="store_true", help="pack: every starter theme")
    s.add_argument("--light-maps", metavar="FOLDER", help="pack: build profiles; each PC takes the one that fits it")
    s.add_argument("--notes", help="pack: one or two lines the owner sees before installing")
    s.add_argument("--out", help="pack: the file to write")
    s.add_argument("--site", metavar="FOLDER", help="pack, publish: the folder to put on the website (the file and feed.json)")
    s.set_defaults(fn=cmd_update)
    import os
    if os.environ.get("RIGTHEME_BENCH") == "1":    # builder's bench only: run a diagnostic script inside the packaged program
        s = sub.add_parser("bench-run", help=argparse.SUPPRESS)
        s.add_argument("script")
        s.add_argument("args", nargs=argparse.REMAINDER)
        s.set_defaults(fn=cmd_bench_run)
    a = p.parse_args(argv)
    if a.home:
        os.environ["RIGTHEME_HOME"] = str(Path(a.home).resolve())
    try:
        return a.fn(a)
    except (ThemeError, devices.DeviceError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        from .hubclient import HubError
        if isinstance(e, HubError):
            print(f"error: {e}", file=sys.stderr)
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())

"""ARGB lighting: effects are plain functions, hardware goes through OpenRGB.

RigTheme does not talk to motherboard RGB chips itself. OpenRGB already
supports the Gigabyte, ASUS and ASRock controllers and exposes them over a
local network socket (its "SDK server"); this module computes the colours
and hands them over. That keeps the per-board work in a maintained project.

A build profile (build.json) names each OpenRGB zone as fans / strip and
gives its LED count, because a motherboard header cannot know what is
plugged into it. Themes address roles, never board-specific zone names.
"""
from __future__ import annotations

import colorsys
import math
import threading
import time

from .render import pulse_shape, rgb, snow_pulses

Color = tuple[int, int, int]
TAU_ = 2 * math.pi


def _lerp(a: Color, b: Color, f: float) -> Color:
    return (round(a[0] + (b[0] - a[0]) * f), round(a[1] + (b[1] - a[1]) * f), round(a[2] + (b[2] - a[2]) * f))


def _palette(colors: list[Color], pos: float) -> Color:
    """Colour at pos (wraps at 1.0) along a looping palette."""
    n = len(colors)
    if n == 1:
        return colors[0]
    x = (pos % 1.0) * n
    i = int(x) % n
    return _lerp(colors[i], colors[(i + 1) % n], x - int(x))


def _hash01(a: int, b: int) -> float:
    h = (a * 73856093) ^ (b * 19349663)
    h = (h ^ (h >> 13)) * 1274126177 & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFF) / 65535.0


def _hue(pos: float) -> Color:
    """The pure colour at pos (0..1, wraps) on the colour wheel: red, yellow, green, cyan, blue, magenta, red."""
    return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(pos % 1.0, 1.0, 1.0))


BAND = 0.3      # width of the travelling dip, as a share of the ring or guide
CHOICES = ("breathing", "pulse", "static", "rotate")      # the styles the owner's app offers


def _dip_levels(n: int, at: float, spec: dict, wrap: bool) -> list[float]:
    """Brightness of n lights, full with a soft dip centred at `at` (0..1 along them). wrap: the ends join (a ring)."""
    floor = float(spec.get("dip", 0.1))
    half = float(spec.get("band", BAND)) / 2
    out = []
    for i in range(n):
        d = abs((i + 0.5) / n - at)
        if wrap:
            d = min(d % 1.0, 1 - d % 1.0)
        k = max(0.0, 1 - d / half)
        k = k * k * (3 - 2 * k)                               # smooth shoulders, no hard edge
        out.append(1 - (1 - floor) * k)
    return out


def _dipped(color: Color, n: int, at: float, spec: dict, wrap: bool) -> list[Color]:
    return [tuple(round(c * v) for c in color) for v in _dip_levels(n, at, spec, wrap)]


def _smooth(k: float) -> float:
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


def _area(n: int, centre: float, width: float, floor: float, wrap: bool) -> list[float]:
    """Brightness of n lights: full, with one wide dimmed area `width` long (a share of the guide) centred at
    `centre`. The middle of the area sits at `floor`; its two ends fade over several lights, so it glides."""
    half = width / 2
    out = []
    for i in range(n):
        d = abs((i + 0.5) / n - centre)
        if wrap:
            d = min(d % 1.0, 1 - d % 1.0)
        out.append(1 - (1 - floor) * _smooth((half - d) / (half * 0.7)))
    return out


def pulse_period(speed: float) -> float:
    return 3.4 - 2.4 * speed                                  # seconds per heartbeat


def strimer_levels(effect: str, n: int, t: float, speed: float, spec: dict) -> list[float] | None:
    """A lit cable's own movement in each of the owner's four styles. None: it does what the fans do.

    Every style has its own picture, all of them slow, with wide dimmed areas (asked for on 2026-12-12 after
    the first version, a narrow dip crossing a guide in about a second, looked hurried and the same everywhere):
      breathing  nothing of its own: the cable breathes together with the fans
      static     sway: one wide dimmed area slides to the far end and back
      rotate     travel: two dimmed areas move along the cable one way, round and round, as the fans turn
      pulse      tide: one long dimmed area comes in at one end and leaves at the other, a step with every heartbeat
    Side-by-side guides of one cable run the same picture a little apart, so it crosses the cable at a slant.
    """
    if effect == "breathing":
        return None
    floor = float(spec.get("dip", 0.12))
    run = 14.0 - 9.0 * speed                                  # seconds for a dimmed area to pass one guide
    lanes = max(1, int(spec.get("_lanes", 1)))
    apart = (int(spec.get("_lane", 0)) % lanes) / lanes
    if effect == "static":
        p = t / (2 * run) + apart * 0.5
        x = 0.5 - 0.5 * math.cos(TAU_ * p)                    # eased: slow at both ends
        width = 0.5
        return _area(n, width / 2 + x * (1 - width), width, floor, wrap=False)
    if effect == "rotate":
        a = _area(n, (t / run + apart) % 1.0, 0.34, floor, wrap=True)
        b = _area(n, (t / run + apart + 0.5) % 1.0, 0.34, floor, wrap=True)
        return [min(x, y) for x, y in zip(a, b)]
    if effect == "pulse":
        beats = t / pulse_period(speed)
        step = int(beats) + _smooth((beats % 1.0 - 0.05) / 0.5)   # it moves on during the lub-dub, then rests
        p = (step / 8 + apart * 0.15) % 1.0                   # eight beats from one end to the other
        width = 0.7
        return _area(n, p * (1 + width) - width / 2, width, floor, wrap=False)
    return None


def render_effect(spec: dict, n: int, t: float, screen: list[Color] | None = None) -> list[Color]:
    """Colours for n LEDs at time t. Pure, so it is easy to test and preview."""
    if n <= 0:
        return []
    effect = spec.get("effect", "static")
    if str(effect).startswith(BOARD):                         # one of the board's own effects: draw its likeness
        return render_effect(board_preview(spec), n, t, screen)
    colors = [rgb(c) for c in (spec.get("colors") or ["#FFFFFF"])]
    speed = float(spec.get("speed", 0.3))
    # RGB colour cycle: "hue_cycle" is the seconds for one trip round the colour wheel. The effect runs in white
    # to give each light its brightness, and the moving colour is laid on at the end, so every style can cycle.
    cycle_s = float(spec.get("hue_cycle") or 0)
    if cycle_s > 0:
        colors = [(255, 255, 255)]
    strimer = effect in CHOICES and spec.get("_role") == "strip" and spec.get("sweep", True)
    if effect == "off":
        out = [(0, 0, 0)] * n
    elif effect == "static":
        out = [colors[0]] * n                                 # everything at full; lit cables still move (see below)
    elif effect == "breathing":
        # Bright is the resting state: the light sits at full and sinks to `min` once per breath.
        period = 9.0 - 7.8 * speed
        floor = float(spec.get("min", 0.18))
        rest = float(spec.get("rest", 0.45))                  # share of each breath spent resting at full
        u = (t / period) % 1.0
        dip = 0.0 if u < rest else 0.5 - 0.5 * math.cos(2 * math.pi * (u - rest) / (1 - rest))
        level = 1 - (1 - floor) * dip
        low = rest + (1 - rest) / 2                           # a second colour comes in at the bottom of the breath
        base = colors[int(t / period + 1 - low) % len(colors)] if spec.get("cycle", True) else colors[0]
        out = [tuple(round(c * level) for c in base)] * n
    elif effect == "pulse":
        # A heartbeat: full brightness with two quick dips (lub-dub) on every beat.
        period = pulse_period(speed)
        floor = float(spec.get("min", 0.2))
        u = (t / period) % 1.0
        dip = max(max(0.0, 1 - abs(u - 0.16) / 0.14) ** 2, 0.7 * max(0.0, 1 - abs(u - 0.44) / 0.14) ** 2)
        level = 1 - (1 - floor) * dip
        if strimer:
            level = 1.0                                       # a lit cable does not flicker: its tide keeps the beat
        out = [tuple(round(c * level) for c in colors[0])] * n
    elif effect == "rotate":
        # Full brightness with one soft dip going round the ring: the bright part turns.
        if strimer:
            out = [colors[0]] * n
        else:
            out = _dipped(colors[0], n, (t * (0.12 + 1.5 * speed)) % 1.0, spec, wrap=True)
    elif effect == "gradient":
        shift = t * (0.02 + 0.2 * speed)
        out = [_palette(colors, i / n + shift) for i in range(n)]
    elif effect == "wave":
        shift = t * (0.05 + 0.5 * speed)
        out = []
        for i in range(n):
            w = 0.5 + 0.5 * math.sin(2 * math.pi * (i / n * 2 - shift))
            out.append(_lerp(_palette(colors, i / n * 0.5 + shift * 0.1), colors[-1], w * 0.6))
    elif effect == "meadow":
        # Grass in the wind: two slow swells of different length roll along the lights and never go dark.
        # colors[0] is the grass, colors[-1] the lit crest of a swell.
        roll = t * (0.04 + 0.3 * speed)
        out = []
        for i in range(n):
            u = i / n
            swell = 0.6 * math.sin(2 * math.pi * (u * 1.5 - roll)) + 0.4 * math.sin(2 * math.pi * (u * 3.5 - roll * 1.7))
            k = 0.5 + 0.5 * swell
            c = _lerp(colors[0], colors[-1], k * k)
            level = 0.45 + 0.55 * k
            out.append(tuple(round(v * level) for v in c))
    elif effect == "chase":
        head = (t * (2 + 28 * speed)) % n
        tail = max(2.0, n * 0.3)
        base = tuple(round(c * 0.12) for c in colors[-1])
        out = []
        for i in range(n):
            d = (head - i) % n
            out.append(_lerp(colors[0], base, min(1.0, d / tail)))
    elif effect == "sparkle":
        bucket = t * (2 + 10 * speed)
        frac = bucket - int(bucket)
        base = tuple(round(c * 0.2) for c in colors[-1])
        out = []
        for i in range(n):
            now_ = _hash01(i, int(bucket)) > 0.88
            nxt = _hash01(i, int(bucket) + 1) > 0.88
            level = (1 - frac) * now_ + frac * nxt
            out.append(_lerp(base, colors[i % max(1, len(colors) - 1)], level))
    elif effect == "snowfall":
        # One sequence, two faces: light guides (strips, strimers) show streaks falling from LED 0 to the
        # last LED; rings (fans, pump) swell softly on the same beat. It repeats exactly every loop_seconds,
        # the screen video's loop length, so the screen and the lights stay in step.
        loop = float(spec.get("loop_seconds", 20.0))
        white, tint = colors[0], colors[-1]
        floor = float(spec.get("min", 0.07))
        lane = int(spec.get("seed", 0))
        if spec.get("_role", "fans") == "strip":
            fall = 2.6 - 1.9 * speed                         # seconds for a flake to cross the guide
            gap = float(spec.get("gap", 0.9 + 1.4 * (1 - speed)))
            flakes = max(1, round(loop / gap))
            tail = max(2.0, n * float(spec.get("tail", 0.28)))
            level = [floor] * n
            for k in range(flakes):
                start = (k + _hash01(k, 31 + lane * 7)) * loop / flakes
                dur = fall * (0.75 + 0.5 * _hash01(k, 57 + lane * 13))
                head = ((t - start) % loop) / dur * (n + tail) - 1.0
                if head > n + tail:
                    continue
                bright = 0.55 + 0.45 * _hash01(k, 91 + lane * 3)
                for i in range(max(0, int(head - tail)), min(n, int(head) + 2)):
                    d = head - i
                    v = (1 - d / tail) ** 2 if d >= 0 else max(0.0, 1 + d)
                    level[i] = max(level[i], floor + (1 - floor) * bright * v)
            out = [tuple(round(c * v) for c in _lerp(tint, white, v)) for v in level]   # dim guide, bright flake
        else:
            beats = snow_pulses(loop, float(spec.get("pulse_seconds", 4.0)))
            x = (t % loop) / loop * beats
            swell = pulse_shape(x)
            base = float(spec.get("fan_min", 0.22))
            out = []
            for i in range(n):                               # a light shimmer so the ring is not flat
                tw = 0.92 + 0.08 * math.sin(TAU_ * (i / n * 2 + t / 6.0) + lane)
                v = (base + (1 - base) * swell) * tw
                out.append(tuple(round(c * v) for c in _lerp(tint, white, 0.35 + 0.65 * swell)))
    elif effect == "screen":
        if not screen:
            out = [_palette(colors, i / n) for i in range(n)]
        else:
            out = [_lerp(screen[min(len(screen) - 1, int(i / n * len(screen)))],
                         screen[min(len(screen) - 1, int(i / n * len(screen)) + 1)],
                         (i / n * len(screen)) % 1.0) for i in range(n)]
    else:
        raise ValueError(f"unknown lighting effect {effect!r}")
    if strimer:
        levels = strimer_levels(effect, n, t, speed, spec)
        if levels is not None:
            out = [tuple(round(c * v) for c in px) for px, v in zip(out, levels)]
    if cycle_s > 0:
        spread = float(spec.get("hue_spread", 0.2))           # share of the wheel shown along one part at a time
        at = t / cycle_s
        out = [tuple(round(c * max(px) / 255) for c in _hue(at + spread * i / n)) for i, px in enumerate(out)]
    level = float(spec.get("brightness", 1.0))
    if level < 1.0:
        out = [tuple(round(c * level) for c in px) for px in out]
    return out


# Bench aid: one colour per zone, so the builder can see which header feeds which part.
IDENT = [("red", (255, 0, 0)), ("green", (0, 255, 0)), ("blue", (0, 0, 255)), ("yellow", (255, 190, 0)),
         ("pink", (255, 0, 160)), ("cyan", (0, 220, 255)), ("orange", (255, 90, 0)), ("purple", (140, 0, 255))]


def identify_colors(index: int, n: int, t: float) -> list[Color]:
    """The zone's own colour, dimmed, with a white dot running from LED 0 to the last LED every 4 seconds.

    The dot shows which way the LEDs are numbered; where it vanishes early, the real part has fewer LEDs.
    """
    base = tuple(round(c * 0.3) for c in IDENT[index % len(IDENT)][1])
    out = [base] * n
    head = int((t % 4.0) / 4.0 * n)
    for i in range(max(0, head - 1), min(n, head + 1)):
        out[i] = (255, 255, 255)
    return out


RULER = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]      # 10 LEDs red, 10 green, 10 blue, and round again
TEST_INTRO, TEST_IDENT, TEST_PER_ZONE, TEST_OUTRO = 3.0, 12.0, 8.0, 2.0


def test_seconds(zones: int) -> float:
    return TEST_INTRO + TEST_IDENT + TEST_PER_ZONE * zones + TEST_OUTRO


def test_colors(index: int, n: int, t: float, zones: int) -> list[Color] | None:
    """A bench sequence made to be filmed. None once it is over.

    0-3 s    three white flashes on everything: the start marker
    3-15 s   every zone in its own colour with the running dot (see identify_colors)
    then 8 s per zone, the others dark: 4 s solid white, then 4 s as a ruler of 10-LED blocks
             (red, green, blue, repeating; LED 0 stays white) so counts and direction can be read off
    last 2 s two white flashes: the end marker
    """
    off, white = [(0, 0, 0)] * n, [(255, 255, 255)] * n
    if t < 0 or t >= test_seconds(zones):
        return None
    if t < TEST_INTRO:
        return white if (t % 1.0) < 0.5 else off
    t -= TEST_INTRO
    if t < TEST_IDENT:
        return identify_colors(index, n, t)
    t -= TEST_IDENT
    if t < TEST_PER_ZONE * zones:
        if int(t // TEST_PER_ZONE) != index:
            return off
        if t % TEST_PER_ZONE < TEST_PER_ZONE / 2:
            return white
        out = [RULER[(i // 10) % 3] for i in range(n)]
        out[0] = (255, 255, 255)
        return out
    t -= TEST_PER_ZONE * zones
    return white if (t % 1.0) < 0.5 else off


def balance(colors: list[Color], wb: tuple[float, float, float]) -> list[Color]:
    """Per-build white balance: ARGB LEDs run blue, which shows badly in a white case."""
    return [(min(255, round(r * wb[0])), min(255, round(g * wb[1])), min(255, round(b * wb[2]))) for r, g, b in colors]


ORDERS = {"rgb": (0, 1, 2), "grb": (1, 0, 2), "rbg": (0, 2, 1), "bgr": (2, 1, 0), "brg": (2, 0, 1), "gbr": (1, 2, 0)}


def reorder(colors: list[Color], order: str) -> list[Color]:
    """Colours as a controller wants them when it sends the three channels in another order than RGB.

    Seen on an ASRock B860 (2026-12-12): driven light by light, its addressable headers show red and green
    exchanged after any restart of the PC (green came out pink, pink came out teal), whatever OpenRGB's own
    RGSwap setting says; the board's own effects are not affected. "order": "grb" in the build profile, for
    the whole board or for one header, sends them exchanged so the lights show what the theme asked for.
    """
    pick = ORDERS.get(str(order or "rgb").lower())
    if not pick or pick == (0, 1, 2):
        return colors
    return [(c[pick[0]], c[pick[1]], c[pick[2]]) for c in colors]


SETTLE_YOUNG = 90.0     # a lighting server younger than this, when the agent first connects, started with Windows


def server_age() -> float | None:
    """Seconds since the lighting server (OpenRGB) started on this PC; None when that cannot be told."""
    try:
        import psutil
        born = [p.info["create_time"] for p in psutil.process_iter(["name", "create_time"])
                if (p.info["name"] or "").lower() == "openrgb.exe"]
        return time.time() - max(born) if born else None
    except Exception:
        return None


def plain(colors: list[Color]) -> list[Color]:
    """The same brightness as a warm white with red equal to green: it looks the same whichever way round a
    board passes red and green on."""
    out = []
    for r, g, b in colors:
        v = max(r, g, b)
        out.append((round(v * 0.94), round(v * 0.94), round(v * 0.72)))
    return out


def zone_parts(zone: dict, leds: int) -> list[dict]:
    """What hangs on one header, in light order. A build profile may split a header into "parts"
    (fans first, a strimer after them on the same hub); without that the whole header is one part."""
    listed = zone.get("parts")
    out = []
    for p in listed or [zone]:
        role = p.get("role", zone.get("role", "fans"))
        start = max(0, int(p.get("start", 0))) if listed else 0
        count = max(0, min(int(p.get("leds") or leds) if listed else leds, leds - start))
        if role == "skip" or count == 0:
            continue
        snake = p.get("serpentine")                           # guides fold back and forth; fan rings do not
        out.append({"start": start, "leds": count, "role": role, "lanes": int(p.get("lanes") or 1),
                    "serpentine": role == "strip" if snake is None else bool(snake),
                    "reverse": bool(p.get("reverse")) if listed else False})
    return out


def zone_spec(lighting: dict, role: str) -> dict:
    """A role's settings: the theme's base lighting with that role's overrides on top."""
    spec = {k: v for k, v in lighting.items() if k != "zones"}
    spec.update((lighting.get("zones") or {}).get(role) or {})
    spec["_role"] = role
    return spec


def lane_colors(spec: dict, leds: int, lanes: int, t: float, screen: list[Color] | None = None,
                serpentine: bool = True) -> list[Color]:
    """Colours for a zone made of side-by-side light guides wired as one chain (a strimer).

    Each guide gets its own run of the effect (its own flakes), then the guides are laid end to end in
    chain order; with serpentine wiring every second guide runs backwards.
    """
    lanes = max(1, min(int(lanes or 1), leds))
    if lanes == 1:
        return render_effect(spec, leds, t, screen)
    per, extra = divmod(leds, lanes)
    out: list[Color] = []
    for k in range(lanes):
        part = render_effect({**spec, "seed": k, "_lane": k, "_lanes": lanes}, per + (1 if k < extra else 0), t, screen)
        out += part[::-1] if serpentine and k % 2 else part
    return out


# Some motherboard controllers cannot be given a colour per light: they only run their own effects in one
# colour (seen on an ASRock B860 board, 2026-12-11). For those, each theme effect maps to the nearest one.
# The board's moving effects (Scan, Stack, Spring) are a streak on a dark base; Cram was the one that stayed
# lit in the bench film, so everything that moves maps to it. A build can remap with "board_map".
BOARD_EFFECTS = {"off": "Off", "static": "Static", "gradient": "Static", "screen": "Static", "breathing": "Breathing",
                 "sparkle": "Breathing", "pulse": "Breathing", "rotate": "Cram", "wave": "Cram", "chase": "Cram", "snowfall": "Cram",
                 "meadow": "Cram"}


BOARD = "board:"          # an effect named "board:Wave" is the board's own effect of that name, chosen by the owner


def board_preview(spec: dict) -> dict:
    """A drawable stand-in for one of the board's own effects, for the app's preview only.

    The board runs these itself, so this is a likeness: names are Gigabyte RGB Fusion 2's and ASRock's.
    """
    name = str(spec.get("effect", ""))[len(BOARD):].lower()
    out = {k: v for k, v in spec.items() if k not in ("effect", "hue_cycle", "min", "rest", "cycle")}
    if name in ("breathing",):
        out.update(effect="breathing", min=0.0, rest=0.0, cycle=False)
    elif name in ("flashing", "double flash", "spring", "stack"):
        out.update(effect="pulse", min=0.0)
    elif name in ("color cycle", "spectrum"):
        out.update(effect="static", hue_cycle=4 + 8 * (1 - float(spec.get("speed", 0.3))))
    elif name.startswith("wave") or name in ("rainbow", "cram", "scan"):
        out.update(effect="rotate" if name in ("cram", "scan") else "static", hue_cycle=3 + 6 * (1 - float(spec.get("speed", 0.3))))
        if name in ("cram", "scan"):
            out.pop("hue_cycle")
    elif name in ("random",):
        out.update(effect="sparkle", hue_cycle=3)
    else:
        out.update(effect="static")
    return out


def board_plan(lighting: dict, wb: tuple[float, float, float] = (1.0, 1.0, 1.0),
               board_map: dict | None = None) -> tuple[str, Color, float]:
    """(board effect name, colour, speed 0..1) for a theme on a board that only runs its own effects."""
    own = lighting.get("board") or {}
    effect = str(lighting.get("effect", "static"))
    if effect == "off":                      # black Static is off on a board that has no Off effect
        return (board_map or {}).get("off", BOARD_EFFECTS["off"]), (0, 0, 0), 0.0
    if effect.startswith(BOARD):
        name = effect[len(BOARD):]
    else:
        name = own.get("effect") or ((board_map or {}).get("hue_cycle", "Spectrum") if lighting.get("hue_cycle") else None) \
            or (board_map or {}).get(effect) or BOARD_EFFECTS.get(effect, "Static")
    color = rgb(own.get("color") or (lighting.get("colors") or ["#FFFFFF"])[0])
    level = max(0.0, min(1.0, float(lighting.get("brightness", 1.0))))
    color = balance([tuple(round(c * level) for c in color)], wb)[0]
    speed = max(0.0, min(1.0, float(own.get("speed", lighting.get("speed", 0.3)))))
    return name, color, speed


def with_choice(lighting: dict, effect: str | None = None, speed: float | None = None,
                color: str | None = None) -> dict:
    """A theme's lighting with the owner's own effect, speed and colour on top.

    color is "#RRGGBB", or "rainbow" for the RGB colour cycle; None keeps the theme's own colour.
    """
    out = dict(lighting)
    if color == "rainbow":
        out["hue_cycle"] = float(out.get("hue_cycle") or 12)
    elif color:
        out["colors"] = [color]
        out.pop("hue_cycle", None)
        if isinstance(out.get("zones"), dict):               # one colour for the whole rig
            out["zones"] = {k: {a: b for a, b in v.items() if a not in ("colors", "hue_cycle")} for k, v in out["zones"].items()}
        if isinstance(out.get("board"), dict):
            out["board"] = {k: v for k, v in out["board"].items() if k != "color"}
    if effect in CHOICES or (effect or "").startswith(BOARD):
        out["effect"] = effect
        for key in ("zones", "board", "min", "cycle"):       # a theme's fine-tuning belongs to its own effect
            out.pop(key, None)
        out["cycle"] = False
    if speed is not None:
        out["speed"] = max(0.0, min(1.0, float(speed)))
        if isinstance(out.get("board"), dict):
            out["board"] = {k: v for k, v in out["board"].items() if k != "speed"}
    return out


# --------------------------------------------------------------------------
# Backends
# --------------------------------------------------------------------------
class SimLighting:
    """Records what would be sent. Used by tests and by `rigtheme run --sim`."""

    def __init__(self, zones: list[dict] | None = None):
        self._zones = zones or [{"device": "Sim Board", "zone": "ARGB 1", "leds": 24},
                                {"device": "Sim Board", "zone": "ARGB 2", "leds": 60}]
        self.sent: dict[int, list[Color]] = {}
        self.writes = 0
        self.direct = True
        self.board: list[tuple[str, Color, float]] = []
        self.modes = [{"name": "Static", "color": True, "speed": False},
                      {"name": "Breathing", "color": True, "speed": True},
                      {"name": "Color Cycle", "color": False, "speed": True}]

    def board_effect(self, name: str, color: Color, speed: float) -> None:
        self.board.append((name, color, speed))

    def board_modes(self) -> list[dict]:
        return [dict(m) for m in self.modes]

    def size_headers(self, leds: int) -> list[str]:
        sized = []
        for z in self._zones:
            if not z["leds"] and not z.get("single"):
                z["leds"] = leds
                sized.append(f"{z['device']} {z['zone']}")
        return sized

    def connect(self) -> None:
        pass

    def inventory(self) -> list[dict]:
        out: dict[str, dict] = {}
        for z in self._zones:
            d = out.setdefault(z["device"], {"device": z["device"], "type": z.get("type", "MOTHERBOARD"), "zones": []})
            d["zones"].append({"zone": z["zone"], "leds": z["leds"], "header": not z.get("single")})
        return list(out.values())

    def zones(self) -> list[dict]:
        return [dict(z) for z in self._zones]

    def resize(self, index: int, leds: int) -> None:
        self._zones[index]["leds"] = leds

    def set_zone(self, index: int, colors: list[Color]) -> None:
        self.sent[index] = colors
        self.writes += 1

    def set_frame(self, frame: dict[int, list[Color]]) -> None:
        self.sent.update(frame)
        self.frames = getattr(self, "frames", 0) + 1

    def close(self) -> None:
        pass


class OpenRGBLighting:
    """Talks to a running OpenRGB SDK server. NOT YET RUN AGAINST A REAL SERVER."""

    def __init__(self, host: str = "127.0.0.1", port: int = 6742):
        self.host, self.port = host, port
        self.client = None
        self._flat: list = []
        self._held: dict[int, list[Color]] = {}
        self.direct = True                   # False: the board only runs its own effects, never switch it to Direct

    def connect(self) -> None:
        from openrgb import OpenRGBClient
        self.client = OpenRGBClient(self.host, self.port, name="RigTheme")
        self._seen = list(self.client.devices)
        self._flat = []
        for dev in self.client.devices:
            if self.direct:
                try:
                    dev.set_mode("direct")   # per-LED control; boards without it keep their own mode
                except Exception:
                    pass
            for zone in dev.zones:
                self._flat.append((dev, zone))

    def board_effect(self, name: str, color: Color, speed: float) -> None:
        """Start one of the board's own effects on every device. speed 0..1, 1 is fastest.

        An effect takes its colour from the steady colour showing when it starts, so that goes first.
        """
        from openrgb.utils import RGBColor
        for dev in self.client.devices:
            modes = {m.name.lower(): m for m in dev.modes}
            steady = modes.get("static")
            if steady is not None:
                self._own_color(steady, color)
                dev.set_mode(steady)
                time.sleep(0.15)
                dev.set_color(RGBColor(*color))
                time.sleep(0.3)
            mode = modes.get(name.lower())
            if mode is None or mode is steady:
                continue
            if mode.speed is not None and mode.speed_min is not None and mode.speed_max is not None:
                mode.speed = round(mode.speed_min + speed * (mode.speed_max - mode.speed_min))   # min is the slow end
            self._own_color(mode, color)
            dev.set_mode(mode)

    @staticmethod
    def _own_color(mode, color: Color) -> None:
        """Give a mode the colour when it keeps one of its own instead of the lights' colours.

        Gigabyte's RGB Fusion 2 controller does this for Static, Breathing, Flashing and Double Flash; there the
        steady colour set beforehand is not what the effect shows.
        """
        from openrgb.utils import ModeColors, RGBColor
        if getattr(mode, "color_mode", None) == ModeColors.MODE_SPECIFIC and mode.colors is not None:
            n = max(1, len(mode.colors), mode.colors_min or 0)
            mode.colors = [RGBColor(*color)] * (min(n, mode.colors_max) if mode.colors_max else n)

    def size_headers(self, leds: int) -> list[str]:
        """Give every addressable header that reports no lights a length. Returns the zones that took it.

        Gigabyte's RGB Fusion 2 starts its ARGB headers (D_LED1, D_LED2) at 0 lights, and OpenRGB sends one of the
        board's own effects only to a header with lights: fans on it would stay dark. A length longer than the
        chain is harmless for the board's effects; a shorter one leaves the lights past it dark.
        """
        from openrgb.utils import ZoneType
        sized = []
        for dev, zone in self._flat:
            if zone.type == ZoneType.LINEAR and not zone.leds:
                zone.resize(leds)                    # re-reads the zone: a size the server refuses stays 0
                if zone.leds:
                    sized.append(f"{dev.name} {zone.name}")
        return sized

    def board_modes(self) -> list[dict]:
        """The motherboard's own effects, for the owner's app: [{"name", "color", "speed"}].

        Taken from the motherboard (the first device if none says it is one). Direct is RigTheme's own way of
        drawing, and Off is the power button, so neither is offered.
        """
        from openrgb.utils import DeviceType, ModeColors
        devs = list(self.client.devices) if self.client else []
        board = next((d for d in devs if d.type == DeviceType.MOTHERBOARD), devs[0] if devs else None)
        if board is None:
            return []
        out = []
        for m in board.modes:
            if m.name.lower() in ("direct", "off"):
                continue
            out.append({"name": m.name, "color": m.color_mode in (ModeColors.MODE_SPECIFIC, ModeColors.PER_LED),
                        "speed": m.speed is not None and m.speed_min is not None and m.speed_min != m.speed_max})
        return out

    def changed(self) -> bool:
        """True when the server's devices are no longer the ones this connection was built on.

        OpenRGB scans again when something is plugged in, taken out or reset. Its list then has a new order (a
        mouse can land in front of the motherboard), and everything addressed by position goes to the wrong device.
        """
        self.client.comms.requestDeviceNum()          # also reads a waiting "device list updated" notice
        now = self.client.devices
        return len(now) != len(self._seen) or any(a is not b for a, b in zip(now, self._seen))

    def inventory(self) -> list[dict]:
        """Every light device the server found: [{"device", "type", "zones": [{"zone", "leds", "header"}]}].
        "type" is the server's own word (MOTHERBOARD, DRAM, GPU, COOLER, LEDSTRIP...); "header" marks a zone
        whose length can be set, which is what a light header on a motherboard or a hub is."""
        from openrgb.utils import ZoneType
        out = []
        for dev in (self.client.devices if self.client else []):
            out.append({"device": dev.name, "type": getattr(getattr(dev, "type", None), "name", "UNKNOWN"),
                        "zones": [{"zone": z.name, "leds": len(z.leds), "header": z.type == ZoneType.LINEAR} for z in dev.zones]})
        return out

    def zones(self) -> list[dict]:
        return [{"device": dev.name, "zone": zone.name, "leds": len(zone.leds)} for dev, zone in self._flat]

    def resize(self, index: int, leds: int) -> None:
        self._flat[index][1].resize(leds)

    def set_zone(self, index: int, colors: list[Color]) -> None:
        from openrgb.utils import RGBColor
        self._flat[index][1].set_colors([RGBColor(*c) for c in colors], fast=True)

    def set_frame(self, frame: dict[int, list[Color]]) -> None:
        """Every light of every device in one write per device ({zone index: colours}).

        Some controllers (ASRock Polychrome USB) only take a colour per light this way; written zone by zone
        they fall back to one colour per header. Zones left out of the frame keep what they showed last.
        """
        from openrgb.utils import RGBColor
        index = 0
        for dev in self.client.devices:
            colors, wanted = [], False
            for zone in dev.zones:
                n = len(zone.leds)
                part = frame.get(index)
                if part is not None:
                    wanted = True
                    self._held[index] = part = (list(part) + [(0, 0, 0)] * n)[:n]
                else:
                    part = (self._held.get(index) or [(0, 0, 0)] * n)[:n]
                    part += [(0, 0, 0)] * (n - len(part))
                colors += part
                index += 1
            if wanted:
                dev.set_colors([RGBColor(*c) for c in colors], fast=True)

    def close(self) -> None:
        try:
            if self.client:
                self.client.disconnect()
        except Exception:
            pass
        self.client = None


# Boards whose controller takes a colour per light only when the whole board goes out in one write
# (ASRock Polychrome USB, proven on a B860 on 2026-12-12). Zone-by-zone writes there give one colour a header.
# A build profile overrides this with "frames": "device" or "zone".
WHOLE_FRAME_BOARDS = ("asrock",)
WHOLE_FRAME_FPS = 12.0
# Lights given to an addressable header that reports none, on boards that run their own effects (Gigabyte starts
# its ARGB headers at 0). Enough for a chain of about six fans; a build profile changes it with "header_leds".
HEADER_LEDS = 120
DEVICE_CHECK_SECONDS = 3.0             # how often the agent asks the server whether its devices are still the same      # what that controller keeps up with over USB


class LightingRunner:
    """Keeps every lighting zone showing the active theme, reconnecting as needed."""

    def __init__(self, backend, fps: float = 30.0, log=print):
        self.backend, self.fps, self.log = backend, fps, log
        self.lighting: dict = {}
        self.profile: dict = {}
        self.screen: list[Color] | None = None       # set by the LCD loop for screen-synced themes
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._plan: list[dict] = []
        self._dirty = True
        self.connected = False
        self.epoch = time.monotonic()                # effect time zero; the screen restarts it with its video
        self.identify = False                        # bench aid: every zone in its own colour
        self.test_at = 0.0                           # bench aid: wall-clock start of the filmed test sequence
        self.hold = False                            # leave the lights to whatever else is driving them
        self._board: tuple | None = None             # the board effect last sent, on boards that only run their own
        self._whole_default = False                  # this board is one of WHOLE_FRAME_BOARDS (set with the plan)
        self._order: dict[int, str] = {}             # zone index -> channel order, for zones the build profile lists
        self.server_age = server_age                 # a test puts its own clock here
        self._connects = 0
        self._settle_until = 0.0                     # until then every colour goes out as plain white (boot_settle)
        self.modes: list[dict] = []                  # the board's own effects, read on connect (board_effects only)
        self.found: list[dict] = []                  # every light device the server reported at the last connection
        self.sized: list[str] = []                   # light headers that reported no lights and were given a length

    def sync(self) -> None:
        """Start the effect clock again, called when a screen starts its loop, so both run together."""
        self.epoch = time.monotonic()

    def set_theme(self, lighting: dict, profile: dict | None = None) -> None:
        self.lighting, self.profile, self._dirty = lighting or {}, profile or {}, True

    @property
    def board_effects(self) -> bool:
        """This build's controller only runs its own effects (set in the build profile)."""
        return bool(self.profile.get("board_effects"))

    @property
    def whole_frames(self) -> bool:
        """This build's controller takes per-light colours only as one write for the whole board."""
        mode = self.profile.get("frames")            # "device", "zone", or unset: decided by the board's name
        return mode == "device" if mode else self._whole_default

    @property
    def rate(self) -> float:
        """Frames a second. A build can lower it: whole-board writes over USB are slow on some controllers."""
        try:
            own = self.profile.get("fps") or (WHOLE_FRAME_FPS if self.whole_frames else self.fps)
            return max(1.0, min(60.0, float(own)))
        except (TypeError, ValueError):
            return self.fps

    def _size_headers(self) -> None:
        """Before the board's own effects start: headers with no lights set would never show them."""
        try:
            n = int(self.profile.get("header_leds", HEADER_LEDS))
        except (TypeError, ValueError):
            n = HEADER_LEDS
        if n <= 0:
            return
        try:
            sized = self.backend.size_headers(n)
        except Exception as e:
            self.log(f"lighting: could not set the light headers' length ({e})")
            return
        self.sized = sized
        if sized:
            self.log(f"lighting: {', '.join(sized)} had no lights set; each now drives {n}")

    def _survey(self) -> None:
        """At every new connection: note every light device the server found, and give a length to light
        headers that report none. A header set to 0 lights stays dark whatever is plugged into it. That is
        done with the board's own effects, and on a PC with no light map of its zones; a light map's own
        counts are left exactly as the bench set them."""
        try:
            self.found = self.backend.inventory()
            self.log("lighting: found " + ("; ".join(d["device"] for d in self.found) or "no light device"))
        except Exception as e:
            self.found = []
            self.log(f"lighting: could not list the light devices ({e})")
        self.sized = []
        if self.board_effects or not self.profile.get("zones"):
            self._size_headers()
            self._dirty = True

    def _build_plan(self) -> None:
        mapped = {(z.get("device"), z.get("zone")): z for z in (self.profile.get("zones") or [])}
        self._plan = []
        self._order = {}
        zones = self.backend.zones()
        self._whole_default = any(str(z.get("device", "")).lower().startswith(WHOLE_FRAME_BOARDS) for z in zones)
        for i, z in enumerate(zones):
            m = mapped.get((z["device"], z["zone"]))
            if m is not None:                      # a listed header: its own order, else the board's
                self._order[i] = str(m.get("order") or self.profile.get("order") or "rgb")
            if (mapped and m is None) or (m or {}).get("role") == "skip":
                continue                          # a profile exists and leaves this zone alone
            leds = z["leds"]
            if m and m.get("leds") and int(m["leds"]) != leds:
                try:
                    self.backend.resize(i, int(m["leds"]))
                    leds = int(m["leds"])
                except Exception as e:
                    self.log(f"lighting: could not resize {z['zone']}: {e}")
            if leds > 0:
                self._plan.append({"index": i, "leds": leds, "role": (m or {}).get("role", "fans"),
                                   "reverse": bool((m or {}).get("reverse")), "last": None,
                                   "parts": zone_parts(m or {}, leds)})
        self._dirty = False

    def step(self, t: float) -> None:
        if self.board_effects:                       # the board animates by itself: one command per change
            want = board_plan(self.lighting, tuple(self.profile.get("white_balance") or (1.0, 1.0, 1.0)),
                              self.profile.get("board_map"))
            if want != self._board:
                self.backend.board_effect(*want)
                self._board = want
                self.log(f"lighting: board effect {want[0]}, colour {want[1]}, speed {want[2]:.2f}")
            self._dirty = False
            return
        if self._settle_until and time.monotonic() >= self._settle_until:
            self._settle_until, self._dirty = 0.0, True          # steady looks are written once: write them again
            self.log("lighting: no restart of the lighting server seen; theme colours from now on")
        if self._dirty:
            self._build_plan()
        if self.test_at:
            zones = [z for z in self.backend.zones()]
            frames = [test_colors(i, z["leds"], time.time() - self.test_at, len(zones)) for i, z in enumerate(zones)]
            if time.time() < self.test_at:           # armed, not started: keep showing the theme
                pass
            elif any(f is not None for f in frames):
                self._write({i: f for i, f in enumerate(frames) if f})
                for z in self._plan:
                    z["last"] = None
                return
            else:
                self.test_at = 0.0
                self.sync()                          # the theme starts fresh after the test
        if self.identify:
            self._write({i: identify_colors(i, z["leds"], t) for i, z in enumerate(self.backend.zones())
                         if z["leds"] > 0})
            for z in self._plan:
                z["last"] = None                     # repaint the theme when identify ends
            return
        wb = tuple(self.profile.get("white_balance") or (1.0, 1.0, 1.0))
        frame: dict[int, list[Color]] = {}
        for z in self._plan:
            colors = [(0, 0, 0)] * z["leds"]
            for k, p in enumerate(z["parts"]):            # usually one part: the whole header
                spec = zone_spec(self.lighting, p["role"])
                spec.setdefault("seed", z["index"] + 31 * k)      # zones do not all show the same flakes
                part = lane_colors(spec, p["leds"], p["lanes"], t, self.screen, p["serpentine"])
                if p["reverse"]:
                    part = part[::-1]
                colors[p["start"]:p["start"] + p["leds"]] = part
            if z["reverse"]:
                colors = colors[::-1]
            if wb != (1.0, 1.0, 1.0):
                colors = balance(colors, wb)
            if colors != z["last"]:               # a static theme writes once, not 30 times a second
                frame[z["index"]] = colors
                z["last"] = colors
        self._write(frame)

    def _on_connect(self) -> None:
        """Called at every new connection to the lighting server.

        ASRock B860, 2026-12-12: after every restart of the PC the lighting server that starts with Windows leaves
        the board showing red and green exchanged, until the server is restarted once (the installer's wake task
        does that 30 s after sign-in). A build profile with "boot_settle": seconds shows plain white from the
        first connection to a just-started server until that restart, so the wrong colours are never seen.
        """
        self._connects += 1
        if self._settle_until:
            self._settle_until = 0.0
            self.log("lighting: the lighting server restarted; theme colours from now on")
            return
        try:
            wait = float(self.profile.get("boot_settle") or 0)
        except (TypeError, ValueError):
            wait = 0.0
        if self._connects == 1 and wait > 0 and not self.board_effects:
            age = self.server_age()
            if age is not None and age < SETTLE_YOUNG:
                self._settle_until = time.monotonic() + wait
                self.log(f"lighting: the lighting server has just started; plain white until it restarts (at most {wait:.0f} s)")

    def _write(self, frame: dict[int, list[Color]]) -> None:
        if not frame:
            return
        if self._settle_until:
            frame = {i: plain(c) for i, c in frame.items()}
        if self._order:                           # last step before the wire, so the bench tests are corrected too
            frame = {i: reorder(c, self._order.get(i, "rgb")) for i, c in frame.items()}
        if self.whole_frames:                     # this controller wants the whole board in one write
            self.backend.set_frame(frame)
        else:
            for index, colors in frame.items():
                self.backend.set_zone(index, colors)

    def _loop(self) -> None:
        self._look_at = 0.0
        while not self._stop.is_set():
            if self.hold:                            # hands off: no connection, no frames
                if self.connected:
                    self.backend.close()
                    self.connected = False
                    self.log("lighting: on hold, the lights are left alone")
                self._stop.wait(1.0)
                continue
            if self.connected and self.backend.direct == self.board_effects:
                self.backend.close()                 # the build profile changed how this board is driven
                self.connected = False
            if not self.connected:
                try:
                    self.backend.direct = not self.board_effects
                    self.backend.connect()
                    self.connected, self._dirty, self._board = True, True, None
                    self._on_connect()
                    self.log(f"lighting: connected, {len(self.backend.zones())} zone(s)")
                    self._survey()
                    if self.board_effects:
                        try:
                            self.modes = self.backend.board_modes()
                            self.log("lighting: the board's own effects: " + ", ".join(m["name"] for m in self.modes))
                        except Exception as e:
                            self.log(f"lighting: could not read the board's effects ({e})")
                except Exception as e:
                    self.log(f"lighting: OpenRGB not reachable ({e.__class__.__name__}); retrying in 10 s")
                    self._stop.wait(10)
                    continue
            try:
                if time.monotonic() >= self._look_at:        # every few seconds: are the devices still the same?
                    self._look_at = time.monotonic() + DEVICE_CHECK_SECONDS
                    look = getattr(self.backend, "changed", None)
                    if look and look():
                        self.log("lighting: the lighting devices changed (something was plugged in or reset); starting over")
                        self.backend.close()
                        self.connected = False
                        continue
                self.step(time.monotonic() - self.epoch)
            except Exception as e:
                self.log(f"lighting: lost connection ({e}); reconnecting")
                self.backend.close()
                self.connected = False
                continue
            self._stop.wait(1.0 / self.rate)

    def start(self) -> "LightingRunner":
        self._thread = threading.Thread(target=self._loop, name="lighting", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self.backend.close()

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
import copy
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
# The styles the owner's app offers. "cycle" and "rainbow" bring their own colours (asked for 2026-12-14).
CHOICES = ("breathing", "pulse", "static", "rotate", "cycle", "rainbow", "stream", "stream2", "streamout")
# The Stream family (owner, 2026-12-21: "convert these into new effects. single color stream. dual color stream,
# stream while outside is fixe"): "stream" in the look's one colour, "stream2" with a second colour taking turns,
# "streamout" both colours inside the case while the parts marked outside it (looks._part "outside") hold the second.
TWO_COLORS = ("stream2", "streamout")
OWN_COLOURS = ("cycle", "rainbow")                        # of those, the ones that show the colour wheel, not the look's colour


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


STREAM_GAP = 6           # lights from one streak to the next: a 12-light fan ring carries two
STREAM_RING = 12         # the lights of a usual fan ring: streaks cross every part at this many rings a second


def _stream(colors: list[Color], n: int, t: float, speed: float, spec: dict) -> list[Color]:
    """Streaks of the look's colours flowing along the lights, from the first light to the last: down a light bar
    or a strip, round a fan ring. Asked for by the owner on 2026-12-21: "a streaming effect when it looks like lights
    are moving down the strip ... and fans should do something similar in a circle".

    Every part runs at the same pace in lights a second and the same gap between streaks, worked out from the one
    clock, so a strip and the fans next to it flow together. A ring of n lights holds a whole number of streaks, so
    the flow joins up round the circle. A part shorter than the gap (a memory stick's five lights) is too short for
    streaks: one slow wave of the first colour moves along it instead, sections fading smoothly from lit to dark and
    back, once along the stick for every two turns of a 12-light ring. The owner asked for the memory to stream too,
    then, seeing streaks on it: "we need a smooth cycle of sections of the ram's light transitioning from lit to not
    lit, not ranom lights turning on an off" (2026-12-21). A single light (one of the board's own) glows in the first
    colour, rising a little each time a streak would pass."""
    per_s = (0.2 + 1.3 * speed) * STREAM_RING                 # lights a second
    floor = float(spec.get("min", 0.06))
    base = tuple(round(c * floor) for c in colors[0])
    if n < 2:
        k = 0.5 + 0.5 * math.cos(TAU_ * t * per_s / STREAM_GAP)
        return [tuple(round(c * (0.8 + 0.2 * k)) for c in colors[0])] * n
    if n < STREAM_GAP:
        turns = float(spec.get("stick_turns", 2))             # once along the stick every two turns of a ring
        phase = t * per_s / (turns * STREAM_RING)
        blend = spec.get("stick", "blend") != "alternate" and len(colors) > 1   # the owner's pick (2026-12-21): "the second is the way to go"
        out = []
        for i in range(n):
            u = phase - i / (2 * n)
            k = (0.5 + 0.5 * math.cos(TAU_ * u)) ** 2         # half the stick lit, fading, moving on
            if blend:                                         # the lit part in the first colour, the rest the second,
                # Never a mix: the first colour for half the wave, the second for the other half. Any red-blue mix
                # read as pink on the LEDs (2026-12-21). Where they change over the light dims gently, in a fixed
                # time whatever the pace, to a low glow and changes colour there: a quick dip to dark read as
                # "abit rough".
                own = colors[0] if math.cos(TAU_ * u) >= 0 else colors[-1]
                x = (u - 0.25) % 0.5                          # the changes are at a quarter and three quarters
                seconds = min(x, 0.5 - x) * turns * STREAM_RING / per_s
                low = float(spec.get("stick_floor", 0.2))
                level = low + (1 - low) * _smooth(seconds / float(spec.get("stick_ramp", 0.25)))
                out.append(tuple(round(c * level) for c in own))
            else:                                             # each pass in the next colour, as the streaks are; a
                own = colors[round(u) % len(colors)]          # light changes colour only while it is dark
                out.append(tuple(round(c * k) for c in own))
        return out
    gap = n / max(1, round(n / STREAM_GAP))
    tail = 0.65 * gap
    head = t * per_s
    out = []
    for i in range(n):
        behind = head - i                                     # how far the flow has gone past this light
        d = behind % gap
        lead = gap - d                                        # the next streak is this close ahead
        v = (1 - d / tail) ** 1.6 if d < tail else 0.0
        if lead < 0.8:                                        # its head comes on smoothly, not with a jump
            v = max(v, (1 - lead / 0.8) * 0.9)
        own = colors[int(math.floor((behind + (0.8 if lead < 0.8 else 0.0)) / gap)) % len(colors)]
        # Only the look's own colours, brighter or dimmer: no white at the head and no first colour under the gap.
        # Mixed colours read wrong on LEDs (2026-12-21: "there is some good red and good blue in between pink and
        # light blue").
        out.append(tuple(round(c * max(v, floor)) for c in own))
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
    elif effect == "cycle":
        # Colour cycle: every light the same colour, drifting round the colour wheel together.
        out = [_hue(t / (40.0 - 34.0 * speed))] * n
    elif effect == "rainbow":
        # Rainbow: the whole colour wheel laid along the part (round a fan, along a guide), travelling.
        lanes = max(1, int(spec.get("_lanes", 1)))
        apart = (int(spec.get("_lane", 0)) % lanes) / lanes * 0.2      # side-by-side guides a little apart: a slant
        shift = t * (0.03 + 0.35 * speed)
        out = [_hue(i / n + apart - shift) for i in range(n)]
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
    elif effect == "stream":
        out = _stream(colors[:1], n, t, speed, spec)
    elif effect in TWO_COLORS:
        out = _stream(colors[:2], n, t, speed, spec)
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
    if cycle_s > 0 and effect not in OWN_COLOURS:             # those two are the colour wheel already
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
        if listed and p.get("own"):                           # a part the owner added (see with_own_parts)
            out[-1]["own"] = p["own"]
            if p.get("outside"):                              # own_part_style reads it: the picture must hold
                out[-1]["outside"] = True                     # what the lights hold (own_run sets it)
    return out


def _driven(row: dict) -> list[tuple[int, int]]:
    """(first, one past the last) light of every run the map drives on one header, in real light positions. A
    header with no count of its own is taken as endless, so a header driven whole covers every light."""
    known = int(row.get("leds") or 0)
    runs = [(p["start"], p["start"] + p["leds"]) for p in zone_parts(row, known or 10 ** 6) if not p.get("own")]
    if row.get("reverse") and known:                          # the header's own "reverse" mirrors them
        span = min(int(row.get("span") or known), known)
        runs = [(span - min(b, span), span - a) if a < span else (a, b) for a, b in runs]
    return runs + [(p["start"], p["start"] + p["leds"]) for p in zone_parts(row, known or 10 ** 6) if p.get("own")]


def with_own_parts(lighting: dict, parts: list, sizes: dict | None = None) -> dict:
    """A build's light map (build.json "lighting") with the parts the owner added merged in (looks.own_parts).
    The map itself is not changed; the agent drives the lights from what comes back and the app draws its
    picture from it, so both agree.

    For each own part, on its (device, zone) header:
    - a header the map leaves out, skips or drives no light on gets a row of its own with just this part;
    - a part wholly inside lights the map already drives changes nothing in "zones" (a hub that repeats one
      signal on several plugs, like the Cougar's header 3): it is there for the picture only;
    - otherwise the part is appended to the header's "parts" (a header driven whole first becomes one part of
      its old length) and the header's "leds" grows to reach the part's last light. "span" keeps the old length:
      the header's own "reverse" mirrors that many lights and no more.
    An appended part is {"role": "fans" (a fan, a cooler) | "strip", "start", "leds", "lanes", "serpentine", "reverse",
    "own": the part's id}. Own parts sit at the light positions the owner counted, whatever the header's
    "reverse" says. With a "picture" list in the map, each own part also gets a picture row.

    A PC with no light map drives every header whole, as fans. One own part must switch nothing off there, not
    on the other headers and not on its own, so the map that comes back says "unmapped": "fans" (headers it does
    not list stay driven whole), and the part's header gets a row with no length of its own: one part for the
    whole header as before, with the own part laid over its lights. "least" is the light the header must reach:
    it keeps the length it has and is only made longer when a part reaches past its end. sizes, {(device, zone):
    lights now}, is for the app's picture: with it such a row also says "leds". The agent leaves it out; the
    runner reads the real length when it drives.

    A board that only runs its own effects ("board_effects") comes back as it is. So does any map when every
    part is a loose one (no device and no header: kept for the app's picture only); loose parts never get a row
    in "zones" or in "picture".
    """
    parts = [p for p in parts or [] if p.get("device") and p.get("zone")]
    if not isinstance(lighting, dict) or not parts or lighting.get("board_effects"):
        return lighting
    out = copy.deepcopy(lighting)
    listed = out.get("zones") if isinstance(out.get("zones"), list) else []
    zones = out["zones"] = [z for z in listed if isinstance(z, dict)]
    bare = not zones                                          # no map of the builder's
    if bare:
        out["unmapped"] = "fans"
    picture = out.get("picture") if isinstance(out.get("picture"), list) else None
    for p in parts:
        start, leds = int(p["start"]), int(p["leds"])
        end = start + leds
        part = own_run(p)
        at = next((i for i, z in enumerate(zones) if (z.get("device"), z.get("zone")) == (p["device"], p["zone"])), None)
        row = zones[at] if at is not None else None
        runs = _driven(row) if row is not None and row.get("role") != "skip" and not bare else []
        if bare:                                              # the header stays whole; the part is laid over its lights
            if row is None:
                row = {"device": p["device"], "zone": p["zone"], "role": "fans", "reverse": False, "least": 0,
                       "parts": [{"role": "fans", "start": 0, "lanes": 1}]}
                zones.append(row)
            laid = [(q["start"], q["start"] + q["leds"]) for q in row["parts"] if q.get("own")]
            if not all(any(a <= i < b for a, b in laid) for i in range(start, end)):
                row["parts"].append(part)
                row["least"] = max(row["least"], end)
            try:
                size = int((sizes or {}).get((p["device"], p["zone"])) or 0)
            except (TypeError, ValueError):
                size = 0
            if size > 0:
                row["leds"] = max(size, row["least"])
        elif not runs:                                        # nothing of the map's on this header: the part alone
            keep = {k: v for k, v in (row or {}).items() if k in ("order",)}
            new = {"device": p["device"], "zone": p["zone"], **keep, "leds": end, "role": part["role"],
                   "reverse": False, "parts": [part]}
            if at is None:
                zones.append(new)
            else:
                zones[at] = new
        elif not all(any(a <= i < b for a, b in runs) for i in range(start, end)):
            known = int(row.get("leds") or 0)
            if not isinstance(row.get("parts"), list) or not row["parts"]:
                whole = {"role": row.get("role", "fans"), "start": 0, "leds": known, "lanes": int(row.get("lanes") or 1)}
                if row.get("serpentine") is not None:
                    whole["serpentine"] = bool(row["serpentine"])
                row["parts"] = [whole]
            if known:
                row.setdefault("span", known)
            row["parts"].append(part)
            row["leds"] = max(known, max(b for _, b in runs if b < 10 ** 6) if any(b < 10 ** 6 for _, b in runs) else 0, end)
        if picture is not None:
            picture.append({"kind": p["kind"], "zone": p["zone"], "start": start, "leds": leds, "lanes": part["lanes"],
                            "fans": _fans(p), "reverse": part["reverse"], "serpentine": part["serpentine"],
                            "name": p.get("name", ""), "device": p["device"], "id": p["id"]})
    return out


def _fans(p: dict) -> int:
    """How many fans one own part is (looks.MOST_FANS): rings sharing its lights evenly, in light order."""
    try:
        return max(1, min(12, int(p.get("fans") or 1))) if p.get("kind") in ("fan", "cooler") else 1
    except (TypeError, ValueError):
        return 1


def own_run(p: dict) -> dict:
    """One own part (looks.own_parts) as a run of a header's lights, the way zone_parts gives them. A part of
    several fans is that many rings: each turns on its own, as a header driven as fans does with its lanes."""
    ring = p["kind"] in ("fan", "cooler")
    per = int(p.get("ring") or 0) if ring else 0              # lights in one ring, where the builder counted them
    rings = max(1, int(p["leds"]) // per) if per else _fans(p)
    return {"role": "fans" if ring else "strip", "start": int(p["start"]), "leds": int(p["leds"]),
            "lanes": rings if ring else int(p.get("lanes") or 1), "serpentine": bool(p.get("serpentine")),
            "reverse": bool(p.get("reverse")), "own": p["id"], **({"outside": True} if p.get("outside") else {})}


def own_part_style(styles: dict, p: dict, lighting: dict | None = None) -> dict | None:
    """The style one own part is drawn in: the owner's for it on this look ("part:<id>"); else, on "Stream, outside
    steady" (streamout), a part outside the case (looks._part "outside") holds the look's second colour; else None:
    it shows what the look shows. p is an own part or its own_run; lighting the look's (effect, colours)."""
    key = p.get("own") or p.get("id")
    mine = (styles or {}).get(PART + str(key)) if key else None
    if mine:
        return mine
    if p.get("outside") and (lighting or {}).get("effect") == "streamout":
        colors = [c for c in (lighting or {}).get("colors") or [] if isinstance(c, str) and c.startswith("#")]
        if colors:
            return {"effect": DRAW + "static", "colors": [colors[1] if len(colors) > 1 else colors[0]]}
    return None


def parts_map(parts: list) -> dict:
    """A light map of the own parts on headers alone, for the app's picture of a board that runs or steps its
    lights whole (with_own_parts leaves such a map as it is): one row for each header a part hangs on, as long as
    its last part reaches, holding just those parts in the order they were added."""
    rows: dict = {}
    for p in parts or []:
        if not (p.get("device") and p.get("zone")):
            continue
        run = own_run(p)
        row = rows.setdefault((p["device"], p["zone"]), {"device": p["device"], "zone": p["zone"], "leds": 0,
                                                         "role": run["role"], "reverse": False, "parts": []})
        row["parts"].append(run)
        row["leds"] = max(row["leds"], run["start"] + run["leds"])
    return {"zones": list(rows.values())}


# The owner's style for one part added on a header ("Bottom fans") is kept with the devices' styles, under this key
# and the part's id (looks.set_device_style). Its lights are drawn by RigTheme on RigTheme's one clock.
PART = "part:"
PART_WORDS = {"fan": "Fan", "cooler": "Cooler", "gpu_strimer": "GPU strimer", "board_strimer": "Motherboard strimer",
              "strip": "Light strip"}


def group_spec(lighting: dict, style: dict | None, rest: dict) -> dict | None:
    """What one own part runs on a look when the owner gave it a style of its own ("part:<id>"), or None: it then
    shows what the lights round it show. rest is the spec those lights are drawn from (the step's on the one clock).

    An effect ("draw:<one of CHOICES>") is RigTheme's pattern at the style's speed and in its colour, else the
    look's; with no effect the part keeps rest and only takes the style's colour and speed. The style's brightness
    (0..100) dims the part on top of the look's own brightness. Rendered at the same moment as everything else, a
    part breathing at the look's speed breathes with it."""
    style = style or {}
    effect = str(style.get("effect") or "")
    name = effect[len(DRAW):] if effect.startswith(DRAW) and effect[len(DRAW):] in CHOICES else None
    colors = [str(c) for c in style.get("colors") or [] if c]
    try:
        speed = max(0.0, min(1.0, float(style["speed"]) / 100)) if style.get("speed") is not None else None
    except (TypeError, ValueError):
        speed = None
    try:
        level = max(0.0, min(1.0, float(style["brightness"]) / 100)) if style.get("brightness") not in (None, "") else None
    except (TypeError, ValueError):
        level = None
    if name is None and not colors and speed is None and level is None:
        return None
    color = colors[0] if colors else None                       # "#RRGGBB", or "rainbow" for the colour cycle
    if name is not None:
        spec = zone_spec(with_choice(lighting, name, speed, color), str(rest.get("_role") or "fans"))
        spec["seed"] = rest.get("seed", 0)
    else:
        spec = with_choice(dict(rest), None, speed, color)
    spec["sweep"] = False
    if level is not None:
        spec["brightness"] = float(spec.get("brightness", 1.0)) * level
    return spec


# ---- the lights of "Add a lit part" in the owner's app (state.json "light_walk") ----
WALK_MODES = ("header", "count", "dot", "film")
WALK_MOST = 60.0          # seconds a walk is kept up after its last sign of life, whatever its "until" says
WALK_DIM = 31             # about 12 %: the part's lights while the dot runs through them
DOT_SECONDS = 3.0         # one pass of the dot
# The filmed test: made to be read by code from a phone film (rigtheme/ui/film.py reads these).
FILM_FLASH, FILM_GAP, FILM_STEP, FILM_END = 2.0, 1.0, 0.2, 1.0


def film_seconds(leds: int) -> float:
    """How long the filmed test of a part with that many lights takes."""
    return FILM_FLASH + FILM_GAP + FILM_STEP * leds + FILM_GAP + FILM_END


def read_walk(raw) -> dict | None:
    """state.json "light_walk" when it is sound, else None. Says nothing about whether its time is up."""
    if not isinstance(raw, dict) or raw.get("mode") not in WALK_MODES:
        return None
    try:
        device, zone = str(raw["device"]), str(raw["zone"])
        start = max(0, min(1999, int(raw.get("start") or 0)))
        out = {"device": device, "zone": zone, "mode": raw["mode"], "start": start,
               "leds": max(1, min(2000 - start, int(raw["leds"]))), "lanes": max(1, min(12, int(raw.get("lanes") or 1))),
               "reverse": bool(raw.get("reverse")), "serpentine": bool(raw.get("serpentine")),
               "at": float(raw["at"]), "until": float(raw["until"])}
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return out if device and zone and out["at"] == out["at"] and out["until"] == out["until"] else None


def lane_order(leds: int, lanes: int, reverse: bool, serpentine: bool) -> list[int]:
    """The lights of a part in the order an effect runs through them: along the first light guide, then the
    next, as lane_colors lays them (every second one backwards when the chain folds back and forth), the whole
    part turned round when it is driven in reverse."""
    lanes = max(1, min(int(lanes or 1), max(1, leds)))
    per, extra = divmod(leds, lanes)
    order, at = [], 0
    for k in range(lanes):
        n = per + (1 if k < extra else 0)
        run = list(range(at, at + n))
        order += run[::-1] if serpentine and lanes > 1 and k % 2 else run
        at += n
    return [leds - 1 - i for i in order] if reverse else order


def walk_colors(mode: str, n: int, start: int, leds: int, lanes: int, reverse: bool, serpentine: bool,
                t: float) -> list[Color]:
    """The n lights of the header a part is being added to, t seconds after the walk's "at".

    "header"  lights 0 .. leds-1 white: how far does the header reach?
    "count"   lights start .. start+leds-1 white, the last of them red: exactly where the part ends
    "dot"     the part dim white with one white dot running through it the way an effect would, a pass every 3 s
    "film"    FILM_FLASH s the whole part white (the start marker; it also shows where the lights are), FILM_GAP s
              dark, then each light alone for FILM_STEP s in plain light order (no lanes, no reverse), FILM_GAP s
              dark, FILM_END s the whole part white (the end marker), then dark. Dark before "at" too.
    """
    off, white = (0, 0, 0), (255, 255, 255)
    out = [off] * max(0, n)
    if mode == "header":
        start = 0
    first, last = max(0, start), min(n, start + max(0, leds))        # the part's lights that this header has
    if last <= first:
        return out
    if mode in ("header", "count"):
        out[first:last] = [white] * (last - first)
        if mode == "count" and start + leds <= n:
            out[start + leds - 1] = (255, 0, 0)
    elif mode == "dot":
        out[first:last] = [(WALK_DIM,) * 3] * (last - first)
        order = lane_order(leds, lanes, reverse, serpentine)
        at = start + order[int((t % DOT_SECONDS) / DOT_SECONDS * leds) % leds]
        if at < n:
            out[at] = white
    elif mode == "film" and t >= 0:
        steps = FILM_FLASH + FILM_GAP
        if t < FILM_FLASH or steps + FILM_STEP * leds + FILM_GAP <= t < film_seconds(leds):
            out[first:last] = [white] * (last - first)
        elif steps <= t < steps + FILM_STEP * leds:
            at = start + min(leds - 1, int((t - steps) / FILM_STEP + 1e-9))
            if at < n:
                out[at] = white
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
                 "meadow": "Cram", "stream": "Cram", "stream2": "Cram", "streamout": "Cram", "cycle": "Spectrum Cycle", "rainbow": "Rainbow Wave"}


BOARD = "board:"          # an effect named "board:Wave" is the board's own effect of that name, chosen by the owner
# A light device other than the motherboard (a graphics card, memory, a strip controller) can be given a style of
# its own: "own:Rainbow Wave" is one of that device's own effects, by the name the device gives it; "draw:pulse" is
# one of RigTheme's own patterns (CHOICES), drawn light by light, for a device that takes a colour per light.
OWN, DRAW = "own:", "draw:"
DEVICE_FPS = 10.0         # frames a second for a device RigTheme draws by itself (a card's lights hang on a slow bus)
DEVICE_PACE = 0.55        # a part's own effect, until the owner sets its speed: about the pace its maker gave it


def mode_speed(slow: float, fast: float, speed: float) -> int:
    """A device's own number for a speed of 0..1 (0 slowest), between its slowest and fastest.

    Where the two lie far apart the number is a time (an EVGA card: 20000 to 1000 ms a round, its own default
    5000), so equal steps of the slider are equal ratios: the middle of the slider is then close to the maker's
    own pace. Taken in a straight line, as before 2026-12-14, the middle gave 10500 and a look's usual speed
    12400: effects ran at under half the pace the card was made for, and its flowing ones moved in steps.
    Short scales (Gigabyte's 9 to 0, 4 to 1) are steps and stay in a straight line.
    """
    speed = max(0.0, min(1.0, float(speed)))
    if slow > 0 and fast > 0 and max(slow, fast) / min(slow, fast) >= 8:
        return round(slow * (fast / slow) ** speed)
    return round(slow + speed * (fast - slow))


def device_choice(style: dict | None, device: dict) -> tuple[str, str] | None:
    """What the owner's style for one device comes to: ("own", the effect's name as the device spells it) or
    ("draw", one of CHOICES). None: no style, or one this device cannot do; it then does what the rest does.
    The motherboard never takes one: it is what "the rest" means."""
    effect = str((style or {}).get("effect") or "")
    if device.get("board"):
        return None
    if effect.startswith(OWN):
        want = effect[len(OWN):].strip().lower()
        for m in device.get("modes") or []:
            if str(m.get("name", "")).lower() == want:
                return "own", m["name"]
    elif effect.startswith(DRAW) and device.get("direct") and effect[len(DRAW):] in CHOICES:
        return "draw", effect[len(DRAW):]
    return None


def mode_row(m, lights: int = 1) -> dict:
    """One of a device's own effects, for the owner's app: {"name", "color", "speed", "colors"}. "color": it
    shows the colour it is given (the others bring their own, a rainbow); "speed": it can run slower or faster;
    "colors": how many colours it can be given at most (a cycle or a stack takes several, one after another;
    an effect that shows the lights' own colours takes one for each light)."""
    from openrgb.utils import ModeColors
    takes = m.color_mode in (ModeColors.MODE_SPECIFIC, ModeColors.PER_LED)
    most = (m.colors_max or 1) if m.color_mode == ModeColors.MODE_SPECIFIC else max(1, int(lights)) if takes else 0
    return {"name": m.name, "color": takes, "colors": most,
            "speed": m.speed is not None and m.speed_min is not None and m.speed_min != m.speed_max}


# One effect, several names. Makers name the same effect differently: Gigabyte's SMBus boards (B450 AORUS, seen
# 2026-12-14) call breathing "Pulse" and have one "Flashing" where its USB boards have "Double Flash" too. A look
# asks for an effect by one name; a device that has none of that name runs its own effect of the same family.
ALIKE = (("breathing", "pulse", "pulsing", "breath", "fade"),
         ("flashing", "double flash", "flash", "strobe", "blinking"),
         ("color cycle", "spectrum cycle", "spectrum", "colour cycle", "rainbow"),
         ("wave", "digital wave", "rainbow wave", "color wave"))


def like_effect(name: str, names) -> str | None:
    """The name, among a device's own effect names, of the effect a look asks for: the same name if the device
    has it (case does not count), else one of the same family (ALIKE), else None."""
    have = {str(n).lower(): n for n in names}
    want = str(name or "").strip().lower()
    if want in have:
        return have[want]
    for family in ALIKE:
        if want in family:
            for other in family:
                if other in have:
                    return have[other]
    return None


def one_colour(name: str) -> bool:
    """Whether a board effect of this name leaves the board's own lights on a single colour: steady, breathing,
    flashing, and Gigabyte's "Digital ..." effects, which only move on light strips plugged into the board's
    addressable headers (the board's own lights hold the colour: seen on a B450 AORUS, 2026-12-14)."""
    name = str(name or "").strip().lower()
    return name in ("static", "direct") or name in ALIKE[0] or name in ALIKE[1] or name.startswith("digital")


# How long one round of an effect takes, where that is known, so parts can keep the same pace:
# (words in the device's description, the effect's name, milliseconds for each unit of its speed number).
# Gigabyte RGB Fusion 2 on the SMBus, Color Cycle: 0.768 s a colour for each unit (OpenRGB's source), seven
# colours a round. At 3 that is 16 s; the owner found a card on 11.7 s "a bit faster" than it (2026-12-14).
ROUND_MS = (("rgb fusion 2 smbus", "color cycle", 5376),)


def round_ms(dev, mode) -> float | None:
    """Milliseconds one round of this effect takes at the speed it is set to, or None when that is not known.
    A speed scale that runs into the thousands is a time already (an EVGA card: 20000 slow to 1000 fast)."""
    lo, hi, now = getattr(mode, "speed_min", None), getattr(mode, "speed_max", None), getattr(mode, "speed", None)
    if None in (lo, hi, now):
        return None
    if max(lo, hi) >= 2000:
        return float(now)
    about = str(getattr(getattr(dev, "metadata", None), "description", "") or "").lower()
    for words, effect, unit in ROUND_MS:
        if words in about and str(getattr(mode, "name", "")).lower() == effect:
            return float(now) * unit
    return None


def part_style(lighting: dict, device: dict) -> dict | None:
    """What a look itself asks of one part, as a style like the owner's (see looks.set_device_style), or None.

    A look's lighting may carry "parts": {kind: {"effect": name or names, "colors": [...], "speed": 0..1}}, kind
    being the part's type in small letters ("gpu", "dram", "cooler"). The effect is one of the part's OWN effects
    by name, the first of the names it has (a card of another make spells them differently; like_effect finds
    one of the same family), or "draw:<one of CHOICES>" for a pattern RigTheme draws. A part that has none of
    them does what the other lights do. This is how a look pairs a graphics card's best effect with the board.
    """
    spec = (lighting.get("parts") or {}).get(str(device.get("type", "")).lower()) if isinstance(lighting.get("parts"), dict) else None
    if not isinstance(spec, dict) or device.get("board"):
        return None
    names = spec.get("effect")
    names = [names] if isinstance(names, str) else [str(n) for n in names or []]
    have = [str(m.get("name", "")) for m in device.get("modes") or []]
    effect = None
    for exact in (True, False):                              # a name it has beats a relative of an earlier name
        for n in names:
            if n.startswith(DRAW):
                hit = n if device.get("direct") and n[len(DRAW):] in CHOICES else None
            else:
                hit = like_effect(n, have)
                if hit and exact and hit.lower() != n.strip().lower():
                    hit = None
                hit = OWN + hit if hit else None
            if hit:
                effect = hit
                break
        if effect:
            break
    if not effect:
        return None
    out = {"effect": effect}
    try:
        if spec.get("speed") is not None:
            out["speed"] = round(max(0.0, min(1.0, float(spec["speed"]))) * 100)
    except (TypeError, ValueError):
        pass
    colors = [str(c) for c in spec.get("colors") or [] if isinstance(c, str)]
    if colors:
        out["colors"] = colors[:MANY]
    return out


# The colour wheel in seven steps, for an effect that takes several colours when the look is the RGB colour cycle.
RAINBOW: list[Color] = [(255, 0, 0), (255, 110, 0), (255, 220, 0), (0, 255, 0), (0, 220, 255), (0, 0, 255), (170, 0, 255)]
MANY = 7                  # the most colours kept for one device


def companions(color: Color, n: int) -> list[Color]:
    """n colours for an effect that wants several when only one was chosen: the colour itself, then its
    neighbours on the colour wheel, a step to each side in turn. A white or grey has no neighbours there, so
    it alternates with a dim version of itself. With identical colours such an effect (a colour cycle, a
    stack) shows no movement at all, which is what happened before 2026-12-14."""
    n = max(1, int(n))
    r, g, b = (c / 255 for c in color)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    out = [tuple(color)]
    for k in range(1, n):
        if s < 0.15 or v < 0.05:
            out.append(tuple(color) if k % 2 == 0 else tuple(round(c * 0.3) for c in color))
        else:
            step = ((k + 1) // 2) * 0.09 * (1 if k % 2 else -1)
            out.append(tuple(round(c * 255) for c in colorsys.hsv_to_rgb((h + step) % 1.0, s, v)))
    return out


def fit_colors(colors: list[Color], least: int, most: int) -> list[Color]:
    """The colours an effect is given, made to fit the number it takes (least..most). One colour for an effect
    that needs several becomes that colour with its companions (three, where it takes three)."""
    colors = [tuple(c) for c in colors] or [(255, 255, 255)]
    least, most = max(1, int(least or 1)), max(1, int(most or least or 1))
    if len(colors) == 1 and least > 1:
        return companions(colors[0], min(max(3, least), most))
    if len(colors) > most:
        return colors[:most]
    return colors + [colors[i % len(colors)] for i in range(least - len(colors))]


def look_colors(lighting: dict, chosen: list | None = None) -> list[Color]:
    """The colours a look gives an effect that takes several: the owner's own list for this device when there is
    one (["rainbow"] is the colour wheel), else the look's: the colour wheel for the RGB colour cycle, or the
    theme's colours in their order."""
    picked = [str(c) for c in (chosen or []) if c]
    if picked and picked[0].lower() == "rainbow":
        return list(RAINBOW)
    if picked:
        return [rgb(c) for c in picked[:MANY]]
    if lighting.get("hue_cycle"):
        return list(RAINBOW)
    seen: list[Color] = []
    for c in lighting.get("colors") or ["#FFFFFF"]:
        if rgb(c) not in seen:
            seen.append(rgb(c))
    return seen[:MANY]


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
    if lighting.get("hue_cycle") and effect.startswith(BOARD) and one_colour(name):
        # The RGB colour cycle with an effect that shows one colour: a board cannot run both, and before
        # 2026-12-14 it showed the effect in white. The colour cycle is what the owner asked for.
        name = (board_map or {}).get("hue_cycle", "Spectrum")
    color = rgb(own.get("color") or (lighting.get("colors") or ["#FFFFFF"])[0])
    level = max(0.0, min(1.0, float(lighting.get("brightness", 1.0))))
    color = balance([tuple(round(c * level) for c in color)], wb)[0]
    speed = max(0.0, min(1.0, float(own.get("speed", lighting.get("speed", 0.3)))))
    return name, color, speed


# One clock for the whole rig (LightingRunner.stepped). On a build whose board runs its own effects, the board's
# effect and each part's own effect (memory, a card) keep their own clocks and drift apart: the owner saw the
# memory "lag behind the rest of the colors" (2026-12-21, the Trofeo PC). RigTheme instead works out one colour a
# step from its own clock and writes it to every device. These looks show one colour on every light at any
# moment, so that is exactly the look:
UNIFORM = ("static", "breathing", "pulse", "cycle")
# A look that moves along the lights, drawn light by light on every part on a header even on the one clock: the
# devices of a few lights (memory, the board's single lights) take the step's one colour (see _stream).
PER_LIGHT = ("stream", "stream2", "streamout")
# Every look that changes along the lights, drawn light by light on the one clock wherever a device takes a colour
# per light, a header with no parts on it too. Before 2026-12-22 only the Stream family was, and only on parts the
# owner had added: a lights-only Gigabyte board with none (a B550M DS3H test PC) showed Stream as one pulsing colour
# and Rotate or Rainbow as the board's Breathing, and the app offered only the board's effects. The owner: "we need to
# make sure all the features we add work with a screen or without".
ALONG = PER_LIGHT + ("rotate", "rainbow", "wave", "chase", "sparkle", "snowfall", "meadow", "gradient")
# These are drawn by RigTheme as one light: a rainbow becomes the colour cycle, a gradient drifts through the
# look's colours, snowfall swells on the screen video's beat (what a fan ring shows of it).
AS_ONE = ("rainbow", "gradient", "snowfall", "stream", "stream2", "streamout")


def _likeness(name: str, spec: dict) -> dict | None:
    """RigTheme's own version of one of a board's effects, in one colour, or None where it has none (Random, the
    moving Wave and Digital effects): there the board keeps its own effect. Names of one family count alike."""
    n = str(name or "").strip().lower()
    out = {k: v for k, v in spec.items() if k not in ("min", "rest", "cycle")}
    if n in ("static", "direct"):
        out["effect"] = "static"
    elif n in ALIKE[0]:                                       # breathing: down to dark and back, as the boards do
        out.update(effect="breathing", min=0.0, rest=0.0, cycle=False)
    elif n in ALIKE[1]:                                       # flashing, double flash
        out.update(effect="pulse", min=0.0)
    elif n in ALIKE[2]:                                       # colour cycle, spectrum, rainbow: the look's own pace
        out["effect"] = "static"
        out["hue_cycle"] = float(spec.get("hue_cycle") or 4 + 8 * (1 - float(spec.get("speed", 0.3))))
    else:
        return None
    return out


def step_spec(lighting: dict, board_map: dict | None = None) -> dict | None:
    """What RigTheme renders, one colour a step, for a look on the one clock (see LightingRunner.stepped), or None
    when the board must keep its own effect: lights off, or a board effect RigTheme has no likeness of.

    A look of one colour everywhere (UNIFORM) and the AS_ONE looks are RigTheme's own effect. A look that moves
    along the lights (rotate, wave, chase, sparkle...) cannot be shown on a board without a colour per light; it
    becomes the board effect it was sent as before (board_map), drawn by RigTheme so every part keeps the beat.
    A board effect the owner chose ("board:Breathing") is drawn the same way, in the look's RGB colour cycle too
    where the look has one (a board cannot run both; RigTheme can).
    """
    effect = str(lighting.get("effect", "static"))
    if effect == "off":
        return None
    spec = zone_spec(lighting, "fans")
    spec["sweep"] = False
    if effect in UNIFORM or effect in AS_ONE:
        return spec
    own = lighting.get("board") if isinstance(lighting.get("board"), dict) else {}
    if effect.startswith(BOARD):
        name = effect[len(BOARD):]
    else:
        name = own.get("effect") or (board_map or {}).get(effect) or BOARD_EFFECTS.get(effect, "Static")
    if own.get("color"):
        spec["colors"] = [own["color"]]
    if own.get("speed") is not None:
        spec["speed"] = own["speed"]
    return _likeness(name, spec)


def with_choice(lighting: dict, effect: str | None = None, speed: float | None = None,
                color: str | None = None, color2: str | None = None) -> dict:
    """A theme's lighting with the owner's own effect, speed and colour on top.

    color is "#RRGGBB", or "rainbow" for the RGB colour cycle; None keeps the theme's own colour. color2 is the
    look's second colour ("#RRGGBB"), for the effects that take two (TWO_COLORS); None keeps the theme's own
    second colour, if it has one.
    """
    out = dict(lighting)
    second = [c for c in (out.get("colors") or [])[1:2] if isinstance(c, str)]
    if color2 and color2 != "rainbow":
        second = [color2]
    if color == "rainbow":
        out["hue_cycle"] = float(out.get("hue_cycle") or 12)
    elif color:
        out["colors"] = [color] + second
        out.pop("hue_cycle", None)
        if isinstance(out.get("zones"), dict):               # one colour for the whole rig
            out["zones"] = {k: {a: b for a, b in v.items() if a not in ("colors", "hue_cycle")} for k, v in out["zones"].items()}
        if isinstance(out.get("board"), dict):
            out["board"] = {k: v for k, v in out["board"].items() if k != "color"}
    if color2 and color != "rainbow" and out.get("colors"):
        out["colors"] = list(out["colors"])[:1] + second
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

    def __init__(self, zones: list[dict] | None = None, own: dict | None = None):
        self._zones = zones or [{"device": "Sim Board", "zone": "ARGB 1", "leds": 24},
                                {"device": "Sim Board", "zone": "ARGB 2", "leds": 60}]
        # What each device can do by itself: {device name: {"modes": [{"name", "color", "speed"}], "direct": bool}}
        self.own = own or {}
        self.device_log: list[tuple] = []            # every command sent to one device, in order
        self.sent: dict[int, list[Color]] = {}
        self.writes = 0
        self.direct = True
        self.board: list[tuple[str, Color, float]] = []
        self.modes = [{"name": "Static", "color": True, "speed": False},
                      {"name": "Breathing", "color": True, "speed": True},
                      {"name": "Color Cycle", "color": False, "speed": True}]

    def board_effect(self, name: str, color: Color, speed: float, skip=(), palette=None) -> None:
        self.board.append((name, color, speed))
        self.skipped, self.palette = set(skip), palette

    def board_modes(self) -> list[dict]:
        return [dict(m) for m in self.modes]

    def steady_color(self, color: Color, skip=(), slow: Color | None = None, lights: dict | None = None) -> None:
        """Records the step: self.steady [(colour, skip, slow colour)], and self.steady_frames, what each device
        was given, in the order it was given it (slow devices first, as OpenRGBLighting does). With lights, also
        self.light_frames: {device key: every light of that device, in one write} for the devices given lights."""
        self.steady = getattr(self, "steady", []) + [(tuple(color), frozenset(skip), slow)]
        frame, whole = {}, {}
        for d in sorted(self.devices(), key=lambda d: not d["slow"]):
            if d["key"] not in skip:
                base = tuple(slow if slow is not None and d["slow"] else color)
                frame[d["key"]] = base
                per = (lights or {}).get(d["key"])
                if per:
                    run = []
                    for i, n in d["zones"]:
                        run += (list(per[i]) + [base] * n)[:n] if per.get(i) is not None else [base] * n
                    whole[d["key"]] = [tuple(c) for c in run]
        self.steady_frames = getattr(self, "steady_frames", []) + [frame]
        self.light_frames = getattr(self, "light_frames", []) + [whole]
        self.sync()

    def steady_one(self, key: str, color: Color) -> bool:
        self.steady_frames = getattr(self, "steady_frames", []) + [{key: tuple(color)}]
        self.sync()
        return any(d["key"] == key for d in self.devices())

    def sync(self) -> None:
        self.syncs = getattr(self, "syncs", 0) + 1

    def devices(self) -> list[dict]:
        out: dict[str, dict] = {}
        for i, z in enumerate(self._zones):
            can = self.own.get(z["device"]) or {}
            d = out.setdefault(z["device"], {"key": z["device"], "device": z["device"], "type": z.get("type", "MOTHERBOARD"),
                                             "direct": bool(can.get("direct")), "lights": 0, "zones": [],
                                             "slow": bool(z.get("slow", True)),
                                             "modes": [dict(m) for m in can.get("modes") or []]})
            d["zones"].append([i, z["leds"]])
            d["lights"] += z["leds"]
        return list(out.values())

    def device_effect(self, key: str, name: str, colors: list[Color], speed: float, level: float = 1.0) -> None:
        self.device_log.append((key, name, list(colors), speed, level))

    def device_direct(self, key: str) -> None:
        self.device_log.append((key, "direct"))

    def device_dark(self, key: str) -> None:
        self.device_log.append((key, "dark"))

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

    def limits(self) -> list[dict]:
        """For every zone, in the order of zones(): {"header": its length can be set, "max": the most lights it
        takes}. A pretended header takes 120 unless it says otherwise."""
        return [{"header": not z.get("single"),
                 "max": z["leds"] if z.get("single") else max(z["leds"], int(z.get("max", 120)))} for z in self._zones]

    def resize(self, index: int, leds: int) -> None:
        z = self._zones[index]
        if not z.get("single"):
            z["leds"] = max(0, min(int(leds), max(z["leds"], int(z.get("max", 120)))))
        self.resized = getattr(self, "resized", []) + [(index, z["leds"])]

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
        self.native_cfg: dict = {}           # the build's "msi_7c35" (see msi_hid)
        self._native: dict = {}              # OpenRGB's location for a device -> RigTheme's own driver standing in for it
        self.notes: list[str] = []           # said once a connection: what RigTheme drives itself, or why not

    def _devs(self) -> list:
        """The light devices in the server's order, a board RigTheme drives itself (msi_hid) in place of OpenRGB's
        device for it: OpenRGB's copy is then never written."""
        if not self.client:
            return []
        return [self._native.get(self._where(d), d) if self._native else d for d in self.client.devices]

    @staticmethod
    def _where(dev) -> str:
        meta = getattr(dev, "metadata", None)
        return str(getattr(meta, "location", "") or getattr(dev, "location", "") or "")

    def _take_native(self) -> None:
        from . import msi_hid
        for board in self._native.values():
            board.close()
        self._native, self.notes = {}, []
        for dev in self.client.devices:
            if msi_hid.is_this_board(dev):
                board, why = msi_hid.open_board(str(getattr(dev, "name", "") or "MSI light controller"), self.native_cfg)
                if board is not None:
                    self._native[self._where(dev)] = board
                    self.notes.append(f"{board.name}: driven by RigTheme over HID (one colour a header), not through OpenRGB")
                else:
                    self.notes.append(f"{getattr(dev, 'name', 'MSI board')}: {why}")

    def locations(self) -> list[str]:
        """Where each light device sits, as the lighting server reports it (a USB device path, an SMBus address)."""
        out = []
        for dev in self._devs():
            meta = getattr(dev, "metadata", None)
            out.append(str(getattr(meta, "location", "") or getattr(dev, "location", "") or ""))
        return out

    def connect(self) -> None:
        from openrgb import OpenRGBClient
        self.client = OpenRGBClient(self.host, self.port, name="RigTheme")
        self._seen = list(self.client.devices)
        self._flat = []
        self._steady_on = set()              # a new connection: every device is put on its steady mode again
        self._take_native()
        for dev in self._devs():
            if self.direct:
                try:
                    dev.set_mode("direct")   # per-LED control; boards without it keep their own mode
                except Exception:
                    pass
            for zone in dev.zones:
                self._flat.append((dev, zone))

    def board_effect(self, name: str, color: Color, speed: float, skip=(), palette=None) -> None:
        """Start one of the board's own effects on every device. speed 0..1, 1 is fastest.

        An effect takes its colour from the steady colour showing when it starts, so that goes first.
        skip: keys of devices the owner gave a style of their own (see devices()); they are left out.
        palette: the look's colours, for an effect that takes several (a colour cycle, a stack).

        A device with no Static effect (an EVGA graphics card) holds a steady colour under per-light control
        instead. Before 2026-12-14 such a device was sent nothing for an effect it does not have, and kept
        showing whatever it showed before.
        """
        from openrgb.utils import ModeColors, RGBColor
        self._steady_on = set()                      # a stepped colour cycle puts each device on Static again
        beat = None                                  # how long the board's round takes, once known: the others keep it
        is_board = lambda d: getattr(getattr(d, "type", None), "name", "") == "MOTHERBOARD"
        for key, dev in sorted(self._keyed(), key=lambda kd: not is_board(kd[1])):   # the board first: it sets the pace
            if key in skip:
                continue
            modes = {m.name.lower(): m for m in dev.modes}
            mode = modes.get(str(like_effect(name, [m.name for m in dev.modes]) or "").lower())   # its own word for it
            steady = modes.get("static")
            if steady is None and (mode is None or mode.color_mode == ModeColors.PER_LED):
                steady = modes.get("direct")     # only when the steady colour is what will show, or what the effect uses
            if steady is not None:
                self._own_color(steady, color)
                dev.set_mode(steady)
                time.sleep(0.15)
                dev.set_color(RGBColor(*color))
                time.sleep(0.3)
            if mode is None or mode is steady:
                continue
            if mode.speed is not None and mode.speed_min is not None and mode.speed_max is not None:
                mode.speed = mode_speed(mode.speed_min, mode.speed_max, speed)                   # min is the slow end
                if is_board(dev):
                    beat = round_ms(dev, mode) or beat
                elif beat and max(mode.speed_min, mode.speed_max) >= 2000:
                    # A part whose speed is a time takes the board's: the same effect at the same pace. Each
                    # keeps its own clock, so they match in pace, not beat for beat.
                    mode.speed = round(max(min(mode.speed_min, mode.speed_max), min(max(mode.speed_min, mode.speed_max), beat)))
            self._own_color(mode, palette or color)
            dev.set_mode(mode)
            if mode.color_mode == ModeColors.PER_LED:
                # Some controllers do nothing when told the effect alone and start it only when colours arrive
                # under it (Gigabyte's RGB Fusion 2 on the SMBus: until 2026-12-14 its Pulse, Flashing and Color
                # Cycle never started, the board just held the steady colour). Harmless where the effect is on.
                time.sleep(0.15)
                dev.set_color(RGBColor(*color))

    @staticmethod
    def _own_color(mode, color) -> None:
        """Give a mode its colour when it keeps colours of its own instead of the lights' colours. color is one
        colour or a list; an effect that takes several gets as many as fit (see fit_colors).

        Gigabyte's RGB Fusion 2 controller does this for Static, Breathing, Flashing and Double Flash; there the
        steady colour set beforehand is not what the effect shows.
        """
        from openrgb.utils import ModeColors, RGBColor
        if getattr(mode, "color_mode", None) == ModeColors.MODE_SPECIFIC and mode.colors is not None:
            given = [tuple(color)] if color and isinstance(color[0], (int, float)) else [tuple(c) for c in color]
            least = max(1, mode.colors_min or 1)
            mode.colors = [RGBColor(*c) for c in fit_colors(given, least, mode.colors_max or max(least, len(mode.colors)))]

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
        from openrgb.utils import DeviceType
        devs = self._devs()
        # Memory is never the board: at start the sticks can be listed before the board is (2026-12-21, Trofeo PC).
        board = next((d for d in devs if d.type == DeviceType.MOTHERBOARD),
                     next((d for d in devs if d.type != DeviceType.DRAM), None))
        if board is None:
            return []
        lights = sum(len(z.leds) for z in getattr(board, "zones", None) or [])
        return [mode_row(m, lights) for m in board.modes if m.name.lower() not in ("direct", "off")]

    def steady_color(self, color: Color, skip=(), slow: Color | None = None, lights: dict | None = None) -> None:
        """Every device (but `skip`) on one colour: one step of RigTheme's one clock for the whole rig (see
        LightingRunner.stepped). slow: the colour for the devices on the SMBus (memory), when they are given the
        colour of a moment a little ahead so they land with the board. lights: {device key: {zone index: colours}}
        for a device whose headers carry parts with a style of their own ("Bottom fans"): that device gets every
        light in one write, those zones as given, the rest of it in the step's colour.

        The SMBus devices go first: their writes take longest. Each device is put once on its Direct mode (made
        for a stream of colours; the Trofeo's board and memory drew the colour cycle on it at 10 a second on
        2026-12-21), or its Static effect where it has no Direct; after that only the colour is written. One round
        trip at the end: the server has taken the whole step before the next one is sent, so writes never pile
        up behind the memory (the lag would grow with every step)."""
        on = self._steady_set()
        first = self._zone_starts() if lights else {}
        for key, dev in sorted(self._keyed(), key=lambda kd: not self._slow(kd[1])):     # stable: server order kept
            if key not in skip:
                self._steady_write(key, dev, slow if slow is not None and self._slow(dev) else color, on,
                                   (lights or {}).get(key), first.get(key, 0))
        self.sync()

    def _zone_starts(self) -> dict:
        """{device key: the zone index of its first zone}, zones counted as devices() and zones() count them."""
        out, index = {}, 0
        for key, dev in self._keyed():
            out[key] = index
            index += len(dev.zones)
        return out

    def steady_one(self, key: str, color: Color) -> bool:
        """One device on one colour, the way steady_color does it, and the server's answer (see write_timing).
        False: there is no such device, or it has no steady mode."""
        dev = self._device(key)
        done = dev is not None and self._steady_write(key, dev, color, self._steady_set())
        self.sync()
        return done

    def _steady_set(self) -> set:
        on = getattr(self, "_steady_on", None)
        if on is None:
            on = self._steady_on = set()
        return on

    def _steady_write(self, key: str, dev, color: Color, on: set, per: dict | None = None, first: int = 0) -> bool:
        from openrgb.utils import RGBColor
        if key not in on:
            modes = {m.name.lower(): m for m in dev.modes}
            board = getattr(getattr(dev, "type", None), "name", "") == "MOTHERBOARD"
            # A board opened for its own effects (self.direct False) is never switched to Direct.
            mode = (modes.get("direct") if self.direct or not board else None) or modes.get("static")
            if mode is None:
                return False
            self._own_color(mode, color)
            dev.set_mode(mode)
            on.add(key)
        if per:                                      # colours for some zones' lights: the whole device in one write
            colors = []
            for k, zone in enumerate(dev.zones):
                n, run = len(zone.leds), per.get(first + k)
                colors += (list(run) + [color] * n)[:n] if run is not None else [color] * n
            dev.set_colors([RGBColor(*c) for c in colors], fast=True)
            return True
        dev.set_color(RGBColor(*color), fast=True)   # a Static that keeps its own colour sends it as the mode, answered
        return True

    def sync(self) -> None:
        """One round trip to the lighting server. It answers only after it has handled everything sent before."""
        if self.client is not None:
            self.client.comms.requestDeviceNum()

    @staticmethod
    def _slow(dev) -> bool:
        """On the SMBus (the server's location says "I2C"): memory sticks, some boards' light chips. Every write
        there takes milliseconds."""
        where = str(getattr(getattr(dev, "metadata", None), "location", "") or "").lower()
        return where.startswith("i2c") or not where

    def _keyed(self) -> list[tuple]:
        """(key, device) for every device, in the server's order. The key is the device's name; the second of two
        with one name (two memory sticks) is "name #2"."""
        out, seen = [], {}
        for dev in self._devs():
            name = str(getattr(dev, "name", "") or "light device")
            n = seen[name] = seen.get(name, 0) + 1
            out.append((name if n == 1 else f"{name} #{n}", dev))
        return out

    def _device(self, key: str):
        return next((dev for k, dev in self._keyed() if k == key), None)

    def devices(self) -> list[dict]:
        """Every light device with what it can do by itself, for the owner's app and the runner:
        [{"key", "device", "type", "direct", "lights", "zones": [[zone index, lights]], "modes": [mode_row]}].
        "direct": it takes a colour per light, so RigTheme can draw its own patterns on it. Direct and Off are
        not listed as effects: one is RigTheme's drawing, the other the power button."""
        out, index = [], 0
        for key, dev in self._keyed():
            zones = []
            for zone in dev.zones:
                zones.append([index, len(zone.leds)])
                index += 1
            names = [m.name.lower() for m in dev.modes]
            # "slow": on the SMBus (see _slow), so how many of those lights there are is what limits drawing.
            slow = self._slow(dev)
            out.append({"key": key, "device": dev.name, "type": getattr(getattr(dev, "type", None), "name", "UNKNOWN"),
                        "direct": "direct" in names, "lights": sum(n for _, n in zones), "zones": zones, "slow": slow,
                        "modes": [mode_row(m, sum(n for _, n in zones)) for m in dev.modes
                                  if m.name.lower() not in ("direct", "off")]})
        return out

    def device_effect(self, key: str, name: str, colors: list[Color], speed: float, level: float = 1.0) -> None:
        """Start one of a device's own effects on that device alone, with the colours it is to show (an effect
        that takes several gets them all; one that shows the lights' own colours gets them spread over its
        lights). speed 0..1, 1 is fastest; level 0..1 is the brightness: given to the effect when it has a
        brightness of its own (it then also dims effects that bring their own colours), else the colours are dimmed."""
        from openrgb.utils import ModeColors, RGBColor
        dev = self._device(key)
        mode = next((m for m in dev.modes if m.name.lower() == name.lower()), None) if dev is not None else None
        if mode is None:
            raise ValueError(f"{key} has no effect named {name}")
        if mode.speed is not None and mode.speed_min is not None and mode.speed_max is not None:
            mode.speed = mode_speed(mode.speed_min, mode.speed_max, speed)                       # min is the slow end
        if mode.brightness is not None and mode.brightness_min is not None and mode.brightness_max is not None:
            mode.brightness = round(mode.brightness_min + level * (mode.brightness_max - mode.brightness_min))
        else:
            colors = [tuple(round(c * level) for c in color) for color in colors]
        self._own_color(mode, colors)
        dev.set_mode(mode)
        if mode.color_mode == ModeColors.PER_LED:        # it shows the lights' own colours: give them theirs
            time.sleep(0.15)
            n = len(dev.leds)
            dev.set_colors([RGBColor(*colors[i % len(colors)]) for i in range(n)])

    def device_direct(self, key: str) -> None:
        """Put one device under per-light control, for RigTheme's own drawing."""
        dev = self._device(key)
        if dev is not None:
            dev.set_mode("direct")

    def device_dark(self, key: str) -> None:
        """Lights off on one device: its Off effect, or black where it has none."""
        from openrgb.utils import RGBColor
        dev = self._device(key)
        if dev is None:
            return
        modes = {m.name.lower(): m for m in dev.modes}
        if "off" in modes:
            dev.set_mode(modes["off"])
            return
        steady = modes.get("static") or modes.get("direct")
        if steady is not None:
            self._own_color(steady, (0, 0, 0))
            dev.set_mode(steady)
            time.sleep(0.15)
            dev.set_color(RGBColor(0, 0, 0))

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
        for dev in self._devs():
            out.append({"device": dev.name, "type": getattr(getattr(dev, "type", None), "name", "UNKNOWN"),
                        "zones": [{"zone": z.name, "leds": len(z.leds), "header": z.type == ZoneType.LINEAR} for z in dev.zones]})
        return out

    def zones(self) -> list[dict]:
        return [{"device": dev.name, "zone": zone.name, "leds": len(zone.leds)} for dev, zone in self._flat]

    def limits(self) -> list[dict]:
        """For every zone, in the order of zones(): {"header": its length can be set, "max": the most lights it
        can be set to (its length now where it cannot be set)}."""
        from openrgb.utils import ZoneType
        out = []
        for dev, zone in self._flat:
            n, header = len(zone.leds), zone.type == ZoneType.LINEAR
            most = n
            if header:
                try:                                 # the server's own limit, kept in the device's raw description
                    most = max(n, int(dev.data.zones[zone.id].leds_max))
                except Exception:
                    most = n
            out.append({"header": header, "max": most})
        return out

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
        for dev in self._devs():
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
        for board in self._native.values():
            board.close()
        self._native = {}
        try:
            if self.client:
                self.client.disconnect()
        except Exception:
            pass
        self.client = None


def write_timing(backend, writes: int = 20, color: Color = (255, 255, 255), pause: float = 0.05, log=print) -> dict:
    """Bench aid: how long one colour write takes on every light device, and one step of the one clock to all of
    them, through RigTheme's own steady-colour path (steady_one, steady_color: the writes LightingRunner.stepped
    makes, nothing else). `backend` is connected. Each write alternates `color` and a slightly dimmer one, and is
    timed until the lighting server has answered (see OpenRGBLighting.sync). One untimed write per device first:
    that one puts the device on its steady mode. The devices are left showing `color`.

    Returns {"writes", "devices": [{"key", "type", "slow", "min_ms", "median_ms", "max_ms"}],
             "step": {"min_ms", "median_ms", "max_ms"}, "step_fps", "slow_lead_ms"}.
    "step_fps" is the rate the one clock picks from this step time; "slow_lead_ms" how much longer a slow
    (SMBus) device's write took than a fast one's, a value for the build profile's "slow_lead_ms".
    """
    import statistics
    writes = max(3, int(writes))
    dim = tuple(round(c * 0.85) for c in color)
    def stats(xs: list[float]) -> dict:
        return {"min_ms": round(min(xs) * 1000, 1), "median_ms": round(statistics.median(xs) * 1000, 1),
                "max_ms": round(max(xs) * 1000, 1)}
    out = {"writes": writes, "devices": []}
    for d in sorted(backend.devices(), key=lambda d: not d.get("slow", True)):
        if not backend.steady_one(d["key"], color):
            log(f"{d['key']}: no steady mode, left out")
            continue
        took = []
        for i in range(writes):
            time.sleep(pause)
            began = time.perf_counter()
            backend.steady_one(d["key"], dim if i % 2 == 0 else color)
            took.append(time.perf_counter() - began)
        row = {"key": d["key"], "type": str(d.get("type", "")), "slow": bool(d.get("slow", True)), **stats(took)}
        out["devices"].append(row)
        log(f"{row['key']} ({row['type'].lower()}, {'SMBus' if row['slow'] else 'USB'}): one colour write "
            f"min {row['min_ms']} ms, median {row['median_ms']} ms, max {row['max_ms']} ms ({writes} writes)")
    took = []
    for i in range(writes):
        time.sleep(pause)
        began = time.perf_counter()
        backend.steady_color(dim if i % 2 == 0 else color)
        took.append(time.perf_counter() - began)
    out["step"] = stats(took)
    need = STEP_HEADROOM * statistics.median(took)
    out["step_fps"] = round(1.0 / max(1.0 / STEP_FPS_MAX, min(1.0 / STEP_FPS, need)), 1)
    slow = [r["median_ms"] for r in out["devices"] if r["slow"]]
    fast = [r["median_ms"] for r in out["devices"] if not r["slow"]]
    out["slow_lead_ms"] = round(max(0.0, statistics.median(slow) - statistics.median(fast)), 1) if slow and fast else 0.0
    log(f"one step to every device: min {out['step']['min_ms']} ms, median {out['step']['median_ms']} ms, "
        f"max {out['step']['max_ms']} ms; the one clock would step {out['step_fps']} times a second; "
        f"slow devices answer {out['slow_lead_ms']} ms after fast ones")
    return out


def light_timing(host: str = "127.0.0.1", port: int = 6742, writes: int = 20, log=print) -> dict:
    """write_timing on the PC's own lighting server, opened as RigTheme opens it to step the rig. Run it with
    RigTheme's own lighting on hold (two programs writing at once spoil both); it repaints the look when released."""
    lights = OpenRGBLighting(host, port)
    lights.connect()
    try:
        return write_timing(lights, writes=writes, log=log)
    finally:
        lights.close()


# Boards whose controller takes a colour per light only when the whole board goes out in one write
# (ASRock Polychrome USB, proven on a B860 on 2026-12-12). Zone-by-zone writes there give one colour a header.
# A build profile overrides this with "frames": "device" or "zone".
# The one clock (LightingRunner.stepped): colours a second, between these, from how long a step to every device
# takes (STEP_HEADROOM times the median of the last STEP_SAMPLES). 20 a second makes breathing smooth; a rig whose
# writes are slower steps as fast as they allow, never slower than STEP_FPS. A build pins it with "step_fps".
STEP_FPS = 5.0
STEP_FPS_MAX = 20.0
STEP_HEADROOM = 1.3
STEP_SAMPLES = 15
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
        self._benched = False                        # identify was showing at the last step (see benching)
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
        self.devices: list[dict] = []                # every light device with what it can do by itself (backend.devices)
        self.device_styles: dict = {}                # the owner's style per device: {key: {"effect", "speed", "color"}}
        self._dev_sent: dict[str, tuple] = {}        # what each device with a style of its own was last told
        self._dev_last: dict[int, list] = {}         # zone index -> colours last drawn on such a device
        self._dev_next = 0.0                         # when the drawn devices get their next frame
        self._taken: frozenset = frozenset()         # keys of the devices that have a style of their own right now
        self._taken_zones: set[int] = set()
        self._small = False                          # few enough lights, all taking a colour each, to be drawn (see drawn)
        self._steady_board = False                   # the board has a Static effect with a colour (see stepped)
        self._step_last: tuple | None = None         # (colour, slow devices' colour, parts left out) last stepped to
        self._step_next = 0.0                        # when the next step is due (monotonic)
        self._step_costs: list[float] = []           # seconds the last STEP_SAMPLES steps took to every device
        self._step_said: tuple | None = None         # what the log last said about stepping
        self.headers: list[dict] = []                # every light header as it is now (status.json "headers")
        self.walk: dict | None = None                # the lights of "Add a lit part" (read_walk), set by the agent
        self._walk_seen: tuple = (None, 0.0)         # (its "until" when last new, the moment it is given up)
        self._walk_last: dict[int, list] = {}        # zone index -> what the walk last showed there
        self._walk_sizes: dict[int, int] = {}        # zone index -> the length a header had before the walk made it longer
        self._walking = False
        # The parts the owner added on a light header (looks.own_parts with a device and a header), set by the agent.
        # A part of several fans in one place ("Bottom fans") is one of them; its style is device_styles["part:<id>"].
        self.groups: list[dict] = []
        self.parts_warning = ""                      # a part whose lights are not on its header as kept (status.json)
        self.windows_lighting: dict = {}             # Windows Dynamic Lighting for the driven devices (status.json)
        self._win_retakes = 0                        # reconnections after Windows let go (at most 3 a run)
        self._gplan: dict[int, list[dict]] | None = None   # zone index -> the parts on that header whose lights it has
        self._gkey = None                            # the parts that plan was made for
        self._gsizes: dict[int, int] = {}            # zone index -> its length when the plan was made
        self._board_direct = False                   # the motherboard takes a colour per light (its Direct mode)
        self._own_fx = False                         # no light map, and a board with no Direct: see _read_devices
        self._groups_said = False                    # the log said the board's own effect runs the parts too

    def sync(self) -> None:
        """Start the effect clock again, called when a screen starts its loop, so both run together."""
        self.epoch = time.monotonic()

    def set_theme(self, lighting: dict, profile: dict | None = None) -> None:
        self.lighting, self.profile, self._dirty = lighting or {}, profile or {}, True
        if self._own_fx:
            self.profile = {**self.profile, "board_effects": True}

    @property
    def drawn(self) -> bool:
        """True while RigTheme draws the look light by light on a build whose board otherwise runs its own effects.

        That is the RGB colour cycle on a small rig (build profile "draw_cycle_up_to": the most lights, every
        device taking a colour per light). A board and a graphics card that each run their own colour cycle keep
        their own clocks and drift apart; the owner asked for them to "change at the same time" (2026-12-14),
        and one clock for all of them is the only way. A board effect the owner chose for the look, a colour of
        their own, or lights off, hand the look back to the board's own effects.

        A look of one colour on every light (UNIFORM) is stepped instead where the board has a steady colour: drawn
        light by light, the colour cycle laid a slice of the colour wheel along every part, so a five-light memory
        stick showed other colours than the board's single lights (2026-12-21, the Trofeo PC: the owner saw the
        memory lag behind "the rest of the colors").
        """
        effect = str(self.lighting.get("effect", ""))
        return bool(self.profile.get("board_effects") and self.profile.get("draw_cycle_up_to") and self._small
                    and (self.lighting.get("hue_cycle") or effect in OWN_COLOURS)
                    and effect != "off" and not effect.startswith(BOARD)
                    and not (effect in UNIFORM and self._steady_board and self.profile.get("step_cycle", True)))

    @property
    def stepped(self) -> bool:
        """True while RigTheme's own clock drives every light device, one colour for all of them a step (see
        step_spec), on a build whose board otherwise runs its own effects. The board must have a steady colour.

        2026-12-21, the Trofeo PC (Gigabyte B550M on RGB Fusion 2 USB, and two G.Skill Trident Z RGB sticks): the
        board ran its own effect and each memory stick its own, three clocks at three paces, and the owner saw the
        memory "sluggish", later "lag behind the rest of the colors", and asked for "the same schedule" for every
        effect. One clock, RigTheme's, now sets the colour of all of them up to STEP_FPS_MAX times a second, for
        breathing, pulse, steady and the colour cycle alike. Only a look RigTheme has no likeness of (lights off, a
        board effect like Random) is left to the board. A build can turn it off ("step_cycle": false) and so keep
        the board's own effects for every look."""
        return bool(self.profile.get("board_effects") and self.profile.get("step_cycle", True) and not self.drawn
                    and not self.benching and self._steady_board and self._step_spec() is not None)

    def _step_spec(self) -> dict | None:
        """What the one clock renders (step_spec). A look that changes along the lights (ALONG) on a board that takes
        a colour per light is drawn as itself even where the board has no likeness of it (a build's board_map
        without "wave"): it never falls back to one of the board's own effects there (2026-12-22)."""
        spec = step_spec(self.lighting, self.profile.get("board_map"))
        if spec is None and (self._board_direct or self._own_fx) and str(self.lighting.get("effect", "")) in ALONG:
            spec = zone_spec(self.lighting, "fans")
            spec["sweep"] = False
        return spec

    @property
    def board_effects(self) -> bool:
        """The board runs its own effects now: the build profile says its controller does, and this look is not
        one RigTheme draws or steps by itself (see drawn, stepped)."""
        return (bool(self.profile.get("board_effects")) and not self.drawn and not self.stepped and not self.walking
                and not self.benching)

    @property
    def benching(self) -> bool:
        """Identify is on ("rigtheme lights --identify on": every zone in its own colour) and this board can show it:
        it takes a colour per light, or its build drives it light by light anyway. Like the walk, the board is then
        driven light by light, whatever the look. Before 2026-12-22 a board that runs its own effects (any Gigabyte)
        showed nothing of it, and nothing sent the look again when it ended (a B550M DS3H test PC, 2026-12-22)."""
        return bool(self.identify) and (not self.profile.get("board_effects") or self._board_direct)

    @property
    def board_direct(self) -> bool:
        """The motherboard takes a colour per light, so parts on its headers can be lit on their own: by the
        walk of "Add a lit part", and by a style of their own, also on a build whose board otherwise runs its own
        effects (the Trofeo PC's Gigabyte B550M, 2026-12-21)."""
        return self._board_direct

    @property
    def walking(self) -> bool:
        """The lights of "Add a lit part" are to show now. On a board that runs its own effects only where the board
        takes a colour per light: the board is then driven light by light while the walk is up, whatever the look."""
        return self._walk_alive() and (not self.profile.get("board_effects") or self._board_direct)

    @property
    def whole_frames(self) -> bool:
        """This build's controller takes per-light colours only as one write for the whole board."""
        mode = self.profile.get("frames")            # "device", "zone", or unset: decided by the board's name
        return True if self.drawn else (mode == "device" if mode else self._whole_default)   # drawn: one write a device

    @property
    def rate(self) -> float:
        """Frames a second. A build can lower it: whole-board writes over USB are slow on some controllers."""
        try:
            own = self.profile.get("fps") or (WHOLE_FRAME_FPS if self.whole_frames else self.fps)
            if self.drawn:                           # a board's light chip on a slow bus: a few frames a second
                own = self.profile.get("draw_fps") or DEVICE_FPS
            elif self.stepped:                       # wake when the next step is due
                own = 1.0 / self._step_interval()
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
        if self.board_effects or not self.profile.get("zones") or self.profile.get("unmapped"):
            self._size_headers()
            self._dirty = True
        self._read_devices()

    def _read_devices(self) -> None:
        """What every light device can do by itself, read after the headers have their length. The motherboard is
        marked: it is "the rest", and never takes a style of its own."""
        self._dev_sent, self._dev_last, self._taken, self._taken_zones = {}, {}, frozenset(), set()
        try:
            rows = self.backend.devices()
        except Exception as e:
            self.devices = []
            self.log(f"lighting: could not read what each light device can do ({e})")
            return
        for d in rows:
            d["board"] = d.get("type") == "MOTHERBOARD"
        self.devices = rows
        try:
            most = int(self.profile.get("draw_cycle_up_to") or 0)
        except (TypeError, ValueError):
            most = 0
        # Only lights on the slow SMBus count: a USB board draws its headers' lights quickly however long they are
        # (2026-12-21, the Trofeo PC: G.Skill Trident Z RGB on a B550M whose two headers were given 120 lights each.
        # The board kept its own Color Cycle, each memory stick ran its own Spectrum Cycle, and the owner saw the
        # memory "sluggish" and not changing "at the same pace as the rest of the machine").
        slow = sum(d["lights"] for d in rows if d.get("slow", True))
        try:
            own = self.backend.board_modes()
        except Exception:
            own = []
        self._steady_board = any(str(m.get("name", "")).lower() == "static" and m.get("color") for m in own)
        self._board_direct = any(d["board"] and d.get("direct") for d in rows)
        # A PC with no light map whose board takes no colour per light (no Direct mode: an older ASRock Polychrome
        # on the SMBus, a B450M/ac R2.0, 2026-12-23). Colours sent light by light would leave it on its own effect,
        # so it is run as a board that runs its own effects: RigTheme steps its Static colour on its one clock.
        board = next((d for d in rows if d["board"]), None)
        steady = board and any(str(m.get("name", "")).lower() == "static" and m.get("color") for m in board.get("modes") or [])
        was, self._own_fx = self._own_fx, bool(steady and not self._board_direct and not self.profile.get("zones")
                                                and (self._own_fx or not self.profile.get("board_effects")))
        if self._own_fx and not was:
            self.profile = {**self.profile, "board_effects": True}
            self.log(f"lighting: {board['key']} takes no colour per light and this PC has no light map: "
                     "RigTheme steps the board's own Static colour")
        self._gplan = None                           # the headers' lengths may have changed: the parts are placed again
        if self.profile.get("board_effects"):
            self.headers = []
            if self._board_direct:
                self._group_plan()                   # also lists the board's headers for "Add a lit part"
        if self.profile.get("board_effects") and own:
            self.modes = own                         # the owner's app lists them also while RigTheme steps the rig
        self._small = bool(rows) and all(d["direct"] for d in rows) and 0 < sum(d["lights"] for d in rows) and slow <= most
        for d in rows:
            if not d["board"] and (d["modes"] or d["direct"]):
                self.log(f"lighting: {d['key']} ({d['lights']} light(s)) has effects of its own: "
                         + (", ".join(m["name"] for m in d["modes"]) or "none")
                         + ("; it also takes a colour per light" if d["direct"] else ""))

    def _own_devices(self, t: float) -> frozenset:
        """Run every device the owner gave a style of its own, and return their keys: the rest of the rig then
        leaves them out. One of the device's own effects is sent once per change, like a board effect; one of
        RigTheme's patterns is drawn across all of the device's lights as one run, a few times a second."""
        taken = {}
        for d in self.devices:
            # The look's own wish for this part, with the owner's style on top; an owner's effect the part cannot
            # do leaves the look's.
            look = part_style(self.lighting, d) or {}
            for style in ({**look, **(self.device_styles.get(d["key"]) or {})}, look):
                pick = device_choice(style, d)
                if pick:
                    taken[d["key"]] = (d, pick, style)
                    break
        for key in [k for k in self._dev_sent if k not in taken]:        # handed back to the rest of the rig
            del self._dev_sent[key]
            self._dev_last.clear()
            if not self.board_effects:
                try:
                    self.backend.device_direct(key)
                except Exception:
                    pass
            self.log(f"lighting: {key} does what the other lights do again")
        keys = frozenset(taken)
        if keys != self._taken:
            self._taken = keys
            self._taken_zones = {i for d, _, _ in taken.values() for i, _ in d["zones"]}
            self._board, self._dirty = None, True
        if not taken:
            return keys
        off = self.lighting.get("effect") == "off"
        wb = tuple(self.profile.get("white_balance") or (1.0, 1.0, 1.0))
        level = max(0.0, min(1.0, float(self.lighting.get("brightness", 1.0))))
        frame_due = time.monotonic() >= self._dev_next
        for key, (d, (how, name), style) in taken.items():
            chosen = [str(c) for c in (style.get("colors") or []) if c]
            try:
                speed = max(0.0, min(1.0, float(style["speed"]) / 100)) if style.get("speed") is not None else None
            except (TypeError, ValueError):
                speed = None
            sent = self._dev_sent.get(key)
            try:
                if off:
                    if sent != ("off",):
                        self._dev_sent[key] = ("off",)
                        self.backend.device_dark(key)
                        self.log(f"lighting: {key} off")
                elif how == "own":
                    colors = balance(look_colors(self.lighting, chosen), wb)
                    pace = DEVICE_PACE if speed is None else speed     # not the look's: that is tuned for RigTheme's own patterns
                    want = ("own", name, tuple(colors), round(pace, 3), round(level, 3))
                    if sent != want:
                        self._dev_sent[key] = want                    # noted first: a refusal is not tried 30 times a second
                        self.backend.device_effect(key, name, colors, pace, level)
                        self.log(f"lighting: {key} runs its own effect {name}, colours {colors}, speed {pace:.2f}, brightness {level:.2f}")
                else:
                    if sent != ("draw", name):
                        self._dev_sent[key] = ("draw", name)
                        for i, _ in d["zones"]:
                            self._dev_last.pop(i, None)
                        self.backend.device_direct(key)
                        self.log(f"lighting: {key} is drawn by RigTheme ({name})")
                    if not frame_due or d["lights"] <= 0:
                        continue
                    spec = zone_spec(with_choice(self.lighting, name, speed, chosen[0] if chosen else None), "fans")
                    spec["sweep"] = False
                    colors = render_effect(spec, d["lights"], t, self.screen)
                    if wb != (1.0, 1.0, 1.0):
                        colors = balance(colors, wb)
                    at = 0
                    for i, n in d["zones"]:
                        part = colors[at:at + n]
                        at += n
                        if n and part != self._dev_last.get(i):
                            self._dev_last[i] = part
                            self.backend.set_zone(i, part)
            except (ValueError, TypeError, KeyError) as e:            # this device refused: the others carry on
                self.log(f"lighting: {key} did not take that ({e})")
        if frame_due:
            try:
                fps = max(1.0, min(30.0, float(self.profile.get("device_fps") or DEVICE_FPS)))
            except (TypeError, ValueError):
                fps = DEVICE_FPS
            self._dev_next = time.monotonic() + 1.0 / fps
        return keys

    def _zones(self) -> list[dict]:
        """backend.zones(), each with "header" (its length can be set) and "max" (the most lights it takes)."""
        zones = self.backend.zones()
        try:
            limits = self.backend.limits()
        except Exception:
            limits = []
        for i, z in enumerate(zones):
            lim = limits[i] if i < len(limits) else {}
            z["header"] = bool(lim.get("header"))
            z["max"] = max(int(lim.get("max") or 0), z["leds"])
        return zones

    def _group_plan(self) -> dict[int, list[dict]]:
        """{zone index: the parts on that header, as the owner kept them}, for the headers as they are now. Made
        again when the parts change and at every new connection, never kept by zone index: a part is found by its
        device's name and its header's name, so a restart or a new scan by the lighting server cannot move it.

        A part whose header is not there, or is shorter than the part's last light (as the lighting server reports
        its length, after header_leds), is left out and said in parts_warning (status.json): its lights then do what
        the lights round them do. It is never moved or cut short: the part stays as it was kept, for the builder or
        the owner to look at.

        On a build whose board runs its own effects this also lists the board's headers for "Add a lit part"."""
        key = repr(self.groups)
        if self._gplan is not None and key == self._gkey:
            return self._gplan
        try:
            zones = self._zones()
        except Exception as e:
            self.log(f"lighting: could not read the light headers ({e})")
            return {}
        plan, said = {}, []
        for g in self.groups:
            name = g.get("name") or PART_WORDS.get(g.get("kind"), "A part")
            start, last = int(g["start"]), int(g["start"]) + int(g["leds"]) - 1
            at = next((i for i, z in enumerate(zones) if (z["device"], z["zone"]) == (g["device"], g["zone"])), None)
            if at is None:
                said.append(f"{name} needs {g['zone']} lights {start}-{last} on {g['device']}; that header is not there")
            elif zones[at]["leds"] <= last:
                said.append(f"{name} needs {g['zone']} lights {start}-{last}; the header has {zones[at]['leds']}")
            else:
                plan.setdefault(at, []).append(g)
        warn = "; ".join(said)
        if warn != self.parts_warning:
            self.log("lighting: " + (f"check the parts: {warn}" if warn else "every part is on its header again"))
        self.parts_warning = warn
        changed = self._gplan is not None and plan != self._gplan
        self._gplan, self._gkey, self._gsizes = plan, key, {i: z["leds"] for i, z in enumerate(zones)}
        if self.profile.get("board_effects"):
            # The board's headers as they are, for "Add a lit part" (status.json "headers"); not the memory's lights.
            kinds = {d["device"]: d for d in self.devices}
            used = {i: max(int(g["start"]) + int(g["leds"]) for g in gs) for i, gs in plan.items()}
            self.headers = [{"device": z["device"], "zone": z["zone"], "leds": z["leds"], "max": max(z["max"], z["leds"]),
                             "mapped": used.get(i, 0), "fixed": False}
                            for i, z in enumerate(zones)
                            if z.get("header") and (kinds.get(z["device"]) or {}).get("direct")
                            and (kinds.get(z["device"]) or {}).get("type") != "DRAM"] if self._board_direct else []
            if changed:
                self._dirty = True                   # a look RigTheme draws light by light lays them out again
        return plan

    def _build_plan(self) -> None:
        mapped = {(z.get("device"), z.get("zone")): z for z in (self.profile.get("zones") or [])}
        rest = bool(self.profile.get("unmapped"))  # no map of the builder's: headers not listed stay driven whole
        before = {z["index"]: z["leds"] for z in self._plan}
        self._plan = []
        self._order = {}
        # A board that runs its own effects has no map with the owner's parts in it (with_own_parts): while RigTheme
        # draws its look light by light, a part with a style of its own is laid over its header here.
        laid = self._group_plan() if self.profile.get("board_effects") else {}
        zones = self._zones()
        self._whole_default = any(str(z.get("device", "")).lower().startswith(WHOLE_FRAME_BOARDS) for z in zones)
        for i, z in enumerate(zones):
            m = mapped.get((z["device"], z["zone"]))
            if m is not None:                      # a listed header: its own order, else the board's
                self._order[i] = str(m.get("order") or self.profile.get("order") or "rgb")
            if (mapped and m is None and not rest) or (m or {}).get("role") == "skip":
                continue                          # a profile exists and leaves this zone alone
            if i in self._taken_zones:
                continue                          # its device has a style of its own (see _own_devices)
            leds = z["leds"]
            # The map's own count for the header; without one, the light an own part needs it to reach ("least").
            want = int((m or {}).get("leds") or 0) or max(leds, min(int((m or {}).get("least") or 0), z["max"]))
            if m and want != leds:
                try:
                    self.backend.resize(i, want)
                    leds = want
                    now = self.backend.zones()[i]["leds"]    # a header takes no more than its controller allows
                    if now != leds:
                        self.log(f"lighting: {z['zone']} takes {now} light(s), not the {leds} asked for")
                        leds = z["leds"] = now
                    else:
                        z["leds"] = leds
                except Exception as e:
                    self.log(f"lighting: could not resize {z['zone']}: {e}")
            if leds > 0:
                parts = zone_parts(m or {}, leds)
                if laid:                          # the owner's parts on a header the board's look runs whole
                    parts += [{**own_run(g), "laid": True} for g in laid.get(i, [])]
                self._plan.append({"index": i, "leds": leds, "role": (m or {}).get("role", "fans"),
                                   "reverse": bool((m or {}).get("reverse")), "last": None,
                                   # the header's own "reverse" mirrors the lights it had before an own part made it longer
                                   "span": max(0, min(int((m or {}).get("span") or leds), leds)),
                                   "parts": parts})
        # A header that is no longer driven (the owner took its part away) goes dark; it would keep its last colours.
        gone = {i: n for i, n in before.items() if i not in {z["index"] for z in self._plan}
                and i not in self._taken_zones and i < len(zones) and zones[i]["leds"] > 0}
        if gone:
            self._write({i: [(0, 0, 0)] * zones[i]["leds"] for i in gone})
        driven = {z["index"]: max((p["start"] + p["leds"] for p in z["parts"]), default=0) for z in self._plan}
        if self.profile.get("board_effects"):
            self._dirty = False                  # its headers are listed with its parts (see _group_plan)
            return
        # Every light header, and every other zone the map drives, as they are now (the app's "Add a lit part").
        self.headers = [{"device": z["device"], "zone": z["zone"], "leds": z["leds"],
                         "max": max(z["max"], z["leds"]), "mapped": driven.get(i, 0),
                         "fixed": not z.get("header")}
                        for i, z in enumerate(zones) if (z.get("header") or i in driven) and i not in self._taken_zones]
        self._gplan = None                       # the headers as they are now, after any was made longer
        self._group_plan()
        self._dirty = False

    def _walk_alive(self) -> bool:
        """A walk lives until its "until", and no longer than WALK_MOST after that last changed: the app keeps
        moving it on while its window is open, so a window that closed or crashed never leaves the PC dark."""
        w = self.walk
        if not w:
            return False
        now = time.time()
        if w["until"] != self._walk_seen[0]:
            self._walk_seen = (w["until"], min(w["until"], now + WALK_MOST))
        return now <= self._walk_seen[1]

    def _walk_now(self):
        """(walk, zone index, zones) while the lights of "Add a lit part" are to show (see walking), else None."""
        if not self.walking:
            return None
        w = self.walk
        zones = self._zones()
        at = next((i for i, z in enumerate(zones) if (z["device"], z["zone"]) == (w["device"], w["zone"])), None)
        return None if at is None else (w, at, zones)

    def _run_walk(self, w: dict, at: int, zones: list[dict]) -> None:
        """Show the walk on its header and nothing anywhere else, whatever the look, the levels and the lights
        switch say. The header is made long enough for the part while it runs, never past what it allows."""
        if not self._walking:
            self._walking, self._walk_last = True, {}
            self.log(f"lighting: showing the lights of a part being added on {w['zone']}; everything else is dark")
            for key in list(self._dev_sent):         # parts with a style of their own: dark, started again afterwards
                try:
                    self.backend.device_dark(key)
                except Exception:
                    pass
            self._dev_sent, self._dev_last = {}, {}
        need = w["leds"] if w["mode"] == "header" else w["start"] + w["leds"]
        have = zones[at]["leds"]
        want = min(need, zones[at]["max"])
        if want > have:
            self._walk_sizes.setdefault(at, have)
            try:
                self.backend.resize(at, want)
                zones = self._zones()
                self._walk_last.pop(at, None)
            except Exception as e:
                self.log(f"lighting: could not make {w['zone']} longer for the part ({e})")
        frame = {}
        for i, z in enumerate(zones):
            if z["leds"] <= 0 or i in self._taken_zones:
                continue
            colors = [(0, 0, 0)] * z["leds"]
            if i == at:
                colors = walk_colors(w["mode"], z["leds"], w["start"], w["leds"], w["lanes"], w["reverse"],
                                     w["serpentine"], time.time() - w["at"])
            if colors != self._walk_last.get(i):
                frame[i] = self._walk_last[i] = colors
        self._write(frame)

    def _end_walk(self) -> None:
        """The walk is over: every header back to the length it had, and the look painted again."""
        self._walking, self._walk_last = False, {}
        for i, n in self._walk_sizes.items():
            try:
                self.backend.resize(i, n)
            except Exception:
                pass
        self._walk_sizes = {}
        self._dev_sent, self._dev_last, self._dirty = {}, {}, True
        self._step_last, self._step_next, self._gplan = None, 0.0, None     # the one clock paints every light again
        self.log("lighting: the part's lights are done; back to the look")
        self.sync()

    def _step_interval(self) -> float:
        """Seconds between two steps of the one clock: what a build pins ("step_fps"), else STEP_HEADROOM times
        the median time the last steps took to reach every device, between 1/STEP_FPS_MAX and 1/STEP_FPS."""
        try:
            pinned = float(self.profile.get("step_fps") or 0)
        except (TypeError, ValueError):
            pinned = 0.0
        if pinned > 0:
            return 1.0 / max(1.0, min(30.0, pinned))
        costs = sorted(self._step_costs)
        need = STEP_HEADROOM * costs[len(costs) // 2] if costs else 0.0
        return max(1.0 / STEP_FPS_MAX, min(1.0 / STEP_FPS, need))

    def _step_lead(self) -> float:
        """Seconds ahead of the clock the SMBus devices' colour is taken ("slow_lead_ms" in the build profile, from
        write_timing on that PC), so a write that lands late shows the colour of the moment it lands. 0: none."""
        try:
            return max(0.0, min(0.5, float(self.profile.get("slow_lead_ms") or 0) / 1000))
        except (TypeError, ValueError):
            return 0.0

    def _step(self, t: float, taken: frozenset) -> None:
        """One step of the one clock (see stepped). The colour comes from the effect's time t every step, never
        from the step before, so nothing drifts however late a step is; an unchanged colour is not sent again."""
        now = time.monotonic()
        if now < self._step_next:
            return
        spec = self._step_spec()
        wb = tuple(self.profile.get("white_balance") or (1.0, 1.0, 1.0))
        def colour(at: float) -> Color:
            c = render_effect(spec, 1, at, self.screen)[0]
            return balance([c], wb)[0] if wb != (1.0, 1.0, 1.0) else c
        color = colour(t)
        lead = self._step_lead()
        slow = colour(t + lead) if lead else None
        lights = self._step_parts(t, spec, wb, lead, color, slow, taken)
        if (color, slow, taken, lights) != self._step_last:        # a part handed back by its own style is painted at once
            began = time.perf_counter()
            try:
                if lights:
                    self.backend.steady_color(color, skip=taken, slow=slow, lights=lights)
                else:                                                # nothing of its own anywhere: exactly as before
                    self.backend.steady_color(color, skip=taken, slow=slow)
            except (ValueError, TypeError, KeyError) as e:
                self.log(f"lighting: could not step the colour ({e})")
            self._step_costs = (self._step_costs + [time.perf_counter() - began])[-STEP_SAMPLES:]
            self._step_last = (color, slow, taken, lights)
            said = (spec.get("effect"), bool(spec.get("hue_cycle")), len(self._step_costs) >= STEP_SAMPLES)
            if said != self._step_said:
                self._step_said = said
                what = str(spec.get("effect")) + (" in the RGB colour cycle" if spec.get("hue_cycle") else "")
                costs = sorted(self._step_costs)
                self.log(f"lighting: {what} is stepped by RigTheme on every device at once, "
                         f"{1.0 / self._step_interval():.0f} colours a second"
                         + (f" (one step to every device takes {costs[len(costs) // 2] * 1000:.0f} ms)" if said[2] else ""))
        self._step_next = now + self._step_interval()

    def _styled(self, g: dict) -> dict | None:
        return own_part_style(self.device_styles, g, self.lighting)

    def _step_parts(self, t: float, rest: dict, wb, lead: float, color: Color, slow: Color | None,
                    taken: frozenset) -> dict:
        """The lights of the headers that carry parts with a style of their own, for one step of the one clock:
        {device key: {zone index: colours}}, or {} when no part has one (the step is then one colour, as before).

        Every light of such a header shows the step's colour, but each styled part's lights show its own style
        (group_spec) worked out at the same moment t (t plus the lead on a device on the SMBus, as its colour is).
        Only a device that takes a colour per light can show them; the memory and the board's single lights keep
        the step's colour."""
        # A look that changes along the lights (ALONG) is drawn on every part, styled or not, and along every header
        # and device that takes a colour per light: one colour a step cannot show it. It is drawn as the look itself
        # (look), not as the board effect it stands for on the step (rest).
        look = zone_spec(self.lighting, str(rest.get("_role") or "fans"))
        look["sweep"], look["seed"] = False, rest.get("seed", 0)
        flows = look.get("effect") in ALONG or rest.get("effect") in PER_LIGHT
        base_spec = look if look.get("effect") in ALONG else rest
        styled = [g for g in self.groups if flows or self._styled(g)]
        if not (styled or flows) or not getattr(self.backend, "direct", True):
            return {}
        plan = self._group_plan()
        out = {}
        for d in self.devices:
            if not d.get("direct") or d["key"] in taken:
                continue
            late = d.get("slow", True) and lead > 0
            at, base = (t + lead, slow) if late and slow is not None else (t, color)
            zones = {}
            for i, size in d["zones"]:
                mine = [g for g in plan.get(i, []) if flows or self._styled(g)]
                n = self._gsizes.get(i, 0)
                if flows and not mine and int(size) > 1:     # a header or light device with no parts (a memory
                    run = render_effect(base_spec, int(size), at, self.screen)    # stick): it flows too, on the same clock
                    zones[i] = balance(run, wb) if wb != (1.0, 1.0, 1.0) else run
                    continue
                if not mine or n <= 0:
                    continue
                colors = [base] * n
                for g in mine:
                    spec = group_spec(self.lighting, self._styled(g), base_spec) or base_spec
                    run = own_run(g)
                    part = lane_colors(spec, run["leds"], run["lanes"], at, self.screen, run["serpentine"])
                    if run["reverse"]:
                        part = part[::-1]
                    if wb != (1.0, 1.0, 1.0):
                        part = balance(part, wb)
                    colors[run["start"]:run["start"] + run["leds"]] = part
                zones[i] = colors
            if zones:
                out[d["key"]] = zones
        return out

    def step(self, t: float) -> None:
        if self.groups and self.profile.get("board_effects") and self._board_direct:
            self._group_plan()                       # notices a part added, moved or taken away
        walk = self._walk_now()
        if walk:
            self._run_walk(*walk)
            return
        if self._walking:
            self._end_walk()
            t = time.monotonic() - self.epoch
        if self._benched and not self.benching:      # identify is over: the look is sent again, whole
            self._board, self._dirty, self._dev_sent, self._dev_last = None, True, {}, {}
            self._step_last, self._step_next = None, 0.0
            self.log("lighting: identify is off; back to the look")
        self._benched = self.benching
        taken = self._own_devices(t) if (self.device_styles or self._dev_sent or self.lighting.get("parts")) else frozenset()
        if self.stepped:                             # one clock for the whole rig: one colour for all, a step at a time
            self._step(t, taken)
            self._board, self._dirty = None, False
            return
        self._step_last, self._step_said, self._step_costs = None, None, []
        if self.board_effects and any(self._styled(g) for g in self.groups):
            if not self._groups_said:                # its parts cannot be told apart from the rest: said once
                self._groups_said = True
                self.log("lighting: the board runs this look's effect itself, so the parts on its headers show it too; "
                         "their own styles come back with a look RigTheme draws or steps")
        else:
            self._groups_said = False
        if self.board_effects:                       # the board animates by itself: one command per change
            want = board_plan(self.lighting, tuple(self.profile.get("white_balance") or (1.0, 1.0, 1.0)),
                              self.profile.get("board_map"))
            if want != self._board:
                # For an effect that takes several colours: the look's own, dimmed like the one colour. A theme's
                # own board colour, and lights off, stay one colour.
                many = None
                if not (self.lighting.get("board") or {}).get("color") and self.lighting.get("effect") != "off":
                    level = max(0.0, min(1.0, float(self.lighting.get("brightness", 1.0))))
                    wb = tuple(self.profile.get("white_balance") or (1.0, 1.0, 1.0))
                    many = balance([tuple(round(c * level) for c in px) for px in look_colors(self.lighting)], wb)
                extra = {k: v for k, v in (("skip", taken), ("palette", many)) if v and (k == "skip" or len(v) > 1)}
                self.backend.board_effect(*want, **extra)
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
            own = []
            for k, p in enumerate(z["parts"]):            # usually one part: the whole header
                style = own_part_style(self.device_styles, p, self.lighting) if p.get("own") else None
                if p.get("laid") and not style:
                    continue                              # laid over the header: it shows what the header shows
                spec = zone_spec(self.lighting, p["role"])
                spec.setdefault("seed", z["index"] + 31 * k)      # zones do not all show the same flakes
                if style:                                 # the owner's style for this part, on the same clock
                    spec = group_spec(self.lighting, style, spec) or spec
                part = lane_colors(spec, p["leds"], p["lanes"], t, self.screen, p["serpentine"])
                if p["reverse"]:
                    part = part[::-1]
                if p.get("own"):                          # a part the owner added: after the header's own mirror
                    own.append((p["start"], part))
                else:
                    colors[p["start"]:p["start"] + p["leds"]] = part
            if z["reverse"]:
                colors[:z["span"]] = colors[:z["span"]][::-1]
            for start, part in own:
                colors[start:start + len(part)] = part
            if wb != (1.0, 1.0, 1.0):
                colors = balance(colors, wb)
            if colors != z["last"]:               # a static theme writes once, not 30 times a second
                frame[z["index"]] = colors
                z["last"] = colors
        self._write(frame)
        if frame and self.drawn:                  # memory on the SMBus: the next frame waits for the server to take this one
            sync = getattr(self.backend, "sync", None)
            if sync:
                sync()

    def _release_from_windows(self) -> bool:
        """The devices RigTheme drives are taken from Windows 11 Dynamic Lighting (see winlighting.py), and how that
        stands is logged at every connection and kept for status.json. True when a device was taken just now: the
        caller then reconnects, because a light controller Windows has just let go of may ignore the commands sent
        in the same second (CUSTOMPC-3429, 2026-12-22). A build profile with "keep_windows_lighting": true leaves
        Windows as it is (a bench test)."""
        keep = bool(self.profile.get("keep_windows_lighting"))
        try:
            from .winlighting import check
            got = check(getattr(self.backend, "locations", lambda: [])(), release=not keep)
        except Exception as e:
            self.windows_lighting = {"error": str(e)}
            self.log(f"lighting: could not check Windows Dynamic Lighting ({e})")
            return False
        self.windows_lighting = {"devices": [{"ids": d["ids"], "state": d["state"]} for d in got["devices"]],
                                 "missing": got["missing"], "providers": got["providers"], "kept": keep}
        for d in got["devices"]:
            if d["state"] == "released":
                self.log(f"lighting: Windows Dynamic Lighting turned off for {d['ids']} "
                         "(it painted the lights in the Windows accent colour over RigTheme's)")
            elif d["state"] == "held":
                self.log(f"lighting: Windows Dynamic Lighting still holds {d['ids']} (left on: keep_windows_lighting)")
            else:
                self.log(f"lighting: Windows Dynamic Lighting for {d['ids']}: {d['state']}")
        for ids in got["missing"]:
            self.log(f"lighting: Windows Dynamic Lighting has no entry for {ids}")
        for name in got["providers"]:
            self.log(f"lighting: another program is set up to paint the lights through Windows: {name}. "
                     "Remove it, or it may take the lights back")
        return any(d["state"] == "released" for d in got["devices"])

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
                    if hasattr(self.backend, "native_cfg"):
                        self.backend.native_cfg = self.profile.get("msi_7c35") or {}
                    self.backend.connect()
                    self.connected, self._dirty, self._board = True, True, None
                    self._plan, self._walking, self._walk_last, self._walk_sizes = [], False, {}, {}
                    self._step_last, self._step_next = None, 0.0          # a new connection: step again at once
                    self._on_connect()
                    self.log(f"lighting: connected, {len(self.backend.zones())} zone(s)")
                    for note in getattr(self.backend, "notes", None) or []:
                        self.log(f"lighting: {note}")
                    if self._release_from_windows() and self._win_retakes < 3:
                        self._win_retakes += 1           # Windows has just let go: connect afresh in a moment
                        self.log("lighting: connecting again in 2 s, now that Windows has let go of the lights")
                        self.backend.close()
                        self.connected = False
                        self._stop.wait(2)
                        continue
                    self._survey()
                    if self.drawn:
                        self.log("lighting: this look's colour cycle is drawn by RigTheme on every light, so all parts change together")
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
            if self.backend.direct == self.board_effects:
                continue                             # what the survey found: this look is driven the other way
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

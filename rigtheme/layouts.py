"""Named overlay layouts.

A theme can place every widget by hand, but most themes only need "which
layout, which colours". `screen.overlay` holds that choice and this module
turns it into widgets for the screen's shape, so the same few settings work
on a tall pump screen, a square one and a wide case strip.
"""
from __future__ import annotations

import colorsys

LAYOUTS = ("gauges", "minimal", "clock", "gpu", "none")
# The readouts a PC's owner can switch on and off for the whole screen (state.json "readouts", a list of these).
# "time" is the clock with its date; "gpu" and "cpu" are the dials (the GPU one with its three bars).
PARTS = ("time", "weather", "gpu", "cpu")
OWN = {"gpu": ("time", "weather", "gpu"), "gauges": ("time", "gpu", "cpu"), "minimal": ("time", "gpu", "cpu"),
       "clock": ("time",), "none": ()}          # what each named layout shows when the owner has not chosen
DEFAULTS = {"layout": "gauges", "text": "#FFFFFF", "label": "#FFFFFFAA", "accent": "#FFFFFF",
            "track": "#FFFFFF33", "font": "light", "warn": "#FF4D6D"}


DARK = "#0A0C10"            # the ink on a white theme: near-black
INK_LUMINANCE = 0.055       # how dark the ink is: dark enough to stand out, light enough to still show its colour


def _luminance(r: float, g: float, b: float) -> float:
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _hex(h: float, s: float, v: float) -> str:
    return "#%02X%02X%02X" % tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h, s, v))


def tones(color: str | None) -> dict | None:
    """The three tones the clock and the gauges wear on a theme of `color` ("#RRGGBB", or "rainbow").

    The owner's rule (2026-12-12, second round): they must stand out from the picture, which is full of the
    theme's colour, without leaving the theme: "like black on white". So they stay in the theme's own colour
    and stand out by tone:
      ink    a deep shade of the colour (near-black on white): the clock's face, the body of the dial
      paper  a pale tint of it (white on white): the edge round everything in ink
      fill   a bright tint of it: what fills the dial and the bars as the reading rises
    A colour cycle has no colour of its own and is treated like white.
    """
    if not color:
        return None
    if str(color).lower() == "rainbow":
        return {"ink": DARK, "paper": "#FFFFFF", "fill": "#FFFFFF"}
    try:
        r, g, b = (int(str(color).lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return None
    h, s, _ = colorsys.rgb_to_hsv(r, g, b)
    if s < 0.2:
        return {"ink": DARK, "paper": "#FFFFFF", "fill": "#FFFFFF"}
    deep = h - 0.05 if 0.09 < h < 0.19 else h      # a dark yellow turns olive; lean it to orange and it is bronze
    v = 0.60                                       # blue is dark at any strength; green and gold must come down
    while v > 0.22 and _luminance(*colorsys.hsv_to_rgb(deep, 0.9, v)) > INK_LUMINANCE:
        v -= 0.01
    return {"ink": _hex(deep, 0.9, v), "paper": _hex(h, 0.10, 1.0), "fill": _hex(h, 0.5, 1.0)}


def chosen(raw) -> list[str] | None:
    """The owner's choice of readouts as stored, cleaned: a list in PARTS order, or None when they have not chosen."""
    if not isinstance(raw, (list, tuple)):
        return None
    return [p for p in PARTS if p in raw]


def own_parts(overlay: dict | None) -> list[str]:
    """What a theme's own layout shows, in the owner's terms: where the switches start before any choice."""
    return list(OWN.get(str((overlay or {}).get("layout") or DEFAULTS["layout"]), ())) if overlay else []


def expand(overlay: dict, shape: str, key: str | None = None, parts=None) -> list[dict]:
    """Widgets for one screen shape ('tall', 'square' or 'wide'). key: the theme's colour, for the contrast rule.

    parts: the owner's own choice of readouts (see PARTS). When given, every theme is drawn with exactly those,
    in the one arrangement that can hold any mix of them, wearing the theme's own colours.
    """
    o = {**DEFAULTS, **{k: v for k, v in (overlay or {}).items() if v not in (None, "")}}
    layout = o["layout"]
    if parts is not None:
        show = frozenset(chosen(parts) or ())
        if not show:
            return []
        o["_tones"] = tones(key) if str(o.get("contrast") or ("auto" if layout == "gpu" else "off")) == "auto" else None
        shadow = None if o.get("outline") else o.get("shadow")
        return _gpu(o, shape, lambda **kw: {"type": "text", **({"shadow": shadow} if shadow else {}), **kw}, show)
    if layout == "none":
        return []
    # "contrast": "auto" (the gpu layout's default) follows the rule, "off" keeps the theme's own colours.
    rule = str(o.get("contrast") or ("auto" if layout == "gpu" else "off"))
    o["_tones"] = tones(key) if rule == "auto" else None
    text, label, accent, track, font, warn = (o[k] for k in ("text", "label", "accent", "track", "font", "warn"))
    shadow, card = (None if o.get("outline") else o.get("shadow")), o.get("card")

    def txt(**kw):
        if shadow:
            kw["shadow"] = shadow
        return {"type": "text", **kw}

    def clock(x, y, size):
        return [{"type": "clock", "format": "%H:%M", "x": x, "y": y, "size": size, "color": text, "font": font,
                 **({"shadow": shadow} if shadow else {})}]

    def backing(w, h):
        return [{"type": "card", "x": 0.5, "y": 0.5, "w": w, "h": h, "radius": 0.06, "fill": card}] if card else []

    def gauge(source, name, x, y, radius, hot, dy, num, lab):
        return [
            {"type": "ring", "source": source, "min": 20, "max": 95, "x": x, "y": y, "radius": radius,
             "thickness": radius * 0.09, "color": accent, "track": track, "warn": {"above": hot, "color": warn}},
            txt(text="{" + source + ":.0f}°", x=x, y=y - dy * 0.1, size=num, color=text, font=font),
            txt(text=name, x=x, y=y + dy, size=lab, color=label, font="semibold"),
        ]

    def bars(x, y, w, gap, h):
        return [{"type": "bar", "source": s, "x": x, "y": y + i * gap, "w": w, "h": h, "color": accent, "track": track}
                for i, s in enumerate(("cpu_load", "gpu_load"))]

    def reading(source, name, x, y, num, lab, gap):
        return [txt(text="{" + source + ":.0f}°", x=x, y=y, size=num, color=text, font=font),
                txt(text=name, x=x, y=y + gap, size=lab, color=label, font="semibold")]

    # x and y are fractions of the screen; sizes are fractions of its shorter side.
    if layout == "gpu":
        return _gpu(o, shape, txt)
    if layout == "clock":
        size = {"tall": 0.26, "square": 0.3, "wide": 0.52}[shape]
        return backing(0.8, 0.4 if shape == "tall" else 0.7) + clock(0.5, 0.5, size)
    if layout == "minimal":
        if shape == "tall":
            return (backing(0.84, 0.5) + clock(0.5, 0.38, 0.24)
                    + reading("cpu_temp", "CPU", 0.32, 0.55, 0.13, 0.045, 0.055)
                    + reading("gpu_temp", "GPU", 0.68, 0.55, 0.13, 0.045, 0.055))
        if shape == "square":
            return (backing(0.88, 0.7) + clock(0.5, 0.36, 0.26)
                    + reading("cpu_temp", "CPU", 0.32, 0.64, 0.14, 0.05, 0.11)
                    + reading("gpu_temp", "GPU", 0.68, 0.64, 0.14, 0.05, 0.11))
        return (backing(0.94, 0.8) + clock(0.24, 0.5, 0.5)
                + reading("cpu_temp", "CPU", 0.6, 0.44, 0.36, 0.1, 0.3)
                + reading("gpu_temp", "GPU", 0.82, 0.44, 0.36, 0.1, 0.3))
    # gauges
    if shape == "tall":
        return (backing(0.86, 0.86) + clock(0.5, 0.14, 0.13)
                + gauge("cpu_temp", "CPU", 0.5, 0.36, 0.2, 85, 0.08, 0.17, 0.05)
                + gauge("gpu_temp", "GPU", 0.5, 0.68, 0.2, 83, 0.08, 0.17, 0.05) + bars(0.5, 0.90, 0.6, 0.03, 0.014))
    if shape == "square":
        return (backing(0.92, 0.92) + clock(0.5, 0.16, 0.13)
                + gauge("cpu_temp", "CPU", 0.27, 0.52, 0.2, 85, 0.17, 0.15, 0.05)
                + gauge("gpu_temp", "GPU", 0.73, 0.52, 0.2, 83, 0.17, 0.15, 0.05) + bars(0.5, 0.86, 0.7, 0.05, 0.016))
    return (backing(0.96, 0.84) + clock(0.13, 0.5, 0.34)
            + gauge("cpu_temp", "CPU", 0.38, 0.5, 0.36, 85, 0.36, 0.30, 0.09)
            + gauge("gpu_temp", "GPU", 0.62, 0.5, 0.36, 83, 0.36, 0.30, 0.09) + bars(0.86, 0.42, 0.18, 0.16, 0.035))


def _gpu(o: dict, shape: str, txt, show=frozenset(("time", "weather", "gpu"))) -> list[dict]:
    """Clock, date and weather on one side; a GPU load dial with temperature, memory and power on the other.

    Made for builds whose cooler already shows the CPU. A dark wash sits behind both groups so they read over
    any video, and the middle of the picture is left clear. `show` is which of PARTS to draw: the owner can
    take any of them away, or add a CPU load dial (it sits beside the GPU's, or in its place).
    """
    text, label, accent, track, font, warn = (o[k] for k in ("text", "label", "accent", "track", "font", "warn"))
    scrim = o.get("scrim") or "#000000A6"
    rimmed = bool(o.get("outline"))            # readouts carry their own dark rim: no wash, no drop shadow
    shadow = {"shadow": o["shadow"]} if o.get("shadow") and not rimmed else {}
    h12 = str(o.get("clock", "12h")) != "24h"
    # The clock and the gauges stand out by tone, inside the theme's own colour (see tones): ink with a paper
    # edge, where everything else is light with a dark edge. The dial and the bars are solid ink, so they show
    # when empty, and fill with the bright tint as the reading rises.
    tone = o.get("_tones")
    clock_color, tick = text, label[:7] + "70"
    worn, pipe = {}, {}
    if tone:
        clock_color, accent, track = tone["ink"], tone["fill"], tone["ink"]
        worn = {"rim": tone["paper"] + "F2"}
        pipe = {"inset": 0.56}                     # the filling is narrower than the body, which frames it

    def time_(x, y, size, anchor):
        return [{"type": "clock", "format": "%-I:%M" if h12 else "%H:%M", "x": x, "y": y, "size": size,
                 "color": clock_color, "font": font, "anchor": anchor, **shadow, **worn,
                 **({"suffix": "%p", "suffix_color": clock_color if tone else label} if h12 and anchor[0] == "l" else {})}]

    def date(x, y, size, anchor):
        return [{"type": "clock", "format": "%A, %B %-d", "x": x, "y": y, "size": size, "color": label,
                 "font": "semibold", "anchor": anchor, **shadow}]

    def weather(x, y, k, room):
        """Pictogram, temperature, then condition over high/low. k scales the group; hidden without a forecast."""
        return [
            {"type": "icon", "source": "weather_icon", "when": "weather_temp", "x": x + 0.6 * k * _AR[shape], "y": y,
             "size": 1.15 * k, "color": text},
            txt(text="{weather_temp:.0f}°", when="weather_temp", x=x + 1.45 * k * _AR[shape], y=y, size=k, color=text,
                font=font, anchor="lm"),
            txt(text="{weather_text}", when="weather_temp", x=x + 3.55 * k * _AR[shape], y=y - 0.26 * k * _VR[shape],
                size=0.5 * k, color=text, font="semibold", anchor="lm", fit=room),
            txt(text="H {weather_hi:.0f}°   L {weather_lo:.0f}°", when="weather_hi", x=x + 3.55 * k * _AR[shape],
                y=y + 0.32 * k * _VR[shape], size=0.42 * k, color=label, font="semibold", anchor="lm"),
        ]

    def dial(x, y, radius, part="gpu"):
        base = {"type": "gauge", "source": part + "_load", "min": 0, "max": 100, "x": x, "y": y, "radius": radius,
                "thickness": radius * 0.13, "color": accent, "track": track, "tick": tick}
        # With tones the ring wears the paper edge and the tick marks keep the dark one, so they are two widgets.
        rings = [{**base, "parts": "ticks"}, {**base, "parts": "ring", **pipe, **worn}] if tone else [base]
        # The CPU dial has no bars beside it, so its temperature sits inside it (only where the PC reports one).
        inside = [txt(text="{cpu_temp:.0f}°C", when="cpu_temp", x=x, y=y + radius * 0.40 * _VR[shape], size=radius * 0.17,
                      color=label, font="semibold")] if part == "cpu" else []
        return rings + [
            txt(text="{" + part + "_load:.0f}%", x=x, y=y - radius * 0.06 * _VR[shape], size=radius * 0.62, color=text, font=font),
            txt(text=part.upper(), x=x, y=y + radius * 0.74 * _VR[shape], size=radius * 0.2, color=label, font="semibold"),
        ] + inside

    def stats(x0, x1, ys, num, lab):
        rows = (("TEMP", "{gpu_temp:.0f}°C", {"source": "gpu_temp", "min": 30, "max": 90,
                                               "warn": {"above": 83, "color": warn}}),
                ("MEMORY", "{gpu_mem_used_gb:.1f} GB", {"source": "gpu_mem_load"}),
                ("POWER", "{gpu_power:.0f} W", {"source": "gpu_power_load"}))
        out = []
        for y, (name, value, bar) in zip(ys, rows):
            out += [txt(text=name, x=x0, y=y, size=lab, color=label, font="semibold", anchor="ls"),
                    txt(text=value, x=x1, y=y, size=num, color=text, font=font, anchor="rs"),
                    {"type": "bar", "x": (x0 + x1) / 2, "y": y + num * 0.42 * _VR[shape], "w": x1 - x0,
                     "h": max(0.008, num * (0.15 if tone else 0.11)), "color": accent, "track": track, **pipe, **worn,
                     **bar}]
        return out

    clk, wx, gpu, cpu = ("time" in show, "weather" in show, "gpu" in show, "cpu" in show)
    if shape == "wide":
        # Left: the clock over the weather; either one alone is larger and sits at mid height.
        if clk and wx:
            left = time_(0.034, 0.47, 0.40, "ls") + date(0.036, 0.615, 0.085, "lm") + weather(0.034, 0.805, 0.15, 0.10)
        elif clk:
            left = time_(0.034, 0.58, 0.46, "ls") + date(0.036, 0.75, 0.095, "lm")
        else:
            left = weather(0.034, 0.5, 0.21, 0.14) if wx else []
        # Right: the GPU dial with its name and bars; the CPU dial beside it, or alone at the right edge.
        right, reach = [], 1.0
        if gpu:
            right += (dial(0.735, 0.52, 0.33)
                      + [txt(text="{gpu_name}", when="gpu_name", x=0.848, y=0.2, size=0.066, color=text, font="semibold",
                             anchor="lm", fit=0.127)]
                      + stats(0.848, 0.975, (0.40, 0.60, 0.80), 0.095, 0.052))
            reach = 0.66
        if cpu:
            right += dial(0.545 if gpu else 0.895, 0.52, 0.33, "cpu")
            reach = 0.47 if gpu else 0.82
        wash = []
        if not rimmed:
            if left:
                wash.append({"type": "scrim", "x": 0.21, "y": 0.5, "from": 0.0, "solid": 0.30, "to": 0.42, "color": scrim})
            if right:
                wash.append({"type": "scrim", "x": 0.78, "y": 0.5, "from": 1.0, "solid": reach, "to": reach - 0.10,
                             "color": scrim})
        return wash + left + right
    wash = [] if rimmed else [{"type": "card", "x": 0.5, "y": 0.5, "w": 1.0, "h": 1.0, "radius": 0.0, "fill": scrim}]
    if shape == "tall":
        top = (time_(0.5, 0.095, 0.25, "mm") + date(0.5, 0.195, 0.07, "mm") if clk else []) \
            + (weather(0.2, 0.275 if clk else 0.14, 0.12, 0.3) if wx else [])
        if gpu and cpu:
            dials = dial(0.27, 0.52, 0.2, "cpu") + dial(0.73, 0.52, 0.2)
        else:
            dials = dial(0.5, 0.52, 0.3, "gpu" if gpu else "cpu") if gpu or cpu else []
        return wash + top + dials + (stats(0.14, 0.86, (0.78, 0.86, 0.94), 0.085, 0.05) if gpu else [])
    top = (time_(0.5, 0.13, 0.2, "mm") + date(0.5, 0.275, 0.06, "mm") if clk else []) \
        + (weather(0.24, 0.39 if clk else 0.2, 0.1, 0.3) if wx else [])
    if gpu and cpu:                                  # two small dials, then the GPU's bars in what is left
        return (wash + top + dial(0.17, 0.72, 0.15, "cpu") + dial(0.47, 0.72, 0.15)
                + stats(0.67, 0.95, (0.62, 0.76, 0.90), 0.048, 0.03))
    if gpu:
        return wash + top + dial(0.28, 0.72, 0.2) + stats(0.56, 0.94, (0.62, 0.76, 0.90), 0.066, 0.038)
    return wash + top + (dial(0.5, 0.72, 0.2, "cpu") if cpu else [])


# Sizes are fractions of the shorter side but x and y are fractions of the whole screen; these turn a size into
# an x step (_AR) or a y step (_VR) for each shape, using typical proportions (wide 1920x462, tall 480x800).
_AR = {"wide": 462 / 1920, "tall": 1.0, "square": 1.0}
_VR = {"wide": 1.0, "tall": 480 / 800, "square": 1.0}

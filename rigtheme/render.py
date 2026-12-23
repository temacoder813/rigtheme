"""Turns a theme into pictures: animated background + sensor overlay.

Backgrounds are either generated here (no third-party footage, so nothing to
license), a still image, or a video decoded by ffmpeg. The overlay is drawn
separately with a transparent background so panels that composite on the
device (Cougar) can take it on its own.
"""
from __future__ import annotations

import io
import math
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import fitted as _fitted
from .theme import Theme

TAU = 2 * math.pi
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def rgb(hexstr: str) -> tuple[int, int, int]:
    h = hexstr.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgba(hexstr: str, default_alpha: int = 255) -> tuple[int, int, int, int]:
    h = hexstr.lstrip("#")
    a = int(h[6:8], 16) if len(h) >= 8 else default_alpha
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a


# --------------------------------------------------------------------------
# Generated backgrounds. Every generator repeats exactly every loop_seconds,
# so it can also be baked into a seamless video for upload-type panels.
def pulse_shape(x: float) -> float:
    """One soft pulse over x in 0..1: a quick swell, then a long fade. Shared by the snow video and the fan lights."""
    x %= 1.0
    return math.sin(math.pi * x / 0.36) ** 2 if x < 0.18 else math.exp(-(x - 0.18) / 0.22)


def snow_pulses(loop: float, seconds: float) -> int:
    """Whole pulses per loop, as near to one every `seconds` as fits, so the pulse loops with the video."""
    return max(1, round(loop / max(0.5, seconds)))


# --------------------------------------------------------------------------
class GeneratedBackground:
    def __init__(self, bg: dict, w: int, h: int):
        self.w, self.h = w, h
        self.kind = bg.get("generator", "solid")
        self.p = bg.get("params") or {}
        self.loop = float(self.p.get("loop_seconds", 20))
        scale = max(1.0, max(w, h) / 220.0)      # work small, upscale: smooth and cheap
        self.lw, self.lh = max(2, round(w / scale)), max(2, round(h / scale))
        ys, xs = np.mgrid[0:self.lh, 0:self.lw].astype(np.float32)
        self.x = xs / max(1, self.lw - 1)
        self.y = ys / max(1, self.lh - 1)
        self.colors = [np.array(rgb(c), dtype=np.float32) for c in (self.p.get("colors") or ["#101418"])]
        self.base = np.array(rgb(self.p.get("base", "#0B1020")), dtype=np.float32)
        self._static: Image.Image | None = None
        part = self.p.get("particles")
        self.particles = None
        if part:
            rng = np.random.default_rng(int(part.get("seed", 7)))
            n = int(part.get("count", 40))
            depth = rng.uniform(0.5, 1.0, n)              # near flakes are bigger and fall faster
            fall = part.get("fall_seconds")
            if fall:                                      # whole trips per loop, so the video repeats cleanly
                slow, fast = (float(fall[0]), float(fall[-1])) if isinstance(fall, (list, tuple)) else (float(fall) * 1.6, float(fall))
                laps = np.maximum(1, np.round(self.loop / (slow + (fast - slow) * (depth - 0.5) * 2))).astype(int)
            else:
                laps = rng.integers(1, 3, n)
            self.particles = {
                "x": rng.random(n), "y": rng.random(n), "seed": rng.random(n) * TAU,
                "laps": laps * (1 if part.get("direction", "down") == "down" else -1),
                "size": depth * float(part.get("size", 0.012)),
                "color": rgba(part.get("color", "#FFFFFFCC"), 204),
                "sway": float(part.get("sway", 0.02)), "twinkle": bool(part.get("twinkle", True)),
                "drift": part.get("direction", "down") != "none",
            }

    def _up(self, arr: np.ndarray) -> Image.Image:
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        return img.resize((self.w, self.h), Image.Resampling.BICUBIC)

    def _field(self, ph: float) -> Image.Image:
        k = self.kind
        if k == "solid":
            if self._static is None:
                self._static = Image.new("RGB", (self.w, self.h), rgb(self.p.get("color", "#101418")))
            return self._static
        if k == "gradient":   # soft blobs of colour circling the centre
            n = len(self.colors)
            acc = np.zeros((self.lh, self.lw, 3), np.float32)
            wsum = np.zeros((self.lh, self.lw), np.float32)
            for i, c in enumerate(self.colors):
                a = ph + i * TAU / n
                cx, cy = 0.5 + 0.38 * math.cos(a), 0.5 + 0.38 * math.sin(a + i)
                wgt = np.exp(-((self.x - cx) ** 2 + (self.y - cy) ** 2) / 0.16)
                acc += wgt[..., None] * c
                wsum += wgt
            return self._up(acc / wsum[..., None])
        if k == "aurora":     # glowing ribbons over a base colour
            out = np.broadcast_to(self.base, (self.lh, self.lw, 3)).copy()
            along, across = (self.y, self.x) if self.h > self.w else (self.x, self.y)
            for i, c in enumerate(self.colors):
                centre = (i + 1) / (len(self.colors) + 1) + 0.12 * np.sin(TAU * along * (1 + 0.5 * i) + ph * (1 + i % 2) + i)
                glow = np.exp(-((across - centre) / 0.11) ** 2) * (0.55 + 0.25 * math.sin(ph + i * 1.7))
                out += glow[..., None] * (c - out) * float(self.p.get("strength", 0.9))
            return self._up(out)
        if k == "snow":       # winter sky: top-to-bottom wash, drifting mist, a soft swell in step with the fan lights
            top, bottom = self.colors[0], self.colors[-1]
            out = top + (bottom - top) * (self.y ** 1.3)[..., None]
            mist = 0.5 + 0.5 * np.sin(TAU * self.x * 1.5 + ph) * np.sin(TAU * self.y * 0.6 - ph)
            hi = np.array(rgb(self.p.get("highlight", "#FFFFFF")), np.float32)
            out = out + (mist * float(self.p.get("mist", 0.10)))[..., None] * (hi - out)
            n = snow_pulses(self.loop, float(self.p.get("pulse_seconds", 4.0)))
            swell = pulse_shape(ph / TAU * n) * float(self.p.get("swell", 0.10))
            return self._up(out + swell * (hi - out))
        if k == "sheen":      # two-colour diagonal wash with a light band sweeping across
            c0, c1 = self.colors[0], self.colors[-1]
            d = (self.x + self.y) / 2
            out = c0 + (c1 - c0) * d[..., None]
            pos = (ph / TAU) * 1.6 - 0.3
            band = np.exp(-((d - pos) / 0.09) ** 2) * float(self.p.get("sheen", 0.5))
            hi = np.array(rgb(self.p.get("highlight", "#FFFFFF")), np.float32)
            return self._up(out + band[..., None] * (hi - out))
        if k == "grid":       # clean lab grid with a scan line
            if self._static is None:
                img = Image.new("RGB", (self.w, self.h), rgb(self.p.get("color", "#F5FAFC")))
                d = ImageDraw.Draw(img)
                step = max(8, round(min(self.w, self.h) * float(self.p.get("spacing", 0.08))))
                line = rgb(self.p.get("line", "#DCEFF5"))
                for gx in range(0, self.w, step):
                    d.line([(gx, 0), (gx, self.h)], fill=line)
                for gy in range(0, self.h, step):
                    d.line([(0, gy), (self.w, gy)], fill=line)
                self._static = img
            img = self._static.copy()
            sweeps = max(1, round(self.loop / float(self.p.get("scan_seconds", 6))))
            frac = (ph / TAU * sweeps) % 1.0
            scan = rgb(self.p.get("scan", "#00B8D9"))
            layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            tall = self.h >= self.w
            span = self.h if tall else self.w
            pos, thick = int(frac * span), max(2, span // 60)
            for j in range(thick * 4):
                alpha = int(150 * (1 - j / (thick * 4)))
                q = pos - j
                if q >= 0:
                    ld.line([(0, q), (self.w, q)] if tall else [(q, 0), (q, self.h)], fill=scan + (alpha,))
            img.paste(layer, (0, 0), layer)
            return img
        raise ValueError(f"unknown generator {k!r}")

    def frame(self, t: float) -> Image.Image:
        ph = TAU * ((t % self.loop) / self.loop)
        img = self._field(ph)
        pr = self.particles
        if not pr:
            return img
        img = img.convert("RGBA")
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        short = min(self.w, self.h)
        frac = ph / TAU
        r, g, b, a = pr["color"]
        ys = (pr["y"] + frac * pr["laps"]) % 1.0 if pr["drift"] else pr["y"]
        xs = (pr["x"] + pr["sway"] * np.sin(ph + pr["seed"])) % 1.0
        tw = 0.6 + 0.4 * np.sin(ph * 2 + pr["seed"]) if pr["twinkle"] else np.ones_like(xs)
        for x, y, s, k in zip(xs, ys, pr["size"], tw):
            rad = max(1.0, s * short)
            cx, cy = x * self.w, y * self.h
            d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(r, g, b, int(a * k)))
        return Image.alpha_composite(img, layer).convert("RGB")

    def close(self):
        pass


def _focus(bg: dict | None) -> tuple[float, float]:
    """Which part of a picture or video survives the crop: (0.5, 0.5) is the middle, (0.5, 1) the bottom edge."""
    try:
        fx, fy = (bg or {}).get("focus") or (0.5, 0.5)
        return min(1.0, max(0.0, float(fx))), min(1.0, max(0.0, float(fy)))
    except (TypeError, ValueError):
        return 0.5, 0.5


def _zoom(bg: dict | None) -> float:
    """How far to move in on a picture or video before the crop: 1 fills the panel, 1.5 shows two thirds of it."""
    try:
        return min(4.0, max(1.0, float((bg or {}).get("zoom") or 1.0)))
    except (TypeError, ValueError):
        return 1.0


def fit_filter(w: int, h: int, focus: tuple[float, float] = (0.5, 0.5), zoom: float = 1.0) -> str:
    """ffmpeg filter: scale to cover w x h (times zoom), then crop around the focus point. A screen-sized copy
    of a video (fitted.py) is made with exactly this, so it shows the same picture as the live filter."""
    sw, sh = (w, h) if zoom <= 1 else (2 * round(w * zoom / 2), 2 * round(h * zoom / 2))
    return (f"scale={sw}:{sh}:force_original_aspect_ratio=increase:flags=area,"  # area: a third less work than bicubic going down from 1080p
            f"crop={w}:{h}:(iw-{w})*{focus[0]:g}:(ih-{h})*{focus[1]:g}")


def fill_filter(w: int, h: int, fps: float, focus: tuple[float, float] = (0.5, 0.5), zoom: float = 1.0) -> str:
    """ffmpeg filter: fit_filter, then the screen's frame rate."""
    return f"{fit_filter(w, h, focus, zoom)},fps={fps:g}"


class ImageBackground:
    def __init__(self, path: Path, w: int, h: int, focus: tuple[float, float] = (0.5, 0.5), zoom: float = 1.0):
        with Image.open(path) as im:
            big = (round(w * zoom), round(h * zoom))
            img = ImageOps.fit(im.convert("RGB"), big, Image.Resampling.LANCZOS, centering=focus)
            x, y = round((big[0] - w) * focus[0]), round((big[1] - h) * focus[1])
            self.img = img.crop((x, y, x + w, y + h))

    def frame(self, t: float) -> Image.Image:
        return self.img

    def close(self):
        pass


class VideoBackground:
    """Loops a video (or GIF) forever through ffmpeg, cropped to fill the panel."""

    def __init__(self, path: Path, w: int, h: int, fps: float, ffmpeg: str,
                 focus: tuple[float, float] = (0.5, 0.5), zoom: float = 1.0,
                 fitted_size: tuple[int, int] | None = None):
        """fitted_size: path is a screen-sized copy (fitted.py) of this size, already cropped: it is only
        scaled down if larger than w x h, then given the frame rate."""
        self.path, self.w, self.h, self.fps, self.ffmpeg = Path(path), w, h, fps, ffmpeg
        self.focus, self.zoom = focus, zoom
        self.fitted_size = tuple(fitted_size) if fitted_size else None
        self.size = w * h * 3
        self.proc: subprocess.Popen | None = None
        self.last: Image.Image | None = None
        self.failures = 0
        self.read = 0            # frames read since ffmpeg started
        self.t0: float | None = None

    def _start(self):
        loop = ["-ignore_loop", "0"] if self.path.suffix.lower() == ".gif" else ["-stream_loop", "-1"]
        if self.fitted_size == (self.w, self.h):
            vf = f"fps={self.fps:g}"
        elif self.fitted_size:
            vf = fill_filter(self.w, self.h, self.fps)       # same shape within 1%: a plain scale down
        else:
            vf = fill_filter(self.w, self.h, self.fps, self.focus, self.zoom)
        self.proc = subprocess.Popen(
            [self.ffmpeg, "-hide_banner", "-loglevel", "error", *loop, "-i", str(self.path),
             "-vf", vf, "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            creationflags=_NO_WINDOW)

    def frame(self, t: float) -> Image.Image:
        """The frame due at t seconds. Frames a slower screen cannot show are skipped, so the video keeps its
        speed: until 2026-12-20 every frame was shown in turn, and a 60 fps theme on a screen taking 12 pictures
        a second played at a fifth of its speed (Trofeo Vision 360)."""
        for _ in range(2):
            if self.proc is None:
                self._start()
                self.read, self.t0 = 0, t
            behind = int((t - (self.t0 or 0.0)) * self.fps) - self.read
            for _ in range(min(max(0, behind), int(self.fps * 2))):       # never more than two seconds at once
                if len(self.proc.stdout.read(self.size)) != self.size:
                    break
                self.read += 1
            buf = self.proc.stdout.read(self.size)
            self.read += 1
            if len(buf) == self.size:
                self.failures = 0
                self.last = Image.frombuffer("RGB", (self.w, self.h), buf, "raw", "RGB", 0, 1)
                return self.last
            self.close()          # ffmpeg ended or died: restart once
            self.failures += 1
        if self.failures > 6:
            raise RuntimeError(f"ffmpeg cannot decode {self.path.name}")
        return self.last or Image.new("RGB", (self.w, self.h), (8, 10, 14))

    def close(self):
        if self.proc:
            try:
                self.proc.kill()
                self.proc.wait(timeout=3)
            except Exception:
                pass
            self.proc = None


def make_background(theme: Theme, w: int, h: int, ffmpeg: str | None, fps: float | None = None,
                    fitted: bool | str = False):
    """fps: the most frames a second the picture is shown at (a screen slower than the theme): a video is
    decoded at that rate, not the theme's.

    fitted (2026-12-21 performance review, see fitted.py): a video theme plays a screen-sized copy of its video
    when there is one, which costs about a quarter of the CPU of decoding the full 1080p video.
      False  - always the original (bakes, tiles, stills, weighing).
      True   - the copy at exactly w x h when made; otherwise the original now, and the copy is made in the
               background for the next time the theme starts (the screen's live loop).
      "use"  - a made copy of the same crop at least w x h and the same shape, scaled down; never makes one
               (the window's preview)."""
    bg = theme.screen.get("background") or {"type": "generated", "generator": "solid"}
    fps = min(float(theme.screen.get("fps", 24)), float(fps or 1e9))
    if bg["type"] == "generated":
        return GeneratedBackground(bg, w, h)
    path = theme.asset(bg["file"])
    if not path.is_file():
        raise FileNotFoundError(f"theme {theme.id}: missing asset {bg['file']}")
    if bg["type"] == "image":
        return ImageBackground(path, w, h, _focus(bg), _zoom(bg))
    if not ffmpeg:
        raise RuntimeError("the video background needs ffmpeg, which was not found")
    focus, zoom = _focus(bg), _zoom(bg)
    if fitted and bg["type"] == "video":
        if fitted == "use":
            found = _fitted.larger(path, w, h, focus, zoom)
            if found:
                return VideoBackground(found[0], w, h, fps, ffmpeg, focus, zoom, fitted_size=found[1:])
        else:
            copy = _fitted.ready(path, w, h, focus, zoom)
            if copy:
                return VideoBackground(copy, w, h, fps, ffmpeg, focus, zoom, fitted_size=(w, h))
            _fitted.request(path, w, h, focus, zoom, ffmpeg)
    return VideoBackground(path, w, h, fps, ffmpeg, focus, zoom)


# --------------------------------------------------------------------------
# Overlay widgets
# --------------------------------------------------------------------------
_FONT_FILES = {
    "sans": ["segoeui.ttf", "DejaVuSans.ttf"], "bold": ["segoeuib.ttf", "DejaVuSans-Bold.ttf"],
    "light": ["segoeuil.ttf", "DejaVuSans-ExtraLight.ttf"], "semibold": ["seguisb.ttf", "DejaVuSans-Bold.ttf"],
    "mono": ["consola.ttf", "DejaVuSansMono.ttf"], "display": ["bahnschrift.ttf", "DejaVuSans-Bold.ttf"],
    # Bahnschrift is Windows' DIN, the road-sign face: made to be read at a glance from a distance, and every
    # weight is as wide as the next, so a reading never shifts as it changes. "din" picks a weight of it.
    "din": ["bahnschrift.ttf", "DejaVuSans.ttf"], "din-semibold": ["bahnschrift.ttf", "DejaVuSans-Bold.ttf"],
    # its light weight: the weather strip's large temperature (thin and large, as the owner's reference widget)
    "din-light": ["bahnschrift.ttf", "DejaVuSans-ExtraLight.ttf"],
}
_FONT_AXES = {"din": (400, 100), "din-semibold": (600, 100), "din-light": (300, 100)}   # weight, width of a variable face
_font_cache: dict = {}


def load_font(name: str, px: int, theme: Theme | None = None):
    px = max(6, int(px))
    key = (name, px, theme.id if theme else None)
    if key in _font_cache:
        return _font_cache[key]
    font = None
    candidates: list[str] = []
    if name.lower().endswith((".ttf", ".otf")) and theme and theme.root:
        candidates.append(str(theme.asset(name)))
    win = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for f in _FONT_FILES.get(name, _FONT_FILES["sans"]):
        candidates += [str(win / f), f]
    for c in candidates:
        try:
            font = ImageFont.truetype(c, px)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default(px)
    elif name in _FONT_AXES:
        try:
            font.set_variation_by_axes(list(_FONT_AXES[name]))
        except (OSError, ValueError, AttributeError):
            pass                                   # a fallback face with no weights: drawn as it is
    _font_cache[key] = font
    return font


class _Missing:
    def __format__(self, spec):
        return "--"


class Values(dict):
    """Sensor values for text templates; an unavailable sensor prints as --."""

    def __getitem__(self, key):
        v = dict.get(self, key)
        return _Missing() if v is None else v


def _fraction(w: dict, values: dict) -> float:
    v = values.get(w.get("source", ""))
    if v is None:
        return 0.0
    lo, hi = float(w.get("min", 0)), float(w.get("max", 100))
    if w.get("scale") == "log" and lo > 0 and hi > lo:   # each tenfold step the same length (network: 0.1 to 100 MB/s)
        return min(1.0, max(0.0, math.log(max(float(v), lo) / lo) / math.log(hi / lo)))
    return min(1.0, max(0.0, (float(v) - lo) / (hi - lo or 1)))


def _level(level: dict, key: str, values: dict, default: float = 80.0) -> float:
    """A threshold of a warning level or a show_if. It may differ by the processor's maker: with "by" (the name
    reading, "cpu_name") the threshold is a table {family: value} (layouts.CPU_HEAT, layouts.cpu_family)."""
    at = level.get(key, default)
    if isinstance(at, dict):
        from .layouts import cpu_family
        fam = cpu_family(values.get(level.get("by", "cpu_name")))
        at = at.get(fam, at.get("", default))
    return float(at)


def _color(w: dict, values: dict, key: str = "color", default: str = "#FFFFFF"):
    """The widget's colour, or its warning colour while its reading is high. "warn" is one level
    ({"above": 80, "color": ...}) or a list of them, lowest first: the highest level passed wins."""
    warn = w.get("warn")
    out = None
    for level in (warn if isinstance(warn, list) else [warn] if warn else []):
        v = values.get(level.get("source", w.get("source", "")))
        if v is not None and float(v) >= _level(level, "above", values):
            out = level.get("color", "#FF4D6D")
    return rgba(out or w.get(key, default))


SS = 3      # curved shapes are drawn this many times larger, then shrunk, so their edges come out smooth


def _smooth(img: Image.Image, box, draw) -> None:
    """Run draw(ImageDraw, scale, offset_x, offset_y) on an enlarged patch covering `box`, then blend it into img."""
    x0, y0 = max(0, int(math.floor(box[0]))), max(0, int(math.floor(box[1])))
    x1, y1 = min(img.width, int(math.ceil(box[2]))), min(img.height, int(math.ceil(box[3])))
    if x1 <= x0 or y1 <= y0:
        return
    big = Image.new("RGBA", ((x1 - x0) * SS, (y1 - y0) * SS), (0, 0, 0, 0))
    draw(ImageDraw.Draw(big), SS, -x0 * SS, -y0 * SS)
    img.alpha_composite(big.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS), (x0, y0))


def _strftime(fmt: str, tm) -> str:
    """strftime plus %-d, %-I and %-H (no leading zero), which Windows does not have."""
    fmt = (fmt.replace("%-d", str(tm.tm_mday)).replace("%-I", str(tm.tm_hour % 12 or 12))
              .replace("%-H", str(tm.tm_hour)))
    return time.strftime(fmt, tm)


def _draw_gauge(dr, s, ox, oy, cx, cy, rad, th, frac, color, track, tick, ticks=20, start=135.0, sweep=270.0,
                parts="all", inset=0.0, notch=None):
    """A dial: fine tick marks outside, a track, the value as a bold arc with round ends.

    Two looks. Classic (inset 0): a faint track, the value arc as wide as the track, a knob at its end.
    Pipe (inset 0.3 to 0.8): a solid track that is the dial's body and shows when the reading is zero; the value
    fills it with an arc `inset` times as wide, so the body frames the filling at every reading.
    parts: "all", or "ticks" / "ring" to draw one of the two (they can then wear different rims).
    "arc" is the panel look (2026-12-21): the groove in `track` and the reading over it as one solid band with
    round ends, nothing else. On a dark panel ticks, knob and hairline were only noise at arm's length.
    """
    X, Y, R, T = cx * s + ox, cy * s + oy, rad * s, th * s

    def at(angle, r):
        a = math.radians(angle)
        return X + r * math.cos(a), Y + r * math.sin(a)

    if parts == "arc":
        mid = R - T / 2

        def band(a0, a1, fill, caps=(True, True)):
            dr.arc([X - R, Y - R, X + R, Y + R], a0, a1, fill=fill, width=max(1, round(T)))
            for ang, cap in zip((a0, a1), caps):
                if cap:
                    px, py = at(ang, mid)
                    dr.ellipse([px - T / 2, py - T / 2, px + T / 2, py + T / 2], fill=fill)

        band(start, start + sweep, track)
        end = start + sweep * frac
        if frac > 0:
            band(start, end, color, (True, notch is None))       # under a notch the reading ends square
        if notch is not None:                                      # the notch: across the band, a little proud of it
            w_ = max(1.0, 0.19 * T)
            dr.line([at(end, R - T - 0.12 * T), at(end, R + 0.12 * T)], fill=notch, width=max(1, round(w_)))
        return

    if parts in ("all", "ticks"):
        for i in range(ticks + 1):                               # ticks light up as the value passes them
            ang, major = start + sweep * i / ticks, i % 5 == 0
            lit = i / ticks <= frac + 1e-6 and frac > 0
            r0, r1 = R + T * 0.55, R + T * (1.35 if major else 1.0)
            dr.line([at(ang, r0), at(ang, r1)], fill=color if lit else tick,
                    width=max(1, round(T * (0.2 if major else 0.12))))
    if parts == "ticks":
        return
    mid = R - T / 2                                              # centre line of the band
    box = [X - R, Y - R, X + R, Y + R]
    dr.arc(box, start, start + sweep, fill=track, width=max(1, round(T)))
    for ang in (start, start + sweep):
        px, py = at(ang, mid)
        dr.ellipse([px - T / 2, py - T / 2, px + T / 2, py + T / 2], fill=track)
    if inset > 0:
        if frac > 0:
            F = T * inset                                        # the filling, centred in the body
            end = start + sweep * frac
            r = mid + F / 2
            dr.arc([X - r, Y - r, X + r, Y + r], start, end, fill=color, width=max(1, round(F)))
            for ang in (start, end):
                px, py = at(ang, mid)
                dr.ellipse([px - F / 2, py - F / 2, px + F / 2, py + F / 2], fill=color)
        return
    inner = R - T * 1.7                                          # hairline ring inside, for depth
    dr.arc([X - inner, Y - inner, X + inner, Y + inner], start, start + sweep, fill=tick, width=max(1, round(T * 0.1)))
    if frac > 0:
        end = start + sweep * frac
        dr.arc(box, start, end, fill=color, width=max(1, round(T)))
        px, py = at(start, mid)
        dr.ellipse([px - T / 2, py - T / 2, px + T / 2, py + T / 2], fill=color)
        px, py = at(end, mid)
        dark = sum(color[:3]) < 200                              # a dark dial gets a light eye in its knob
        if not dark:
            dr.ellipse([px - T * 0.95, py - T * 0.95, px + T * 0.95, py + T * 0.95], fill=(0, 0, 0, 150))
        dr.ellipse([px - T * 0.72, py - T * 0.72, px + T * 0.72, py + T * 0.72], fill=color)
        dr.ellipse([px - T * 0.26, py - T * 0.26, px + T * 0.26, py + T * 0.26],
                   fill=(255, 255, 255, 235) if dark else (0, 0, 0, 170))


# Where each pictogram's ink lies, in its own size units (x0, y0, x1, y1), plain and bold: an icon given a "box" is
# scaled to fill it and centred on its ink, so a flat cloud and a tall storm read as the same size (JUDGE-WX m2).
_ICON_INK = {"clear": (-0.42, -0.42, 0.42, 0.42), "moon": (-0.3, -0.3, 0.3, 0.3),
             # the two partly skies measured again 2026-12-21 (their cloud ends at 0.37, 0.26 of the size): with the
             # icons now centred on the figures, the old box set them 2 px high
             "partly-day": (-0.43, -0.4, 0.37, 0.26), "partly-night": (-0.37, -0.34, 0.37, 0.26),
             "cloud": (-0.34, -0.32, 0.37, 0.18), "rain": (-0.34, -0.44, 0.37, 0.44), "snow": (-0.34, -0.44, 0.37, 0.46),
             "fog": (-0.34, -0.44, 0.37, 0.42), "storm": (-0.34, -0.44, 0.37, 0.56)}


def icon_ink(name: str) -> tuple[float, float, float, float]:
    kind, _, when = str(name).partition("-")
    if kind == "clear":
        return _ICON_INK["moon" if when == "night" else "clear"]
    if kind == "partly":
        return _ICON_INK["partly-night" if when == "night" else "partly-day"]
    return _ICON_INK.get(kind, _ICON_INK["cloud"])


def _draw_icon(dr, s, ox, oy, cx, cy, size, name, color, bold=False):
    """Weather pictograms (see weather.ICONS), drawn from circles and lines so they stay sharp at any size.
    bold: rain, snow and fog marks thick enough to tell apart from across a room (6 px and more on the Trofeo)."""
    X, Y, S = cx * s + ox, cy * s + oy, size * s
    clear = (0, 0, 0, 0)
    lw = max(1, round(S * (0.11 if bold else 0.07)))

    def disc(x, y, r, fill=color):
        dr.ellipse([X + x * S - r * S, Y + y * S - r * S, X + x * S + r * S, Y + y * S + r * S], fill=fill)

    def sun(x, y, r):
        ray = max(1, round(S * 0.085)) if bold else lw
        for i in range(8):
            a = math.radians(45 * i)
            dr.line([X + (x + r * 1.45 * math.cos(a)) * S, Y + (y + r * 1.45 * math.sin(a)) * S,
                     X + (x + r * 2.0 * math.cos(a)) * S, Y + (y + r * 2.0 * math.sin(a)) * S], fill=color, width=ray)
        disc(x, y, r)

    def moon(x, y, r):
        disc(x, y, r)
        disc(x + r * 0.5, y - r * 0.35, r * 0.85, clear)

    def cloud(y, fill=color, grow=0.0):
        for px, py, r in ((-0.18, 0.02, 0.16), (0.02, -0.10, 0.22), (0.22, 0.03, 0.15)):
            disc(px, y + py, r + grow, fill)
        dr.rounded_rectangle([X + (-0.34 - grow) * S, Y + (y + 0.02 - grow) * S, X + (0.37 + grow) * S,
                              Y + (y + 0.18 + grow) * S], radius=(0.08 + grow) * S, fill=fill)

    kind, _, when = name.partition("-")
    if kind == "clear":
        (sun if when != "night" else moon)(0, 0, 0.2 if when != "night" else 0.3)
    elif kind == "partly":
        (sun if when != "night" else moon)(-0.17, -0.14, 0.13 if when != "night" else 0.2)
        cloud(0.08, clear, 0.045)                      # a gap between the cloud and what is behind it
        cloud(0.08)
    elif kind == "cloud":
        cloud(0.0)
    else:
        cloud(-0.12)
        if kind == "rain":
            for px in (-0.2, 0.0, 0.2):
                dr.line([X + (px + 0.05) * S, Y + 0.16 * S, X + (px - 0.05) * S, Y + (0.4 if bold else 0.38) * S],
                        fill=color, width=lw)
        elif kind == "snow":
            flakes = ((-0.2, 0.26, 0.07), (0.0, 0.39, 0.07), (0.2, 0.26, 0.07)) if bold else \
                ((-0.2, 0.2, 0.042), (0.0, 0.33, 0.042), (0.2, 0.2, 0.042), (-0.1, 0.42, 0.042), (0.1, 0.42, 0.042))
            for px, py, r in flakes:
                disc(px, py, r)
        elif kind == "fog":
            for py in ((0.2, 0.36) if bold else (0.2, 0.34)):
                dr.line([X - 0.3 * S, Y + py * S, X + 0.3 * S, Y + py * S], fill=color, width=lw)
        elif kind == "storm":
            pts = [(0.06, 0.09), (-0.17, 0.36), (0.0, 0.36), (-0.08, 0.56), (0.21, 0.22), (0.05, 0.22), (0.16, 0.09)] \
                if bold else [(0.06, 0.1), (-0.12, 0.32), (0.0, 0.32), (-0.07, 0.5), (0.16, 0.24), (0.03, 0.24), (0.13, 0.1)]
            dr.polygon([(X + px * S, Y + py * S) for px, py in pts], fill=color)


def _draw_sun_mark(dr, s, ox, oy, cx, base, size, rising, color, line):
    """Sunrise (rising) or sunset: half a sun on the horizon, which lies on `base`, a few short rays, and an arrow
    above it pointing up or down. Line drawing, `line` px wide. Our own drawing (2026-12-21)."""
    X, B, S, lw = cx * s + ox, base * s + oy, size * s, max(1, round(line * s))
    r = S * 0.30
    dr.arc([X - r, B - r, X + r, B + r], 180, 360, fill=color, width=lw)
    dr.line([X - S * 0.55, B, X + S * 0.55, B], fill=color, width=lw)
    for ang in (200, 245, 295, 340):
        a = math.radians(ang)
        dr.line([X + math.cos(a) * r * 1.35, B + math.sin(a) * r * 1.35,
                 X + math.cos(a) * r * 1.70, B + math.sin(a) * r * 1.70], fill=color, width=lw)
    low, high = B - r * 1.8, B - r * 3.05
    a0, a1 = (low, high) if rising else (high, low)
    head = S * 0.12 * (1 if rising else -1)
    dr.line([X, a0, X, a1], fill=color, width=lw)
    dr.line([X - abs(head), a1 + head, X, a1, X + abs(head), a1 + head], fill=color, width=lw, joint="curve")


def _outline_icon(img: Image.Image, cx: float, cy: float, size: float, name: str, color, line: float) -> None:
    """A weather pictogram (see _draw_icon) as an outline `line` px wide: the filled shape less itself shrunk by
    the line. Thin marks (rain, fog) are narrower than the line and stay as they are."""
    reach = size * 0.62
    x0, y0 = max(0, int(cx - reach)), max(0, int(cy - reach))
    x1, y1 = min(img.width, int(math.ceil(cx + reach))), min(img.height, int(math.ceil(cy + reach)))
    if x1 <= x0 or y1 <= y0:
        return
    big = Image.new("RGBA", ((x1 - x0) * SS, (y1 - y0) * SS), (0, 0, 0, 0))
    _draw_icon(ImageDraw.Draw(big), SS, -x0 * SS, -y0 * SS, cx, cy, size, name, (255, 255, 255, 255), bold=True)
    full = np.asarray(big.getchannel("A"), np.float32) / 255.0
    k = max(1, round(line * SS))
    inner = full
    for axis in (0, 1):                                # shrink by k: the least within k, across then down
        pad = [(0, 0), (0, 0)]
        pad[axis] = (k, k)
        q = np.pad(inner, pad, constant_values=0.0)
        n = inner.shape[axis]
        inner = np.minimum.reduce([q[i:i + n] if axis == 0 else q[:, i:i + n] for i in range(2 * k + 1)])
    ring = np.clip(full - inner, 0, 1)
    r_, g_, b_, a_ = color
    patch = np.zeros(ring.shape + (4,), np.uint8)
    patch[..., 0], patch[..., 1], patch[..., 2] = r_, g_, b_
    patch[..., 3] = np.round(ring * a_).astype(np.uint8)
    small = Image.fromarray(patch, "RGBA").resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS)
    img.alpha_composite(small, (x0, y0))


def _piece_on(p: dict, values: dict) -> bool:
    """Whether one piece of a strip (or a whole group) is drawn: as "when", "and_when", "unless", "when_any" in _paint."""
    if p.get("when") and values.get(p["when"]) in (None, ""):
        return False
    if any(values.get(k) in (None, "") for k in p.get("and_when") or ()):
        return False
    if any(values.get(k) not in (None, "") for k in p.get("unless") or ()):
        return False
    if p.get("when_any") and all(values.get(k) in (None, "") for k in p["when_any"]):
        return False
    return True


def _ink_rows(font, text: str) -> tuple[int, int]:
    """The rows a text's ink takes, above its baseline (negative), as drawn. Not font.getbbox: for a dash that box
    reaches down to the baseline, though the ink is a thin line well above it."""
    hi = int(font.size * 2) + 4
    m = Image.new("L", (int(font.getlength(text)) + 8, hi), 0)
    ImageDraw.Draw(m).text((4, hi * 3 // 4), text, font=font, fill=255, anchor="ls")
    rows = np.nonzero(np.asarray(m).max(axis=1) > 127)[0]
    return (int(rows.min()) - hi * 3 // 4, int(rows.max()) - hi * 3 // 4) if rows.size else (0, 0)


def _paint_strip(img: Image.Image, d, wd: dict, theme, w: int, h: int, values: dict, vals) -> None:
    """A row of groups of pieces on one baseline, across `w` (a fraction of the width) from x (see "strip" in
    _paint). The weather strip (the owner, 2026-12-21, after his reference widget): the groups are spread over the
    row with equal room between them, the first at its left end, the last at its right; inside a group its pieces
    sit close. A piece is
      {"text": format, "size", "font", "color", "minus"}       a run of writing on the baseline
      {"time": reading, "format", ...}                          a time of day held as seconds (the sunrise)
      {"icon": reading or name, "size", "color", "line"}        a pictogram as an outline, its ink centred in a box
                                                                `size` high, sitting on the baseline
      {"sun": "rise" | "set", "size", "color", "line"}          the sunrise or sunset mark (_draw_sun_mark)
      {"gap": fraction of the width}
    An icon or sun mark with "mid_of" (a figure size, as a text piece's "size") is centred on the middle of the
    height of figures that size instead of standing on the baseline: the owner, 2026-12-21, "make sure the time,
    temperature and the rest of the weather numbers are all vertically aligned"; the marks then sit level with the
    numbers beside them.
    A text piece with "mid" is drawn centred on the middle of the figures' height rather than on the baseline: the
    dash of a reading not there yet, which otherwise sits low, by the baseline, and reads as a blank to fill in.
    and any piece or group may carry when / and_when / unless / when_any. A piece with "give" is the one that gives
    way when the row is full: it may shrink to its "floor" (a size), then is cut with "…", until the groups are at
    least "least" apart (a fraction of the width) or it is down to "fit_least"."""
    short = min(w, h)
    x0, base, room = float(wd.get("x", 0)) * w, float(wd.get("y", 0.5)) * h, float(wd.get("w", 1)) * w
    groups = [[p for p in g["pieces"] if _piece_on(p, values)] for g in wd["groups"] if _piece_on(g, values)]
    groups = [g for g in groups if any("gap" not in p for p in g)]
    for g in groups:                                   # no gap at either end of a group
        while g and "gap" in g[0]:
            g.pop(0)
        while g and "gap" in g[-1]:
            g.pop()
    if not groups:
        return

    def text_of(p):
        if "time" in p:
            return _strftime(p.get("format", "%H:%M"), time.localtime(float(values[p["time"]])))
        try:
            t = str(p["text"]).format_map(vals)
        except (ValueError, KeyError, IndexError):
            t = "--"
        return t.replace("-", MINUS) if p.get("minus") else t

    def font_of(p, px=None):
        return load_font(p.get("font", "din"), px if px is not None else float(p.get("size", 0.05)) * short, theme)

    give = {"fit": None}

    def lay(p):
        """(width, what to draw) of one piece; the piece that gives way is fitted to give["fit"]."""
        if "gap" in p:
            return float(p["gap"]) * w, None
        if "icon" in p:
            hgt = float(p.get("size", 0.08)) * h
            return hgt * float(p.get("aspect", 1.3)), None
        if "sun" in p:
            return float(p.get("size", 0.08)) * h * 1.15, None
        t, px = text_of(p), float(p.get("size", 0.05)) * short
        font = font_of(p, px)
        if p.get("give") and give["fit"] is not None:
            floor = float(p.get("floor", 0)) * short
            while px > floor and d.textlength(t, font=font) > give["fit"]:
                px = max(floor, px - 1)
                font = font_of(p, px)
            if d.textlength(t, font=font) > give["fit"]:
                words_ = t.split()
                for n in range(len(words_) - 1, 0, -1):
                    if d.textlength(" ".join(words_[:n]) + "…", font=font) <= give["fit"]:
                        t = " ".join(words_[:n]) + "…"
                        break
                else:
                    t = _cut(d, t, font, give["fit"])
        return d.textlength(t, font=font), (t, font)

    giver = next((p for g in groups for p in g if p.get("give")), None)
    least = float(wd.get("least", 0.03)) * w

    def layout():
        laid_ = [[lay(p) for p in g] for g in groups]
        gap_ = (room - sum(sum(x for x, _ in g) for g in laid_)) / (len(groups) - 1) if len(groups) > 1 else 0.0
        return laid_, gap_

    if giver is not None:
        give["fit"] = float(giver.get("fit", 0.16)) * w
    laid, gap = layout()
    if giver is not None and len(groups) > 1 and gap < least:
        # the widest room for the piece that gives way that still keeps the groups `least` apart: found by halving
        # (a step at a time overshot, and cut a town that would have fitted whole a size smaller)
        lo, hi = float(giver.get("fit_least", 0.09)) * w, give["fit"]
        give["fit"] = lo
        best = layout()
        if best[1] >= least:
            for _ in range(12):
                give["fit"] = (lo + hi) / 2
                got = layout()
                if got[1] >= least:
                    lo, best = give["fit"], got
                else:
                    hi = give["fit"]
            give["fit"] = lo
        laid, gap = best
    if wd.get("most") is not None:
        gap = min(gap, float(wd["most"]) * w)
    def middle(p):
        """Where the middle of figures of size p["mid_of"] lies (the digit 0's ink), or None: stand on the base."""
        if p.get("mid_of") is None:
            return None
        z0, z1 = _ink_rows(font_of({"font": p.get("font", "din")}, float(p["mid_of"]) * short), "0")
        return base + (z0 + z1) / 2

    x = x0
    for g, parts in zip(groups, laid):
        for p, (wide, drawn) in zip(g, parts):
            if "icon" in p:
                name = str(values.get(p["icon"]) or p["icon"])
                bw_, bh_ = wide, float(p.get("size", 0.08)) * h
                i0, j0, i1, j1 = icon_ink(name)
                # as wide as the box where it can be: a tall one (rain, snow, storm) may stand a quarter over it
                size = min(bw_ / (i1 - i0), 1.25 * bh_ / (j1 - j0))
                mid = middle(p)
                cx_ = x + wide / 2 - size * (i0 + i1) / 2
                cy_ = base - size * j1 if mid is None else mid - size * (j0 + j1) / 2    # foot on the base, or centred
                _outline_icon(img, cx_, cy_, size, name, rgba(p.get("color", "#FFFFFF")), float(p.get("line", 0.005)) * h)
            elif "sun" in p:
                size, col = float(p.get("size", 0.08)) * h, rgba(p.get("color", "#FFFFFF"))
                line = float(p.get("line", 0.005)) * h
                mid = middle(p)
                # the mark reaches from its horizon up 0.915 of its size (_draw_sun_mark): centred, its horizon is
                # that half below the figures' middle
                foot = base if mid is None else mid + size * 0.4575
                _smooth(img, [x - 2, foot - size * 1.1, x + wide + 2, foot + line + 2],
                        lambda dr, s_, ox, oy, cx=x + wide / 2, size=size, col=col, line=line, up=p["sun"] == "rise",
                        foot=foot: _draw_sun_mark(dr, s_, ox, oy, cx, foot, size, up, col, line))
            elif drawn is not None:
                lift = 0.0
                if p.get("mid"):                       # centred on the figures' middle (see above)
                    t0, t1 = _ink_rows(drawn[1], drawn[0])
                    z0, z1 = _ink_rows(drawn[1], "0")
                    lift = (t0 + t1) / 2 - (z0 + z1) / 2     # up (rows above the baseline are negative)
                _text_draw(d, (x, base - lift), drawn[0], drawn[1], rgba(p.get("color", "#FFFFFF")), "ls")
            x += wide
        x += gap


WRITING = ("text", "clock", "strip")        # the widgets that are writing (a strip: the weather row)
TEXT_OUTLINE = 2.0                          # px of black round every letter on the panels, on a 480-pixel screen


def text_outline_px(w: int, h: int) -> int:
    return max(1, round(TEXT_OUTLINE * min(w, h) / 480))


def render_overlay(theme: Theme, w: int, h: int, values: dict, now: float | None = None) -> Image.Image:
    """Everything drawn over the background, on a transparent picture.

    With `overlay.outline` the readouts carry a rim of that colour. A widget can name its own "rim" (a dark
    clock on a white theme needs a light one), so such widgets are painted and rimmed apart, then laid on top.
    """
    tm = time.localtime(now if now is not None else time.time())
    widgets = theme.widgets(w, h)
    if any(x.get("type") == "panel" for x in widgets):
        # Readouts set on panels of their own (the Trofeo look, 2026-12-21) need no rim: the panel is what they
        # are read against. One pass, in order, panels first: also about a quarter of the time the rims took.
        # A see-through panel names a "keyline": every fill and letter on it then carries a thin line of the
        # panel's own shade (2 px on a 480-pixel screen), so it is read off that, whatever the glass lets through
        # (round 3, JUDGE-R2 N3). The grooves are faint, and so is their keyline (it follows their alpha).
        # 2026-12-22, the owner, filming the screen: "give it a black thin outline ... so the text resolves and isnt
        # washed out and smeared". The writing (and the weather marks that stand in its row) is painted last, each
        # letter with a solid black outline TEXT_OUTLINE px wide on a 480-pixel screen, at every panel strength; the
        # dials and bars keep the panel-shade keyline above.
        line = next((x["keyline"] for x in widgets if x.get("type") == "panel" and x.get("keyline")), None)
        img = _paint(theme, w, h, [x for x in widgets if x.get("type") == "panel"], values, tm)
        art = _paint(theme, w, h, [x for x in widgets if x.get("type") not in ("panel",) + WRITING], values, tm)
        if line:
            wide_ = max(float(x.get("keyline_px", 2)) for x in widgets if x.get("type") == "panel" and x.get("keyline"))
            art = outlined(art, rgba(line), max(1, round(wide_ * min(w, h) / 480)))
        img.alpha_composite(art)
        words = _paint(theme, w, h, [x for x in widgets if x.get("type") in WRITING], values, tm)
        img.alpha_composite(outlined(words, (0, 0, 0, 255), text_outline_px(w, h)))
        return img
    ov = theme.screen.get("overlay") or {}
    px = max(1, round(float(ov.get("outline_width", 0.0045)) * min(w, h)))
    img = _paint(theme, w, h, [x for x in widgets if not x.get("rim")], values, tm)
    if ov.get("outline"):
        img = outlined(img, rgba(ov["outline"]), px)
    for rim in dict.fromkeys(x["rim"] for x in widgets if x.get("rim")):
        own = _paint(theme, w, h, [x for x in widgets if x.get("rim") == rim], values, tm)
        img.alpha_composite(outlined(own, rgba(rim), px + 1))
    return img


_UNIT = re.compile(r"^([-+\u2013]?\d[\d.,:]*)(\D.*)?$")  # "13.1 GB" -> "13.1", " GB"; "--" does not split
MINUS = "\u2013"           # a minus as wide as a figure: Bahnschrift has no U+2212, its en dash is the width of a digit


def _text_len(d, text: str, font, tab: bool = False) -> float:
    """Width of a line. tab: every digit takes the room of a "0" (tabular figures), so a number that changes
    keeps its place: Bahnschrift's own digits are of different widths, and this Pillow cannot ask for "tnum"."""
    if not tab:
        return d.textlength(text, font=font)
    cell = d.textlength("0", font=font)
    return sum(cell if ch.isdigit() else d.textlength(ch, font=font) for ch in text)


def _text_draw(d, xy, text: str, font, fill, anchor: str, tab: bool = False) -> None:
    if not tab:
        d.text(xy, text, font=font, fill=fill, anchor=anchor)
        return
    cell = d.textlength("0", font=font)
    x = xy[0] - {"l": 0.0, "m": 0.5, "r": 1.0}[anchor[0]] * _text_len(d, text, font, True)
    for ch in text:
        own = d.textlength(ch, font=font)
        step = cell if ch.isdigit() else own
        d.text((x + (step - own) / 2, xy[1]), ch, font=font, fill=fill, anchor="l" + anchor[1])
        x += step


def _cut(d, text: str, font, room: float, tab: bool = False) -> str:
    """The line as it fits in `room`, ended with an ellipsis when it had to be shortened."""
    if _text_len(d, text, font, tab) <= room:
        return text
    while text and _text_len(d, text.rstrip() + "…", font, tab) > room:
        text = text[:-1]
    return text.rstrip() + "…"


# Words a processor's or graphics card's name can do without (JUDGE-R2 N7): "96-Cores", an iGPU tail
# ("w/ Radeon 780M Graphics"), "Workstation Edition", "Processor".
_FILLER = re.compile(r"\s+\d+-Cores?\b|\s+(?:w/|with)\s+Radeon\b.*$|\s+Workstation Edition\b|\s+Processor\b", re.I)
_SHORTER = {"Threadripper": "TR"}


def _plain_name(text: str) -> str:
    return re.sub(r"\s+", " ", _FILLER.sub("", text)).strip() or text


def _squeeze(d, text: str, font, room: float, tab: bool = False) -> str:
    """A part's name as it fits in `room`, never cut inside its model number where that can be helped: known long
    words get their short form, then whole words go (first those after the model number, then those before it,
    from the front, keeping one word before it), and only then is it cut with "…".
    "Ryzen Threadripper PRO 7995WX" -> "TR PRO 7995WX"; "RTX PRO 6000 Blackwell" -> "RTX PRO 6000"."""
    fits = lambda t: _text_len(d, t, font, tab) <= room
    if fits(text):
        return text
    words = [_SHORTER.get(x, x) for x in text.split()]
    if fits(" ".join(words)):
        return " ".join(words)
    digits = [i for i, x in enumerate(words) if any(ch.isdigit() for ch in x)]
    if digits:
        model = digits[-1]
        after = [i for i in range(len(words) - 1, model, -1) if not any(ch.isdigit() for ch in words[i])]
        before = [i for i in range(model - 1) if not any(ch.isdigit() for ch in words[i])]
        gone: set = set()
        for i in after + before:
            gone.add(i)
            short = " ".join(x for j, x in enumerate(words) if j not in gone)
            if fits(short):
                return short
        text = " ".join(x for j, x in enumerate(words) if j not in gone)
    return _cut(d, text, font, room, tab)


def _two_lines(d, text: str, font, room: float):
    """The most even break of a line into two that both fit `room`, or None."""
    words, best = text.split(), None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        wide = max(d.textlength(a, font=font), d.textlength(b, font=font))
        if wide <= room and (best is None or wide < best[0]):
            best = (wide, a, b)
    return best and best[1:]


def _paint_with_unit(d, wd, theme, x, y, head, tail, px, values, w):
    """A number and its unit (see "unit" in _paint): placed as one line by the widget's anchor, on its baseline."""
    name, scale, tab = wd.get("font", "sans"), float(wd["unit"]), bool(wd.get("tabular"))
    while True:
        big, small = load_font(name, px, theme), load_font(name, px * scale, theme)
        wide = _text_len(d, head, big, tab) + d.textlength(tail, font=small)
        if not wd.get("fit") or px <= 8 or wide <= float(wd["fit"]) * w:
            break
        px *= 0.94
    anchor = wd.get("anchor", "ms")
    left = x - {"l": 0.0, "m": wide / 2, "r": wide}[anchor[0]]
    _text_draw(d, (left, y), head, big, _color(wd, values), "ls", tab)
    d.text((left + _text_len(d, head, big, tab), y), tail, font=small,
           fill=rgba(wd.get("unit_color", wd.get("color", "#FFFFFF"))), anchor="ls")
    return left, left + wide


def _paint_runs(d, wd, theme, x, y, short, vals, room: float | None = None) -> tuple[float, float]:
    """A line of several runs on one baseline (see "runs" in _paint), placed as one by the widget's anchor. With
    `room` (pixels) a line wider than it is set smaller, every run alike, until it fits (2026-12-22: the larger
    writing of the wide screen keeps "127.9 / 128 GB" clear of its RAM label)."""
    scale = 1.0
    while True:
        left, right = _runs_once(d, wd, theme, x, y, short, vals, scale, room)
        if left is not None:
            return left, right
        scale *= 0.96


def _runs_once(d, wd, theme, x, y, short, vals, scale, room):
    parts = []
    for r in wd["runs"]:
        try:
            text = str(r.get("text", "")).format_map(vals)
        except (ValueError, KeyError, IndexError):
            text = "--"
        if r.get("minus", wd.get("minus")):
            text = text.replace("-", MINUS)
        font = load_font(r.get("font", wd.get("font", "sans")),
                         float(r.get("size", wd.get("size", 0.1))) * short * scale, theme)
        tab = bool(r.get("tabular"))
        parts.append((text, font, rgba(r.get("color", wd.get("color", "#FFFFFF"))), tab, _text_len(d, text, font, tab)))
    wide = sum(p[4] for p in parts)
    if room is not None and wide > room and scale > 0.6:
        return None, None
    anchor = wd.get("anchor", "ls")
    left = x - {"l": 0.0, "m": wide / 2, "r": wide}[anchor[0]]
    at = left
    for text, font, fill, tab, run in parts:
        _text_draw(d, (at, y), text, font, fill, "l" + anchor[1], tab)
        at += run
    return left, left + wide


def _restack(widgets: list[dict], gone) -> dict:
    """How far each readout row moves when rows of its panel are gone for good (see "row" in _paint): the rows
    still there close up and sit in the middle of the room the full set had, so no panel shows a hole."""
    groups: dict = {}
    for wd in widgets:
        r = wd.get("row")
        if r:
            groups.setdefault(r["group"], {})[int(r["i"])] = (int(r["of"]), r.get("need"), float(r["pitch"]))
    move = {}
    for g, rows in groups.items():
        of = max(n for n, _, _ in rows.values())
        kept = [i for i in sorted(rows) if rows[i][1] not in gone]
        for rank, i in enumerate(kept):
            move[(g, i)] = (rank + (of - len(kept)) / 2 - i) * rows[i][2]
    return move


# 2026-12-21 performance review: the panels never change while a theme plays, yet every overlay redraw rebuilt
# them (numpy shapes, 28 ms of the 71 ms a 1280x480 redraw took). Each finished patch, and its glass note, is kept
# here, keyed by the screen size and the panel's own drawing values. Bounded: a theme has a handful of panels.
_PANEL_KEYS = ("x", "y", "w", "h", "radius", "fill", "edge", "edge_width", "glass")
_PANELS: dict = {}
_PANELS_MAX = 64
_PANELS_LOCK = threading.Lock()
_panel_builds = 0                     # how many patches were computed (the tests count these, not milliseconds)


def _panel(img: Image.Image, wd: dict, w: int, h: int) -> None:
    """A flat rounded panel behind one group of readouts, with an optional hairline edge.

    Its sides fall on whole pixels and its corners are smoothed by their exact coverage, so it is crisp and
    costs the JPEG almost nothing: a flat area is the cheapest thing a picture can hold, and it hides the busy
    video under it (2026-12-21).
    """
    key = (w, h, repr([(k, wd.get(k)) for k in _PANEL_KEYS]))
    with _PANELS_LOCK:
        done = _PANELS.get(key)
    if done is None:
        done = _panel_patch(wd, w, h)
        with _PANELS_LOCK:
            if len(_PANELS) >= _PANELS_MAX:
                _PANELS.pop(next(iter(_PANELS)))      # the oldest goes
            _PANELS[key] = done
    if not done:
        return
    x0, y0, patch, glass = done
    if glass is not None:
        # A see-through panel is glass: the picture under it is smoothed and toned down when each frame is made
        # (see frost), and the overlay notes where. The note travels with the overlay picture. The mask is
        # shared between overlays: frost only reads it.
        img.info.setdefault("glass", []).append(glass)
    img.alpha_composite(patch, (x0, y0))


def _panel_patch(wd: dict, w: int, h: int):
    """The panel's finished RGBA patch: (x0, y0, patch, glass note or None), or () when it is too small."""
    global _panel_builds
    _panel_builds += 1
    short = min(w, h)
    cx, cy = float(wd.get("x", 0.5)) * w, float(wd.get("y", 0.5)) * h
    pw, ph = float(wd.get("w", 0.3)) * w, float(wd.get("h", 0.3)) * h
    x0, y0 = max(0, round(cx - pw / 2)), max(0, round(cy - ph / 2))
    x1, y1 = min(w, round(cx + pw / 2)), min(h, round(cy + ph / 2))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return ()
    bw, bh = x1 - x0, y1 - y0
    r = min(float(wd.get("radius", 0.03)) * short, bw / 2, bh / 2)
    ys, xs = np.ogrid[0:bh, 0:bw]
    qx = np.abs(xs + 0.5 - bw / 2) - (bw / 2 - r)
    qy = np.abs(ys + 0.5 - bh / 2) - (bh / 2 - r)
    sd = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r   # < 0 inside
    cover = np.clip(0.5 - sd, 0, 1)
    glass = None
    if wd.get("glass"):
        g = wd["glass"]
        glass = (x0, y0, Image.fromarray(np.round(cover * 255).astype(np.uint8), "L"),
                 (float(g["cap"]) if g.get("cap", GLASS_CAP) is not None else 0.0) if "cap" in g else GLASS_CAP,
                 max(2, int(g.get("blur", 8))))
    fr, fg, fb, fa = rgba(wd.get("fill", "#0C0E12E8"))
    a = cover * (fa / 255)
    rgb_ = np.empty((bh, bw, 3), np.float32)
    rgb_[...] = (fr, fg, fb)
    if wd.get("edge"):
        er, eg, eb, ea = rgba(wd["edge"])
        line = max(1.0, float(wd.get("edge_width", 0.003)) * short)
        e = np.clip(sd + line + 0.5, 0, 1) * cover * (ea / 255)            # the outermost `line` pixels
        out_a = e + a * (1 - e)
        rgb_ = (np.array((er, eg, eb), np.float32) * e[..., None] + rgb_ * (a * (1 - e))[..., None]) \
            / np.maximum(out_a, 1e-6)[..., None]
        a = out_a
    patch = np.dstack([np.clip(rgb_ + 0.5, 0, 255), np.clip(a * 255 + 0.5, 0, 255)]).astype(np.uint8)
    return x0, y0, Image.fromarray(patch, "RGBA"), glass


# Glass (2026-12-21, the owner: "a bit more transparent, or a toggle of transparency for the gauges"). Under a
# see-through panel the picture is blurred and its light is held under the panel's cap (linear luminance), hue
# kept: a dark scene shows through as it is, a bright one is dimmed as a whole, texture and all. So at any
# see-through step the glass is never lighter than its cap, and the readouts keep their contrast against it.
GLASS_CAP = 0.022
_SRGB = np.arange(256) / 255.0
_TO_LIN = np.where(_SRGB <= 0.04045, _SRGB / 12.92, ((_SRGB + 0.055) / 1.055) ** 2.4).astype(np.float32)


def frost(base: Image.Image, overlay: Image.Image | None) -> Image.Image:
    """The picture with the glass of each see-through panel the overlay drew (see _panel) laid into it.

    Cheap enough for every frame: each panel's patch is shrunk `blur` times, toned down there, and stretched
    back smoothly, which is also what blurs it (about 2 ms for the four Trofeo panels)."""
    spots = overlay.info.get("glass") if overlay is not None else None
    if not spots:
        return base
    out = base.copy()
    for x0, y0, mask, cap, step in spots:
        bw, bh = mask.size
        small = base.crop((x0, y0, x0 + bw, y0 + bh)).convert("RGB").reduce(step)
        small = small.filter(ImageFilter.BoxBlur(1))
        if not cap:                                    # blur only: the panel's own fill does the rest
            out.paste(small.resize((bw, bh), Image.Resampling.BILINEAR).convert(out.mode), (x0, y0), mask)
            continue
        lin = _TO_LIN[np.asarray(small)]
        lum = lin @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        # Scaled as a whole, so its brightest spot lands on the cap: the picture keeps its own texture. Until
        # round 3 every bright pixel was bent onto the cap, and a white sky turned to flat gray (JUDGE-R2 N3).
        lin *= min(1.0, cap / max(float(lum.max()), 1e-6))
        srgb = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * np.power(np.maximum(lin, 0), 1 / 2.4) - 0.055)
        glass = Image.fromarray(np.clip(srgb * 255 + 0.5, 0, 255).astype(np.uint8), "RGB")
        glass = glass.resize((bw, bh), Image.Resampling.BILINEAR)
        out.paste(glass if out.mode == "RGB" else glass.convert(out.mode), (x0, y0), mask)
    return out


def _paint(theme: Theme, w: int, h: int, widgets: list[dict], values: dict, tm) -> Image.Image:
    """Draw the widgets in order. Beyond each type's own keys, any widget may carry:
      when     a reading it needs: without it the widget is left out, or, with "missing", that text is drawn in
               its place in "missing_color" (a text whose sensor is silent shows a dash, not a hole)
      drop     readings that, when every one of them is gone for good (values["_gone"], see sensors.py), take
               the widget away: a PC with no graphics card the sensors can read loses the GPU panel
      row      {"group", "i", "of", "need", "pitch"}: one row of readouts on a panel. A row whose sensor is gone
               for good is left out and the rows still there close up (_restack)
      and_when more readings it needs (a list): without any of them it is left out, "missing" or not
      trim     shorter forms of the text (format strings), tried in order when it is wider than its fit
      unless   readings (a list) that, when any of them is there, leave it out: the stand-in for a pair whose
               other half is missing (the weather's "H 58°" alone when the low did not come)
      box      (icon) [w, h]: the pictogram scaled to fill this box round (x, y), centred on its ink; "bold" for
               thicker rain, snow and fog marks
      when_any readings (a list) of which at least one must be there (the weather panel: a town, or a forecast)
      runs     (text) a line of several runs on one baseline, each {"text", "size", "color", "font", "tabular",
               "minus"} (the widget's own where a run has none): numbers and their labels in two tones and sizes,
               "H 58°", anchored as one line. "text" then only names the widget
      minus    (text) a "-" is drawn as a minus as wide as a figure (MINUS): a sign that must not be lost
      mark     (text) a name under which the widget notes where it was drawn, left and right edge
      clear    (text) {"id", "gap"}: keep `gap` (a fraction of the width) clear of the widget that marked `id`,
               if it was drawn: a line anchored right ends that far after it, one anchored left that far before
               it. The room it then has is its "fit" (shrink to the floor, wrap, cut) as usual
      show_if  {"source", "above", "below"}: drawn only while that reading is at or over `above` and, with
               `below`, under it (the HOT and MAX chips); either may be a table by maker (see _level)
      squeeze  a name (cpu_name, gpu_name) that does not fit at its floor loses filler words, then whole words
               round its model number, before it is cut (_squeeze)
    A "strip" is a row of groups laid out when drawn, from what each reading is then (_paint_strip); a "rule" a
    thin line {"w", "h", "color"} centred on (x, y).
    """
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    short = min(w, h)
    vals = Values(values)
    gone = set(values.get("_gone") or ())
    move = _restack(widgets, gone) if gone else {}
    flow: dict = {}                                    # what a wrapped line told the widgets that follow it
    for wd in widgets:
        kind = wd["type"]
        missing = False
        if wd.get("when") and values.get(wd["when"]) in (None, ""):
            if "missing" not in wd:
                continue                               # this widget needs a reading that is not there
            missing = True
        if any(values.get(k) in (None, "") for k in wd.get("and_when") or ()):
            continue                                   # ... and these too, or it is not drawn at all
        if any(values.get(k) not in (None, "") for k in wd.get("unless") or ()):
            continue                                   # stands in for one of these, which is there
        if wd.get("when_any") and all(values.get(k) in (None, "") for k in wd["when_any"]):
            continue
        if wd.get("drop") and all(k in gone for k in wd["drop"]):
            continue
        slot = wd.get("row")
        if slot and slot.get("need") in gone:
            continue
        cond = wd.get("show_if")
        if cond:
            v = values.get(cond["source"])
            if v is None or float(v) < _level(cond, "above", values) or \
                    ("below" in cond and float(v) >= _level(cond, "below", values)):
                continue
        x, y = float(wd.get("x", 0.5)) * w, float(wd.get("y", 0.5)) * h
        if slot:
            y += move.get((slot["group"], int(slot["i"])), 0.0) * h
        follows = wd.get("follows")
        if follows and flow.get(follows["id"], 1) > 1:
            y = float(follows["y"]) * h
        if kind == "scrim":
            # A dark wash that is solid from `from` to `solid` and fades out by `to` (fractions of the width).
            # Every row is the same, so it adds almost nothing to the overlay file.
            f0, f1, fs = float(wd.get("from", 0)), float(wd.get("to", 0.4)), float(wd.get("solid", 0.3))
            r, g, b, a = rgba(wd.get("color", "#000000A6"))
            u = (np.arange(w) + 0.5) / w
            pos = np.clip((u - f0) / ((f1 - f0) or 1e-6), 0, 1)
            edge = np.clip((fs - f0) / ((f1 - f0) or 1e-6), 0, 0.999)
            k = np.clip((pos - edge) / (1 - edge), 0, 1)
            alpha = a * (1 - k * k * (3 - 2 * k)) * ((u - f0) * (f1 - f0) >= 0)
            row = np.zeros((1, w, 4), np.uint8)
            row[0, :, 0], row[0, :, 1], row[0, :, 2], row[0, :, 3] = r, g, b, np.round(alpha)
            img.alpha_composite(Image.fromarray(np.repeat(row, h, axis=0), "RGBA"))
        elif kind == "gauge":
            rad = float(wd.get("radius", 0.3)) * short
            th = float(wd.get("thickness", 0.04)) * short
            frac, col = _fraction(wd, values), _color(wd, values)
            track, tick = rgba(wd.get("track", "#FFFFFF33")), rgba(wd.get("tick", "#FFFFFF66"))
            # "notch": a light line across the band where the reading ends, so the reading is read off a 10:1
            # edge, not off where a dim red meets dimmer red. With no reading the band stays empty and unmarked.
            notch = rgba(wd["notch"]) if wd.get("notch") and values.get(wd.get("source", "")) is not None else None
            reach = rad + th * 1.6
            _smooth(img, [x - reach, y - reach, x + reach, y + reach],
                    lambda dr, s, ox, oy: _draw_gauge(dr, s, ox, oy, x, y, rad, th, frac, col, track, tick,
                                                      int(wd.get("ticks", 20)), parts=str(wd.get("parts", "all")),
                                                      inset=float(wd.get("inset", 0)), notch=notch))
        elif kind == "icon":
            size = float(wd.get("size", 0.2)) * short
            name = str(values.get(wd.get("source", "")) or wd.get("name", "cloud"))
            col = rgba(wd.get("color", "#FFFFFF"))
            bold = bool(wd.get("bold"))
            reach = size * 0.6
            if wd.get("box"):                          # [w, h] (of the width, of the height): filled, centred
                bw_, bh_ = float(wd["box"][0]) * w, float(wd["box"][1]) * h
                i0, j0, i1, j1 = icon_ink(name)
                size = min(bw_ / (i1 - i0), bh_ / (j1 - j0))
                x, y = x - size * (i0 + i1) / 2, y - size * (j0 + j1) / 2
                reach = size * 0.62
            _smooth(img, [x - reach, y - reach, x + reach, y + reach],
                    lambda dr, s, ox, oy: _draw_icon(dr, s, ox, oy, x, y, size, name, col, bold))
        elif kind == "strip":
            _paint_strip(img, d, wd, theme, w, h, values, vals)
        elif kind == "rule":                           # a thin line, centred on (x, y): the strip's divider
            rw, rh, col = float(wd.get("w", 0.002)) * w, float(wd.get("h", 0.1)) * h, rgba(wd.get("color", "#FFFFFF55"))
            _smooth(img, [x - rw / 2 - 1, y - rh / 2 - 1, x + rw / 2 + 1, y + rh / 2 + 1],
                    lambda dr, s_, ox, oy, x=x, y=y, rw=rw, rh=rh, col=col: dr.rectangle(
                        [(x - rw / 2) * s_ + ox, (y - rh / 2) * s_ + oy, (x + rw / 2) * s_ + ox, (y + rh / 2) * s_ + oy],
                        fill=col))
        elif kind == "panel":
            _panel(img, wd, w, h)
        elif kind == "card":
            cw, ch = float(wd.get("w", 0.8)) * w, float(wd.get("h", 0.3)) * h
            box = [x - cw / 2, y - ch / 2, x + cw / 2, y + ch / 2]
            layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ImageDraw.Draw(layer).rounded_rectangle(box, radius=float(wd.get("radius", 0.04)) * short,
                                                    fill=rgba(wd.get("fill", "#FFFFFFB3")))
            img = Image.alpha_composite(img, layer)
            d = ImageDraw.Draw(img)
        elif kind in ("text", "clock"):
            if wd.get("runs") and not missing:
                keep, room_ = wd.get("clear"), None
                if keep and ("at:" + keep["id"]) in flow and wd.get("anchor", "ls")[0] == "r":
                    room_ = x - flow["at:" + keep["id"]][1] - float(keep.get("gap", 0)) * w
                edges = _paint_runs(d, wd, theme, x, y, short, vals, room_)
                if wd.get("mark"):
                    flow["at:" + wd["mark"]] = edges
                continue
            if missing:
                text = str(wd["missing"])
            elif kind == "clock":
                text = _strftime(wd.get("format", "%H:%M"), tm)
            else:
                try:
                    text = str(wd.get("text", "")).format_map(vals)
                except (ValueError, KeyError, IndexError):
                    text = "--"
                if wd.get("minus"):
                    text = text.replace("-", MINUS)
            px = float(wd.get("size", 0.1)) * short
            fname, tab = wd.get("font", "sans"), bool(wd.get("tabular"))
            font = load_font(fname, px, theme)
            # "unit": the unit after a number ("52°C", "13.1 GB", "34%") is set this many times smaller, in
            # unit_color, on the same baseline, so the number is what the eye finds first (2026-12-21).
            split = _UNIT.match(text) if wd.get("unit") and not missing else None
            if split and split.group(2):
                edges = _paint_with_unit(d, wd, theme, x, y, split.group(1), split.group(2), px, values, w)
                if wd.get("mark"):
                    flow["at:" + wd["mark"]] = edges
                continue
            anchor = wd.get("anchor", "mm")
            keep = wd.get("clear")
            if keep and wd.get("fit") and ("at:" + keep["id"]) in flow:
                l_, r_ = flow["at:" + keep["id"]]
                gap = float(keep.get("gap", 0)) * w
                room_ = (x - r_ - gap) if anchor[0] == "r" else (l_ - gap - x) if anchor[0] == "l" else None
                if room_ is not None:
                    wd = {**wd, "fit": max(0.0, min(float(wd["fit"]), room_ / w))}
            fill = rgba(wd.get("missing_color", wd.get("color", "#FFFFFF"))) if missing else _color(wd, values)
            wrap = wd.get("wrap")
            if wrap and wd.get("fit") and _text_len(d, text, font, tab) > float(wd["fit"]) * w:
                # A long line goes onto two at a floor size rather than shrinking out of sight; past two lines
                # it is cut, at wrap["cut"] when it has one (the forecast's " then ..."), and ended with "…".
                room, low = float(wd["fit"]) * w, load_font(fname, float(wrap["floor"]) * short, theme)
                cut = wrap.get("cut")
                tries = [text] + ([text.split(cut)[0].strip() + "…"] if cut and cut in text else [])
                pair = None
                for line in tries:
                    if _text_len(d, line, font, tab) <= room:
                        text = line
                        break
                    pair = _two_lines(d, line, low, room)
                    if pair:
                        break
                else:                                  # not even on two lines: fill the first, end the second "…"
                    words, top = tries[-1].split(), ""
                    while words and d.textlength((top + " " + words[0]).strip(), font=low) <= room:
                        top = (top + " " + words.pop(0)).strip()
                    pair = (top, _cut(d, " ".join(words), low, room)) if top and words else None
                    if pair is None:
                        text = _cut(d, tries[-1], font, room, tab)
                if pair:
                    flow[wrap["id"]] = 2
                    y1 = y + float(wrap["up"]) * h
                    for i, line in enumerate(pair):
                        _text_draw(d, (x, y1 + i * float(wrap["leading"]) * h), line, low, fill, anchor)
                    continue
            if wd.get("trim") and wd.get("fit") and not missing \
                    and _text_len(d, text, font, tab) > float(wd["fit"]) * w:
                # "trim": shorter forms of the same reading, tried in order before the line is shrunk (the owner,
                # 2026-12-21: numbers stay their full size; drop a decimal, never shrink the text). "101.2 / 128 GB"
                # becomes "101 / 128 GB", then "101 GB"; only if even the last is too long does fit shrink it.
                for alt in wd["trim"]:
                    try:
                        text = str(alt).format_map(vals)
                    except (ValueError, KeyError, IndexError):
                        continue
                    if _text_len(d, text, font, tab) <= float(wd["fit"]) * w:
                        break
            if wd.get("fit"):                          # shrink a long line to the room it has
                room = float(wd["fit"]) * w
                floor = float(wd.get("floor", 0)) * short
                if wd.get("squeeze") and not missing:
                    text = _plain_name(text)
                while px > max(8, floor) and _text_len(d, text, font, tab) > room:
                    px = max(px * 0.94, floor)
                    font = load_font(fname, px, theme)
                if floor:                              # at its floor a line is cut rather than shrunk further
                    text = _squeeze(d, text, font, room, tab) if wd.get("squeeze") and not missing \
                        else _cut(d, text, font, room, tab)
            if wd.get("chip"):                         # a small solid tag behind the text ("HOT")
                tw_, pad = _text_len(d, text, font, tab), px * 0.4
                a0 = x - {"l": 0.0, "m": 0.5, "r": 1.0}[anchor[0]] * tw_
                cy_ = y if anchor[1] == "m" else y - px * 0.36
                box = [a0 - pad, cy_ - px * 0.68, a0 + tw_ + pad, cy_ + px * 0.68]
                ccol = _color({**wd, "color": wd["chip"]}, values)
                _smooth(img, [box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1],
                        lambda dr, s, ox, oy, box=box, ccol=ccol: dr.rounded_rectangle(
                            [box[0] * s + ox, box[1] * s + oy, box[2] * s + ox, box[3] * s + oy],
                            radius=px * 0.3 * s, fill=ccol))
                fill = rgba(wd.get("color", "#0A0C10"))
            off = max(1, short // 240)
            if "shadow" in wd:
                _text_draw(d, (x + off, y + off), text, font, rgba(wd["shadow"]), anchor, tab)
            _text_draw(d, (x, y), text, font, fill, anchor, tab)
            if wd.get("mark"):
                run = _text_len(d, text, font, tab)
                left = x - {"l": 0.0, "m": 0.5, "r": 1.0}[anchor[0]] * run
                flow["at:" + wd["mark"]] = (left, left + run)
            if kind == "clock" and wd.get("suffix"):   # AM/PM, small, on the same baseline after the time
                small = load_font(wd.get("suffix_font", "semibold"), px * float(wd.get("suffix_size", 0.3)), theme)
                sx = x + d.textlength(text, font=font) + px * 0.08
                tail = _strftime(wd["suffix"], tm)
                if "shadow" in wd:
                    d.text((sx + off, y + off), tail, font=small, fill=rgba(wd["shadow"]), anchor="ls")
                d.text((sx, y), tail, font=small, fill=rgba(wd.get("suffix_color", wd.get("color", "#FFFFFF"))),
                       anchor="ls")
        elif kind == "ring":
            rad = float(wd.get("radius", 0.2)) * short
            th = max(2, round(float(wd.get("thickness", 0.02)) * short))
            box = [x - rad, y - rad, x + rad, y + rad]
            start = float(wd.get("start", 135))
            sweep = float(wd.get("sweep", 270))
            d.arc(box, start, start + sweep, fill=rgba(wd.get("track", "#FFFFFF33")), width=th)
            frac = _fraction(wd, values)
            if frac > 0:
                d.arc(box, start, start + sweep * frac, fill=_color(wd, values), width=th)
        elif kind == "bar":
            bw, bh = float(wd.get("w", 0.6)) * w, max(2.0, float(wd.get("h", 0.02)) * short)
            box = [x - bw / 2, y - bh / 2, x + bw / 2, y + bh / 2]
            frac = _fraction(wd, values)
            pad = bh * (1 - float(wd["inset"])) / 2 if wd.get("inset") else 0.0       # pipe look: see _draw_gauge
            run = [box[0] + pad, box[1] + pad, box[0] + max(bh, bw * frac) - pad, box[3] - pad]
            track, fill = rgba(wd.get("track", "#FFFFFF33")), _color(wd, values)
            # "notch": as on a dial, a light mark where the reading ends; the filling then ends square under it.
            notch = rgba(wd["notch"]) if wd.get("notch") and values.get(wd.get("source", "")) is not None else None
            end = box[0] + bw * frac

            def _bar(dr, s, ox, oy, box=box, run=run, frac=frac, track=track, fill=fill, bh=bh, notch=notch, end=end):
                # Drawn apart and laid on top, smoothed: a see-through track drawn straight onto a panel
                # would punch a hole in it (2026-12-21).
                at = lambda r: [v * s + (ox if i % 2 == 0 else oy) for i, v in enumerate(r)]
                dr.rounded_rectangle(at(box), radius=bh / 2 * s, fill=track)
                if notch is not None:
                    if end - box[0] > bh / 2:
                        dr.rounded_rectangle(at([box[0], box[1], end, box[3]]), radius=bh / 2 * s, fill=fill)
                        dr.rectangle(at([end - bh / 2, box[1], end, box[3]]), fill=fill)
                    nw = max(2.0, bh * 0.4)
                    dr.rectangle(at([end - nw / 2, box[1] - bh * 0.4, end + nw / 2, box[3] + bh * 0.4]), fill=notch)
                elif frac > 0:
                    dr.rounded_rectangle(at(run), radius=bh / 2 * s, fill=fill)

            _smooth(img, [box[0] - 3, box[1] - bh, box[2] + 3, box[3] + bh], _bar)
    return img


def _grow(alpha: np.ndarray, px: int) -> np.ndarray:
    """The largest value within px pixels across and down: exactly ImageFilter.MaxFilter(2 * px + 1).

    2026-12-21 performance review: PIL's rank filter sorts a full square per pixel (24 ms on a 1280x480
    keyline); a square's maximum is the maximum of its rows' maxima, so it is taken along the rows, then down
    the columns, a handful of numpy passes. PIL pads the picture with copies of its edge pixels before
    filtering, which for a maximum is the same as looking only at the pixels that are there: so here the
    window is simply cut at the edges."""
    out = alpha.copy()
    for axis in (1, 0):
        src, n = out.copy(), out.shape[axis]
        for k in range(1, min(px, n - 1) + 1):
            if axis == 1:
                np.maximum(out[:, :-k], src[:, k:], out=out[:, :-k])
                np.maximum(out[:, k:], src[:, :-k], out=out[:, k:])
            else:
                np.maximum(out[:-k], src[k:], out=out[:-k])
                np.maximum(out[k:], src[:-k], out=out[k:])
    return out


def outlined(img: Image.Image, color: tuple[int, int, int, int], px: int) -> Image.Image:
    """Put a rim of `color`, px wide, around everything drawn on a transparent picture.

    This is how the readouts stay legible over bright or busy video without a dark wash behind them: the rim
    only touches the few pixels next to each shape, so the rest of the picture keeps its full brightness.
    """
    grown = _grow(np.asarray(img.getchannel("A")), px)     # no blur: it bloats the overlay file
    r, g, b, a = color
    rim = Image.new("RGBA", img.size, (r, g, b, 0))
    rim.putalpha(Image.fromarray((grown.astype(np.uint16) * a // 255).astype(np.uint8), "L"))
    rim.alpha_composite(img)
    return rim


OVERLAY_SAFETY = 5.0                               # seconds: a live screen redraws its readouts at least this often
_SECONDS = re.compile(r"%[-#]?[STXcr]")             # strftime codes that show the seconds


class Compositor:
    """One theme on one screen size. frame(t, values) gives the finished picture."""

    def __init__(self, theme: Theme, w: int, h: int, ffmpeg: str | None = None, overlay_interval: float = 0.5,
                 fps: float | None = None, live: bool = False, fitted: bool | str = False):
        """live: a screen playing in real time. The readouts are then redrawn on a thread of their own and the
        newest finished ones are used, so the picture never waits for them: drawn in turn they took about 100 ms
        every half second on a 1280x480 theme and the video stuttered (Trofeo Vision 360, 2026-12-20). Without
        live (baking a loop, previews) every frame has readouts drawn for its own time."""
        self.theme, self.w, self.h = theme, w, h
        self.bg = make_background(theme, w, h, ffmpeg, fps, fitted=fitted)    # fitted: see make_background
        self.overlay_interval = overlay_interval
        self.live = live
        self._overlay: Image.Image | None = None
        self._overlay_at = -1e9
        self._drawing: threading.Thread | None = None
        # 2026-12-21 performance review: a live screen redraws its readouts only when what they show changed
        # (the readings, or the clock's minute; the second when a clock shows seconds), so once a second
        # instead of twice. `_shown` is what the newest drawing was made from.
        self._shown: tuple | None = None
        try:
            self._seconds = any(_SECONDS.search(str(v)) for wd in theme.widgets(w, h)
                                for k, v in wd.items() if k in ("format", "suffix", "text"))
        except Exception:
            self._seconds = True                     # cannot tell: redraw as often as before
        self._split: tuple | None = None             # (overlay, its RGB, its alpha, their box): see frame

    def _draw(self, values: dict, t: float) -> None:
        try:
            self._overlay = render_overlay(self.theme, self.w, self.h, values)
        finally:
            self._overlay_at = t

    def _clock(self) -> int:
        """Changes when a clock on the screen would show something new."""
        return int(time.time()) if getattr(self, "_seconds", True) else int(time.time() // 60)

    def overlay(self, values: dict, t: float | None = None) -> Image.Image:
        t = time.monotonic() if t is None else t
        due = self._overlay is None or t - self._overlay_at >= self.overlay_interval or t < self._overlay_at
        if due and self.live and self._overlay is not None and t >= self._overlay_at \
                and t - self._overlay_at < OVERLAY_SAFETY and getattr(self, "_shown", None) == (values, self._clock()):
            due = False                                  # nothing it shows has changed: keep the one there is
        if due and self.live and self._overlay is not None:
            if self._drawing is None or not self._drawing.is_alive():
                self._overlay_at = t                         # not due again while this one is drawn
                self._shown = (dict(values), self._clock())
                self._drawing = threading.Thread(target=self._draw, args=(dict(values), t), daemon=True,
                                                 name="overlay")
                self._drawing.start()
        elif due:
            if self.live:
                self._shown = (dict(values), self._clock())
            self._draw(values, t)
        return self._overlay

    def frame(self, t: float, values: dict) -> Image.Image:
        base = self.bg.frame(t)
        if not self.theme.widgets(self.w, self.h):
            return base
        ov = self.overlay(values, t)
        out = frost(base, ov)                          # see-through panels: the picture under them turns to glass
        # 2026-12-21 performance review: the readouts are pasted through their own alpha straight onto the RGB
        # picture, not RGB -> RGBA -> alpha_composite -> RGB (2.6 ms a picture at 1280x480). The overlay's RGB,
        # alpha and the box they cover are split once per redraw. Over an opaque picture the two give the same
        # bytes (checked on random pictures and alphas, Pillow 13.0: tests/test_render_speed.py).
        split = getattr(self, "_split", None)
        if split is None or split[0] is not ov:
            box = ov.getchannel("A").getbbox()
            part = ov.crop(box) if box else None
            split = self._split = (ov, part.convert("RGB") if part else None, part.getchannel("A") if part else None, box)
        if out.mode != "RGB":                          # not an opaque RGB picture: the long way, as before
            out = out.convert("RGBA")
            out.alpha_composite(ov)
            return out.convert("RGB")
        if split[3] is None:
            return out.copy() if out is base else out
        # Never draw into the background's own picture: a video keeps its last frame, a still is the same every time
        if out is base:
            out = out.copy()
        out.paste(split[1], split[3][:2], split[2])
        return out

    def close(self):
        self.bg.close()


# --------------------------------------------------------------------------
# Output helpers
# --------------------------------------------------------------------------
def encode_jpeg(img: Image.Image, max_bytes: int = 64 * 1024) -> bytes:
    """Baseline 4:2:0 JPEG under max_bytes (what the Jungle Leopard panels decode)."""
    img = img.convert("RGB")
    size = img.size
    for _ in range(5):
        for q in (90, 85, 80, 72, 64, 56, 48, 40, 32, 25, 18, 12):
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=q, subsampling=2, optimize=False, progressive=False)
            if buf.tell() <= max_bytes:
                return buf.getvalue()
        # Still too big at the lowest quality (extremely busy picture): soften it and try again.
        # The picture keeps its pixel size, because the panel expects exactly that.
        img = img.resize((max(1, img.width // 2), max(1, img.height // 2)), Image.Resampling.BOX) \
                 .resize(size, Image.Resampling.BILINEAR)
    raise ValueError("picture cannot be compressed under the panel's size limit")


def screen_colors(img: Image.Image, n: int) -> list[tuple[int, int, int]]:
    """Average colour of n slices along the picture's long side, for screen-synced lighting."""
    n = max(1, n)
    size = (n, 1) if img.width >= img.height else (1, n)
    small = img.convert("RGB").resize(size, Image.Resampling.BOX)
    return [tuple(int(v) for v in px) for px in np.asarray(small).reshape(-1, 3)]


def _media_seconds(ffmpeg: str, path: Path) -> float:
    """Length of a video file, read from ffmpeg's own description of it."""
    import re
    text = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                          creationflags=_NO_WINDOW).stderr
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


def fit_mp4(path: Path, max_bytes: int, ffmpeg: str) -> Path:
    """Re-encode a video at a fixed bitrate so the file fits max_bytes (some panels lock up on big files)."""
    path = Path(path)
    for share in (0.88, 0.70):
        if path.stat().st_size <= max_bytes:
            break
        seconds = _media_seconds(ffmpeg, path) or 30.0
        rate = max(40, int(max_bytes * 8 * share / seconds / 1000))
        tmp = path.with_name(path.stem + ".fit.mp4")
        subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(path), "-c:v", "libx264",
                        "-preset", "slow", "-b:v", f"{rate}k", "-maxrate", f"{rate}k", "-bufsize", f"{rate * 2}k",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(tmp)],
                       check=True, creationflags=_NO_WINDOW)
        os.replace(tmp, path)
    return path


def bake_mp4(theme: Theme, w: int, h: int, out: Path, ffmpeg: str, seconds: float | None = None,
             fps: float | None = None, max_bytes: int | None = None) -> Path:
    """Render the background to a looping H.264 file, for panels that store their own video."""
    out = _bake_mp4(theme, w, h, out, ffmpeg, seconds, fps)
    return fit_mp4(out, max_bytes, ffmpeg) if max_bytes else out


def _bake_mp4(theme: Theme, w: int, h: int, out: Path, ffmpeg: str, seconds: float | None = None,
              fps: float | None = None) -> Path:
    bg = theme.screen.get("background") or {}
    fps = float(fps or theme.screen.get("fps", 24))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    enc = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-an", str(out)]
    if bg.get("type") == "video":
        vf = fill_filter(w, h, fps, _focus(bg), _zoom(bg))
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(theme.asset(bg["file"])), "-vf", vf]
        if seconds:
            cmd += ["-t", f"{seconds:g}"]
        subprocess.run(cmd + enc, check=True, creationflags=_NO_WINDOW)
        return out
    src = make_background(theme, w, h, ffmpeg)
    seconds = float(seconds or getattr(src, "loop", 10))
    proc = subprocess.Popen(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{w}x{h}", "-r", f"{fps:g}", "-i", "-"] + enc,
        stdin=subprocess.PIPE, creationflags=_NO_WINDOW)
    try:
        for i in range(int(round(seconds * fps))):
            proc.stdin.write(src.frame(i / fps).convert("RGB").tobytes())
        proc.stdin.close()
        if proc.wait(timeout=600) != 0:
            raise RuntimeError("ffmpeg failed while baking the theme video")
    finally:
        src.close()
        if proc.poll() is None:
            proc.kill()
    return out

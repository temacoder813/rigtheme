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
import subprocess
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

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


def fill_filter(w: int, h: int, fps: float, focus: tuple[float, float] = (0.5, 0.5), zoom: float = 1.0) -> str:
    """ffmpeg filter: scale to cover w x h (times zoom), then crop around the focus point."""
    sw, sh = (w, h) if zoom <= 1 else (2 * round(w * zoom / 2), 2 * round(h * zoom / 2))
    return (f"scale={sw}:{sh}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h}:(iw-{w})*{focus[0]:g}:(ih-{h})*{focus[1]:g},fps={fps:g}")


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
                 focus: tuple[float, float] = (0.5, 0.5), zoom: float = 1.0):
        self.path, self.w, self.h, self.fps, self.ffmpeg = Path(path), w, h, fps, ffmpeg
        self.focus, self.zoom = focus, zoom
        self.size = w * h * 3
        self.proc: subprocess.Popen | None = None
        self.last: Image.Image | None = None
        self.failures = 0

    def _start(self):
        loop = ["-ignore_loop", "0"] if self.path.suffix.lower() == ".gif" else ["-stream_loop", "-1"]
        vf = fill_filter(self.w, self.h, self.fps, self.focus, self.zoom)
        self.proc = subprocess.Popen(
            [self.ffmpeg, "-hide_banner", "-loglevel", "error", *loop, "-i", str(self.path),
             "-vf", vf, "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            creationflags=_NO_WINDOW)

    def frame(self, t: float) -> Image.Image:
        for _ in range(2):
            if self.proc is None:
                self._start()
            buf = self.proc.stdout.read(self.size)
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


def make_background(theme: Theme, w: int, h: int, ffmpeg: str | None):
    bg = theme.screen.get("background") or {"type": "generated", "generator": "solid"}
    fps = float(theme.screen.get("fps", 24))
    if bg["type"] == "generated":
        return GeneratedBackground(bg, w, h)
    path = theme.asset(bg["file"])
    if not path.is_file():
        raise FileNotFoundError(f"theme {theme.id}: missing asset {bg['file']}")
    if bg["type"] == "image":
        return ImageBackground(path, w, h, _focus(bg), _zoom(bg))
    if not ffmpeg:
        raise RuntimeError("this theme uses a video background and ffmpeg was not found")
    return VideoBackground(path, w, h, fps, ffmpeg, _focus(bg), _zoom(bg))


# --------------------------------------------------------------------------
# Overlay widgets
# --------------------------------------------------------------------------
_FONT_FILES = {
    "sans": ["segoeui.ttf", "DejaVuSans.ttf"], "bold": ["segoeuib.ttf", "DejaVuSans-Bold.ttf"],
    "light": ["segoeuil.ttf", "DejaVuSans-ExtraLight.ttf"], "semibold": ["seguisb.ttf", "DejaVuSans-Bold.ttf"],
    "mono": ["consola.ttf", "DejaVuSansMono.ttf"], "display": ["bahnschrift.ttf", "DejaVuSans-Bold.ttf"],
}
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
    return min(1.0, max(0.0, (float(v) - lo) / (hi - lo or 1)))


def _color(w: dict, values: dict, key: str = "color", default: str = "#FFFFFF"):
    warn = w.get("warn")
    if warn:
        v = values.get(warn.get("source", w.get("source", "")))
        if v is not None and float(v) >= float(warn.get("above", 80)):
            return rgba(warn.get("color", "#FF4D6D"))
    return rgba(w.get(key, default))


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
                parts="all", inset=0.0):
    """A dial: fine tick marks outside, a track, the value as a bold arc with round ends.

    Two looks. Classic (inset 0): a faint track, the value arc as wide as the track, a knob at its end.
    Pipe (inset 0.3 to 0.8): a solid track that is the dial's body and shows when the reading is zero; the value
    fills it with an arc `inset` times as wide, so the body frames the filling at every reading.
    parts: "all", or "ticks" / "ring" to draw one of the two (they can then wear different rims).
    """
    X, Y, R, T = cx * s + ox, cy * s + oy, rad * s, th * s

    def at(angle, r):
        a = math.radians(angle)
        return X + r * math.cos(a), Y + r * math.sin(a)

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


def _draw_icon(dr, s, ox, oy, cx, cy, size, name, color):
    """Weather pictograms (see weather.ICONS), drawn from circles and lines so they stay sharp at any size."""
    X, Y, S = cx * s + ox, cy * s + oy, size * s
    clear = (0, 0, 0, 0)
    lw = max(1, round(S * 0.07))

    def disc(x, y, r, fill=color):
        dr.ellipse([X + x * S - r * S, Y + y * S - r * S, X + x * S + r * S, Y + y * S + r * S], fill=fill)

    def sun(x, y, r):
        for i in range(8):
            a = math.radians(45 * i)
            dr.line([X + (x + r * 1.45 * math.cos(a)) * S, Y + (y + r * 1.45 * math.sin(a)) * S,
                     X + (x + r * 2.0 * math.cos(a)) * S, Y + (y + r * 2.0 * math.sin(a)) * S], fill=color, width=lw)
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
                dr.line([X + (px + 0.04) * S, Y + 0.16 * S, X + (px - 0.04) * S, Y + 0.38 * S], fill=color, width=lw)
        elif kind == "snow":
            for px, py in ((-0.2, 0.2), (0.0, 0.33), (0.2, 0.2), (-0.1, 0.42), (0.1, 0.42)):
                disc(px, py, 0.042)
        elif kind == "fog":
            for py in (0.2, 0.34):
                dr.line([X - 0.3 * S, Y + py * S, X + 0.3 * S, Y + py * S], fill=color, width=lw)
        elif kind == "storm":
            pts = [(0.06, 0.1), (-0.12, 0.32), (0.0, 0.32), (-0.07, 0.5), (0.16, 0.24), (0.03, 0.24), (0.13, 0.1)]
            dr.polygon([(X + px * S, Y + py * S) for px, py in pts], fill=color)


def render_overlay(theme: Theme, w: int, h: int, values: dict, now: float | None = None) -> Image.Image:
    """Everything drawn over the background, on a transparent picture.

    With `overlay.outline` the readouts carry a rim of that colour. A widget can name its own "rim" (a dark
    clock on a white theme needs a light one), so such widgets are painted and rimmed apart, then laid on top.
    """
    tm = time.localtime(now if now is not None else time.time())
    widgets = theme.widgets(w, h)
    ov = theme.screen.get("overlay") or {}
    px = max(1, round(float(ov.get("outline_width", 0.0045)) * min(w, h)))
    img = _paint(theme, w, h, [x for x in widgets if not x.get("rim")], values, tm)
    if ov.get("outline"):
        img = outlined(img, rgba(ov["outline"]), px)
    for rim in dict.fromkeys(x["rim"] for x in widgets if x.get("rim")):
        own = _paint(theme, w, h, [x for x in widgets if x.get("rim") == rim], values, tm)
        img.alpha_composite(outlined(own, rgba(rim), px + 1))
    return img


def _paint(theme: Theme, w: int, h: int, widgets: list[dict], values: dict, tm) -> Image.Image:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    short = min(w, h)
    vals = Values(values)
    for wd in widgets:
        kind = wd["type"]
        if wd.get("when") and values.get(wd["when"]) in (None, ""):
            continue                                   # this widget needs a reading that is not there
        x, y = float(wd.get("x", 0.5)) * w, float(wd.get("y", 0.5)) * h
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
            reach = rad + th * 1.6
            _smooth(img, [x - reach, y - reach, x + reach, y + reach],
                    lambda dr, s, ox, oy: _draw_gauge(dr, s, ox, oy, x, y, rad, th, frac, col, track, tick,
                                                      int(wd.get("ticks", 20)), parts=str(wd.get("parts", "all")),
                                                      inset=float(wd.get("inset", 0))))
        elif kind == "icon":
            size = float(wd.get("size", 0.2)) * short
            name = str(values.get(wd.get("source", "")) or wd.get("name", "cloud"))
            col = rgba(wd.get("color", "#FFFFFF"))
            _smooth(img, [x - size * 0.6, y - size * 0.6, x + size * 0.6, y + size * 0.6],
                    lambda dr, s, ox, oy: _draw_icon(dr, s, ox, oy, x, y, size, name, col))
        elif kind == "card":
            cw, ch = float(wd.get("w", 0.8)) * w, float(wd.get("h", 0.3)) * h
            box = [x - cw / 2, y - ch / 2, x + cw / 2, y + ch / 2]
            layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ImageDraw.Draw(layer).rounded_rectangle(box, radius=float(wd.get("radius", 0.04)) * short,
                                                    fill=rgba(wd.get("fill", "#FFFFFFB3")))
            img = Image.alpha_composite(img, layer)
            d = ImageDraw.Draw(img)
        elif kind in ("text", "clock"):
            if kind == "clock":
                text = _strftime(wd.get("format", "%H:%M"), tm)
            else:
                try:
                    text = str(wd.get("text", "")).format_map(vals)
                except (ValueError, KeyError, IndexError):
                    text = "--"
            px = float(wd.get("size", 0.1)) * short
            font = load_font(wd.get("font", "sans"), px, theme)
            if wd.get("fit"):                          # shrink a long line to the room it has
                room = float(wd["fit"]) * w
                while px > 8 and d.textlength(text, font=font) > room:
                    px *= 0.94
                    font = load_font(wd.get("font", "sans"), px, theme)
            anchor = wd.get("anchor", "mm")
            off = max(1, short // 240)
            if "shadow" in wd:
                d.text((x + off, y + off), text, font=font, fill=rgba(wd["shadow"]), anchor=anchor)
            d.text((x, y), text, font=font, fill=_color(wd, values), anchor=anchor)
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
            d.rounded_rectangle(box, radius=bh / 2, fill=rgba(wd.get("track", "#FFFFFF33")))
            frac = _fraction(wd, values)
            if frac > 0:
                pad = bh * (1 - float(wd["inset"])) / 2 if wd.get("inset") else 0.0   # pipe look: see _draw_gauge
                d.rounded_rectangle([box[0] + pad, box[1] + pad, box[0] + max(bh, bw * frac) - pad, box[3] - pad],
                                    radius=bh / 2, fill=_color(wd, values))
    return img


def outlined(img: Image.Image, color: tuple[int, int, int, int], px: int) -> Image.Image:
    """Put a rim of `color`, px wide, around everything drawn on a transparent picture.

    This is how the readouts stay legible over bright or busy video without a dark wash behind them: the rim
    only touches the few pixels next to each shape, so the rest of the picture keeps its full brightness.
    """
    grown = img.getchannel("A").filter(ImageFilter.MaxFilter(2 * px + 1))   # no blur: it bloats the overlay file
    r, g, b, a = color
    rim = Image.new("RGBA", img.size, (r, g, b, 0))
    rim.putalpha(grown.point(lambda v: v * a // 255))
    rim.alpha_composite(img)
    return rim


class Compositor:
    """One theme on one screen size. frame(t, values) gives the finished picture."""

    def __init__(self, theme: Theme, w: int, h: int, ffmpeg: str | None = None, overlay_interval: float = 0.5):
        self.theme, self.w, self.h = theme, w, h
        self.bg = make_background(theme, w, h, ffmpeg)
        self.overlay_interval = overlay_interval
        self._overlay: Image.Image | None = None
        self._overlay_at = -1e9

    def overlay(self, values: dict, t: float | None = None) -> Image.Image:
        t = time.monotonic() if t is None else t
        if self._overlay is None or t - self._overlay_at >= self.overlay_interval or t < self._overlay_at:
            self._overlay = render_overlay(self.theme, self.w, self.h, values)
            self._overlay_at = t
        return self._overlay

    def frame(self, t: float, values: dict) -> Image.Image:
        base = self.bg.frame(t)
        if not self.theme.widgets(self.w, self.h):
            return base
        out = base.convert("RGBA")
        out.alpha_composite(self.overlay(values, t))
        return out.convert("RGB")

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

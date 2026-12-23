"""The colour of the picture a theme shows: what its readouts are matched to.

The owner (2026-12-21): "when I change the picture on a theme, the guage color doesnt change, it stays with the
theme. i think guauge colors should go with the picture since that is where the contrast is tied to". Until then
the readouts took their colour key from the theme's lights (its look), so a picture swapped in the theme editor,
or one the owner uploaded, kept the colours of the picture it replaced.

So the key now comes from the picture or video itself, as it is shown on a wide screen (cropped to the Trofeo's
1280x480 around the theme's focus and zoom), counted mostly where the readout panels sit: the four corners
(layouts._pods). The answer is one of

  "#RRGGBB"   the picture's dominant hue, at full strength (only its hue counts: layouts.pod_tones, tones,
              family and gauge_colors read the hue, and whether it has colour at all)
  "neutral"   white, gray, black or washed-out: too little colour to wear
  "rainbow"   many colours, none leading (a colour cycle, a kaleidoscope)

A video is sampled at a few moments across its length. The answer is kept per file (path, size and change time,
with the theme's focus and zoom), so it is worked out once: when the theme loads (agent.reload_theme) or its
picture changes, never again in the frame loop. Since 2026-12-21 the answers are also kept on disk for the next
start, the frames of the last few files stay in memory for a new focus or zoom, and the agent works every theme's
key out in the background (see media_key and warm_up).
"""
from __future__ import annotations

import colorsys
import io
import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
SHOWN = (192, 72)            # the wide screen the panels sit on (1280x480), small: enough to judge colour
MOMENTS = 6                  # frames sampled across a video

# Where the panels sit on the 1280x480 screen (layouts._pods), in pixels: they count CORNER times a bare pixel.
PANELS = ((16, 16, 320, 128), (880, 16, 1264, 128), (16, 272, 448, 464), (832, 272, 1264, 464))
CORNER = 4.0

# What counts as colour. A pixel has colour when its chroma (max - min channel) and saturation both clear these;
# near-black pixels are left out of the count altogether (a night sky is not "neutral" for being dark). A dark
# mossy cave (moon-cave) has little chroma but plenty of saturation: it counts as green.
LIT, CHROMA, SAT = 0.15, 0.08, 0.25
COLOURFUL = 0.25             # below this share of lit (weighted) pixels with colour, the picture is neutral
LEAD, SECTOR, SECTORS = 0.50, 0.15, 3   # rainbow: the leading hue holds under LEAD, and SECTORS of six hue sectors
                                        # hold SECTOR or more each
TURNING = 0.6                # rainbow too: a video whose leading hue moves round the wheel (kaleido-bloom), when
                             # the frames' own leading hues average out to under this (1: all the same hue)


def _weights() -> np.ndarray:
    w, h = SHOWN
    out = np.ones((h, w), np.float32)
    for x0, y0, x1, y1 in PANELS:
        out[round(y0 * h / 480):round(y1 * h / 480), round(x0 * w / 1280):round(x1 * w / 1280)] = CORNER
    return out


_W = _weights()


def shown(img: Image.Image, focus=(0.5, 0.5), zoom: float = 1.0) -> np.ndarray:
    """The part of a picture a wide screen shows (as render.ImageBackground crops it), small, as floats 0..1."""
    w, h = SHOWN
    big = (round(w * zoom), round(h * zoom))
    img = ImageOps.fit(img.convert("RGB"), big, Image.Resampling.BILINEAR, centering=focus)
    x, y = round((big[0] - w) * focus[0]), round((big[1] - h) * focus[1])
    return np.asarray(img.crop((x, y, x + w, y + h)), np.float32) / 255.0


def _judge(frames: list[np.ndarray]) -> tuple[str, float]:
    """('neutral' | 'rainbow' | 'hue', the hue in turns) for frames as `shown` gives them."""
    rgb = np.concatenate([f.reshape(-1, 3) for f in frames])
    w = np.tile(_W.ravel(), len(frames))
    mx, mn = rgb.max(axis=1), rgb.min(axis=1)
    c = mx - mn
    lit = mx >= LIT
    colour = lit & (c >= CHROMA) & (c >= SAT * np.maximum(mx, 1e-6))
    lit_w = float(w[lit].sum())
    if lit_w < 0.03 * float(w.sum()) or float(w[colour].sum()) < COLOURFUL * lit_w:
        return "neutral", 0.0
    r, g, b = rgb[colour, 0], rgb[colour, 1], rgb[colour, 2]
    cc, m = c[colour], mx[colour]
    hue = np.where(m == r, ((g - b) / cc) % 6, np.where(m == g, (b - r) / cc + 2, (r - g) / cc + 4)) / 6.0
    vote = w[colour] * cc                                  # a vivid pixel counts for more than a dull one
    total = float(vote.sum())
    hist = np.bincount((hue * 36).astype(int) % 36, weights=vote, minlength=36)
    # the hues within 40 degrees of each, the nearer counting more (so a single hue peaks at its own bin)
    near = np.convolve(np.concatenate([hist[-4:], hist, hist[:4]]), 5 - np.abs(np.arange(-4, 5)), "valid")
    peak = (int(np.argmax(near)) + 0.5) / 36
    d = np.abs(((hue - peak + 0.5) % 1.0) - 0.5)           # circular distance to the peak, in turns
    lead = d <= 40 / 360
    sectors = np.bincount(((hue + 1 / 12) * 6).astype(int) % 6, weights=vote, minlength=6) / total
    if float(vote[lead].sum()) / total < LEAD and int((sectors >= SECTOR).sum()) >= SECTORS:
        return "rainbow", 0.0
    ang = 2 * np.pi * hue[lead]
    h = (np.arctan2((np.sin(ang) * vote[lead]).sum(), (np.cos(ang) * vote[lead]).sum()) / (2 * np.pi)) % 1.0
    return "hue", float(h)


def classify(frames: list[np.ndarray]) -> str:
    """'neutral', 'rainbow' or '#RRGGBB' for frames as `shown` gives them (each SHOWN in size)."""
    if not frames:
        return "neutral"
    kind, h = _judge(frames)
    if kind == "hue" and len(frames) >= 3:
        each = [hh for k, hh in map(lambda f: _judge([f]), frames) if k == "hue"]
        if len(each) >= 3 and abs(np.mean(np.exp(2j * np.pi * np.array(each)))) < TURNING:
            return "rainbow"
    if kind != "hue":
        return kind
    return "#%02X%02X%02X" % tuple(round(v * 255) for v in colorsys.hsv_to_rgb(h, 0.85, 1.0))


# 2026-12-21 performance review: a video's key took 0.4-1.1 s (one ffmpeg probe and MOMENTS frame grabs), was
# kept only in memory, and one lock covered the whole computation. A fresh window waited about 39 s for its 57
# tiles, every zoom or move in the theme editor grabbed all frames again (0.75 s a step), and the agent's first
# switch to each look waited 0.7 s. So now: the grabbed frames are kept per file, before the crop, so a new focus
# or zoom is judged again in milliseconds; each file has its own lock, so different files work in parallel; the
# answers are kept on disk, shared by the window and the agent; and the agent works every theme's key out in the
# background (warm_up) at low priority, so nobody waits for one.
ALGORITHM = 1                # part of every key kept on disk: bump it whenever classify or shown changes its answer
FRAME_FILES = 6              # files whose grabbed frames stay in memory (about 1.5 MB each for a 1080p video)
DISK_MAX = 2000              # answers kept on disk, newest first
DISK: Path | None = None     # where they are kept; None: paths.home() / "cache" / "picture-keys.json"
_BELOW_NORMAL = 0x00004000 if os.name == "nt" else 0


def _video_frames(path: Path, ffmpeg: str, background: bool = False) -> list[Image.Image]:
    """The frames of a video at MOMENTS moments across its length, as decoded, before `shown` crops them.
    In the background (warm_up) ffmpeg runs below normal priority, two at a time, so it never competes with a
    game; when the owner is waiting it runs as before."""
    from .render import _media_seconds
    secs = _media_seconds(ffmpeg, path) or 0.0
    moments = [secs * (i + 0.5) / MOMENTS for i in range(MOMENTS)] if secs > 0.5 else [0.0]
    flags = _NO_WINDOW | (_BELOW_NORMAL if background else 0)

    def grab(t: float):
        out = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(path),
                              "-frames:v", "1", "-vf", "scale=384:-2", "-an", "-f", "image2pipe", "-vcodec", "png", "-"],
                             capture_output=True, timeout=60, stdin=subprocess.DEVNULL, creationflags=flags)
        if not out.stdout:
            return None
        with Image.open(io.BytesIO(out.stdout)) as im:
            return im.convert("RGB")     # what `shown` starts with anyway; loads it so the pipe's bytes can go

    with ThreadPoolExecutor(max_workers=min(2 if background else MOMENTS, len(moments))) as pool:
        return [f for f in pool.map(grab, moments) if f is not None]


def _frames(path: Path, file_id: tuple, ffmpeg: str | None, background: bool) -> list[Image.Image] | None:
    """The file's frames (one for a still picture), from memory when this file was read lately. None when it
    cannot be read. Called with the file's own lock held."""
    with _LOCK:
        hit = _FRAMES.get(file_id)
        if hit is not None:
            _FRAMES[file_id] = _FRAMES.pop(file_id)          # most recently used last
            return hit
    if path.suffix.lower() in PICTURES and path.suffix.lower() != ".gif":
        with Image.open(path) as im:
            frames = [im.convert("RGB")]
    else:
        if ffmpeg is None:
            from .paths import find_ffmpeg
            ffmpeg = find_ffmpeg()
        if not ffmpeg:
            return None
        frames = _video_frames(path, ffmpeg, background)
    if not frames:
        return None                                          # perhaps a passing problem: try again next time
    with _LOCK:
        _FRAMES[file_id] = frames
        while len(_FRAMES) > FRAME_FILES:
            _FRAMES.pop(next(iter(_FRAMES)))
    return frames


def _disk_file() -> Path:
    if DISK is not None:
        return DISK
    from .paths import home
    return home() / "cache" / "picture-keys.json"


def _disk_name(key: tuple) -> str:
    path, size, mtime, focus, zoom = key
    return json.dumps([ALGORITHM, path, size, mtime, focus[0], focus[1], zoom])


def _disk_read(f: Path) -> dict:
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return {str(k): v for k, v in data.items() if isinstance(v, str)} if isinstance(data, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}                                            # none yet, or broken: worked out afresh


def _disk_get(key: tuple) -> str | None:
    """The answer kept on disk, if any. The file is read again whenever it changed: the other program (the
    window or the agent) may have just written it."""
    try:
        f = _disk_file()
        st = f.stat()
        stamp = (str(f), st.st_size, st.st_mtime_ns)
    except OSError:
        return None
    with _LOCK:
        if _DISK["stamp"] != stamp:
            _DISK["stamp"], _DISK["keys"] = stamp, _disk_read(f)
        return _DISK["keys"].get(_disk_name(key))


def _disk_put(key: tuple, answer: str) -> None:
    """Add one answer to the file, merged with what is there now, written whole and swapped in at once (a
    temporary name of this process's own, so the window and the agent never write the same one)."""
    try:
        f = _disk_file()
        with _DISK_WRITE:
            keys = _disk_read(f)
            name = _disk_name(key)
            keys.pop(name, None)
            keys[name] = answer                              # newest last; the oldest go first past DISK_MAX
            keys = dict(list(keys.items())[-DISK_MAX:])
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f"{f.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(keys), encoding="utf-8")
            for _ in range(50):                              # Windows refuses the swap while the other reads it
                try:
                    os.replace(tmp, f)
                    break
                except PermissionError:
                    time.sleep(0.02)
            else:
                tmp.unlink(missing_ok=True)
                return
            st = f.stat()
            with _LOCK:
                _DISK["stamp"], _DISK["keys"] = (str(f), st.st_size, st.st_mtime_ns), keys
    except Exception:
        pass                                                 # a cache that cannot be written only costs time


def media_key(path: Path | str, ffmpeg: str | None = None, focus=(0.5, 0.5), zoom: float = 1.0,
              background: bool = False) -> str | None:
    """The colour key of a picture or video file; None when it cannot be read (no ffmpeg for a video, a broken
    file). Kept per file (path, size, change time) with the focus and zoom: in memory, and on disk for the next
    start. `background`: asked by warm_up, so ffmpeg runs at low priority."""
    path = Path(path)
    try:
        st = path.stat()
    except OSError:
        return None
    focus = (float(focus[0]), float(focus[1]))
    file_id = (str(path), st.st_size, st.st_mtime_ns)
    key = (*file_id, focus, float(zoom))
    with _LOCK:
        if key in _CACHE:
            return _CACHE[key]
        lock = _FILE_LOCKS.setdefault(file_id, threading.Lock())
    with lock:                       # one file at a time; other files go on in parallel
        with _LOCK:
            if key in _CACHE:        # the one we waited for worked it out
                return _CACHE[key]
        result = _disk_get(key)
        found = result is not None
        if not found:
            try:
                frames = _frames(path, file_id, ffmpeg, background)
                result = classify([shown(f, focus, zoom) for f in frames]) if frames else None
            except Exception:
                result = None
        with _LOCK:
            _CACHE[key] = result
        if result is not None and not found:
            _disk_put(key, result)   # None is not kept on disk: it may pass (a file still being copied)
        return result


_LOCK = threading.Lock()     # held only for a moment, to look in or change the dictionaries below
_CACHE: dict = {}
_FRAMES: dict = {}           # (path, size, mtime_ns) -> frames, least recently used first
_FILE_LOCKS: dict = {}       # (path, size, mtime_ns) -> the lock held while that file is read
_DISK: dict = {"stamp": None, "keys": {}}
_DISK_WRITE = threading.Lock()
_SEEN: dict = {}             # (theme folder, file, focus, zoom) -> (checked at, answer): one stat every few seconds
RECHECK = 2.0


def theme_key(theme, background: bool = False) -> str | None:
    """The colour key of the picture or video a theme shows; None for a generated background (or one that cannot
    be read), where the theme's lights still decide. Cheap after the first call for a file: the frame loop asks
    this for every picture it draws."""
    bg = theme.screen.get("background") or {}
    if bg.get("type") not in ("video", "image") or theme.root is None or not bg.get("file"):
        return None
    from .render import _focus, _zoom
    focus, zoom = _focus(bg), _zoom(bg)
    memo = (str(theme.root), str(bg["file"]), focus, zoom)
    now = time.monotonic()
    hit = _SEEN.get(memo)
    if hit and now - hit[0] < RECHECK:
        return hit[1]
    try:
        path = theme.asset(str(bg["file"]))
    except Exception:
        return None
    answer = media_key(path, None, focus, zoom, background)
    _SEEN[memo] = (now, answer)
    return answer


def warm_up(stopping: threading.Event, first: float = 20.0, every: float = 600.0, pause: float = 0.5) -> None:
    """Work out the key of every installed theme, one at a time and at low priority, so the owner's window finds
    every colour ready and a change of look never waits for one (2026-12-21 performance review). The agent runs
    this on its own thread: `first` seconds after it starts (once its own theme is up), then every `every`
    seconds, which costs next to nothing once the answers are on disk. Returns when `stopping` is set."""
    from .paths import themes_dir
    from .theme import list_themes
    if stopping.wait(first):
        return
    while True:
        try:
            themes = list_themes(themes_dir())
        except Exception:
            themes = []
        for theme in themes:
            if stopping.is_set():
                return
            try:
                theme_key(theme, background=True)
            except Exception:
                pass
            if stopping.wait(pause):
                return
        if stopping.wait(every):
            return

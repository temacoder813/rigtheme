"""Screen-sized copies of a theme's video, so the live picture does not decode 1080p all day.

2026-12-21 performance review: every theme plays a 1920x1080 loop, but the Trofeo Vision 360 screen is
1280x480. Scaling and cropping the full video every frame took 35% of a core on the test PC (Ryzen 5 5600X3D)
for as long as the PC was on. A copy made once at the screen's size, with the same crop, plays the same
picture for about a quarter of that.

A copy is exactly what the live pipeline shows before its frame-rate step: the scale and crop of
`render.fit_filter` at w x h, the whole video once, at the source's own frame rate, no sound, so it loops as
seamlessly as the original under `-stream_loop -1`. Copies live in home()/cache/fitted, are made in the
background by one worker thread at below-normal priority, and only the most recently used few are kept.

Nothing here raises into the caller: when a copy cannot be made, the original simply keeps playing.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

from . import paths

FORMAT = 1                          # bump when the way a copy is made changes, so old copies are not used
MAX_FILES = 12                      # copies kept, most recently used first
MAX_BYTES = 1024 * 1024 * 1024      # and never more than this on disk
VIDEO_TYPES = {".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi"}      # not GIF: it loops differently
# libx264 tuned so the copy is cheap to decode, which is the whole point; crf 18 looks the same as the source.
CODEC_ARGS = ["-c:v", "libx264", "-preset", "veryfast", "-tune", "fastdecode", "-crf", "18", "-pix_fmt", "yuv420p"]
_LOW_PRIORITY = (0x00004000 | 0x08000000) if os.name == "nt" else 0   # BELOW_NORMAL_PRIORITY_CLASS + no window
_NAME = re.compile(r"^([0-9a-f]{20})-(\d+)x(\d+)\.mp4$")

_lock = threading.Lock()
_jobs: queue.Queue = queue.Queue()
_pending: set[str] = set()          # file names queued or being made
_failed: set[str] = set()           # ffmpeg programs that could not make a copy: the original is used from then on
_worker: threading.Thread | None = None


def folder() -> Path:
    return paths.home() / "cache" / "fitted"


def _source_key(src: Path, focus: tuple[float, float], zoom: float) -> str | None:
    """Hash of the source file (path, size, time changed) and the crop. None when the source cannot be read."""
    try:
        src = Path(src).resolve()
        st = src.stat()
    except OSError:
        return None
    ident = [str(src).lower() if os.name == "nt" else str(src), st.st_size, st.st_mtime_ns,
             [round(float(focus[0]), 4), round(float(focus[1]), 4)], round(float(zoom), 4), FORMAT]
    return hashlib.sha256(json.dumps(ident).encode()).hexdigest()[:20]


def _name(key: str, w: int, h: int) -> str:
    """The screen size is in the name in plain digits, so a preview can find a larger copy of the same crop."""
    return f"{key}-{w}x{h}.mp4"


def eligible(src: Path, w: int, h: int) -> bool:
    """Only real video files, and only an even size: H.264 in yuv420p cannot be an odd number of pixels across."""
    return Path(src).suffix.lower() in VIDEO_TYPES and w > 0 and h > 0 and w % 2 == 0 and h % 2 == 0


def _touch(p: Path) -> None:
    try:
        os.utime(p)                 # the trim keeps the most recently used copies
    except OSError:
        pass


def ready(src: Path, w: int, h: int, focus=(0.5, 0.5), zoom: float = 1.0) -> Path | None:
    """The copy at exactly w x h, if it has been made."""
    key = _source_key(src, focus, zoom) if eligible(src, w, h) else None
    if not key:
        return None
    p = folder() / _name(key, w, h)
    if p.is_file():
        _touch(p)
        return p
    return None


def larger(src: Path, w: int, h: int, focus=(0.5, 0.5), zoom: float = 1.0) -> tuple[Path, int, int] | None:
    """The smallest ready copy of the same crop at least w x h whose shape is within 1% of w x h. For the
    window's preview: it scales that copy down rather than decode the full video."""
    if Path(src).suffix.lower() not in VIDEO_TYPES or w <= 0 or h <= 0:
        return None
    key = _source_key(src, focus, zoom)
    if not key:
        return None
    best = None
    try:
        files = list(folder().glob(f"{key}-*.mp4"))
    except OSError:
        return None
    for p in files:
        m = _NAME.match(p.name)
        if not m:
            continue
        cw, ch = int(m.group(2)), int(m.group(3))
        if cw >= w and ch >= h and abs((cw / ch) / (w / h) - 1) <= 0.01 and (best is None or cw * ch < best[1] * best[2]):
            best = (p, cw, ch)
    if best:
        _touch(best[0])
    return best


def request(src: Path, w: int, h: int, focus=(0.5, 0.5), zoom: float = 1.0, ffmpeg: str | None = None) -> bool:
    """Ask for the copy at w x h to be made in the background. True when it was queued (not already made,
    queued, or impossible)."""
    try:
        if not ffmpeg or ffmpeg in _failed or not eligible(src, w, h):
            return False
        key = _source_key(src, focus, zoom)
        if not key:
            return False
        name = _name(key, w, h)
        if (folder() / name).is_file():
            return False
        global _worker
        with _lock:
            if name in _pending:
                return False
            _pending.add(name)
            _jobs.put((Path(src), w, h, tuple(focus), float(zoom), ffmpeg, name))
            if _worker is None or not _worker.is_alive():
                _worker = threading.Thread(target=_work, name="rigtheme-fitted", daemon=True)
                _worker.start()
        return True
    except Exception:
        return False


def wait(timeout: float = 120.0) -> bool:
    """Wait until every queued copy is made or given up on (tests, and the bench tool). True when idle."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with _lock:
            if not _pending:
                return True
        time.sleep(0.05)
    return False


def _work() -> None:
    while True:
        job = _jobs.get()
        try:
            _make(*job)
        except Exception:
            pass
        finally:
            with _lock:
                _pending.discard(job[-1])
            _jobs.task_done()


def _make(src: Path, w: int, h: int, focus, zoom: float, ffmpeg: str, name: str) -> None:
    from .render import fit_filter
    if ffmpeg in _failed:
        return
    out = folder() / name
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f"{out.stem}.{os.getpid()}.part.mp4")
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(src), "-map", "0:v:0",
           "-vf", fit_filter(w, h, focus, zoom), "-an", "-sn", "-dn", *CODEC_ARGS, "-threads", "2",
           "-movflags", "+faststart", "-f", "mp4", str(tmp)]
    ok = False
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=_LOW_PRIORITY, timeout=1800)
        ok = r.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0
        if ok:
            os.replace(tmp, out)
    except Exception:
        ok = False
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    if not ok:
        # Most likely this ffmpeg has no libx264 (the PCs ship their own build): do not try again with it.
        _failed.add(ffmpeg)
        return
    trim()


def trim(keep: int = MAX_FILES, max_bytes: int = MAX_BYTES) -> None:
    """Keep the most recently used copies only. Leftover parts of a copy cut short are removed after an hour."""
    try:
        files = []
        for p in folder().iterdir():
            st = p.stat()
            if p.name.endswith(".part.mp4"):
                if time.time() - st.st_mtime > 3600:
                    p.unlink(missing_ok=True)
            elif _NAME.match(p.name):
                files.append((st.st_mtime, st.st_size, p))
    except OSError:
        return
    files.sort(key=lambda f: f[0], reverse=True)
    total = kept = 0
    for _, size, p in files:
        if kept < keep and (kept == 0 or total + size <= max_bytes):     # the newest copy always stays
            total, kept = total + size, kept + 1
        else:
            try:
                p.unlink()
            except OSError:
                pass                # in use by a player right now (Windows): gone at a later trim

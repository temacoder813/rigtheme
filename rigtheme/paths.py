"""Where RigTheme keeps its files on a PC.

One folder holds everything a build needs: themes, the active-theme pointer,
the build profile and settings. Set RIGTHEME_HOME to move it (tests do).
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import threading
import time
from contextlib import contextmanager
from pathlib import Path

DEFAULT_CONFIG = {
    "hub_url": "http://hub:8796",   # LAN theme library; unused on customer PCs
    "hub_token": "",
    "openrgb_host": "127.0.0.1",
    "openrgb_port": 6742,
    "lhm_url": "",                  # LibreHardwareMonitor web server, e.g. http://127.0.0.1:8086/data.json
    "ffmpeg": "",                   # empty = look next to the app, then on PATH
    "lighting_fps": 30,
    "companions": True,             # look after cooler programs RigTheme does not replace (see companions.py)
}


def home() -> Path:
    env = os.environ.get("RIGTHEME_HOME")
    if env:
        return Path(env)
    if os.name == "nt":
        return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "RigTheme"
    return Path.home() / ".rigtheme"


def themes_dir() -> Path:
    return home() / "themes"


def ensure_home() -> Path:
    h = home()
    (h / "themes").mkdir(parents=True, exist_ok=True)
    return h


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))   # -sig: a file saved by Windows PowerShell has a BOM
    except (OSError, ValueError):
        return default


def _writable(path: Path) -> None:
    """Clear the read-only mark Windows gives files copied off an ISO or DVD (the install image's settings files
    arrive that way). Windows refuses to replace a read-only file even for an administrator."""
    try:
        if os.name == "nt" and path.exists() and not os.access(path, os.W_OK):
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    except OSError:
        pass                                     # the replace below reports the real problem


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    _writable(tmp)
    _writable(path)
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    # Atomic: the agent never reads a half-written file. Windows refuses the swap for the instant another
    # program has the file open to read it (the agent does, every second), so try again for a moment.
    give_up = time.monotonic() + 3.0
    while True:
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if time.monotonic() > give_up:
                raise
            time.sleep(0.02)


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(read_json(home() / "config.json", {}))
    return cfg


def get_state() -> dict:
    return read_json(home() / "state.json", {})


_STATE_LOCK = threading.Lock()


@contextmanager
def changing_state():
    """Read state.json, let the caller change it, write it back: `with changing_state() as state: state[...] = ...`.

    One writer at a time. Every change is read-change-write of the whole file, so two at once (two quick presses
    in the app, or the app and the agent's rotation) would otherwise lose one of them. A lock in this program
    covers its own threads; a lock file covers the agent and the app between them. The lock file is never
    waited on for long and one left behind by a crash is cleared, so a press can not hang.
    """
    with _STATE_LOCK:
        lock, fd, give_up = home() / "state.lock", None, time.monotonic() + 2.0
        while fd is None:
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    if time.time() - lock.stat().st_mtime > 5:
                        lock.unlink()
                        continue
                except OSError:
                    pass
                if time.monotonic() > give_up:
                    break
                time.sleep(0.01)
            except OSError:
                break                                   # no lock file possible here: carry on without one
        try:
            state = get_state()
            yield state
            write_json(home() / "state.json", state)
        finally:
            if fd is not None:
                os.close(fd)
                try:
                    lock.unlink()
                except OSError:
                    pass


def set_active_theme(theme_id: str) -> None:
    with changing_state() as state:
        state["active_theme"] = theme_id


def find_ffmpeg(cfg: dict | None = None) -> str | None:
    cfg = cfg or load_config()
    import sys
    candidates = [cfg.get("ffmpeg") or "", str(home() / "bin" / "ffmpeg.exe"),
                  str(Path(sys.executable).resolve().parent / "bin" / "ffmpeg.exe"),
                  str(Path(__file__).resolve().parent.parent / "bin" / "ffmpeg.exe")]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return shutil.which("ffmpeg")

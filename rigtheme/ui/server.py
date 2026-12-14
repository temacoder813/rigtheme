"""The local web server behind both apps.

It listens on 127.0.0.1 only and serves one of two front ends:

  studio   the builder's tool: edit themes, set up a build, ship it
  home     the PC owner's app: pick a theme, set brightness

In home mode the editing, library and shipping routes do not exist, so the
customer app cannot reach them however it is poked. Previews are drawn by
the same renderer that drives the real LCD.

The owner can add a theme of their own in either mode: one video (or picture)
plus a light colour (`UiApp.make_theme`). It is made from a fixed recipe, so
the owner never edits a theme file, and only themes made this way (tag
"custom") can be removed from the owner's app.

An update arrives as a file the builder sent (update.py). The owner's app checks it, shows what it is, and
hands it to Windows to install; the app itself never looks anywhere for one.

The owner can also change any theme (`UiApp.save_edit`): its name, its video
or picture and how that sits on the screen, and the two readout colours. The
first change to a theme the PC came with keeps that theme's file as
theme.orig.json beside it, so the owner can always go back.

Two guards stop a web page in the owner's browser from driving this server:
every change needs a token that only our own page is given, and requests
must be addressed to 127.0.0.1 (which defeats DNS-rebinding tricks).
"""
from __future__ import annotations

import io
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image

from .. import __version__, devices, layouts, looks, paths
from .. import hardware
from .. import update as updates
from ..lighting import BOARD, board_plan, lane_colors, render_effect, with_choice, zone_spec
from ..render import Compositor, screen_colors
from ..sensors import Sensors, demo_values
from ..theme import ID_RE, Theme, ThemeError, bundle, list_themes, load_theme, sha256, validate

STATIC = Path(__file__).resolve().parent / "static"
REPO = Path(__file__).resolve().parent.parent.parent
REPO_THEMES = REPO / "themes"
MEDIA_EXT = {".mp4": "video", ".webm": "video", ".mov": "video", ".mkv": "video", ".gif": "video",
             ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image"}
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}
HOME_FILES = {"app.css", "common.js", "home.js", "icon.svg"}
MAX_STREAMS = 8
CUSTOM = "custom"                        # the tag on a theme the owner made on this PC
ORIGINAL = "theme.orig.json"             # a theme the PC came with, as it was before the owner changed it
OWN_MEDIA = re.compile(r"assets/own-[0-9a-f]{8}\.(mp4|jpg)")   # a video or picture the owner put into a theme
REMOVED = ".removed"                     # marks a removed theme's folder that could not move yet (a file was open)
MAX_UPLOAD = 2 * 1024 * 1024 * 1024      # the owner's own video: phone clips run to hundreds of MB
MAX_CLIP_SECONDS = 60                    # a longer video is cut to its first minute, then loops
MAX_CLIP_SIDE = 1920                     # the longer side of the stored video (the widest screen is 1920 across)
# A phone's HDR video (HLG or PQ) looks grey and washed out if it is only converted; this maps it to normal video first.
HDR_FILTER = "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"


def _hex(c) -> str:
    return "#%02X%02X%02X" % tuple(c)


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    return s if len(s) >= 2 else "theme"


class UiApp:
    def __init__(self, mode: str = "home"):
        assert mode in ("studio", "home")
        self.mode = mode
        self.token = secrets.token_urlsafe(18)
        self.t0 = time.monotonic()
        self.cfg = paths.load_config()
        self.ffmpeg = paths.find_ffmpeg(self.cfg)
        self.draft: Theme | None = None
        self.draft_rev = 0
        self.stills: dict = {}
        self.jobs: dict[str, dict] = {}
        self.streams = 0
        self.lock = threading.Lock()
        self.update_open = False                 # started by opening an update file: the page shows it at once
        self.update_info: dict | None = None     # the update that is checked and waiting to be installed
        self.update_error = ""
        self.update_before = None                # when the last install was tried, as of choosing the file
        try:
            self.sweep()
            for own in paths.themes_dir().glob("*/assets/own-*"):      # a video tried in the editor and never saved
                self.tidy_media(own.parent.parent)
        except OSError:
            pass
        self.closing = threading.Event()
        self.sensors = Sensors(self.cfg.get("lhm_url", ""))
        if mode == "home":
            self.sensors.start()
        paths.ensure_home()

    # ---- themes -----------------------------------------------------------
    def values(self) -> dict:
        t = time.monotonic() - self.t0
        if self.mode == "home":
            v = dict(self.sensors.values)
            if v.get("cpu_load") is not None:
                return v
        return demo_values(t)

    def find(self, theme_id: str) -> Theme:
        if theme_id == "~draft":
            if self.draft is None:
                raise ThemeError("no draft")
            return self.draft
        roots = [paths.themes_dir()] + ([REPO_THEMES] if self.mode == "studio" else [])
        for root in roots:
            if (root / theme_id / "theme.json").is_file():
                return self._as_shown(load_theme(root / theme_id))
        raise ThemeError(f"no theme {theme_id!r}")

    def _as_shown(self, theme: Theme) -> Theme:
        """The owner's app shows the screen as the owner set it up: with their choice of readouts."""
        if self.mode == "home":
            shown = layouts.chosen(paths.get_state().get("readouts"))
            if shown is not None:
                theme.data["readouts"] = shown
        return theme

    def theme_rows(self) -> list[dict]:
        rows, seen = [], set()
        sources = [("installed", paths.themes_dir())] + ([("starter", REPO_THEMES)] if self.mode == "studio" else [])
        for source, root in sources:
            for t in list_themes(root):
                if t.id in seen:
                    continue
                seen.add(t.id)
                overlay = t.screen.get("overlay") or {}
                tags = t.data.get("tags", [])
                bg = t.screen.get("background") or {}
                rows.append({"id": t.id, "name": t.name, "version": t.version, "tags": tags, "source": source,
                             "custom": CUSTOM in tags,
                             "edited": (t.root / ORIGINAL).is_file(),
                             "edit": {"text": (overlay.get("text") or "")[:7].upper(), "dials": (overlay.get("accent") or "")[:7].upper(),
                                      "match": str(overlay.get("contrast") or ("auto" if overlay.get("layout") == "gpu" else "off")) == "auto",
                                      "media": bg.get("type") in ("video", "image"),
                                      "focus": list(bg.get("focus") or [0.5, 0.5]), "zoom": bg.get("zoom") or 1},
                             "tone": "dark" if "dark" in tags else "light",
                             "accent": (overlay.get("accent") or (t.lighting.get("colors") or ["#888888"])[0])[:7],
                             "light": {"effect": t.lighting.get("effect", "static"),
                                       "speed": round(100 * float(t.lighting.get("speed", 0.3))),
                                       "color": "rainbow" if t.lighting.get("hue_cycle")
                                       else (t.lighting.get("colors") or ["#FFFFFF"])[0][:7].upper()},
                             "stamp": (t.root / "theme.json").stat().st_mtime_ns // 1_000_000, "_lighting": t.lighting})
        return sorted(rows, key=lambda r: r["name"].lower())

    def screen_size(self) -> list[int]:
        status = paths.read_json(paths.home() / "status.json", {})
        for s in status.get("screens") or []:
            if s.get("logical"):
                return [int(s["logical"][0]), int(s["logical"][1])]
        return [480, 960]

    def state(self) -> dict:
        st = paths.get_state()
        rows = self.theme_rows()
        active = st.get("active_theme", "")
        if self.mode == "home" and rows and active not in {r["id"] for r in rows}:
            active = rows[0]["id"]
        # A board that only runs its own effects (build.json lighting.board_effects): the app offers those effects,
        # and each theme's style is shown as the board effect it turns into.
        prof = paths.read_json(paths.home() / "build.json", {})
        lit = prof.get("lighting") or {}
        modes = []
        if lit.get("board_effects"):
            modes = paths.read_json(paths.home() / "status.json", {}).get("board_modes") or []
            for r in rows:
                t = r.pop("_lighting", None)
                if t is not None and not str(r["light"]["effect"]).startswith(BOARD):
                    r["light"]["effect"] = BOARD + board_plan(t, board_map=lit.get("board_map"))[0]
        for r in rows:
            r.pop("_lighting", None)
        # The readouts on the screen (time, weather, GPU, CPU): the owner's choice, or until they make one, what
        # the theme in use shows by itself. A choice changes every picture, so it is part of each theme's stamp.
        shown = layouts.chosen(st.get("readouts")) if self.mode == "home" else None
        if shown is not None:
            for r in rows:
                r["stamp"] = f"{r['stamp']}.{''.join(p[0] for p in shown)}"
        theirs = []
        if shown is None and active:
            try:
                theirs = layouts.own_parts(self.find(active).screen.get("overlay"))
            except ThemeError:
                pass
        return {"mode": self.mode, "readouts": {"shown": theirs if shown is None else shown, "own": shown is not None}, "version": __version__, "active": active, "themes": rows,
                "lights_only": hardware.lights_only(prof), "board_modes": modes,
                "screen": self.screen_size(),
                "looks": looks.looks({r["id"] for r in rows if r["source"] == "installed"}, st),
                "palette": self.palette(), "can_make": bool(self.ffmpeg), "update": self.update_state(),
                "rotate": looks.rotation(st),
                "settings": {"screen_brightness": st.get("screen_brightness", 85),
                             "light_brightness": st.get("light_brightness", 100),
                             "lights_on": st.get("lights_on", True)},
                "styles": looks.styles(st)}

    def palette(self) -> list[dict]:
        """Every light colour this PC's looks use, installed or not, for the owner's own themes: name and colour."""
        out, seen = [], set()
        for r in self.cfg.get("looks") or looks.DEFAULT_LOOKS:
            c = str(r.get("color", "")) if isinstance(r, dict) else ""
            c = "rainbow" if c.lower() == "rainbow" else c.upper()
            if (c == "rainbow" or re.fullmatch(r"#[0-9A-F]{6}", c)) and c not in seen:
                seen.add(c)
                out.append({"name": str(r.get("name") or c), "color": c})
        return out

    # ---- updates -----------------------------------------------------------
    def open_update(self, path: str) -> None:
        """The owner opened an update file (double-click): check it now, so the app starts with it ready."""
        self.update_open = True
        try:
            self.take_update(Path(path))
        except ThemeError:
            pass                                          # the page says why (update_state "error")

    def take_update(self, path: Path | None) -> dict:
        """Check an update and leave it ready to install: the file at `path`, or with no path the one the
        builder's website names. Both go through the same checks."""
        self.update_info, self.update_error = None, ""
        self.update_before = (updates.status()["last"] or {}).get("when")
        try:
            self.update_info = updates.stage(path) if path else updates.download()
        except (updates.UpdateError, OSError) as e:
            self.update_error = str(e)
            raise ThemeError(str(e)) from None
        return self.update_info

    def look_for_update(self) -> dict:
        try:
            return {"available": updates.check_online()}
        except (updates.UpdateError, OSError) as e:
            raise ThemeError(str(e)) from None

    def update_state(self) -> dict:
        st = updates.status()
        if st["last"]:                                    # told to the owner once, the first time the app is open after it
            st["last"]["new"] = st["last"].get("when") != paths.get_state().get("update_seen")
        if self.update_info and (st["last"] or {}).get("when") != self.update_before:
            # Installed, or tried: the waiting file is used up. Cleared away here, as the owner; the installing
            # task runs as Windows itself and never deletes anything in a folder the owner can write.
            self.update_info = None
            updates.pending_path().unlink(missing_ok=True)
        # "online": does this program have an address to ask ("on"), has the owner left the daily look switched
        # on ("look"), and what the last look found.
        online = {"on": bool(updates.feed_url()) and st["can"], "look": paths.get_state().get("update_check", True) is not False,
                  **updates.online()}
        return {**st, "open": self.update_open, "pending": self.update_info, "error": self.update_error, "online": online}

    # ---- the owner's own themes ------------------------------------------
    def incoming(self) -> Path:
        """An empty work folder for one upload, outside the themes folder so a half-made theme is never listed."""
        root = paths.home() / "incoming"
        root.mkdir(parents=True, exist_ok=True)
        for old in root.iterdir():                       # what a crash or a closed window left behind
            if time.time() - old.stat().st_mtime > 6 * 3600:
                shutil.rmtree(old, ignore_errors=True)
        work = root / secrets.token_hex(6)
        work.mkdir()
        return work

    @staticmethod
    def discard(folder: Path) -> None:
        """Remove an upload's work folder. A file written a moment ago can be held briefly (a virus scan), so try again."""
        for _ in range(10):
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                return
            time.sleep(0.15)

    def _run(self, args: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run(args, capture_output=True, text=True, errors="replace",
                              creationflags=0x08000000 if os.name == "nt" else 0)

    def _prepare_video(self, src: Path, dest: Path) -> float:
        """The owner's video as the screen wants it: no sound, a sane size, normal (not HDR) colour. Returns seconds."""
        from ..render import _media_seconds
        info = self._run([self.ffmpeg, "-hide_banner", "-i", str(src)]).stderr
        if "Video:" not in info:
            raise ThemeError("that file has no video in it")
        hdr = HDR_FILTER if ("arib-std-b67" in info or "smpte2084" in info) else ""
        # Fewer frames and a smaller picture first: the HDR mapping is the slow part, and it then has a quarter of the work.
        size = (f"fps=24,scale=w='if(gte(iw,ih),2*trunc(min({MAX_CLIP_SIDE},iw)/2),-2)':"
                f"h='if(gte(iw,ih),-2,2*trunc(min({MAX_CLIP_SIDE},ih)/2))':flags=lanczos,")
        for chain in ([size + hdr, size] if hdr else [size]):    # an HDR clip this ffmpeg cannot map is still converted
            chain += "format=yuv420p"
            p = self._run([self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-t", str(MAX_CLIP_SECONDS),
                           "-an", "-sn", "-vf", chain, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                           "-movflags", "+faststart", str(dest)])
            if p.returncode == 0 and dest.is_file() and dest.stat().st_size > 1000:
                return round(_media_seconds(self.ffmpeg, dest) or 20.0, 2)
        raise ThemeError("that video could not be read")

    def _media(self, filename: str, upload: Path, folder: Path, video: str, picture: str) -> dict:
        """The owner's video or picture made ready in `folder`/assets; returns the theme's background entry for it."""
        kind = MEDIA_EXT.get(Path(filename).suffix.lower())
        if not kind:
            raise ThemeError(f"{Path(filename).suffix.lower() or 'this file type'} is not a video or picture this app can use")
        if kind == "video" and not self.ffmpeg:
            raise ThemeError("this PC's RigTheme has no video tool, so it cannot take a video")
        (folder / "assets").mkdir(exist_ok=True)
        if kind == "video":
            file = f"assets/{video}.mp4"
            seconds = self._prepare_video(upload, folder / file)
            background = {"type": "video", "file": file, "params": {"loop_seconds": seconds}}
        else:
            file = f"assets/{picture}.jpg"
            try:
                with Image.open(upload) as im:
                    im = im.convert("RGB")
                    im.thumbnail((2 * MAX_CLIP_SIDE, 2 * MAX_CLIP_SIDE))
                    im.save(folder / file, "JPEG", quality=92)
            except Exception:
                raise ThemeError("that picture could not be read") from None
            background = {"type": "image", "file": file}
        upload.unlink(missing_ok=True)
        return background

    def make_theme(self, name: str, filename: str, upload: Path, color: str) -> dict:
        """A new theme from the owner's own video or picture and one light colour. Runs as a job: returns {"id"}.

        The recipe is fixed: the video fills the screen and loops, the readouts are the ones this PC's themes use,
        and the lights hold the chosen colour (the owner can still change effect and speed from the app's bar).
        """
        ext = Path(filename).suffix.lower()
        kind = MEDIA_EXT.get(ext)
        if not kind:
            raise ThemeError(f"{ext or 'this file type'} is not a video or picture this app can use")
        if kind == "video" and not self.ffmpeg:
            raise ThemeError("this PC's RigTheme has no video tool, so it cannot take a video")
        color = str(color or "").strip()
        color = "rainbow" if color.lower() == "rainbow" else color.upper()
        if color != "rainbow" and not re.fullmatch(r"#[0-9A-F]{6}", color):
            raise ThemeError("choose a light colour")
        name = re.sub(r"\s+", " ", str(name or "")).strip()[:40] or Path(filename).stem[:40] or "My theme"
        work = upload.parent
        background = self._media(filename, upload, work, "video", "picture")
        # Readouts as this PC's own themes draw them (the layout suits its screen); white with a dark edge reads on any video.
        like = {}
        try:
            like = self.find(paths.get_state().get("active_theme", "")).screen.get("overlay") or {}
        except ThemeError:
            pass
        accent = "#FFFFFF" if color == "rainbow" else color
        overlay = {"layout": like.get("layout", "gpu"), "text": "#FFFFFF", "label": "#FFFFFFEB", "accent": accent,
                   "track": accent + "66", "font": like.get("font", "sans"), "warn": "#FF5A5A",
                   "clock": like.get("clock", "12h"), "outline": "#000000D0"}
        lighting = {"effect": "static", "colors": ["#FFFFFF" if color == "rainbow" else color], "speed": 0.4}
        if color == "rainbow":
            lighting["hue_cycle"] = 12
        with self.lock:                                   # two windows making "My theme" at once get two names
            taken = {r["id"] for r in self.theme_rows()} | {d.name for d in REPO_THEMES.glob("*") if d.is_dir()}
            base = new_id = slug(name)
            n = 2
            while new_id in taken or (paths.themes_dir() / new_id).exists():
                new_id, n = f"{base[:36]}-{n}", n + 1
            data = {"schema": 1, "id": new_id, "name": name, "version": 1, "author": "", "license": "",
                    "tags": [CUSTOM], "screen": {"fps": 24, "brightness": 100, "background": background, "overlay": overlay},
                    "lighting": lighting}
            errs = validate(data)
            if errs:
                raise ThemeError("; ".join(errs))
            paths.write_json(work / "theme.json", data)
            shutil.move(str(work), str(paths.themes_dir() / new_id))
        return {"id": new_id}

    def remove_custom(self, theme_id: str) -> dict:
        """The owner's app removes only what the owner made; the themes the PC came with stay."""
        folder = paths.themes_dir() / theme_id
        if not (folder / "theme.json").is_file() or CUSTOM not in (load_theme(folder).data.get("tags") or []):
            return {"ok": False, "errors": ["only a theme you made here can be removed"]}
        return self.delete(theme_id)

    # ---- the owner changes a theme ----------------------------------------
    def _installed(self, theme_id: str) -> Path:
        folder = paths.themes_dir() / str(theme_id)
        if not ID_RE.match(str(theme_id)) or not (folder / "theme.json").is_file():
            raise ThemeError("that theme is not on this PC")
        return folder

    def edit_media(self, theme_id: str, filename: str, upload: Path) -> dict:
        """A new video or picture for a theme, made ready inside the theme's folder. Runs as a job: returns the
        background entry to send back with the change. Nothing shows it until the change is saved."""
        folder = self._installed(theme_id)
        own = "own-" + secrets.token_hex(4)
        made = self._media(filename, upload, upload.parent, own, own)       # in the work folder first: a failure leaves nothing
        (folder / "assets").mkdir(exist_ok=True)
        shutil.move(str(upload.parent / made["file"]), str(folder / made["file"]))
        return {"background": made}

    def edited(self, theme_id: str, change: dict) -> tuple[Path, dict]:
        """A theme's data with the owner's change applied: name, video or picture, where it sits, readout colours."""
        folder = self._installed(theme_id)
        data = json.loads((folder / "theme.json").read_text(encoding="utf-8"))
        if not isinstance(change, dict):
            raise ThemeError("nothing to change")
        if "name" in change:
            name = re.sub(r"\s+", " ", str(change["name"] or "")).strip()[:40]
            if not name:
                raise ThemeError("give the theme a name")
            data["name"] = name
        screen = data.setdefault("screen", {})
        if change.get("background") is not None:           # a video or picture `edit_media` put in this theme's folder
            new = change["background"] if isinstance(change["background"], dict) else {}
            file, kind = str(new.get("file", "")), new.get("type")
            if not OWN_MEDIA.fullmatch(file) or kind not in ("video", "image") or not (folder / file).is_file():
                raise ThemeError("that video or picture is not in this theme")
            screen["background"] = {"type": kind, "file": file}
            if kind == "video":
                seconds = float((new.get("params") or {}).get("loop_seconds") or 20)
                screen["background"]["params"] = {"loop_seconds": round(max(0.5, min(MAX_CLIP_SECONDS + 1, seconds)), 2)}
        bg = screen.get("background") or {}
        if bg.get("type") in ("video", "image"):
            if "focus" in change:
                x, y = (max(0.0, min(1.0, float(v))) for v in change["focus"])
                bg["focus"] = [round(x, 3), round(y, 3)]
            if "zoom" in change:
                bg["zoom"] = round(max(1.0, min(4.0, float(change["zoom"]))), 2)
        overlay = screen.get("overlay")
        if "match" in change and isinstance(overlay, dict):
            # The clock and the dials either take their tones from the light colour (layouts.tones, the rule the
            # themes ship with) or wear the two colours the owner picks here.
            overlay["contrast"] = "auto" if change["match"] else "off"
        for key, also, alpha in (("text", "label", "EB"), ("dials", "track", "66")):
            if key not in change:
                continue
            c = str(change[key]).upper()
            if not re.fullmatch(r"#[0-9A-F]{6}", c):
                raise ThemeError("choose a colour")
            if not isinstance(overlay, dict):
                raise ThemeError("this theme's readouts were placed by hand, so their colours cannot be changed here")
            overlay["text" if key == "text" else "accent"] = c
            overlay[also] = c + (str(overlay.get(also) or "")[7:9] or alpha)      # the faint partner keeps its own see-through
        errs = validate(data)
        if errs:
            raise ThemeError("; ".join(errs))
        return folder, data

    def preview_edit(self, theme_id: str, change: dict) -> dict:
        """Show a change before it is saved: the picture comes back as theme "~draft"."""
        folder, data = self.edited(theme_id, change)
        self.draft = self._as_shown(Theme(data, folder))
        self.draft_rev += 1
        return {"ok": True, "rev": self.draft_rev}

    def save_edit(self, theme_id: str, change: dict) -> dict:
        with self.lock:
            folder, data = self.edited(theme_id, change)
            current = json.loads((folder / "theme.json").read_text(encoding="utf-8"))
            if data != current:
                if CUSTOM not in (current.get("tags") or []) and not (folder / ORIGINAL).exists():
                    shutil.copyfile(folder / "theme.json", folder / ORIGINAL)       # as the PC came, to go back to
                data["version"] = int(current.get("version", 1)) + 1
                paths.write_json(folder / "theme.json", data)
            self.tidy_media(folder)
        return {"ok": True, "changed": data != current}

    def restore(self, theme_id: str) -> dict:
        """Back to the theme as the PC came with it."""
        with self.lock:
            folder = self._installed(theme_id)
            if not (folder / ORIGINAL).is_file():
                return {"ok": False, "errors": ["this theme is as it came"]}
            data = json.loads((folder / ORIGINAL).read_text(encoding="utf-8"))
            errs = validate(data)
            if errs or data.get("id") != theme_id:
                return {"ok": False, "errors": ["the first version of this theme can no longer be read"]}
            paths.write_json(folder / "theme.json", data)      # written afresh, so the screen and every picture notice
            (folder / ORIGINAL).unlink()
            self.tidy_media(folder)
        return {"ok": True}

    @staticmethod
    def tidy_media(folder: Path) -> None:
        """Remove the owner's videos and pictures a theme no longer uses (replaced, or tried and not saved)."""
        used = set()
        for name in ("theme.json", ORIGINAL):
            data = paths.read_json(folder / name, {})
            used.add(str(((data.get("screen") or {}).get("background") or {}).get("file", "")))
        all_own = CUSTOM in (paths.read_json(folder / "theme.json", {}).get("tags") or [])
        for f in (folder / "assets").glob("*"):
            rel = f"assets/{f.name}"
            if f.is_file() and rel not in used and (all_own or OWN_MEDIA.fullmatch(rel)):
                try:
                    f.unlink()
                except OSError:
                    pass                                  # the preview still has it open: next time

    # ---- pictures ---------------------------------------------------------
    @staticmethod
    def clamp(w: int, h: int) -> tuple[int, int]:
        w, h = max(16, min(2400, w)), max(16, min(2400, h))
        while w * h > 2_400_000:
            w, h = w * 9 // 10, h * 9 // 10
        return w, h

    def still(self, theme: Theme, w: int, h: int, t: float) -> bytes:
        stamp = (theme.root / "theme.json").stat().st_mtime_ns if theme.root and theme is not self.draft else self.draft_rev
        key = (theme.id, stamp, w, h, round(t, 1), theme is self.draft, str(theme.data.get("readouts")))
        if key in self.stills:
            return self.stills[key]
        comp = Compositor(theme, w, h, self.ffmpeg)
        try:
            img = comp.frame(t, demo_values(t) if self.mode == "studio" else self.values())
        finally:
            comp.close()
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=92, subsampling=0)
        with self.lock:
            if len(self.stills) > 300:
                self.stills.clear()
            self.stills[key] = buf.getvalue()
        return buf.getvalue()

    # ---- studio: editing --------------------------------------------------
    def set_draft(self, data: dict) -> dict:
        errs = validate(data)
        if errs:
            return {"ok": False, "errors": errs}
        root = None
        for base in (paths.themes_dir(), REPO_THEMES):
            if (base / data["id"] / "theme.json").is_file():
                root = base / data["id"]
                break
        self.draft = Theme(data, root)
        self.draft_rev += 1
        return {"ok": True, "rev": self.draft_rev}

    def ensure_installed(self, theme_id: str) -> Path:
        dest = paths.themes_dir() / theme_id
        if not (dest / "theme.json").is_file():
            src = REPO_THEMES / theme_id
            if not (src / "theme.json").is_file():
                raise ThemeError(f"no theme {theme_id!r}")
            shutil.copytree(src, dest, dirs_exist_ok=True)
        return dest

    def save_theme(self, data: dict) -> dict:
        errs = validate(data)
        if errs:
            return {"ok": False, "errors": errs}
        dest = paths.themes_dir() / data["id"]
        if (dest / "theme.json").is_file() or (REPO_THEMES / data["id"] / "theme.json").is_file():
            current = load_theme(self.ensure_installed(data["id"]))
            same = {**current.data, "version": 0} == {**data, "version": 0}
            data = {**data, "version": current.version if same else current.version + 1}
        else:
            dest.mkdir(parents=True)
        paths.write_json(dest / "theme.json", data)
        return {"ok": True, "version": data["version"]}

    def duplicate(self, theme_id: str, name: str) -> dict:
        src = self.find(theme_id)
        base, new_id, n = slug(name), slug(name), 2
        taken = {r["id"] for r in self.theme_rows()}
        while new_id in taken:
            new_id, n = f"{base}-{n}", n + 1
        dest = paths.themes_dir() / new_id
        shutil.copytree(src.root, dest)
        data = {**src.data, "id": new_id, "name": name.strip() or new_id, "version": 1, "author": "", "license": ""}
        paths.write_json(dest / "theme.json", data)
        return {"ok": True, "id": new_id}

    def delete(self, theme_id: str) -> dict:
        folder = paths.themes_dir() / theme_id
        if not (folder / "theme.json").is_file():
            return {"ok": False, "errors": ["only themes installed on this PC can be removed"]}
        if paths.get_state().get("active_theme") == theme_id:
            return {"ok": False, "errors": ["this theme is in use on this PC"]}
        trash = paths.home() / "trash"
        trash.mkdir(exist_ok=True)
        self.sweep()
        dest = trash / f"{theme_id}-{int(time.time())}"                           # recoverable, not erased
        # Windows will not move a folder while a file in it is open, and the preview or the screen itself may
        # still be playing this theme's video for a moment after another theme was chosen. Wait for that.
        for _ in range(20):
            try:
                os.rename(folder, dest)
                return {"ok": True}
            except PermissionError:
                time.sleep(0.2)
            except OSError:                               # the trash is on another drive: copy, then remove
                shutil.move(str(folder), str(dest))
                return {"ok": True}
        # Still open somewhere. Its theme file can move on its own, and without it this is no longer a theme:
        # it leaves every list now, and the rest of the folder follows once it is free (`sweep`).
        dest.mkdir()
        os.replace(folder / "theme.json", dest / "theme.json")
        (folder / REMOVED).write_text(dest.name, encoding="utf-8")
        return {"ok": True}

    def sweep(self) -> None:
        """Finish removing themes whose video was still open when they were removed."""
        for mark in paths.themes_dir().glob(f"*/{REMOVED}"):
            folder, trash = mark.parent, paths.home() / "trash"
            if (folder / "theme.json").exists():          # a theme again (reinstalled): not ours to take
                mark.unlink(missing_ok=True)
                continue
            dest = trash / mark.read_text(encoding="utf-8").strip() / "rest"
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.rename(folder, dest if not dest.exists() else trash / f"{folder.name}-rest-{int(time.time())}")
            except OSError:
                pass                                      # still open: next time

    def add_asset(self, theme_id: str, name: str, blob: bytes) -> dict:
        ext = Path(name).suffix.lower()
        if ext not in MEDIA_EXT:
            return {"ok": False, "errors": [f"{ext or 'this file type'} is not a supported video or image"]}
        folder = self.ensure_installed(theme_id) / "assets"
        folder.mkdir(exist_ok=True)
        safe = slug(Path(name).stem) + ext
        (folder / safe).write_bytes(blob)
        return {"ok": True, "file": f"assets/{safe}", "type": MEDIA_EXT[ext]}

    # ---- studio: this build ----------------------------------------------
    def build_info(self) -> dict:
        status = paths.read_json(paths.home() / "status.json", {})
        opened = {s.get("address"): s for s in status.get("screens") or []}
        screens = []
        for c in devices.detect():
            addr = c["address"].decode("ascii", "replace") if isinstance(c["address"], bytes) else str(c["address"])
            live = opened.get(addr) or {}
            screens.append({"name": c["name"], "usb": f"{c['vid']:04X}:{c['pid']:04X}", "address": addr,
                            "driver": c["driver"], "quirks": c.get("quirks") or {},
                            "key": live.get("serial") or c["driver"],      # what build.json files this screen under
                            "width": live.get("width"), "height": live.get("height"), "running": bool(live)})
        lighting = {"reachable": False, "zones": []}
        result: dict = {}

        def probe_lights():
            from ..lighting import OpenRGBLighting
            b = OpenRGBLighting(self.cfg["openrgb_host"], int(self.cfg["openrgb_port"]))
            try:
                b.connect()
                result["zones"] = b.zones()
            except Exception:
                pass
            finally:
                b.close()
        th = threading.Thread(target=probe_lights, daemon=True)
        th.start()
        th.join(3.0)
        if "zones" in result:
            lighting = {"reachable": True, "zones": result["zones"]}
        return {"screens": screens, "lighting": lighting, "agent": bool(status),
                "profile": paths.read_json(paths.home() / "build.json", {})}

    def test_card(self, address: str, quirks: dict, seconds: float = 4.0) -> dict:
        from ..cli import _test_card
        for c in devices.detect():
            addr = c["address"].decode("ascii", "replace") if isinstance(c["address"], bytes) else str(c["address"])
            if addr != address:
                continue
            try:
                dev = devices.open_device({**c, "quirks": {**(c.get("quirks") or {}), **quirks}})
            except Exception as e:
                return {"ok": False, "errors": [str(e)]}
            try:
                info = dev.info
                card = _test_card(info.width, info.height, "TEST")
                if dev.mode == "stream":
                    end = time.monotonic() + seconds
                    while time.monotonic() < end:
                        dev.send_frame(card)
                        time.sleep(0.1)
                else:
                    tmp = paths.home() / "probe.png"
                    card.save(tmp)
                    dev.set_background(tmp, "image")
                    time.sleep(seconds)
                return {"ok": True, "info": info.as_dict()}
            except Exception as e:
                return {"ok": False, "errors": [str(e)]}
            finally:
                dev.close()
        return {"ok": False, "errors": ["that screen is no longer plugged in"]}

    def save_quirks(self, usb: str, driver: str, name: str, quirks: dict) -> dict:
        vid, pid = usb.split(":")
        path = paths.home() / "devices.json"
        rows = [r for r in paths.read_json(path, []) if (str(r.get("vid")).upper(), str(r.get("pid")).upper()) != (vid, pid)]
        rows.append({"vid": vid, "pid": pid, "driver": driver, "name": name, "quirks": quirks})
        paths.write_json(path, rows)
        return {"ok": True}

    # ---- studio: library and shipping ------------------------------------
    def library(self) -> dict:
        from ..hubclient import Hub, HubError
        self.cfg = paths.load_config()
        out = {"url": self.cfg.get("hub_url", ""), "has_token": bool(self.cfg.get("hub_token")), "reachable": False,
               "themes": {}}
        try:
            remote = {t["id"]: t for t in Hub().themes(timeout=2.5)}
        except HubError:
            return out
        out["reachable"] = True
        local = {r["id"]: r for r in self.theme_rows()}
        for tid in set(remote) | set(local):
            r, l = remote.get(tid), local.get(tid)
            if r and not l:
                sync = "library-only"
            elif l and not r:
                sync = "local-only"
            elif l["version"] > r["version"]:
                sync = "ahead"
            elif l["version"] < r["version"]:
                sync = "behind"
            else:
                sync = "same"
            out["themes"][tid] = {"sync": sync, "name": (r or l)["name"], "version": (r or l)["version"]}
        return out

    def start_job(self, kind: str, fn) -> dict:
        job_id = secrets.token_hex(6)
        job = {"id": job_id, "kind": kind, "state": "running", "log": "", "result": None}
        self.jobs[job_id] = job

        def run():
            try:
                job["result"] = fn(job)
                job["state"] = "done"
            except Exception as e:
                job["state"], job["log"] = "error", (job["log"] + f"\n{e}").strip()
        threading.Thread(target=run, daemon=True).start()
        return {"ok": True, "job": job_id}

    def make_payload(self, theme_id: str, extras: list[str], all_themes: bool) -> dict:
        script = REPO / "phase2" / "build_payload.ps1"
        if not script.is_file():
            return {"ok": False, "errors": ["the installer builder is only available from the project folder"]}
        self.ensure_installed(theme_id)
        args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Theme", theme_id]
        if all_themes:
            args.append("-AllThemes")
        elif extras:
            args += ["-ExtraThemes", ",".join(extras)]
        if (paths.home() / "build.json").is_file():
            args += ["-BuildProfile", str(paths.home() / "build.json")]
        if (REPO / "dist" / "RigThemeApp" / "rigthemew.exe").is_file():
            args.append("-SkipCompile")

        def run(job):
            p = subprocess.run(args, capture_output=True, text=True, cwd=REPO,
                               creationflags=0x08000000 if os.name == "nt" else 0)
            job["log"] = (p.stdout + p.stderr).strip()[-1500:]
            if p.returncode != 0:
                raise RuntimeError(f"builder exited with code {p.returncode}")
            return {"path": str(REPO / "dist" / "payload")}
        return self.start_job("payload", run)


def make_handler(app: UiApp):
    studio = app.mode == "studio"

    class Handler(BaseHTTPRequestHandler):
        server_version = f"RigThemeUI/{__version__}"

        def log_message(self, fmt, *args):
            pass

        # -- plumbing --
        def _send(self, code: int, body, ctype: str = "application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _local(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in ("127.0.0.1", "localhost"):
                self._send(403, {"errors": ["this app answers on this PC only"]})
                return False
            return True

        def _q(self) -> dict:
            return {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}

        def _size(self, q: dict) -> tuple[int, int]:
            return app.clamp(int(q.get("w", 240)), int(q.get("h", 480)))

        # -- reads --
        def do_GET(self):
            if not self._local():
                return
            parts = [p for p in urlparse(self.path).path.split("/") if p]
            try:
                if not parts:
                    page = (STATIC / f"{app.mode}.html").read_text(encoding="utf-8").replace("__TOKEN__", app.token)
                    return self._send(200, page.encode(), TYPES[".html"])
                if parts[0] == "static" and len(parts) == 2:
                    f = STATIC / parts[1]
                    allowed = studio or parts[1] in HOME_FILES      # the owner's app never serves Studio's files
                    if allowed and f.is_file() and f.suffix in TYPES and f.parent == STATIC:
                        return self._send(200, f.read_bytes(), TYPES[f.suffix])
                    return self._send(404, {"errors": ["not found"]})
                if parts[0] != "api":
                    return self._send(404, {"errors": ["not found"]})
                q = self._q()
                if parts[1:] == ["state"]:
                    return self._send(200, app.state())
                if len(parts) == 3 and parts[1] == "frame":
                    theme = app.find(parts[2])
                    w, h = self._size(q)
                    return self._send(200, app.still(theme, w, h, float(q.get("t", 2.0))), "image/jpeg")
                if len(parts) == 3 and parts[1] == "stream":
                    return self._stream(app.find(parts[2]), *self._size(q), min(30.0, float(q.get("fps", 15))))
                if len(parts) == 3 and parts[1] == "lights":
                    return self._lights(app.find(parts[2]), q)
                if len(parts) == 3 and parts[1] == "job":
                    job = app.jobs.get(parts[2])
                    return self._send(200 if job else 404, job or {"errors": ["no such job"]})
                if studio:
                    if len(parts) == 3 and parts[1] == "theme":
                        t = app.find(parts[2])
                        return self._send(200, {"theme": t.data, "installed": (paths.themes_dir() / t.id).is_dir()})
                    if parts[1:] == ["build"]:
                        return self._send(200, app.build_info())
                    if parts[1:] == ["library"]:
                        return self._send(200, app.library())
                self._send(404, {"errors": ["not found"]})
            except ThemeError as e:
                self._send(404, {"errors": [str(e)]})
            except (BrokenPipeError, ConnectionError):
                pass

        def _stream(self, theme: Theme, w: int, h: int, fps: float):
            if app.streams >= MAX_STREAMS:
                return self._send(503, {"errors": ["too many live previews"]})
            app.streams += 1
            comp = None
            try:
                comp = Compositor(theme, w, h, app.ffmpeg)
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                nxt = time.monotonic()
                while not app.closing.is_set():
                    img = comp.frame(time.monotonic() - app.t0, app.values())
                    buf = io.BytesIO()
                    img.save(buf, "JPEG", quality=88, subsampling=0)
                    data = buf.getvalue()
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(data)
                                     + data + b"\r\n")
                    nxt += 1.0 / fps
                    delay = nxt - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
                    else:
                        nxt = time.monotonic()
            except (BrokenPipeError, ConnectionError, OSError, RuntimeError):
                pass                                   # the page moved on; that is how a stream ends
            finally:
                app.streams -= 1
                if comp:
                    comp.close()

        def _lights(self, theme: Theme, q: dict):
            """Server-sent events: the colours the fans and strip would show right now."""
            fans, strip = min(120, int(q.get("fans", 24))), min(240, int(q.get("strip", 40)))
            loop = float(((theme.screen.get("background") or {}).get("params") or {}).get("loop_seconds", 20))
            lighting = {"loop_seconds": loop, **theme.lighting}      # a copy: the lights loop with the video
            if "e" in q or "s" in q or "c" in q:                     # the owner's own effect, speed and colour on top
                lighting = with_choice(lighting, q.get("e") or None, float(q["s"]) / 100 if q.get("s") else None,
                                       q.get("c") or None)
            comp = None
            try:
                if "screen" in json.dumps(lighting):
                    w, h = app.screen_size()
                    scale = 96 / max(w, h)
                    comp = Compositor(theme, max(16, int(w * scale)), max(16, int(h * scale)), app.ffmpeg)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                while not app.closing.is_set():
                    t = time.monotonic() - app.t0
                    screen = screen_colors(comp.frame(t, app.values()), 24) if comp else None
                    msg = {"fans": [_hex(c) for c in lane_colors(zone_spec(lighting, "fans"), fans, 3, t, screen, False)],
                           "strip": [_hex(c) for c in render_effect(zone_spec(lighting, "strip"), strip, t, screen)]}
                    self.wfile.write(b"data: " + json.dumps(msg).encode() + b"\n\n")
                    self.wfile.flush()
                    time.sleep(0.06)
            except (BrokenPipeError, ConnectionError, OSError, RuntimeError):
                pass
            finally:
                if comp:
                    comp.close()

        # -- changes --
        def do_POST(self):
            if not self._local():
                return
            if not secrets.compare_digest(self.headers.get("X-RigTheme-UI", ""), app.token):
                return self._send(401, {"errors": ["this request did not come from the RigTheme window"]})
            parts = [p for p in urlparse(self.path).path.split("/") if p]
            length = int(self.headers.get("Content-Length") or 0)
            is_asset = studio and parts == ["api", "theme", "asset"]
            if parts == ["api", "theme", "make"]:
                return self._make(length)
            if parts == ["api", "theme", "media"]:
                return self._edit_media(length)
            if parts == ["api", "update", "file"]:
                return self._update_file(length)
            if length > (400 * 1024 * 1024 if is_asset else 2 * 1024 * 1024):
                return self._send(413, {"errors": ["that file is too large"]})
            raw = self.rfile.read(length) if length else b""
            try:
                if is_asset:
                    q = self._q()
                    return self._send(200, app.add_asset(q.get("id", ""), q.get("name", ""), raw))
                body = json.loads(raw or b"{}")
                route = "/".join(parts[1:]) if parts and parts[0] == "api" else ""
                if route == "active":
                    theme = app.find(str(body.get("id", "")))
                    if studio:
                        app.ensure_installed(theme.id)
                    paths.set_active_theme(theme.id)
                    return self._send(200, {"ok": True})
                if route == "rotate":
                    return self._send(200, {"ok": True, "rotate": looks.set_rotation(
                        body.get("on"), body.get("seconds") if "seconds" in body else None)})
                if route == "rotating":                       # one screen into or out of the rotation
                    theme = app.find(str(body.get("theme", "")))
                    return self._send(200, {"ok": True, "skip": looks.set_in_rotation(theme.id, bool(body.get("on")))})
                if route == "style":                          # the owner's light style for one theme
                    theme = app.find(str(body.get("theme", "")))
                    return self._send(200, {"ok": True, "style": looks.set_style(
                        theme.id, body.get("effect"), body.get("speed"), body.get("color"))})
                if route == "readouts":                       # what the screen shows: time, weather, GPU, CPU
                    shown = layouts.chosen(body.get("shown"))
                    with paths.changing_state() as st:
                        if shown is None:                     # back to what each theme shows by itself
                            st.pop("readouts", None)
                        else:
                            st["readouts"] = shown
                    return self._send(200, {"ok": True, "shown": shown})
                if route == "settings":
                    with paths.changing_state() as st:
                        for key in ("screen_brightness", "light_brightness"):
                            if key in body:
                                st[key] = max(0, min(100, int(body[key])))
                        if "lights_on" in body:
                            st["lights_on"] = bool(body["lights_on"])
                    return self._send(200, {"ok": True})
                if route == "theme/remove":                   # the owner's own theme, to the recoverable trash
                    return self._send(200, app.remove_custom(str(body.get("id", ""))))
                if route == "theme/edit":                     # the owner changes a theme: try it first, then save it
                    change = body.get("change") or {}
                    edit = app.preview_edit if body.get("preview") else app.save_edit
                    return self._send(200, edit(str(body.get("id", "")), change))
                if route == "theme/restore":
                    return self._send(200, app.restore(str(body.get("id", ""))))
                if route == "update/install":                 # Windows installs the update that was checked
                    if not app.update_info:
                        return self._send(200, {"ok": False, "errors": ["choose the update file first"]})
                    return self._send(200, {"ok": True, "how": updates.start()})
                if route == "update/look":                    # ask the builder's website now
                    return self._send(200, app.start_job("update", lambda job: app.look_for_update()))
                if route == "update/fetch":                   # fetch what it names; checked like a chosen file
                    return self._send(200, app.start_job("update", lambda job: app.take_update(None)))
                if route == "update/online":                  # the owner's switch for the daily look
                    with paths.changing_state() as st:
                        st["update_check"] = bool(body.get("on"))
                    return self._send(200, {"ok": True})
                if route == "update/seen":
                    if body.get("opened"):                    # the page has shown the file the app was opened with
                        app.update_open = False
                    else:                                     # the owner has been told how the last update went
                        with paths.changing_state() as st:
                            st["update_seen"] = (updates.status()["last"] or {}).get("when")
                    return self._send(200, {"ok": True})
                if studio:
                    out = self._studio_post(route, body)
                    if out is not None:
                        return self._send(200, out)
                self._send(404, {"errors": ["not found"]})
            except ThemeError as e:
                self._send(200, {"ok": False, "errors": [str(e)]})
            except (ValueError, KeyError, TypeError) as e:
                self._send(400, {"ok": False, "errors": [f"bad request: {e}"]})
            except Exception as e:               # hub errors and the like: show them, do not crash the window
                self._send(200, {"ok": False, "errors": [str(e)]})

        def _receive(self, length: int, filename: str) -> Path | None:
            """A file sent as the request body, saved in pieces (it can be large) in a work folder of its own.
            Returns where it is, or None when it did not arrive (the answer is then already sent)."""
            if length <= 0 or length > MAX_UPLOAD:
                self._send(413, {"ok": False, "errors": ["that file is too large" if length else "no file was sent"]})
                return None
            work = app.incoming()
            upload = work / ("upload" + (Path(filename).suffix.lower() if Path(filename).suffix.lower() in MEDIA_EXT else ".bin"))
            try:
                left = length
                with open(upload, "wb") as f:
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 20, left))
                        if not chunk:
                            raise ConnectionError("the upload stopped early")
                        f.write(chunk)
                        left -= len(chunk)
            except (OSError, ConnectionError) as e:
                app.discard(work)
                self._send(200, {"ok": False, "errors": [f"the file did not arrive: {e}"]})
                return None
            return upload

        def _make(self, length: int):
            """The owner's video arrives as the request body and is made into a theme."""
            q = self._q()
            name, filename, color = q.get("name", ""), q.get("file", ""), q.get("color", "")
            upload = self._receive(length, filename)
            if upload is None:
                return

            def run(job):
                try:
                    return app.make_theme(name, filename, upload, color)
                finally:
                    app.discard(upload.parent)                   # gone already when the theme was made
            self._send(200, app.start_job("make", run))

        def _update_file(self, length: int):
            """An update file the owner chose: checked in full, then left where Windows' installing task looks."""
            upload = self._receive(length, "update.bin")
            if upload is None:
                return

            def run(job):
                try:
                    return app.take_update(upload)
                finally:
                    app.discard(upload.parent)
            self._send(200, app.start_job("update", run))

        def _edit_media(self, length: int):
            """A new video or picture for a theme the owner is changing."""
            q = self._q()
            theme_id, filename = q.get("id", ""), q.get("file", "")
            upload = self._receive(length, filename)
            if upload is None:
                return

            def run(job):
                try:
                    return app.edit_media(theme_id, filename, upload)
                finally:
                    app.discard(upload.parent)
            self._send(200, app.start_job("media", run))

        def _studio_post(self, route: str, body: dict):
            from ..hubclient import Hub
            if route == "draft":
                return app.set_draft(body["theme"])
            if route == "theme/save":
                return app.save_theme(body["theme"])
            if route == "theme/duplicate":
                return app.duplicate(body["id"], body.get("name", ""))
            if route == "theme/delete":
                return app.delete(body["id"])
            if route == "build/profile":
                prof = paths.read_json(paths.home() / "build.json", {})
                prof.update({k: body[k] for k in ("lighting", "screens") if k in body})
                paths.write_json(paths.home() / "build.json", prof)
                return {"ok": True}
            if route == "build/test":
                return app.test_card(body["address"], body.get("quirks") or {})
            if route == "build/quirks":
                return app.save_quirks(body["usb"], body["driver"], body.get("name", "LCD"), body.get("quirks") or {})
            if route == "config":
                cfg = paths.read_json(paths.home() / "config.json", {})
                cfg["hub_url"] = str(body.get("hub_url", "")).strip().rstrip("/")
                if body.get("hub_token") is not None:
                    cfg["hub_token"] = str(body["hub_token"]).strip()
                paths.write_json(paths.home() / "config.json", cfg)
                return {"ok": True}
            if route == "library/push":
                got = Hub().push(app.ensure_installed(body["id"]))
                return {"ok": True, "version": got["version"]}
            if route == "library/pull":
                Hub().pull(body["id"])
                return {"ok": True}
            if route == "library/record":
                serial = str(body.get("serial", "")).strip()
                if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", serial):
                    return {"ok": False, "errors": ["use letters, digits, dot, dash or underscore"]}
                rec = {"theme": body.get("theme") or paths.get_state().get("active_theme", ""),
                       "extras": body.get("extras") or [],
                       "profile": paths.read_json(paths.home() / "build.json", {}),
                       "screens": [{k: v for k, v in s.items() if k != "address"} for s in app.build_info()["screens"]]}
                Hub().record_build(serial, rec)
                return {"ok": True}
            if route == "payload":
                return app.make_payload(body["theme"], body.get("extras") or [], bool(body.get("all")))
            if route == "open":
                target = {"payload": REPO / "dist" / "payload", "themes": paths.themes_dir()}.get(body.get("what"))
                if target and target.is_dir() and os.name == "nt":
                    os.startfile(target)     # noqa: S606 - fixed, whitelisted folders only
                    return {"ok": True}
                return {"ok": False, "errors": ["that folder does not exist yet"]}
            return None

    return Handler


def serve(mode: str = "home", port: int = 0) -> tuple[ThreadingHTTPServer, UiApp]:
    app = UiApp(mode)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    server.daemon_threads = True
    return server, app

"""Theme format: a folder with theme.json plus an assets/ folder.

A theme is resolution-independent. Positions are fractions of the screen
(0..1) and sizes are fractions of the screen's shorter side, so one theme
fits a 480x960 pump screen and a 1920x462 case strip alike.

A bundle is the same folder zipped deterministically, so the same theme
always produces the same SHA-256. The hub and every PC compare hashes.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

SCHEMA = 1
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")
BG_TYPES = {"generated", "video", "image"}
WIDGET_TYPES = {"text", "clock", "ring", "bar", "card", "scrim", "gauge", "icon", "panel", "strip", "rule"}
SHAPES = {"tall", "square", "wide"}
EFFECTS = {"static", "breathing", "pulse", "rotate", "gradient", "wave", "chase", "sparkle", "snowfall", "meadow", "stream", "stream2", "streamout", "screen",
           "off"}
MAX_BUNDLE_BYTES = 300 * 1024 * 1024
MAX_FILES = 200


class ThemeError(ValueError):
    pass


def _is_hex(c) -> bool:
    return isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", c) is not None


def validate(data: dict) -> list[str]:
    """Return a list of problems; empty means the theme is usable."""
    errs: list[str] = []
    if data.get("schema") != SCHEMA:
        errs.append(f"schema must be {SCHEMA}")
    if not ID_RE.match(str(data.get("id", ""))):
        errs.append("id must be lowercase letters, digits and dashes (2 to 49 characters)")
    if not data.get("name"):
        errs.append("name is required")
    screen = data.get("screen") or {}
    bg = screen.get("background") or {}
    if bg.get("type") not in BG_TYPES:
        errs.append(f"screen.background.type must be one of {sorted(BG_TYPES)}")
    if bg.get("type") in ("video", "image"):
        f = str(bg.get("file", ""))
        if not f or f.startswith(("/", "\\")) or ".." in Path(f).parts or ":" in f:
            errs.append("screen.background.file must be a relative path inside the theme")
    focus = bg.get("focus")
    if focus is not None and not (isinstance(focus, (list, tuple)) and len(focus) == 2
                                  and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in focus)):
        errs.append("screen.background.focus must be two numbers from 0 to 1 (across, down)")
    zoom = bg.get("zoom")
    if zoom is not None and not (isinstance(zoom, (int, float)) and not isinstance(zoom, bool) and 1 <= zoom <= 4):
        errs.append("screen.background.zoom must be a number from 1 to 4")
    overlay = screen.get("overlay")
    if overlay is not None:
        from .layouts import LAYOUTS
        if not isinstance(overlay, dict) or overlay.get("layout", "gauges") not in LAYOUTS:
            errs.append(f"screen.overlay.layout must be one of {list(LAYOUTS)}")
        else:
            for key in ("text", "label", "accent", "track", "shadow", "card", "warn", "scrim", "outline"):
                if overlay.get(key) and not _is_hex(overlay[key]):
                    errs.append(f"screen.overlay.{key} must be a #RRGGBB or #RRGGBBAA colour")
            pin = overlay.get("key")             # pins the readouts' colour key (Theme.key_color)
            if pin and not (str(pin).lower() in ("neutral", "rainbow") or re.fullmatch(r"#[0-9a-fA-F]{6}", str(pin))):
                errs.append('screen.overlay.key must be a #RRGGBB colour, "neutral" or "rainbow"')
    layouts = {"widgets": screen.get("widgets") or []}
    for shape, items in (screen.get("layouts") or {}).items():
        if shape not in SHAPES:
            errs.append(f"screen.layouts: {shape!r} is not one of {sorted(SHAPES)}")
        layouts[f"layouts.{shape}"] = items or []
    for where, items in layouts.items():
        for i, w in enumerate(items):
            if w.get("type") not in WIDGET_TYPES:
                errs.append(f"{where}[{i}]: type must be one of {sorted(WIDGET_TYPES)}")
            for key in ("color", "track", "fill", "shadow"):
                if key in w and not _is_hex(w[key]):
                    errs.append(f"{where}[{i}]: {key} must be a #RRGGBB or #RRGGBBAA colour")
    for where, lt in [("lighting", data.get("lighting") or {})] + [
            (f"lighting.zones.{k}", v) for k, v in ((data.get("lighting") or {}).get("zones") or {}).items()]:
        if lt.get("effect", "static") not in EFFECTS:
            errs.append(f"{where}.effect must be one of {sorted(EFFECTS)}")
        for c in lt.get("colors") or []:
            if not _is_hex(c):
                errs.append(f"{where}.colors: {c!r} is not a #RRGGBB colour")
        cyc = lt.get("hue_cycle")
        if cyc is not None and (isinstance(cyc, bool) or not isinstance(cyc, (int, float)) or cyc <= 0):
            errs.append(f"{where}.hue_cycle must be a number of seconds above 0")
    return errs


class Theme:
    def __init__(self, data: dict, root: Path | None = None):
        errs = validate(data)
        if errs:
            raise ThemeError("; ".join(errs))
        self.data = data
        self.root = root

    id = property(lambda self: self.data["id"])
    name = property(lambda self: self.data["name"])
    version = property(lambda self: int(self.data.get("version", 1)))
    screen = property(lambda self: self.data.get("screen") or {})
    lighting = property(lambda self: self.data.get("lighting") or {})

    def widgets(self, w: int, h: int) -> list[dict]:
        """The overlay for this screen shape.

        Hand-placed widgets win; otherwise `screen.overlay` (a named layout plus
        colours) is expanded for the shape.
        """
        shape = "wide" if w / h > 1.6 else "tall" if w / h < 0.7 else "square"
        layouts = self.screen.get("layouts") or {}
        if shape in layouts:
            return layouts[shape]
        if self.screen.get("widgets"):
            return self.screen["widgets"]
        from .layouts import expand
        # `readouts` in the data is the owner's own choice of what the screen shows (time, weather, GPU, CPU):
        # the agent and the owner's app put it there, as they do `key_color`. It applies to every theme.
        parts = self.data.get("readouts")
        # `panel_opacity` likewise: how solid the owner wants the panels the readouts sit on (layouts.OPACITY).
        strength = {"panel_opacity": self.data["panel_opacity"]} if self.data.get("panel_opacity") is not None else {}
        # and `text_size`: how large the owner wants the CPU and GPU boxes, text and all (layouts.TEXT_SIZES).
        if self.data.get("text_size") is not None:
            strength["text_size"] = self.data["text_size"]
        if parts is not None:
            overlay = {**(self.screen.get("overlay") or {"layout": "gpu", "outline": "#000000D0"}), **strength}
        elif self.screen.get("overlay"):
            overlay = {**self.screen["overlay"], **strength}
        else:
            return []
        # The screen draws this every frame; the layout only changes when one of expand's inputs does (the owner's
        # readouts, panel strength or colors, or the theme's overlay), so the last one is kept and reused.
        args = (shape, self.key_color(), min(w, h) / max(w, h))
        stamp = (args, repr(overlay), repr(parts))
        last = getattr(self, "_laid", None)
        if last is None or last[0] != stamp:
            last = self._laid = (stamp, expand(overlay, args[0], args[1], parts=parts, aspect=args[2]))
        return last[1]

    def key_color(self) -> str | None:
        """The colour the readouts are matched to: "#RRGGBB", "neutral" or "rainbow" (layouts reads it).

        The owner (2026-12-21): the gauge colours "should go with the picture since that is where the contrast is
        tied to". So, in this order:
          1. `screen.overlay.key` in theme.json: a theme that pins its readouts' colour keeps it;
          2. the picture or video the theme shows (picture_colors): a picture changed in the theme editor, or
             one the owner uploaded, brings its own colours, whatever the theme's look or lights say;
          3. a generated background has no file to look at: the colour of the lights (light_color).
        """
        pinned = (self.screen.get("overlay") or {}).get("key")
        if pinned:
            return str(pinned)
        from .picture_colors import theme_key
        return theme_key(self) or self.light_color()

    def light_color(self) -> str | None:
        """The theme's colour: what its lights show ("#RRGGBB", or "rainbow" for a colour cycle).

        `key_color` in the data wins: the agent puts the owner's own choice of light colour there.
        """
        if self.data.get("key_color"):
            return str(self.data["key_color"])
        if float(self.lighting.get("hue_cycle") or 0) > 0:
            return "rainbow"
        colors = self.lighting.get("colors") or []
        return str(colors[0]) if colors else None

    def without_overlay(self) -> "Theme":
        """The same theme with nothing drawn over its background."""
        screen = {k: v for k, v in self.screen.items() if k not in ("widgets", "layouts", "overlay")}
        return Theme({**self.data, "screen": screen}, self.root)

    def asset(self, rel: str) -> Path:
        if self.root is None:
            raise ThemeError("theme has no folder, so it has no assets")
        p = (self.root / rel).resolve()
        if self.root.resolve() not in p.parents:
            raise ThemeError(f"asset path escapes the theme folder: {rel}")
        return p

    def summary(self) -> dict:
        return {"id": self.id, "name": self.name, "version": self.version,
                "tags": self.data.get("tags", []), "license": self.data.get("license", ""),
                "background": (self.screen.get("background") or {}).get("type")}


def load_theme(folder: Path | str) -> Theme:
    folder = Path(folder)
    try:
        data = json.loads((folder / "theme.json").read_text(encoding="utf-8"))
    except OSError as e:
        raise ThemeError(f"no theme.json in {folder}") from e
    except ValueError as e:
        raise ThemeError(f"theme.json in {folder} is not valid JSON: {e}") from e
    return Theme(data, folder)


def list_themes(parent: Path) -> list[Theme]:
    out = []
    if parent.is_dir():
        for d in sorted(parent.iterdir()):
            if (d / "theme.json").is_file():
                try:
                    out.append(load_theme(d))
                except ThemeError:
                    continue
    return out


def bundle(folder: Path | str) -> bytes:
    """Zip a theme folder. Sorted names and a fixed timestamp make it repeatable."""
    folder = Path(folder)
    load_theme(folder)  # refuse to bundle an invalid theme
    buf = io.BytesIO()
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            rel = p.relative_to(folder).as_posix()
            zi = zipfile.ZipInfo(rel, date_time=(2020, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED if p.suffix.lower() in (".mp4", ".jpg", ".png", ".gif", ".webm") \
                else zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, p.read_bytes())
    return buf.getvalue()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_bundle_manifest(blob: bytes) -> dict:
    """Validate a bundle without writing anything; return its theme.json."""
    if len(blob) > MAX_BUNDLE_BYTES:
        raise ThemeError("bundle is larger than the 300 MB limit")
    try:
        z = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as e:
        raise ThemeError("bundle is not a zip file") from e
    names = z.namelist()
    if len(names) > MAX_FILES:
        raise ThemeError("bundle has too many files")
    total = 0
    for info in z.infolist():
        n = info.filename
        parts = Path(n).parts
        if n.startswith(("/", "\\")) or ".." in parts or ":" in n or "\\" in n:
            raise ThemeError(f"bundle has an unsafe path: {n}")
        total += info.file_size
    if total > MAX_BUNDLE_BYTES:
        raise ThemeError("bundle unpacks to more than the 300 MB limit")
    if "theme.json" not in names:
        raise ThemeError("bundle has no theme.json at its top level")
    try:
        data = json.loads(z.read("theme.json").decode("utf-8"))
    except ValueError as e:
        raise ThemeError("bundle theme.json is not valid JSON") from e
    errs = validate(data)
    if errs:
        raise ThemeError("; ".join(errs))
    return data


def unbundle(blob: bytes, parent: Path) -> Theme:
    """Unpack a bundle into parent/<theme id>/, replacing any earlier copy."""
    data = read_bundle_manifest(blob)
    dest = parent / data["id"]
    tmp = parent / (data["id"] + ".incoming")
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            out = tmp / info.filename
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(z.read(info))
    shutil.rmtree(dest, ignore_errors=True)
    tmp.rename(dest)
    return load_theme(dest)

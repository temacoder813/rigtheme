"""How heavy each theme is for a screen fed pictures over a slow link, and which ones to leave out there.

A screen like the Thermalright Trofeo takes JPEG pictures over USB at about 880 KB a second. A theme whose
pictures are busy (star streaks, snow, fine leaves) makes large JPEGs and reaches the screen only 10 or so times
a second, which looks steppy; smooth themes reach it 16 to 18 times. The owner asked to keep only the ones that
run well there (2026-12-20). The agent weighs each installed theme once for each screen size (three pictures at
the quality floor, readouts and all) and keeps the result; the app and the colour rotation then leave out the
themes too heavy for this PC's screen. A screen without a slow link (one that plays its own video) is not weighed.
"""

from __future__ import annotations

import io

from . import paths

QUALITY = 50              # the quality floor the JPEG pacer goes down to (devices/base.py JpegPacer.LADDER)
LEAST = 16.0              # pictures a second a theme must reach to be offered there: Gold Vortex reached 17.9 and
                          # looked smooth on his film, Hyperspace about 15 and looked steppy (Trofeo, 2026-12-20)
SAMPLES = (1.0, 3.0, 5.0)
# Themes the owner looked at on such a screen and wants left out there, whatever they weigh. His words
# (2026-12-20, Trofeo): "so far, for this bit rate screen only hide dragon summit, rest look fine".
OWNER_HIDES = frozenset({"dragon-summit"})
# Whether the measure alone also hides themes. Off since he looked them over on the screen himself and kept all
# but Dragon Summit (and missed the bright ones it had hidden, 2026-12-20). Themes are still weighed and logged.
HIDE_BY_MEASURE = False


def _cache_path():
    return paths.home() / "cache" / "weights.json"


def weigh(theme, w: int, h: int, ffmpeg: str | None) -> int:
    """Average JPEG size in bytes of the theme's picture at this size and the quality floor."""
    from .render import Compositor
    from .sensors import demo_values
    comp = Compositor(theme, w, h, ffmpeg)               # with its readouts: they are a good part of each picture
    try:
        sizes = []
        for t in SAMPLES:
            buf = io.BytesIO()
            comp.frame(t, demo_values(t)).convert("RGB").save(buf, "JPEG", quality=QUALITY, subsampling=2)
            sizes.append(len(buf.getvalue()))
    finally:
        comp.close()
    return int(sum(sizes) / len(sizes))


def heavy(themes, w: int, h: int, link: float, ffmpeg: str | None, stop=None) -> list[str]:
    """The ids of the themes too heavy for a screen of this size taking `link` bytes a second. Weighs what it
    has not weighed yet (kept in cache/weights.json by theme, version of its file and size)."""
    if not link:
        return []
    store = paths.read_json(_cache_path(), {})
    store = store if isinstance(store, dict) else {}
    out, changed = [], False
    for t in themes:
        if stop is not None and stop():
            break
        # A theme can also say for itself that it is for fast screens only (screen.fast_screens_only): the owner,
        # 2026-12-21, of the fish-school clip: "only high refresh rate screens".
        if t.id in OWNER_HIDES or t.screen.get("fast_screens_only"):
            out.append(t.id)
            continue
        if (t.screen.get("background") or {}).get("type") != "video":
            continue                                   # a picture or a drawn background barely changes: light
        try:
            stamp = (t.root / "theme.json").stat().st_mtime_ns
        except OSError:
            continue
        key = f"{t.id}|{stamp}|{w}x{h}"
        if key not in store:
            try:
                store[key] = weigh(t, w, h, ffmpeg)
            except Exception:
                continue
            changed = True
        if HIDE_BY_MEASURE and link / max(1, store[key]) < LEAST:
            out.append(t.id)
    if changed:
        try:
            _cache_path().parent.mkdir(parents=True, exist_ok=True)
            paths.write_json(_cache_path(), store)
        except OSError:
            pass
    return sorted(out)


def too_heavy() -> set[str]:
    """The themes the agent found too heavy for this PC's screen (status.json, screens[].heavy)."""
    status = paths.read_json(paths.home() / "status.json", {})
    out = set()
    for s in (status.get("screens") or []) if isinstance(status, dict) else []:
        out |= {str(i) for i in s.get("heavy") or []}
    return out

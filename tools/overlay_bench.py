"""Readability bench for the screen's readouts: real frames from every theme, worst case first.

    python tools/overlay_bench.py frames  OUT            # cache 8 frames of every theme at 1280x480 (once)
    python tools/overlay_bench.py measure OUT TAG        # draw the current readouts over them and measure
    python tools/overlay_bench.py compare OUT TAG_A TAG_B  # before/after sheets on the same frames
    python tools/overlay_bench.py weights OUT TAG_A TAG_B  # JPEG weight of each theme in two runs, side by side
    --opacity N   draw the panels at the owner's step N (layouts.OPACITY) instead of the standard one
    --default     a fresh PC instead: no readouts chosen (each theme's default), no CPU temperature (gone, as
                  with no LibreHardwareMonitor) and no weather place (JUDGE-R2 N1)

What it measures, for every readout (each text line, dial, bar and icon) over every frame:
  edge      WCAG contrast between the readout and the pixels 1-2 px round it, 10th percentile (worst tenth of
            its outline). This is what a thin rim helps.
  surround  the same for pixels 3-8 px out: what the eye sees round a letter when the rim is thin. A busy or
            bright picture shows up here.
  px        the cap height of a text line in pixels (how big it is on the 1280x480 panel).
Each readout keeps its worst frame across every theme. The JPEG weight is the picture at the Trofeo's quality
floor (50), with and without readouts, averaged over the frames.

  reading   for each dial and bar, the mark where its reading ends (its notch, or the last 3 px of its fill)
            against the first 3 px of the groove after it: the value is read off that edge (2026-12-21). The
            rings above cannot see it, as the groove is a readout's own ink.
Text needs 4.5 (WCAG AA for text), a dial or a bar 3.0 (WCAG 1.4.11 for graphics).

And for the panels themselves (JUDGE-R2 N3), over each panel's bare ground (inside it, 4 px or more from any ink):
  texture   the spread (std) of L* there: how much of the picture shows through. The owner's ask; pass mark 1.5
            on the white themes at the default step
  panel dL* the mean L* of the top panels less that of the bottom ones, each theme over its frames: whether the
            four panels match. Pass mark 2
"""
from __future__ import annotations

import io
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rigtheme import render  # noqa: E402
from rigtheme.sensors import demo_values  # noqa: E402
from rigtheme.theme import list_themes  # noqa: E402

W, H, N = 1280, 480, 8
READOUTS = ["time", "weather", "gpu", "cpu"]
NOW = time.mktime((2026, 9, 30, 12, 58, 0, 0, 0, -1))      # "Wednesday, September 30": a long date line
FOCUS = ["storm-coast-white", "ice-dragon-white", "kaleidoscope", "hidden-cove", "snowfall-forest",
         "skull-emblem-red", "moon-cave-rich-green", "anime-fest-light", "sunset-shore", "synthwave-blue",
         "astro-skull", "dragon-oath", "k2-summit-white", "crochet-lace", "kaleido-bloom"]


def ffmpeg() -> str:
    hits = sorted(ROOT.glob("dist/payload/**/ffmpeg.exe"))
    return str(hits[0]) if hits else "ffmpeg"


QUICK = "--quick" in sys.argv          # only the focus themes and the worst ones of the first run: a fast check
DEFAULT = "--default" in sys.argv      # a fresh PC: nothing chosen, no CPU temperature, no weather place
OPACITY = None                         # --opacity N: the owner's panel strength (layouts.OPACITY)
WHITE = ["storm-coast-white", "ice-dragon-white", "k2-summit-white", "crochet-lace", "rain-gaze", "sunset-shore",
         "snowfield-minimal", "white-gold-atelier"]      # the brightest pictures: where the glass is toned most


def bench_values() -> dict:
    vals = demo_values(0.0)
    if DEFAULT:
        vals.update({k: None for k in list(vals) if k.startswith("weather_")})
        vals["cpu_temp"] = None
        vals["_gone"] = ("cpu_temp",)
    return vals


def needs(wd, vals) -> bool:
    """Whether the readings a widget needs are there (render._paint's "when", "and_when", "when_any", "unless")."""
    there = lambda k: vals.get(k) not in (None, "")
    return all(there(k) for k in ([wd["when"]] if wd.get("when") else []) + list(wd.get("and_when") or ())) and \
        not any(there(k) for k in wd.get("unless") or ()) and \
        (not wd.get("when_any") or any(there(k) for k in wd["when_any"]))


def themes():
    ts = list_themes(ROOT / "themes")
    if QUICK:
        keep = set(FOCUS) | {"soft-aurora", "ink-dragons", "sunset-shore", "dragon-summit", "gold-vortex",
                             "pink-bokeh", "wormhole", "prism-eye", "snowfield-minimal", "glow-bloom",
                             "evergreen-sun", "rain-gaze", "white-gold-atelier", "blossom-falls"}
        ts = [t for t in ts if t.id in keep]
    return ts


_c = np.arange(256) / 255.0
_LIN = np.where(_c <= 0.04045, _c / 12.92, ((_c + 0.055) / 1.055) ** 2.4).astype(np.float32)


def lum(rgb: np.ndarray) -> np.ndarray:
    return 0.2126 * _LIN[rgb[..., 0]] + 0.7152 * _LIN[rgb[..., 1]] + 0.0722 * _LIN[rgb[..., 2]]


def ratio(a, b):
    hi, lo = np.maximum(a, b), np.minimum(a, b)
    return (hi + 0.05) / (lo + 0.05)


# ---------------------------------------------------------------- frames
def cmd_frames(out: Path):
    ff = ffmpeg()
    for t in themes():
        d = out / "frames" / t.id
        if d.is_dir() and len(list(d.glob("*.png"))) >= N:
            continue
        d.mkdir(parents=True, exist_ok=True)
        bg = t.screen.get("background") or {}
        if bg.get("type") == "video":
            path = t.asset(bg["file"])
            secs = render._media_seconds(ff, path) or 10.0
            vf = render.fill_filter(W, H, N / secs, render._focus(bg), render._zoom(bg))
            subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-i", str(path), "-vf", vf, "-frames:v",
                            str(N), str(d / "%02d.png")], check=True)
        else:
            b = render.make_background(t.without_overlay(), W, H, ff)
            for i in range(N):
                b.frame(i * 1.3).convert("RGB").save(d / f"{i + 1:02d}.png")
            b.close()
        print("frames", t.id, len(list(d.glob("*.png"))))


# ---------------------------------------------------------------- measure
_CACHE: dict = {}


def overlay_for(t):
    """The readouts of theme t and, for each, where its ink is and the two rings round it (flat pixel indices).
    Themes that share their overlay settings and colour share the result."""
    if DEFAULT:
        t.data.pop("readouts", None)
    else:
        t.data["readouts"] = list(READOUTS)
    if OPACITY is not None:
        t.data["panel_opacity"] = OPACITY
    key = json.dumps([t.screen.get("overlay"), t.key_color()], sort_keys=True)
    if key in _CACHE:
        return _CACHE[key]
    vals = bench_values()
    ov = render.render_overlay(t, W, H, vals, now=NOW)
    tm = time.localtime(NOW)
    ws = placed(t.widgets(W, H), vals)
    raw = []
    for wd in ws:
        if wd["type"] in ("card", "scrim", "panel") or wd.get("decor"):
            continue
        if not needs(wd, vals) and "missing" not in wd:
            continue
        a = np.asarray(render._paint(t, W, H, [wd], vals, tm).getchannel("A"))
        if a.max() < 200:
            continue
        raw.append((wd, a))
    ink = np.zeros((H, W), bool)                  # every readout's own ink: never counted as what is behind another
    for _, a in raw:
        ink |= a > 40
    pieces = []
    for wd, a in raw:
        kind = "text" if wd["type"] in ("text", "clock") else "graphic"
        label = wd.get("text") or wd.get("format") or wd.get("source") or wd["type"]
        if wd["type"] == "gauge":
            label = f"gauge {wd.get('source')} {wd.get('parts', 'all')}"
        elif wd["type"] == "bar":
            label = f"bar {wd.get('source')}"
        elif wd["type"] == "icon":
            label = "weather icon"
        core = a >= 200
        m = Image.fromarray((core * 255).astype(np.uint8))
        d2 = np.asarray(m.filter(ImageFilter.MaxFilter(5))) > 0
        d8 = np.asarray(m.filter(ImageFilter.MaxFilter(17))) > 0
        edge = d2 & ~ink
        sur = d8 & ~d2 & ~ink
        ys, xs = np.nonzero(core)
        cap = int(ys.max() - ys.min() + 1) if kind == "text" else None
        flat = lambda m_: np.flatnonzero(m_)
        pieces.append({"label": label, "kind": kind, "core": flat(core), "edge": flat(edge), "sur": flat(sur),
                       "px": cap, "box": (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)})
    pieces += reading_edges(ws, vals)
    # each panel's bare ground: inside it by 6 px, and 4 px or more from any ink (for texture and tone)
    allink = np.zeros((H, W), bool)
    for _, a in raw:
        allink |= a > 8
    allink = np.asarray(Image.fromarray((allink * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(9))) > 0
    panels = []
    for wd in ws:
        if wd["type"] != "panel" or not needs(wd, vals) or \
                (wd.get("drop") and all(k in (vals.get("_gone") or ()) for k in wd["drop"])):
            continue
        cx, cy, pw, ph = wd["x"] * W, wd["y"] * H, wd["w"] * W, wd["h"] * H
        x0, y0, x1, y1 = round(cx - pw / 2), round(cy - ph / 2), round(cx + pw / 2), round(cy + ph / 2)
        m = np.zeros((H, W), bool)
        m[y0 + 6:y1 - 6, x0 + 6:x1 - 6] = True
        panels.append({"top": cy < H / 2, "bare": np.flatnonzero(m & ~allink)})
    _CACHE[key] = (ov, pieces, panels)
    return ov, pieces, panels


def placed(widgets, vals):
    """The widgets as the full overlay draws them when sensors are gone: the gone ones left out, and the rows
    still there moved to where they close up (render._restack), so each can be painted alone in its place."""
    gone = set(vals.get("_gone") or ())
    move = render._restack(widgets, gone) if gone else {}
    out = []
    for wd in widgets:
        r = wd.get("row")
        if wd.get("drop") and all(k in gone for k in wd["drop"]) or (r and r.get("need") in gone):
            continue
        if r and move:
            wd = {k: v for k, v in wd.items() if k != "row"}
            wd["y"] = float(wd["y"]) + move.get((r["group"], int(r["i"])), 0.0)
        out.append(wd)
    return out


def Lstar(Y):
    f = np.where(Y > 0.008856, np.cbrt(Y), 7.787 * Y + 16 / 116)
    return 116 * f - 16


def reading_edges(widgets, vals):
    """Where each dial and bar shows its reading: the pixels of the mark at the end of the filling (the notch,
    or the filling's last 3 px), the filling just before it, and the groove's first 3 px after it."""
    short = min(W, H)
    out = []
    flat = lambda pts: np.unique([int(round(y)) * W + int(round(x)) for x, y in pts
                                  if 0 <= round(x) < W and 0 <= round(y) < H])
    for wd in widgets:
        if wd["type"] not in ("gauge", "bar") or vals.get(wd.get("source", "")) is None:
            continue
        if wd["type"] == "gauge" and wd.get("parts") != "arc":
            continue
        frac = render._fraction(wd, vals)
        if not 0.02 < frac < 0.98:
            continue
        x, y = float(wd["x"]) * W, float(wd["y"]) * H
        notch = bool(wd.get("notch"))
        if wd["type"] == "gauge":
            rad, th = float(wd["radius"]) * short, float(wd["thickness"]) * short
            mid, end = rad - th / 2, math.radians(135 + 270 * frac)
            at = lambda a, r: (x + r * math.cos(a), y + r * math.sin(a))
            across = np.linspace(mid - th / 4, mid + th / 4, 5)
            along = lambda p0, p1: [at(end + d / mid, r) for d in np.arange(p0, p1 + 0.01, 0.5) for r in across]
            mark = [at(end, r) for r in np.linspace(rad - th * 0.9, rad - th * 0.1, 7)] if notch else along(-3, -0.5)
            fill, groove = along(-6, -3), along(2, 5)
        else:
            bw, bh = float(wd["w"]) * W, max(2.0, float(wd["h"]) * short)
            end = x - bw / 2 + bw * frac
            rows = np.linspace(y - bh / 4, y + bh / 4, 3)
            along = lambda p0, p1: [(end + d, r) for d in np.arange(p0, p1 + 0.01, 1.0) for r in rows]
            mark = [(end, r) for r in rows] if notch else along(-3, -1)
            fill, groove = along(-6, -3), along(2, 5)
        out.append({"label": f"reading {wd['type']} {wd.get('source')}", "kind": "reading", "mark": flat(mark),
                    "fill": flat(fill), "groove": flat(groove), "px": None, "box": (int(x), int(y), int(x) + 1, int(y) + 1)})
    return out


def jpeg_bytes(img: Image.Image) -> int:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=50, subsampling=2)
    return len(buf.getvalue())


def cmd_measure(out: Path, tag: str):
    dst = out / tag
    (dst / "worst").mkdir(parents=True, exist_ok=True)
    rows, weights, grounds = [], [], {}
    for t in themes():
        frames = sorted((out / "frames" / t.id).glob("*.png"))
        if not frames:
            continue
        ov, pieces, panels = overlay_for(t)
        for fp in frames:
            bg = Image.open(fp).convert("RGBA")
            # see-through panels: the picture under them is glass. frost hands back the frame itself when there
            # is no glass, so it is copied first: the bare frame's weight must stay the bare frame's
            comp = render.frost(bg.copy(), ov)
            comp.alpha_composite(ov)
            arr = np.asarray(comp.convert("RGB"))
            L = lum(arr).ravel()
            weights.append((t.id, jpeg_bytes(bg), jpeg_bytes(comp)))
            Ls = Lstar(L)
            for i, p in enumerate(panels):
                if p["bare"].size:
                    g = Ls[p["bare"]]
                    grounds.setdefault(t.id, []).append((fp.name, i, p["top"], float(g.mean()), float(g.std())))
            for p in pieces:
                if p["kind"] == "reading":              # the mark against the groove, and the plain fill against it
                    g = float(np.median(L[p["groove"]]))
                    r_mark, r_fill = float(ratio(np.median(L[p["mark"]]), g)), float(ratio(np.median(L[p["fill"]]), g))
                    rows.append({"theme": t.id, "frame": fp.name, "label": p["label"], "kind": "graphic", "px": None,
                                 "edge": r_mark, "surround": r_mark, "fill_groove": r_fill, "box": p["box"]})
                    continue
                lg = float(np.median(L[p["core"]]))
                e = ratio(lg, L[p["edge"]]) if p["edge"].size else np.array([21.0])
                s = ratio(lg, L[p["sur"]]) if p["sur"].size else np.array([21.0])
                rows.append({"theme": t.id, "frame": fp.name, "label": p["label"], "kind": p["kind"],
                             "px": p["px"], "edge": float(np.percentile(e, 10)),
                             "surround": float(np.percentile(s, 10)), "box": p["box"]})
        print("measured", t.id, flush=True)
    # every readout's worst frame
    worst = {}
    for r in rows:
        key = r["label"]
        score = min(r["edge"], r["surround"])
        if key not in worst or score < min(worst[key]["edge"], worst[key]["surround"]):
            worst[key] = r
    need = {"text": 4.5, "graphic": 3.0}
    lines = [f"# {tag}: worst frame of each readout over {len({r['theme'] for r in rows})} themes x {N} frames",
             "", f"{'readout':38} {'px':>4} {'edge':>6} {'surround':>9}  worst theme/frame"]
    for k, r in sorted(worst.items(), key=lambda kv: min(kv[1]["edge"], kv[1]["surround"])):
        flag = "  FAIL" if min(r["edge"], r["surround"]) < need[r["kind"]] else ""
        lines.append(f"{k[:38]:38} {r['px'] or '':>4} {r['edge']:6.2f} {r['surround']:9.2f}  "
                     f"{r['theme']}/{r['frame']}{flag}")
    # share of (readout, frame) pairs under the bar, and per-theme worst
    under = sum(1 for r in rows if min(r["edge"], r["surround"]) < need[r["kind"]])
    lines += ["", f"pairs under the bar: {under} of {len(rows)} ({100 * under / max(1, len(rows)):.1f}%)"]
    by_theme = {}
    for r in rows:
        v = min(r["edge"], r["surround"]) / need[r["kind"]]
        if r["theme"] not in by_theme or v < by_theme[r["theme"]][0]:
            by_theme[r["theme"]] = (v, r["frame"], r["label"])
    lines += ["", "themes by their worst readout (1.0 = just meets the bar):"]
    for th, (v, fr, lab) in sorted(by_theme.items(), key=lambda kv: kv[1][0])[:20]:
        lines.append(f"  {v:5.2f}  {th}/{fr}  {lab[:40]}")
    bare = np.mean([b for _, b, _ in weights])
    full = np.mean([c for _, _, c in weights])
    lines += ["", f"JPEG q50 mean bytes: bare frame {bare:,.0f}, with readouts {full:,.0f} "
                  f"(readouts add {full - bare:,.0f}, {100 * (full - bare) / bare:.1f}%)",
              f"at 880 KB/s that is {880e3 / full:.1f} pictures a second on average"]
    lines += panel_lines(grounds)
    (dst / "report.txt").write_text("\n".join(lines), encoding="utf-8")
    (dst / "rows.json").write_text(json.dumps({"rows": rows, "weights": weights}), encoding="utf-8")
    # composites: the focus themes at their worst frame, and the 8 worst themes overall
    pick = []
    for th in FOCUS:
        rs = [r for r in rows if r["theme"] == th]
        if rs:
            pick.append((th, min(rs, key=lambda r: min(r["edge"], r["surround"]) / need[r["kind"]])["frame"]))
    for th, (v, fr, lab) in sorted(by_theme.items(), key=lambda kv: kv[1][0])[:8]:
        if (th, fr) not in pick:
            pick.append((th, fr))
    (dst / "picks.json").write_text(json.dumps(pick), encoding="utf-8")
    render_picks(out, tag, pick)
    print("\n".join(lines))


def panel_lines(grounds: dict) -> list[str]:
    """Texture (L* spread) of each panel's bare ground, and how far the top and bottom panels differ in tone."""
    if not grounds:
        return []
    tex = {th: float(np.mean([s for _, _, _, _, s in g])) for th, g in grounds.items()}
    gap = {}
    for th, g in grounds.items():
        top = [m for _, _, up, m, _ in g if up]
        low = [m for _, _, up, m, _ in g if not up]
        if top and low:
            gap[th] = float(np.mean(top) - np.mean(low))
    white = [th for th in WHITE if th in tex]
    out = ["", "panels over their bare ground (texture: L* spread, pass 1.5 on the white themes at the default;"
               " panel dL*: top less bottom, pass 2):",
           f"  texture, mean of all {len(tex)} themes: {np.mean(list(tex.values())):.2f}"]
    if white:
        out.append(f"  texture, white themes: mean {np.mean([tex[t] for t in white]):.2f}, lowest "
                   f"{min(tex[t] for t in white):.2f} ({min(white, key=tex.get)})")
        out += [f"    {t:24} {tex[t]:5.2f}" for t in white]
    if gap:
        worst = max(gap, key=lambda t: abs(gap[t]))
        out.append(f"  panel dL*: mean {np.mean(list(gap.values())):+.2f}, mean of |dL*| "
                   f"{np.mean(np.abs(list(gap.values()))):.2f}, largest {gap[worst]:+.2f} ({worst})")
        if white:
            out.append(f"  panel dL*, white themes: mean {np.mean([gap[t] for t in white if t in gap]):+.2f}")
    return out


def render_picks(out: Path, tag: str, pick):
    dst = out / tag / "worst"
    dst.mkdir(parents=True, exist_ok=True)
    cache = {t.id: t for t in themes()}
    for th, fr in pick:
        if th not in cache:                  # a theme that has left themes\ since the other run
            continue
        t = cache[th]
        ov = overlay_for(t)[0]
        bg = render.frost(Image.open(out / "frames" / th / fr).convert("RGBA"), ov)
        bg.alpha_composite(ov)
        bg.convert("RGB").save(dst / f"{th}__{fr}")
    sheet(sorted(dst.glob("*.png")), out / tag / "sheet.png", tag)


def sheet(files, path: Path, title: str, cols: int = 2, scale: float = 0.5):
    tw, th = int(W * scale), int(H * scale)
    rows = (len(files) + cols - 1) // cols
    img = Image.new("RGB", (cols * tw + (cols + 1) * 8, rows * (th + 26) + 40), (24, 24, 28))
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("segoeui.ttf", 18)
    except OSError:
        f = ImageFont.load_default()
    d.text((8, 8), title, fill=(235, 235, 235), font=f)
    for i, fp in enumerate(files):
        x, y = 8 + (i % cols) * (tw + 8), 40 + (i // cols) * (th + 26)
        img.paste(Image.open(fp).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS), (x, y + 22))
        d.text((x, y + 2), Path(fp).stem.replace("__", "  "), fill=(200, 200, 200), font=f)
    img.save(path)


def cmd_compare(out: Path, a: str, b: str):
    """Before (a) and after (b) on the same frames: b's picks drawn again with a's look are not possible once
    the code changed, so this pairs the files both runs saved for the same theme and frame."""
    pa, pb = out / a / "worst", out / b / "worst"
    names = sorted({p.name for p in pa.glob("*.png")} & {p.name for p in pb.glob("*.png")})
    tw, th = 640, 240
    img = Image.new("RGB", (2 * tw + 24, len(names) * (th + 26) + 40), (24, 24, 28))
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("segoeui.ttf", 18)
    except OSError:
        f = ImageFont.load_default()
    d.text((8, 8), f"left: {a}    right: {b}", fill=(235, 235, 235), font=f)
    for i, n in enumerate(names):
        y = 40 + i * (th + 26)
        d.text((8, y + 2), n.replace("__", "  ").replace(".png", ""), fill=(200, 200, 200), font=f)
        img.paste(Image.open(pa / n).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS), (8, y + 22))
        img.paste(Image.open(pb / n).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS), (16 + tw, y + 22))
    img.save(out / f"compare_{a}_vs_{b}.png")
    print(out / f"compare_{a}_vs_{b}.png")


def cmd_weights(out: Path, a: str, b: str, only=None):
    """Mean JPEG bytes of each theme in run a and run b (the same frames), largest rise first."""
    def mean(tag):
        acc = {}
        for th, _, c in json.loads((out / tag / "rows.json").read_text())["weights"]:
            acc.setdefault(th, []).append(c)
        return {th: float(np.mean(v)) for th, v in acc.items()}
    wa, wb = mean(a), mean(b)
    names = sorted(set(wa) & set(wb) & (set(only) if only else set(wa)), key=lambda n: wa[n] - wb[n])
    lines = [f"{'theme':28} {a:>10} {b:>10}  change"]
    for n in names:
        lines.append(f"{n:28} {wa[n]:10,.0f} {wb[n]:10,.0f}  {100 * (wb[n] - wa[n]) / wa[n]:+6.1f}%")
    ma, mb = np.mean([wa[n] for n in names]), np.mean([wb[n] for n in names])
    lines.append(f"{'mean of ' + str(len(names)):28} {ma:10,.0f} {mb:10,.0f}  {100 * (mb - ma) / ma:+6.1f}%")
    print("\n".join(lines))
    return lines


if __name__ == "__main__":
    if "--opacity" in sys.argv:
        i = sys.argv.index("--opacity")
        OPACITY = int(sys.argv[i + 1])
        del sys.argv[i:i + 2]
    sys.argv = [a for a in sys.argv if a not in ("--quick", "--default")]
    cmd, out = sys.argv[1], Path(sys.argv[2])
    if cmd == "frames":
        cmd_frames(out)
    elif cmd == "measure":
        cmd_measure(out, sys.argv[3])
    elif cmd == "pick":                      # draw the current readouts on another run's picks (same frames)
        render_picks(out, sys.argv[3], json.loads((out / sys.argv[4] / "picks.json").read_text()))
    elif cmd == "compare":
        cmd_compare(out, sys.argv[3], sys.argv[4])
    elif cmd == "weights":                   # only the themes in themes\ now
        cmd_weights(out, sys.argv[3], sys.argv[4], [t.id for t in themes()])

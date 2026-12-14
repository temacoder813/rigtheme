"""RigTheme's icon: the candidate drawings, a comparison sheet, and the files the app needs from the chosen one.

    .venv\\Scripts\\python.exe tools\\icon\\make_icons.py sheet <out.png>         all candidates, large and at taskbar sizes
    .venv\\Scripts\\python.exe tools\\icon\\make_icons.py apply <A|B|C|D>         write icon.svg, rigtheme.ico and the pages' icon

Each icon is one small SVG drawn here (no artwork from anywhere else), so it stays sharp at any size. They are
rasterised by headless Edge through its debugging port (the same few lines app_shot.py uses), because that is the
renderer the app's own window uses.
"""
import base64
import colorsys
import io
import json
import math
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools" / "listing"))
from app_shot import EDGE, Ws, spare_port  # noqa: E402

TILE = ('<defs><linearGradient id="t" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1B2230"/>'
        '<stop offset="1" stop-color="#07090D"/></linearGradient>'
        '<linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2FE6FF"/>'
        '<stop offset=".38" stop-color="#6C7BFF"/><stop offset=".68" stop-color="#FF4FB8"/><stop offset="1" stop-color="#FFB53E"/></linearGradient>'
        '<filter id="b" filterUnits="userSpaceOnUse" x="-30" y="-30" width="316" height="316"><feGaussianBlur stdDeviation="9"/></filter></defs>'
        '<rect width="256" height="256" rx="58" fill="url(#t)"/>'
        '<rect x="1.5" y="1.5" width="253" height="253" rx="56.5" fill="none" stroke="#FFFFFF" stroke-opacity=".10" stroke-width="3"/>')


def ring(cx: float, cy: float, r: float, w: float, n: int = 36, start: float = 200.0) -> str:
    """A ring of light running through the whole colour wheel: n short arcs, each one hue."""
    out = []
    for i in range(n):
        a0 = math.radians(i * 360 / n - 90)
        a1 = math.radians((i + 1) * 360 / n - 90 + 1.2)                     # a hair of overlap, so no gaps show
        red, green, blue = colorsys.hls_to_rgb(((start + i * 360 / n) % 360) / 360, 0.60, 1.0)
        col = f"#{int(red * 255):02X}{int(green * 255):02X}{int(blue * 255):02X}"
        out.append(f'<path d="M{cx + r * math.cos(a0):.2f} {cy + r * math.sin(a0):.2f} A{r} {r} 0 0 1 '
                   f'{cx + r * math.cos(a1):.2f} {cy + r * math.sin(a1):.2f}" stroke="{col}" stroke-width="{w}" fill="none"/>')
    return "".join(out)


def svg(body: str) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">{TILE}{body}</svg>'


def candidates() -> dict:
    a_ring = ring(128, 128, 78, 24)
    r_path = '<path d="M90 200 V62 H136 A36 36 0 0 1 136 134 H90 M130 134 L172 200" fill="none" stroke-linecap="round" stroke-linejoin="round"'
    c_ring = ring(128, 96, 31, 11, 24)
    return {
        "A": ("Light ring", "A fan's ring of light around the case screen",
              svg(f'<g filter="url(#b)" opacity=".75">{a_ring}</g>{a_ring}'
                  '<rect x="72" y="105" width="112" height="46" rx="13" fill="#FFFFFF"/>'
                  '<rect x="84" y="121" width="42" height="14" rx="7" fill="#0B0E14"/>'
                  '<circle cx="158" cy="128" r="10" fill="none" stroke="#0B0E14" stroke-width="6"/>')),
        "B": ("Neon R", "The R drawn as one lit strip",
              svg(f'<g filter="url(#b)" opacity=".8">{r_path} stroke="url(#g)" stroke-width="30"/></g>'
                  f'{r_path} stroke="url(#g)" stroke-width="26"/>{r_path} stroke="#FFFFFF" stroke-opacity=".55" stroke-width="5"/>')),
        "C": ("The rig", "Glass tower, lit fan, screen in the base",
              svg(f'<rect x="60" y="34" width="136" height="126" rx="16" fill="#FFFFFF" fill-opacity=".06" stroke="url(#g)" stroke-width="9"/>'
                  f'<g filter="url(#b)" opacity=".8">{c_ring}</g>{c_ring}'
                  '<rect x="46" y="170" width="164" height="54" rx="14" fill="#F3F6FA"/>'
                  '<rect x="60" y="183" width="96" height="28" rx="7" fill="url(#g)"/>'
                  '<circle cx="186" cy="197" r="6" fill="#0B0E14"/>')),
        "D": ("Colour mix", "Three lights crossing: every colour, and white",
              svg('<g style="mix-blend-mode:screen"><g filter="url(#b)" opacity=".6"><circle cx="128" cy="100" r="56" fill="#FF2D55"/>'
                  '<circle cx="96" cy="156" r="56" fill="#19E38A"/><circle cx="160" cy="156" r="56" fill="#2E7BFF"/></g></g>'
                  '<g style="isolation:isolate"><circle cx="128" cy="100" r="54" fill="#FF2D55" style="mix-blend-mode:screen"/>'
                  '<circle cx="96" cy="156" r="54" fill="#19E38A" style="mix-blend-mode:screen"/>'
                  '<circle cx="160" cy="156" r="54" fill="#2E7BFF" style="mix-blend-mode:screen"/></g>')),
    }


def shoot(html: str, w: int, h: int, out: Path | None = None, clear: bool = False, scale: float = 1) -> bytes:
    """Render a page in headless Edge and return its picture as PNG bytes."""
    page_file = Path(tempfile.gettempdir()) / "rigtheme-icon-page.html"
    page_file.write_text(html, encoding="utf-8")
    edge = next(p for p in EDGE if Path(p).is_file())
    port = spare_port()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as prof:
        proc = subprocess.Popen([edge, "--headless=new", f"--remote-debugging-port={port}", f"--window-size={w},{h}", f"--user-data-dir={prof}",
                                 "--no-first-run", "--hide-scrollbars", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            page = None
            for _ in range(60):
                try:
                    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2).read())
                    page = next(t for t in tabs if t.get("type") == "page")
                    break
                except Exception:
                    time.sleep(0.25)
            ws = Ws(page["webSocketDebuggerUrl"])
            ws.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=scale, mobile=False)
            if clear:
                ws.call("Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0})
            ws.call("Page.navigate", url=page_file.as_uri())
            time.sleep(1.2)
            png = base64.b64decode(ws.call("Page.captureScreenshot", format="png")["data"])
        finally:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)      # the Edge started here
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(png)
    return png


def sheet(out: Path) -> None:
    cells = []
    for key, (name, why, art) in candidates().items():
        uri = "data:image/svg+xml," + urllib.parse.quote(art)
        small = "".join(f'<span class="s {bg}"><img src="{uri}" width="{n}" height="{n}"></span>' for bg in ("dk", "lt") for n in (48, 32, 16))
        cells.append(f'<div class="c"><img src="{uri}" width="300" height="300"><h2>{key} &nbsp;{name}</h2><p>{why}</p><div class="row">{small}</div></div>')
    html = ('<meta charset="utf-8"><style>body{margin:0;background:#12151B;color:#fff;font-family:Segoe UI,sans-serif;padding:36px 30px}'
            'h1{font-size:34px;margin:0 0 26px 14px;font-weight:700}.g{display:flex;gap:26px}.c{width:340px;text-align:center}'
            'h2{font-size:25px;margin:18px 0 4px}p{color:#B9C2CC;font-size:18px;margin:0 0 16px;height:48px}'
            '.row{display:flex;gap:8px;justify-content:center;align-items:center}.s{padding:7px;border-radius:8px;display:flex}'
            '.dk{background:#1F242D}.lt{background:#E9EDF2}</style>'
            f'<h1>RigTheme icon options</h1><div class="g">{"".join(cells)}</div>')
    shoot(html, 1520, 640, out)
    print(out)


def apply(key: str) -> None:
    from PIL import Image
    name, _, art = candidates()[key]
    static = REPO / "rigtheme" / "ui" / "static"
    (static / "icon.svg").write_text(art, encoding="utf-8")
    html = f'<style>body{{margin:0}}</style><img src="data:image/svg+xml,{urllib.parse.quote(art)}" width="256" height="256">'
    big = Image.open(io.BytesIO(shoot(html, 256, 256, clear=True, scale=4))).convert("RGBA")           # 1024 px master
    big.save(REPO / "phase2" / "rigtheme-icon-1024.png")
    big.resize((256, 256), Image.LANCZOS).save(REPO / "phase2" / "rigtheme.ico",
                                                 sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)])
    link = '<link rel="icon" href="/static/icon.svg">'
    for page in ("home.html", "studio.html"):
        p = static / page
        lines = p.read_text(encoding="utf-8").split("\n")
        i = next(n for n, line in enumerate(lines) if line.startswith('<link rel="icon"'))
        lines[i] = link
        p.write_text("\n".join(lines), encoding="utf-8")
    print(f"icon {key} ({name}): icon.svg, phase2/rigtheme.ico, rigtheme-icon-1024.png, and both pages point at it")


if __name__ == "__main__":
    if sys.argv[1] == "sheet":
        sheet(Path(sys.argv[2]))
    else:
        apply(sys.argv[2].upper())

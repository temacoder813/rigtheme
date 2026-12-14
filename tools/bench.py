"""How fast can this PC render theme frames, and how big are the JPEGs?

Run:  python tools/bench.py
A Jungle Leopard panel needs each frame under 80 KB; 24 fps needs under 41 ms a frame.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rigtheme.render import Compositor, encode_jpeg  # noqa: E402
from rigtheme.sensors import demo_values  # noqa: E402
from rigtheme.theme import list_themes  # noqa: E402

themes = list_themes(Path(__file__).resolve().parent.parent / "themes")
for size in ((480, 960), (1920, 462)):
    worst_ms, worst_kb = 0.0, 0.0
    for theme in themes:
        comp = Compositor(theme, *size)
        n, total, t0 = 30, 0, time.perf_counter()
        for i in range(n):
            total += len(encode_jpeg(comp.frame(i / 24, demo_values(i / 24))))
        ms = (time.perf_counter() - t0) / n * 1000
        kb = total / n / 1024
        worst_ms, worst_kb = max(worst_ms, ms), max(worst_kb, kb)
        print(f"{theme.id:22} {size[0]}x{size[1]:<4} {ms:6.1f} ms/frame  {kb:6.1f} KB/frame")
        comp.close()
    print(f"--> {size[0]}x{size[1]}: slowest {worst_ms:.1f} ms ({1000 / worst_ms:.0f} fps), largest {worst_kb:.1f} KB\n")

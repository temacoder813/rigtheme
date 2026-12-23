"""The screen's layout is worked out once and reused (Theme.widgets), and numpy runs one math thread.

Performance review, 2026-12-21: the agent drew a frame by first laying out the readouts again (0.3 to 0.4 ms a
frame), and each process held about 350 MB for numpy's per-core math threads.
"""
from __future__ import annotations

import re
from pathlib import Path

from rigtheme.theme import Theme

W, H = 1280, 480
ROOT = Path(__file__).resolve().parents[1]


def trofeo(**extra):
    data = {"schema": 1, "id": "t-cache", "name": "T", "version": 1, "lighting": {"effect": "off"},
            "screen": {"background": {"type": "generated", "generator": "solid"}, "overlay": {"layout": "gpu"}},
            "readouts": ["time", "weather", "gpu", "cpu"], **extra}
    return Theme(data)


def test_the_same_screen_reuses_its_layout():
    t = trofeo(key_color="#3060FF")
    assert t.widgets(W, H) is t.widgets(W, H)


def test_a_change_the_owner_makes_gives_a_fresh_layout():
    t = trofeo(key_color="#3060FF")
    first = t.widgets(W, H)
    t.data["readouts"] = ["time", "gpu"]                 # the agent and the app change these in place
    fewer = t.widgets(W, H)
    assert fewer is not first and fewer == Theme(t.data).widgets(W, H)
    t.data["panel_opacity"] = 75
    solid = t.widgets(W, H)
    assert solid is not fewer and solid == Theme(t.data).widgets(W, H)
    t.data["key_color"] = "#FF3030"
    red = t.widgets(W, H)
    assert red is not solid and red == Theme(t.data).widgets(W, H)
    t.data["screen"]["overlay"]["text"] = "#FFFFFF"      # an edit to the theme's own overlay
    assert t.widgets(W, H) is not red and t.widgets(W, H) == Theme(t.data).widgets(W, H)


def test_another_screen_size_gets_its_own_layout():
    t = trofeo(key_color="#3060FF")
    wide, tall = t.widgets(W, H), t.widgets(480, 960)
    assert wide != tall
    assert t.widgets(W, H) == wide


def test_hand_placed_widgets_and_none_are_untouched():
    hand = [{"type": "clock", "x": 0.5, "y": 0.5, "size": 0.2}]
    t = Theme({"schema": 1, "id": "t-hand", "name": "T",
               "screen": {"background": {"type": "generated"}, "widgets": hand}})
    assert t.widgets(W, H) is hand
    bare = Theme({"schema": 1, "id": "t-bare", "name": "T", "screen": {"background": {"type": "generated"}}})
    assert bare.widgets(W, H) == []


def _sets_one_thread_before_imports(path: Path) -> bool:
    text = path.read_text(encoding="utf-8")
    line = text.find('os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")')
    first = re.search(r"^from (rigtheme|\.)\S* import|^import (numpy|PIL)", text, re.M)
    return line != -1 and first is not None and line < first.start()


def test_the_programs_ask_numpy_for_one_math_thread_before_it_loads():
    assert _sets_one_thread_before_imports(ROOT / "phase2" / "entry.py")
    assert _sets_one_thread_before_imports(ROOT / "rigtheme" / "__main__.py")

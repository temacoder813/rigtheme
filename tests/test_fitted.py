"""Screen-sized copies of a theme's video (fitted.py, 2026-12-21 performance review)."""
from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from rigtheme import fitted, paths
from rigtheme.render import Compositor, VideoBackground, make_background
from rigtheme.theme import Theme

FFMPEG = paths.find_ffmpeg({})
pytestmark = pytest.mark.skipif(not FFMPEG, reason="no ffmpeg on this machine")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(fitted, "_failed", set())
    paths.ensure_home()
    yield tmp_path / "home"
    fitted.wait(60)


def _theme(tmp_path: Path, size="320x180", rate=12, seconds=2, focus=None, name="clip.mp4") -> Theme:
    root = tmp_path / "t"
    (root / "assets").mkdir(parents=True, exist_ok=True)
    clip = root / "assets" / name
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=size={size}:rate={rate}:duration={seconds}",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    bg = {"type": "video", "file": f"assets/{name}"}
    if focus:
        bg["focus"] = focus
    return Theme({"schema": 1, "id": "clip", "name": "Clip", "screen": {"fps": rate, "background": bg}}, root)


def _frames(path: Path) -> int:
    err = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path), "-map", "0:v", "-c", "copy", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return int(re.findall(r"frame=\s*(\d+)", err)[-1])


def _size(path: Path) -> tuple[int, int]:
    err = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr
    w, h = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", err).groups()
    return int(w), int(h)


def test_a_copy_is_made_in_the_background_and_used_next_time(tmp_path):
    theme = _theme(tmp_path, focus=[0.2, 0.5])
    src = theme.asset("assets/clip.mp4")
    first = Compositor(theme, 128, 48, FFMPEG, fitted=True)
    assert first.bg.path == src and first.bg.fitted_size is None             # nothing made yet: the original now
    assert fitted.wait(60)
    copies = list(fitted.folder().glob("*.mp4"))
    assert len(copies) == 1 and copies[0].name.endswith("-128x48.mp4")
    assert _size(copies[0]) == (128, 48) and _frames(copies[0]) == _frames(src)   # whole video, its own rate
    assert not list(fitted.folder().glob("*.part*"))
    first.bg.close()

    second = Compositor(theme, 128, 48, FFMPEG, fitted=True)
    assert second.bg.path == copies[0] and second.bg.fitted_size == (128, 48)
    assert second.frame(0.0, {}).size == (128, 48)
    second.bg.close()
    assert fitted.request(src, 128, 48, (0.2, 0.5), 1.0, FFMPEG) is False      # made already: not asked again


def test_use_never_makes_a_copy_and_picks_a_larger_one_of_the_same_shape(tmp_path):
    theme = _theme(tmp_path)
    src = theme.asset("assets/clip.mp4")
    bg = make_background(theme, 64, 24, FFMPEG, fitted="use")
    assert bg.path == src and fitted.wait(5)                                   # nothing was queued
    assert not fitted.folder().exists() or not list(fitted.folder().glob("*.mp4"))
    for size in ((128, 48), (256, 96), (128, 64)):                             # 128x64 is the wrong shape
        assert fitted.request(src, *size, ffmpeg=FFMPEG)
    assert fitted.wait(60)
    bg = make_background(theme, 64, 24, FFMPEG, fitted="use")
    assert bg.path.name.endswith("-128x48.mp4") and bg.fitted_size == (128, 48)  # the smallest that is big enough
    assert bg.frame(0.0).size == (64, 24)
    bg.close()
    assert make_background(theme, 300, 112, FFMPEG, fitted="use").path == src     # none large enough
    theme.data["screen"]["background"]["focus"] = [0.0, 0.0]                    # another crop: not that copy
    assert make_background(theme, 64, 24, FFMPEG, fitted="use").path == src


def test_a_failing_ffmpeg_falls_back_to_the_original_and_stops_trying(tmp_path, monkeypatch):
    theme = _theme(tmp_path)
    src = theme.asset("assets/clip.mp4")
    monkeypatch.setattr(fitted, "CODEC_ARGS", ["-c:v", "no-such-encoder"])      # like a build without libx264
    bg = make_background(theme, 128, 48, FFMPEG, fitted=True)
    assert bg.path == src
    assert fitted.wait(60)
    assert FFMPEG in fitted._failed and not list(fitted.folder().glob("*"))     # no copy, no leftover part
    assert fitted.request(src, 64, 24, ffmpeg=FFMPEG) is False                 # not tried again with it
    bg = make_background(theme, 128, 48, FFMPEG, fitted=True)
    assert bg.path == src and bg.frame(0.0).size == (128, 48)                  # the original still plays
    bg.close()


def test_only_real_videos_get_a_copy(tmp_path):
    assert not fitted.eligible(Path("a.gif"), 128, 48)
    assert not fitted.eligible(Path("a.png"), 128, 48)
    assert not fitted.eligible(Path("a.mp4"), 127, 48)                         # H.264 needs an even size
    assert fitted.eligible(Path("a.mp4"), 128, 48)
    assert fitted.request(Path(tmp_path / "missing.mp4"), 128, 48, ffmpeg=FFMPEG) is False


def test_trimming_keeps_the_most_recently_used(tmp_path):
    d = fitted.folder()
    d.mkdir(parents=True)
    now = time.time()
    for i in range(15):
        p = d / f"{i:020x}-128x48.mp4"
        p.write_bytes(b"x" * 100)
        os.utime(p, (now - 100 + i, now - 100 + i))
    old_part = d / "abc.123.part.mp4"
    old_part.write_bytes(b"x")
    os.utime(old_part, (now - 7200, now - 7200))
    fitted.trim()
    left = sorted(p.name for p in d.iterdir())
    assert len(left) == fitted.MAX_FILES and left[0].startswith(f"{3:020x}")   # the three oldest went
    fitted.trim(max_bytes=350)
    assert len(list(d.iterdir())) == 3


def test_fitted_false_is_unchanged(tmp_path):
    theme = _theme(tmp_path)
    src = theme.asset("assets/clip.mp4")
    assert fitted.request(src, 128, 48, ffmpeg=FFMPEG) and fitted.wait(60)    # a copy exists, but is not used
    bg = make_background(theme, 128, 48, FFMPEG)
    assert isinstance(bg, VideoBackground) and bg.path == src and bg.fitted_size is None
    assert Compositor(theme, 128, 48, FFMPEG).bg.path == src
    assert len(list(fitted.folder().glob("*.mp4"))) == 1                         # and none more asked for

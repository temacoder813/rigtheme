"""The readouts take their colours from the picture a theme shows, not from its lights (picture_colors), 2026-12-21.

The owner: "when I change the picture on a theme, the guage color doesnt change, it stays with the theme. i think
guauge colors should go with the picture since that is where the contrast is tied to"."""
from __future__ import annotations

import json
import os
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

from rigtheme import layouts, picture_colors
from rigtheme.paths import find_ffmpeg
from rigtheme.theme import Theme, ThemeError

W, H = 1280, 480


def solid(rgb, size=(640, 240)) -> Image.Image:
    return Image.new("RGB", size, rgb)


def frame(img: Image.Image) -> np.ndarray:
    return picture_colors.shown(img)


def picture_theme(folder, img: Image.Image, light="#1E6BFF", name="pic.png", **overlay):
    (folder / "assets").mkdir(parents=True, exist_ok=True)
    img.save(folder / "assets" / name)
    data = {"schema": 1, "id": "t-pic", "name": "T", "version": 1,
            "lighting": {"effect": "static", "colors": [light]},
            "screen": {"background": {"type": "image", "file": f"assets/{name}"},
                       "overlay": {"layout": "gpu", **overlay}},
            "readouts": ["time", "weather", "gpu", "cpu"]}
    (folder / "theme.json").write_text(json.dumps(data), encoding="utf-8")
    return Theme(data, folder)


def pods(theme):
    """The two dial colors and the panel fill of the Trofeo screen."""
    ws = theme.widgets(W, H)
    dials = {w["source"][:3]: w["color"] for w in ws if w["type"] == "gauge"}
    return dials, next(w for w in ws if w["type"] == "panel")["fill"]


# ---------------- what a picture's colour is ----------------
@pytest.mark.parametrize("rgb, want", [((220, 30, 30), "red"), ((30, 200, 60), "green"), ((40, 90, 255), None)])
def test_a_coloured_picture_gives_its_hue(rgb, want):
    key = picture_colors.classify([frame(solid(rgb))])
    assert key.startswith("#") and layouts.family(key) == want


@pytest.mark.parametrize("rgb", [(255, 255, 255), (128, 128, 128), (0, 0, 0), (200, 196, 190)])
def test_white_gray_black_and_washed_out_pictures_are_neutral(rgb):
    assert picture_colors.classify([frame(solid(rgb))]) == "neutral"
    assert layouts.tones("neutral") == layouts.tones("#FFFFFF")          # like a white theme: black on white
    assert layouts.pod_tones("neutral") == layouts.pod_tones(None) and layouts.gauge_colors("neutral") == layouts.MAKER


def test_a_dark_mossy_picture_is_still_green():
    """moon-cave: a dark green cave has little chroma but is plainly green."""
    assert layouts.family(picture_colors.classify([frame(solid((38, 66, 34)))])) == "green"


def test_many_colours_at_once_or_one_after_another_are_a_rainbow():
    stripes = Image.new("RGB", (600, 240))
    for i, c in enumerate([(255, 0, 0), (255, 220, 0), (0, 220, 0), (0, 200, 255), (0, 40, 255), (220, 0, 255)]):
        stripes.paste(c, (i * 100, 0, i * 100 + 100, 240))
    assert picture_colors.classify([frame(stripes)]) == "rainbow"
    # a video whose colour moves round the wheel (kaleido-bloom): each frame one hue, a different one each time
    turning = [frame(solid(c)) for c in [(255, 40, 40), (40, 255, 40), (40, 40, 255), (255, 230, 40), (230, 40, 255)]]
    assert picture_colors.classify(turning) == "rainbow"
    # ... but one that only breathes in one colour keeps it
    breathing = [frame(solid((40, 200 - 20 * i, 255))) for i in range(5)]
    assert picture_colors.classify(breathing).startswith("#")


def test_the_corners_where_the_panels_sit_count_most():
    """A green subject in the middle of a red picture: the panels sit on the red, so the key is red."""
    img = solid((210, 30, 40), (1280, 480))
    img.paste((30, 210, 60), (400, 0, 880, 480))           # the middle 3/8 of the width, top to bottom
    assert layouts.family(picture_colors.classify([frame(img)])) == "red"


# ---------------- the theme follows its picture ----------------
def test_the_dials_follow_the_picture_not_the_lights(tmp_path):
    blue_lights = picture_theme(tmp_path / "a", solid((30, 200, 60)), light="#1E6BFF")      # green picture
    assert layouts.family(blue_lights.key_color()) == "green" and blue_lights.light_color() == "#1E6BFF"
    dials, _ = pods(blue_lights)
    assert dials == {"cpu": layouts.MAKER["cpu"], "gpu": layouts.INSTEAD["gpu"]}           # off NVIDIA green
    red = picture_theme(tmp_path / "b", solid((220, 30, 30)), light="#2BD437")              # red picture, green lights
    assert pods(red)[0] == {"cpu": layouts.INSTEAD["cpu"], "gpu": layouts.MAKER["gpu"]}    # off AMD red
    # the owner's own light colour (the agent puts it in the data) moves the lights, not the readouts
    red.data["key_color"] = "#62E66C"
    assert pods(red)[0]["cpu"] == layouts.INSTEAD["cpu"]


def test_changing_the_picture_changes_the_colours(tmp_path, monkeypatch):
    """As the theme editor does it: a new picture under a new name, then theme.json saved."""
    folder = tmp_path / "t"
    theme = picture_theme(folder, solid((220, 30, 30)), light="#D10000")
    before = pods(theme)
    assert before[0]["cpu"] == layouts.INSTEAD["cpu"]
    solid((40, 90, 255)).save(folder / "assets" / "own-0a1b2c3d.jpg")
    theme.data["screen"]["background"]["file"] = "assets/own-0a1b2c3d.jpg"
    after = pods(theme)
    assert after[0] == layouts.MAKER and after[1] != before[1]                              # a blue panel now
    # the same file written over (an upload that keeps its name) is noticed too, once its size or time changes
    monkeypatch.setattr(picture_colors, "RECHECK", 0.0)
    solid((30, 200, 60)).save(folder / "assets" / "own-0a1b2c3d.jpg")
    os.utime(folder / "assets" / "own-0a1b2c3d.jpg", ns=(1, 2_000_000_000_000_000_000))
    assert pods(theme)[0]["gpu"] == layouts.INSTEAD["gpu"]


def test_the_picture_is_read_once_not_every_frame(tmp_path, monkeypatch):
    theme = picture_theme(tmp_path / "t", solid((220, 30, 30)))
    calls = []
    real = picture_colors.classify
    monkeypatch.setattr(picture_colors, "classify", lambda fr: calls.append(1) or real(fr))
    for _ in range(50):
        theme.widgets(W, H)
    again = Theme(json.loads((tmp_path / "t" / "theme.json").read_text()), tmp_path / "t")     # loaded afresh
    again.key_color()
    assert len(calls) == 1


def test_a_theme_can_pin_its_colour_and_a_generated_background_keeps_its_lights(tmp_path):
    pinned = picture_theme(tmp_path / "a", solid((220, 30, 30)), key="#2BD437")
    assert pinned.key_color() == "#2BD437" and pods(pinned)[0]["gpu"] == layouts.INSTEAD["gpu"]
    assert picture_theme(tmp_path / "b", solid((220, 30, 30)), key="neutral").key_color() == "neutral"
    with pytest.raises(ThemeError):
        picture_theme(tmp_path / "c", solid((220, 30, 30)), key="red")
    generated = Theme({"schema": 1, "id": "t-gen", "name": "T", "lighting": {"colors": ["#D10000"]},
                       "screen": {"background": {"type": "generated", "generator": "solid"}, "overlay": {"layout": "gpu"}}})
    assert generated.key_color() == "#D10000"
    gone = picture_theme(tmp_path / "d", solid((220, 30, 30)), light="#1E6BFF")
    (tmp_path / "d" / "assets" / "pic.png").unlink()
    gone.data["screen"]["background"]["file"] = "assets/missing.png"
    assert gone.key_color() == "#1E6BFF"                                                    # nothing to read: the lights


def test_a_video_is_read_across_its_length(tmp_path):
    ff = find_ffmpeg()
    if not ff:
        pytest.skip("no ffmpeg")
    path = tmp_path / "loop.mp4"
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x1EC83C:s=320x120:d=3",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    assert layouts.family(picture_colors.media_key(path, ff)) == "green"
    shutil.copy(path, tmp_path / "again.mp4")
    assert picture_colors.media_key(tmp_path / "again.mp4", None) == picture_colors.media_key(path, ff)

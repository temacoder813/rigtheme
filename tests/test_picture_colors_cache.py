"""Picture colors are worked out once and kept: grabbed frames per file, answers on disk, a background warm-up
(2026-12-21 performance review: a fresh window waited about 39 s for its theme tiles' colors)."""
from __future__ import annotations

import io
import json
import os
import subprocess
import threading
import time

import pytest
from PIL import Image

from rigtheme import picture_colors as pc
from rigtheme.paths import find_ffmpeg
from rigtheme.render import _media_seconds


@pytest.fixture(autouse=True)
def fresh():
    """Every test starts as a new program would: nothing in memory."""
    for d in (pc._CACHE, pc._FRAMES, pc._FILE_LOCKS):
        d.clear()
    pc._DISK["stamp"] = None
    yield
    for d in (pc._CACHE, pc._FRAMES, pc._FILE_LOCKS):
        d.clear()
    pc._DISK["stamp"] = None


def forget():
    """What a second program starts with: the disk, not this one's memory."""
    pc._CACHE.clear()
    pc._FRAMES.clear()
    pc._DISK["stamp"] = None


def count_runs(monkeypatch) -> list:
    calls = []
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(k.get("creationflags")) or real(*a, **k))
    return calls


@pytest.fixture
def video(tmp_path):
    ff = find_ffmpeg()
    if not ff:
        pytest.skip("no ffmpeg")
    path = tmp_path / "halves.mp4"           # red on the left, blue on the right, a test pattern in the middle
    subprocess.run([ff, "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=0xD82020:s=320x240:d=3",
                    "-f", "lavfi", "-i", "testsrc=s=320x240:d=3",
                    "-f", "lavfi", "-i", "color=c=0x2040E0:s=320x240:d=3",
                    "-filter_complex", "[0][1][2]hstack=inputs=3", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path, ff


def as_before(path, ff, focus, zoom) -> str:
    """The key as picture_colors worked it out before any cache: each grab cropped as it came out of ffmpeg."""
    secs = _media_seconds(ff, path)
    out = []
    for i in range(pc.MOMENTS):
        png = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-ss", f"{secs * (i + 0.5) / pc.MOMENTS:.2f}",
                              "-i", str(path), "-frames:v", "1", "-vf", "scale=384:-2", "-an", "-f", "image2pipe",
                              "-vcodec", "png", "-"], capture_output=True).stdout
        with Image.open(io.BytesIO(png)) as im:
            out.append(pc.shown(im, focus, zoom))
    return pc.classify(out)


SPOTS = [((0.5, 0.5), 1.0), ((0.0, 0.5), 2.5), ((1.0, 0.5), 2.5), ((0.3, 0.7), 1.4)]


def test_the_keys_are_the_same_as_without_any_cache(video):
    path, ff = video
    want = [as_before(path, ff, f, z) for f, z in SPOTS]
    assert len(set(want)) > 1                                         # the spots really differ
    assert [pc.media_key(path, ff, f, z) for f, z in SPOTS] == want   # from frames kept in memory
    forget()
    assert [pc.media_key(path, ff, f, z) for f, z in SPOTS] == want   # from disk


def test_a_new_focus_or_zoom_on_the_same_file_runs_no_ffmpeg(video, monkeypatch):
    path, ff = video
    pc.media_key(path, ff)
    calls = count_runs(monkeypatch)
    t = time.perf_counter()
    for f, z in SPOTS[1:]:
        assert pc.media_key(path, ff, f, z)
    assert calls == [] and time.perf_counter() - t < 0.5


def test_a_new_program_reads_the_answer_from_disk(video, tmp_path, monkeypatch):
    path, ff = video
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(pc, "DISK", None)                             # the real place: home / cache
    want = pc.media_key(path, ff, (0.2, 0.5), 1.8)
    assert (tmp_path / "home" / "cache" / "picture-keys.json").is_file()
    forget()
    calls = count_runs(monkeypatch)
    assert pc.media_key(path, ff, (0.2, 0.5), 1.8) == want and calls == []


def test_a_still_picture_is_kept_too(tmp_path, monkeypatch):
    pic = tmp_path / "red.png"
    Image.new("RGB", (640, 240), (220, 30, 30)).save(pic)
    want = pc.media_key(pic)
    opened = []
    real = Image.open
    monkeypatch.setattr(Image, "open", lambda *a, **k: opened.append(1) or real(*a, **k))
    assert pc.media_key(pic, None, (0.1, 0.1), 2.0) == want and opened == []
    forget()
    assert pc.media_key(pic) == want and opened == []


def test_different_files_work_in_parallel_and_one_file_once(tmp_path, monkeypatch):
    grabs = []

    def slow(path, ffmpeg, background=False):
        grabs.append(path.name)
        time.sleep(0.5)
        return [Image.new("RGB", (384, 216), (30, 200, 60))]

    monkeypatch.setattr(pc, "_video_frames", slow)
    files = []
    for name in ("a.mp4", "b.mp4"):
        (tmp_path / name).write_bytes(name.encode())
        files.append(tmp_path / name)
    asks = files + [files[0]]                                         # a.mp4 asked twice at once
    answers = [None] * len(asks)

    def ask(i):
        answers[i] = pc.media_key(asks[i], "ffmpeg")

    t = time.perf_counter()
    threads = [threading.Thread(target=ask, args=(i,)) for i in range(len(asks))]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert time.perf_counter() - t < 0.9                              # side by side, not one after the other
    assert sorted(grabs) == ["a.mp4", "b.mp4"] and len(set(answers)) == 1 and answers[0].startswith("#")


@pytest.mark.parametrize("junk", ["{not json", "[1, 2]", '{"x": 5}', ""])
def test_a_broken_cache_file_is_ignored_and_mended(tmp_path, junk):
    pc.DISK.write_text(junk, encoding="utf-8")
    pic = tmp_path / "green.png"
    Image.new("RGB", (640, 240), (30, 200, 60)).save(pic)
    assert pc.media_key(pic).startswith("#")
    assert len(json.loads(pc.DISK.read_text(encoding="utf-8"))) == 1


def test_an_unreadable_file_is_not_kept_on_disk(tmp_path):
    bad = tmp_path / "broken.mp4"
    bad.write_bytes(b"not a video")
    assert pc.media_key(bad, find_ffmpeg() or "ffmpeg-missing") is None
    assert not pc.DISK.exists()


def test_a_cache_that_cannot_be_written_still_gives_the_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "DISK", tmp_path / "a-file" / "picture-keys.json")
    (tmp_path / "a-file").write_text("in the way")                    # the folder cannot be made
    pic = tmp_path / "blue.png"
    Image.new("RGB", (640, 240), (40, 90, 255)).save(pic)
    assert pc.media_key(pic).startswith("#")


def test_the_disk_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "DISK_MAX", 3)
    pic = tmp_path / "red.png"
    Image.new("RGB", (640, 240), (220, 30, 30)).save(pic)
    for z in (1.0, 1.1, 1.2, 1.3, 1.4):
        pc.media_key(pic, None, (0.5, 0.5), z)
    kept = json.loads(pc.DISK.read_text(encoding="utf-8"))
    assert len(kept) == 3 and all(json.loads(k)[-1] in (1.2, 1.3, 1.4) for k in kept)


@pytest.mark.skipif(os.name != "nt", reason="Windows priority class")
def test_the_background_warm_up_runs_ffmpeg_below_normal_priority(video, monkeypatch):
    path, ff = video
    calls = count_runs(monkeypatch)
    pc.media_key(path, ff, background=True)
    grabs = calls[1:]                                                 # the first is the length probe
    assert len(grabs) == pc.MOMENTS and all(f & 0x00004000 and f & 0x08000000 for f in grabs)


def test_the_warm_up_walks_the_themes_and_stops_when_asked(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    for i in range(3):
        folder = tmp_path / "home" / "themes" / f"t{i}"
        (folder / "assets").mkdir(parents=True)
        Image.new("RGB", (64, 24), (200, 30 * i, 30)).save(folder / "assets" / "pic.png")
        (folder / "theme.json").write_text(json.dumps({
            "schema": 1, "id": f"t{i}", "name": "T", "lighting": {"colors": ["#FFFFFF"]},
            "screen": {"background": {"type": "image", "file": "assets/pic.png"}}}), encoding="utf-8")
    asked = []
    monkeypatch.setattr(pc, "theme_key", lambda theme, background=False: asked.append((theme.id, background)))
    stopping = threading.Event()
    th = threading.Thread(target=pc.warm_up, args=(stopping, 0.0, 600.0, 0.01), daemon=True)
    th.start()
    give_up = time.monotonic() + 5
    while len(asked) < 3 and time.monotonic() < give_up:
        time.sleep(0.01)
    assert asked == [("t0", True), ("t1", True), ("t2", True)]
    stopping.set()                                                    # now waiting out its 10 minutes
    th.join(2)
    assert not th.is_alive()

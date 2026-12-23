"""Reads a phone film of the wizard's light test, with plain arithmetic: no model, nothing learned, nothing sent
anywhere. The owner films the PC while the lights run lighting.walk_colors(mode "film"):

    all the lights of one header white (the start marker)  ->  dark  ->  one light at a time, in light order
    ->  dark  ->  all white (the end marker)

From the film this works out what hangs on that header: how many lights answer, which of them sit together as one
part, whether a part is a ring (a fan), a line (a light strip) or several lines side by side (a lit cable), and
which parts light up together because a hub repeats one signal to them. The wizard shows the answer for the owner
to confirm; it never saves anything by itself.

How: every frame is made small and grey. The picture each pixel shows most of the time (its median) is the room
with the lights dark; what a frame has over that is light from the test. The two markers are the stretches with
most of it; between them the film is cut into one slice per light, and the bright spot in a slice is where that
light is. Spots that follow each other closely are one part.
"""
from __future__ import annotations

import math
import subprocess

import numpy as np

from ..lighting import FILM_END, FILM_FLASH, FILM_GAP, FILM_STEP

SIDE = 160                 # frames are read as SIDE x SIDE grey pictures, the film's shape kept inside them
FPS = 20                   # and this many a second: four to a light
MOST_SECONDS = 75          # a longer film is read to here (the longest test runs half a minute)
_NO_WINDOW = 0x08000000 if hasattr(subprocess, "STARTUPINFO") else 0


class FilmError(ValueError):
    """The film cannot be read as a light test; the message says what to do about it."""


def frames_of(ffmpeg: str, path: str) -> np.ndarray:
    """The film as [n, SIDE, SIDE] grey frames at FPS a second (turned the way the phone was held)."""
    vf = (f"fps={FPS},scale={SIDE}:{SIDE}:force_original_aspect_ratio=decrease,"
          f"pad={SIDE}:{SIDE}:(ow-iw)/2:(oh-ih)/2:black")
    p = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(path), "-t", str(MOST_SECONDS), "-an",
                        "-vf", vf, "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                       capture_output=True, creationflags=_NO_WINDOW, timeout=300)
    n = len(p.stdout) // (SIDE * SIDE)
    if p.returncode != 0 or n < FPS * 3:
        raise FilmError("That file could not be read as a video. Film the test again and choose the new file.")
    return np.frombuffer(p.stdout[:n * SIDE * SIDE], dtype=np.uint8).reshape(n, SIDE, SIDE)


def _runs(on: np.ndarray) -> list[tuple[int, int]]:
    """[(first, one past last)] for every stretch of True."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], on.astype(np.int8), [0]))))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def _spots(img: np.ndarray, floor: float) -> list[tuple[float, float, float]]:
    """The bright spots of one slice: [(x, y, light)], brightest first. A spot is a patch of touching pixels at
    half the slice's brightest or more; a slice with nothing over `floor` has none."""
    top = float(img.max())
    if top < floor:
        return []
    hot = img >= max(floor, top * 0.5)
    seen = np.zeros_like(hot)
    out = []
    for y0, x0 in zip(*np.nonzero(hot)):
        if seen[y0, x0]:
            continue
        stack, xs, ys, ws = [(int(y0), int(x0))], [], [], []
        seen[y0, x0] = True
        while stack:
            y, x = stack.pop()
            w = float(img[y, x])
            xs.append(x * w), ys.append(y * w), ws.append(w)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < hot.shape[0] and 0 <= xx < hot.shape[1] and hot[yy, xx] and not seen[yy, xx]:
                        seen[yy, xx] = True
                        stack.append((yy, xx))
        total = sum(ws)
        out.append((sum(xs) / total, sum(ys) / total, total))
    out.sort(key=lambda s: -s[2])
    strongest = out[0][2]
    return [s for s in out if s[2] >= strongest * 0.2][:8]         # a faint one is a reflection or noise


def _shape(points: np.ndarray) -> dict:
    """What a row of spots is: {"kind": "fan" | "strip" | "cable", "lanes", "serpentine"}."""
    n = len(points)
    if n < 4:
        return {"kind": "strip", "lanes": 1, "serpentine": False}
    centred = points - points.mean(axis=0)
    values, vectors = np.linalg.eigh(np.cov(centred.T))
    long_, short = math.sqrt(max(values[1], 1e-9)), math.sqrt(max(values[0], 1e-9))
    along = centred @ vectors[:, 1]
    if short > long_ * 0.3:
        # Not a line. Seen at a slant a ring is an oval: stretched back into a circle, a ring's spots keep one
        # distance from the middle and go all the way round it.
        across = centred @ vectors[:, 0]
        x, y = along / long_, across / short
        radius = np.hypot(x, y)
        turn = np.diff(np.unwrap(np.arctan2(y, x)))
        if radius.std() < radius.mean() * 0.35 and abs(turn.sum()) > math.pi * 1.4:
            return {"kind": "fan", "lanes": 1, "serpentine": False}
    # Lines: the spots run along the long side once (a strip), or again and again side by side (a cable's light
    # guides). A new guide starts where the run turns round (wired back and forth) or leaps back to the start.
    step = np.diff(along)
    usual = float(np.median(np.abs(step))) or 1.0
    lanes, way, ways, since = 1, 0, [], 0
    for d in step:
        leap = abs(d) > usual * 3.5
        sign = 0 if abs(d) < usual * 0.35 else (1 if d > 0 else -1)
        if way == 0 and sign and not leap:
            way = sign
        turned = bool(sign) and bool(way) and sign != way and not leap
        if (leap or turned) and since >= 2:
            ways.append(way)
            lanes, since = lanes + 1, 0
            way = sign if turned else 0
        else:
            since += 1
    ways.append(way)
    if lanes == 1 or lanes > 12 or n < lanes * 3:
        return {"kind": "strip", "lanes": 1, "serpentine": False}
    back_and_forth = sum(1 for a, b in zip(ways, ways[1:]) if a and b and a != b) > (lanes - 1) / 2
    return {"kind": "cable", "lanes": lanes, "serpentine": back_and_forth}


def read_frames(frames: np.ndarray, leds: int, fps: float = FPS) -> dict:
    """What the film shows. `leds` is how many lights the test stepped through.

    {"lights": how many of them answered, "parts": [{"kind", "start", "leds", "lanes", "serpentine", "path":
    [[x, y] 0..1, in light order], "together": how many parts show these same lights}], "notes": [str]}
    """
    n = len(frames)
    if n < fps * (FILM_FLASH + FILM_GAP + 2):
        raise FilmError("The film is too short. Start filming, then press Start, and stop only after the lights have flashed a second time.")
    quiet = np.median(frames[::max(1, n // 240)], axis=0).astype(np.int16)        # the room with the test's lights dark
    over = np.clip(frames.astype(np.int16) - quiet, 0, 255).astype(np.uint8)      # what each frame has over that
    # The film's grain is read from the dark side: light only ever adds, so what falls BELOW the quiet picture is grain.
    noise = float(np.percentile(np.clip(quiet - frames[::max(1, n // 60)].astype(np.int16), 0, 255), 99.5))
    floor = max(14.0, noise * 1.5)
    lit = np.where(over > floor, over, 0).reshape(n, -1).sum(axis=1).astype(np.float64)
    most = float(np.sort(lit)[-max(3, int(fps * 0.6)):].mean())
    if most <= 0:
        raise FilmError("No lights could be seen changing in the film. Bring the phone closer, make the room darker and film the test again.")
    # The markers: every light at once, for FILM_FLASH seconds at the start and FILM_END at the end.
    marks = [(a, b) for a, b in _runs(lit > most * 0.4) if (b - a) / fps >= 0.4]
    start = next((m for m in marks if FILM_FLASH * 0.55 <= (m[1] - m[0]) / fps <= FILM_FLASH * 1.6), None)
    if start is None:
        raise FilmError("The start of the test is not in the film. Start filming before you press Start, and keep the phone still.")
    t0 = start[1] / fps                                            # the start marker goes out here
    want = t0 + FILM_GAP + FILM_STEP * leds + FILM_GAP             # and the end marker should come on here
    end = next((m for m in marks if m[0] > start[1] and abs(m[0] / fps - want) <= max(1.0, 0.06 * (want - t0))), None)
    notes = []
    scale = 1.0
    if end is not None:
        scale = (end[0] / fps - t0) / (want - t0)                  # the film's clock against the test's
    else:
        notes.append("The end of the test is not in the film, so the last lights may be missing.")
    # One slice per light: the middle half of its turn, so a slow phone or a late light does not smear into the next.
    def cut(shift: float) -> list[tuple[int, int]]:
        out = []
        for i in range(leds):
            a = t0 + shift + scale * (FILM_GAP + FILM_STEP * (i + 0.25))
            fa = int(round(a * fps))
            fb = max(fa + 1, int(round((a + scale * FILM_STEP * 0.5) * fps)))
            if fa < 0 or fb > n:
                break
            out.append((fa, fb))
        return out

    # The lights are written a few times a second, so each one comes on a little after the clock says, and the
    # start marker the clock is read from went out late by an amount of its own. The slices are moved, all
    # together, to where the frames inside each slice agree most: there every slice lies inside one light's turn.
    def agree(cuts: list[tuple[int, int]]) -> float:
        total = 0.0
        for fa, fb in cuts:
            both = over[fa:min(n, max(fb, fa + 2))].min(axis=0)
            total += float(both[both > floor].sum())
        return total / max(1, len(cuts))

    shifts = sorted((k / (2.0 * fps) for k in range(-2, 3)), key=abs)
    cuts = max((cut(sh) for sh in shifts), key=agree)              # the first of equals: the smallest move
    found = [_spots(over[fa:fb].mean(axis=0), floor) for fa, fb in cuts]
    strong = sorted(s[0][2] for s in found if s)
    if not strong:
        raise FilmError("The lights flashed, but no single light could be followed. Bring the phone closer and keep it still: lean it on something.")
    least = strong[len(strong) // 2] * 0.2                         # far below the usual spot: a reflection or a flicker
    found = [[s for s in spots if s[2] >= least] for spots in found]

    # A light caught at the very edge of its turn still shows, faintly, in its neighbour's slice. A spot sitting
    # where the slice before or after has a clearly stronger one is that same light, not one more part.
    def echo(i: int, spot: tuple[float, float, float]) -> bool:
        return any(math.dist(spot[:2], o[:2]) <= 1.5 and o[2] >= spot[2] * 1.3
                   for j in (i - 1, i + 1) if 0 <= j < len(found) for o in found[j])

    found = [[s for s in spots if not echo(i, s)] for i, spots in enumerate(found)]
    # Spots that follow each other closely are one part. A leap starts the next part (the next fan on a chain);
    # several spots in one slice are several parts lit by one signal (a hub).
    tracks: list[dict] = []
    for i, spots in enumerate(found):
        taken = set()
        for x, y, w in spots:
            best, near = None, 0.0
            for k, t in enumerate(tracks):
                if k in taken or i - t["steps"][-1] > 2:
                    continue
                pts = t["points"]
                gaps = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
                if len(gaps) >= 2:
                    usual = max(2.0, float(np.median(gaps)))
                    if len(pts) >= 5 and math.dist(pts[-1], pts[0]) <= usual * 1.4 and _shape(np.array(pts))["kind"] == "fan":
                        continue                                  # a ring that has come round: this fan is complete
                    # The next light of a part is where the last step points to, give or take: on round a ring's
                    # bend, or across to the next guide of a cable. Anything further off is another part.
                    ahead = (2 * pts[-1][0] - pts[-2][0], 2 * pts[-1][1] - pts[-2][1])
                    d, reach = math.dist((x, y), ahead), usual * 1.6
                else:
                    d, reach = math.dist((x, y), pts[-1]), SIDE * 0.14
                if d <= reach and (best is None or d < near):
                    best, near = k, d
            if best is None:
                tracks.append({"steps": [i], "points": [(x, y)]})
                taken.add(len(tracks) - 1)
            else:
                tracks[best]["steps"].append(i)
                tracks[best]["points"].append((x, y))
                taken.add(best)
    tracks = [t for t in tracks if len(t["steps"]) >= 2]
    # A cable whose guides all start at the same end leaps back for every guide: lines of one length, one right
    # after the other and side by side, are one cable.
    merged: list[dict] = []
    for t in sorted(tracks, key=lambda t: t["steps"][0]):
        last = next((m for m in merged if 0 < t["steps"][0] - m["steps"][-1] <= 2 and _beside(m, t)), None)
        if last is not None:
            last["steps"] += t["steps"]
            last["points"] += t["points"]
            last["guides"] = last.get("guides", 1) + 1
        else:
            merged.append(t)
    parts = []
    for t in merged:
        pts = np.array(t["points"], dtype=np.float64)
        shape = _shape(pts)
        if t.get("guides", 1) > 1 and shape["kind"] != "fan":
            shape = {"kind": "cable", "lanes": max(shape["lanes"], t["guides"]), "serpentine": shape["serpentine"]}
        first, last = t["steps"][0], t["steps"][-1]
        parts.append({**shape, "start": first, "leds": last - first + 1,
                      "path": [[round(x / SIDE, 4), round(y / SIDE, 4)] for x, y in t["points"]]})
    for p in parts:
        p["together"] = sum(1 for q in parts if abs(q["start"] - p["start"]) <= 1 and abs(q["leds"] - p["leds"]) <= 1)
    parts.sort(key=lambda p: (p["start"], -p["leds"]))
    answered = max((i for i, s in enumerate(found) if s), default=-1) + 1
    if answered >= leds and leds > 1:
        notes.append("Every light of the test showed, so the part may have more lights than were tested. Raise the number and film again.")
    return {"lights": answered, "parts": parts[:24], "notes": notes}


def _beside(a: dict, b: dict) -> bool:
    """Two rows of spots that are lines of about one length lying side by side."""
    if len(a["points"]) < 3 or len(b["points"]) < 3:
        return False
    per = len(a["points"]) / a.get("guides", 1)
    if abs(per - len(b["points"])) > max(1.0, per * 0.25):
        return False
    pa, pb = np.array(a["points"][-int(round(per)):], dtype=np.float64), np.array(b["points"], dtype=np.float64)

    def line(p):
        c = p - p.mean(axis=0)
        values, vectors = np.linalg.eigh(np.cov(c.T))
        return math.sqrt(max(values[1], 1e-9)), math.sqrt(max(values[0], 1e-9)), vectors[:, 1]
    la, sa, va = line(pa)
    lb, sb, vb = line(pb)
    if sa > la * 0.3 or sb > lb * 0.3 or abs(float(va @ vb)) < 0.9:
        return False                                              # not lines, or not lying the same way
    return math.dist(pa.mean(axis=0), pb.mean(axis=0)) < max(la, lb) * 1.2


def read(ffmpeg: str, path: str, leds: int) -> dict:
    """What a film of the test shows (see read_frames). Raises FilmError with words for the owner."""
    if not ffmpeg:
        raise FilmError("This PC has no video reader installed, so a film cannot be read here. Count the lights in the wizard instead.")
    return read_frames(frames_of(ffmpeg, path), max(1, int(leds)))

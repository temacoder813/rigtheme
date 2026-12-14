"""Turn a piece of stock footage into a theme background: a seamless loop, graded, with an optional brightness
swell that keeps time with the fan lights.

    python tools/make_video_loop.py clip.mp4 themes/my-theme/assets/loop.mp4 --seconds 12 --mono --swell 0.05

The loop is seamless because its first `--fade` seconds are the clip's tail cross-fading into its head, so the
last frame runs straight into the first. Works best on a locked-off shot.

The swell uses the same pulse as the `snowfall` lighting effect (rigtheme.render.pulse_shape), one pulse every
`--pulse-seconds`, a whole number of pulses per loop.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rigtheme import paths                      # noqa: E402
from rigtheme.render import snow_pulses         # noqa: E402


def loop_filter(start: float, seconds: float, fade: float, fps: float, mono: bool, contrast: float,
                brightness: float, swell: float, pulse_seconds: float) -> str:
    """The ffmpeg filter graph. Output label is [out]."""
    grade = []
    if mono:
        grade.append("hue=s=0")
    period = seconds / snow_pulses(seconds, pulse_seconds)
    # pulse_shape(x): a quick swell (sin squared) for 18% of the period, then an exponential fade.
    x = f"mod(t/{period:g},1)"
    pulse = f"if(lt({x},0.18),pow(sin(PI*{x}/0.36),2),exp(-({x}-0.18)/0.22))"
    grade.append(f"eq=contrast={contrast:g}:brightness='{brightness:g}+{swell:g}*{pulse}':eval=frame")
    return (
        f"[0:v]trim=start={start:g}:duration={seconds + fade:g},setpts=PTS-STARTPTS,fps={fps:g},format=yuv420p,"
        f"split=3[a][b][c];"
        f"[a]trim=start={seconds:g}:duration={fade:g},setpts=PTS-STARTPTS[tail];"
        f"[b]trim=start=0:duration={fade:g},setpts=PTS-STARTPTS[head];"
        f"[c]trim=start={fade:g}:duration={seconds - fade:g},setpts=PTS-STARTPTS[body];"
        f"[tail][head]xfade=transition=fade:duration={fade:g}:offset=0[blend];"
        f"[blend][body]concat=n=2:v=1:a=0,{','.join(grade)}[out]"
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--start", type=float, default=0.0, help="where in the clip the loop begins, seconds")
    ap.add_argument("--seconds", type=float, default=12.0, help="loop length")
    ap.add_argument("--fade", type=float, default=1.5, help="cross-fade that hides the join")
    ap.add_argument("--fps", type=float, default=24.0)
    ap.add_argument("--mono", action="store_true", help="remove all colour")
    ap.add_argument("--contrast", type=float, default=1.0)
    ap.add_argument("--brightness", type=float, default=0.0, help="-1..1, added to every frame")
    ap.add_argument("--swell", type=float, default=0.0, help="extra brightness at the top of each pulse")
    ap.add_argument("--pulse-seconds", type=float, default=4.0)
    ap.add_argument("--crf", type=int, default=23)
    a = ap.parse_args()
    ffmpeg = paths.find_ffmpeg()
    if not ffmpeg:
        print("ffmpeg was not found")
        return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    graph = loop_filter(a.start, a.seconds, a.fade, a.fps, a.mono, a.contrast, a.brightness, a.swell, a.pulse_seconds)
    subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(a.src), "-filter_complex", graph,
                    "-map", "[out]", "-c:v", "libx264", "-preset", "slow", "-crf", str(a.crf), "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", "-an", str(a.out)], check=True)
    print(f"{a.out}: {a.out.stat().st_size:,} bytes, {a.seconds:g} s loop, "
          f"{snow_pulses(a.seconds, a.pulse_seconds)} pulse(s) per loop")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

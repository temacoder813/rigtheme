"""Reads the named colors, the rotation order and the light frames out of 0.3.2 (specs/4).

reference.py starts this file with 0.3.2's own Python, as `python -P old_program.py <export of the pinned commit>`,
and reads the one JSON object it prints. It uses only the standard library and imports nothing from the new rigtheme:
both programs are called rigtheme, so one would hide the other. The read_ functions take 0.3.2's modules as arguments.
"""
from __future__ import annotations

import importlib
import itertools
import json
import sys
from typing import Any

STEPS = 300
SKIPPED = ("ufo-city", "moon-cave", "skull-emblem-red", "sunset-shore")   # two looks have nothing left
EFFECTS = ("off", "static", "breathing", "pulse", "rotate", "cycle", "rainbow", "gradient", "wave", "meadow",
           "chase", "sparkle", "snowfall", "stream", "stream2", "streamout", "screen")
ROLES = ("fans", "strip")
LIGHTS = (1, 5, 12, 36)
SPEEDS = (0, 0.3, 1)
TIMES = (0, 0.4, 1.7, 5, 12.3)
COLORS = ("#FF0000", "#0004FF")


class StateLostError(Exception):
    """0.3.2 did not keep what a rotation step wrote: it reads a state file it cannot open as empty, silently."""


def read_colors(looks: Any) -> dict[str, Any]:
    """The named looks and the replaced colors of 0.3.2's looks module, as they are."""
    return {"looks": looks.DEFAULT_LOOKS, "replaced": looks.RETIRED}


def read_rotation(looks: Any) -> dict[str, Any]:
    """The theme after each step of every rotation run; None for a step that changes nothing."""
    runs = []
    for name, themes, start in _planned_runs(looks):
        looks.paths.write_json(looks.paths.home() / "state.json", start)
        rows = looks.looks(themes, start)
        steps = [_step(looks, rows, f"run {name} step {number}") for number in range(1, STEPS + 1)]
        runs.append({"name": name, "start": start, "themes": themes, "steps": steps})
    return {"runs": runs}


def read_lights(lighting: Any) -> dict[str, Any]:
    """Every light frame, one RRGGBB per light, nested effect, role, lights, speed, time."""
    frames = []
    for effect, role, lights, speed, time in itertools.product(EFFECTS, ROLES, LIGHTS, SPEEDS, TIMES):
        spec = {"effect": effect, "colors": list(COLORS), "speed": speed, "_role": role}
        shown = lighting.render_effect(spec, lights, time)
        frames.append({"effect": effect, "role": role, "lights": lights, "speed": speed, "time": time,
                       "colors": "".join(f"{red:02X}{green:02X}{blue:02X}" for red, green, blue in shown)})
    return {"frames": frames}


def _planned_runs(looks: Any) -> list[tuple[str, list[str], dict[str, Any]]]:
    """(name, installed themes in DEFAULT_LOOKS order, start state) of each rotation run."""
    every = list(dict.fromkeys(theme for row in looks.DEFAULT_LOOKS for theme in row["themes"]))
    green = next(row["themes"] for row in looks.DEFAULT_LOOKS if row["id"] == "green")
    return [("everything", every, {}),
            ("some taken out", every, {"rotation_skip": list(SKIPPED)}),
            ("one look", [theme for theme in every if theme in green], {}),
            ("one theme", [theme for theme in every if theme == "gold-vortex"], {}),
            ("nothing", [], {})]


def _step(looks: Any, rows: list[dict[str, Any]], where: str) -> str | None:
    """One step of the rotation as 0.3.2's agent takes it, read afresh from the state each time."""
    active = looks.paths.get_state().get("active_theme") or ""
    last = looks.rotation_at()
    stamps = looks.played()
    theme = looks.next_theme(active, rows, last, stamps)
    if theme is None:
        return None
    looks.step_rotation(theme, rows)
    if looks.paths.get_state().get("active_theme") != theme or not stamps.keys() <= looks.played().keys():
        raise StateLostError(f"the state was lost at {where}")
    return theme


def main(argv: list[str]) -> int:
    """Print what the export at argv[0] does, as one JSON object."""
    sys.path.insert(0, argv[0])
    looks = importlib.import_module("rigtheme.looks")
    lighting = importlib.import_module("rigtheme.lighting")
    print(json.dumps({"colors": read_colors(looks), "rotation": read_rotation(looks),
                      "lights": read_lights(lighting)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""The rotation: which video comes next, and when its timer says to step."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from rigtheme.core.errors import RigThemeError
from rigtheme.core.looks import OfferedLook

_SHORTEST_SECONDS: Final = 10
_LONGEST_SECONDS: Final = 86_400    # a day
_NEVER_PLAYED: Final = -1           # below every stamp


class RotationError(RigThemeError):
    """A time between steps outside 10 seconds to a day."""


@dataclass(frozen=True, slots=True)
class RotationSettings:
    """Whether the rotation is on, and the seconds between its steps."""

    on: bool = False
    seconds: int = 60

    def __post_init__(self) -> None:
        if not _SHORTEST_SECONDS <= self.seconds <= _LONGEST_SECONDS:
            raise RotationError(
                f"rotation seconds {self.seconds}: not within {_SHORTEST_SECONDS} to {_LONGEST_SECONDS}")

    @classmethod
    def held(cls, on: bool, seconds: int) -> RotationSettings:
        """Settings with `seconds` brought inside the limits."""
        return cls(on, min(max(seconds, _SHORTEST_SECONDS), _LONGEST_SECONDS))


@dataclass(frozen=True, slots=True)
class RotationTimer:
    """What the count was started for, and when."""

    on: bool
    active: str | None
    since: float    # seconds of a clock that does not follow the wall clock


def next_theme(active: str | None, looks: Sequence[OfferedLook], played: Mapping[str, int]) -> str | None:
    """The video a step goes to from `active`, or None when no color has another one in the rotation."""
    home = _home_of(active, looks)
    first = 0 if home is None else home + 1    # so the home color comes last
    for offset in range(len(looks)):
        index = (first + offset) % len(looks)
        candidates = [video for video in looks[index].rotating
                      if video != active and _home_of(video, looks) == index]
        if candidates:
            return min(candidates, key=lambda video: played.get(video, _NEVER_PLAYED))
    return None


def stamp_step(active: str | None, chosen: str, looks: Sequence[OfferedLook],
               played: Mapping[str, int]) -> dict[str, int]:
    """The playing history after the step from `active` to `chosen`: the higher the stamp, the later played."""
    stamps = {video: stamp for video, stamp in played.items() if _home_of(video, looks) is not None}
    now = max(played.values(), default=0)
    for video in (active, chosen):
        if video is not None and _home_of(video, looks) is not None:
            now += 1
            stamps[video] = now
    return stamps


def tick(timer: RotationTimer | None, now: float, settings: RotationSettings,
         active: str | None) -> tuple[RotationTimer, bool]:
    """The timer to keep, and whether to step now; `timer` is None before the first tick."""
    if timer is None or timer.on != settings.on or timer.active != active or now < timer.since:
        return RotationTimer(settings.on, active, now), False
    if settings.on and now - timer.since >= settings.seconds:
        return RotationTimer(settings.on, active, now), True
    return timer, False


def _home_of(video: str | None, looks: Sequence[OfferedLook]) -> int | None:
    # the first color that lists a video is the one it belongs to
    return next((index for index, offered in enumerate(looks) if video in offered.themes), None)

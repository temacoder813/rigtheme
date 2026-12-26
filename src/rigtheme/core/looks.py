"""The named colors, and what each one offers on this PC."""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, overload

from rigtheme.core.color import RAINBOW, Color, LightColor, parse_color, parse_light_color
from rigtheme.core.errors import RigThemeError


class LookDataError(RigThemeError):
    """A named color without an id, a name or a theme."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Look:
    """A named color: the light it sets and the themes that go with it, in their order."""

    id: str
    name: str
    color: LightColor
    themes: tuple[str, ...]

    def __post_init__(self) -> None:
        if not (self.id and self.name and self.themes):
            raise LookDataError("a look needs an id, a name and at least one theme")


@dataclass(frozen=True, slots=True)
class OfferedLook:
    """A named color as this PC offers it."""

    look: Look
    themes: tuple[str, ...]      # installed, and not too heavy for this screen
    rotating: tuple[str, ...]    # those of them left in the rotation


# The owner's own values, as 0.3.2 has them: none are changed without them.
DEFAULT_LOOKS: Final[tuple[Look, ...]] = (
    Look(id="green", name="Light green", color=parse_light_color("#19E62E"), themes=(
        "ufo-city", "moon-cave", "turquoise-coast", "storm-coast-green", "kelp-school-green", "fish-school-green",
        "aurora-ribbons-green", "aurora-peak-green", "particle-orb-green")),
    Look(id="rich-green", name="Emerald green", color=parse_light_color("#009E10"), themes=(
        "ufo-city-rich-green", "moon-cave-rich-green", "evergreen-sun", "synthwave-green", "kelp-school-rich-green",
        "fish-school-rich-green", "aurora-ribbons-rich-green", "aurora-peak-rich-green", "particle-orb-rich-green")),
    Look(id="white", name="White", color=parse_light_color("#FFFFFF"), themes=(
        "dragon-oath", "dragon-summit", "ink-dragons", "snowfall-forest", "hidden-cove", "storm-coast-white",
        "ice-dragon-white", "k2-summit-white", "crochet-lace")),
    Look(id="cyan", name="Light blue", color=parse_light_color("#0B9DFF"), themes=(
        "prism-eye", "rain-gaze", "ghost-isle-cyan", "ocean-worlds", "storm-coast-cyan", "ice-dragon-cyan",
        "kelp-school-cyan", "fish-school-cyan", "k2-summit-cyan")),
    Look(id="blue", name="Blue", color=parse_light_color("#0004FF"), themes=(
        "hyperspace", "moon-tide", "blade-gaze", "blossom-falls", "ghost-isle-blue", "synthwave-blue",
        "skull-emblem-blue")),
    Look(id="red", name="Red", color=parse_light_color("#FF0000"), themes=("skull-emblem-red",)),
    Look(id="orange", name="Orange", color=parse_light_color("#FF8200"), themes=("sunset-shore",)),
    Look(id="purple", name="Purple", color=parse_light_color("#DD00FF"), themes=(
        "amethyst-glow", "synthwave-purple", "astro-skull")),
    Look(id="gold", name="Gold", color=parse_light_color("#FF4500"), themes=(
        "gold-vortex", "event-horizon", "amber-gems-gold")),
    Look(id="yellow", name="Yellow", color=parse_light_color("#FFC200"), themes=("amber-gems-yellow",)),
    Look(id="pink", name="Light pink", color=parse_light_color("#FF2B84"), themes=(
        "pink-bokeh", "anime-fest-light")),
    Look(id="rich-pink", name="Rich pink", color=parse_light_color("#F00061"), themes=(
        "pink-nebula", "anime-fest-rich")),
    Look(id="rgb", name="RGB color cycle", color=RAINBOW, themes=(
        "glow-bloom", "aurora-trees", "kaleidoscope", "kaleido-bloom")),
)

REPLACED: Final[Mapping[Color, Color]] = MappingProxyType({
    parse_color("#F55F00"): parse_color("#FF4500"),
    parse_color("#FF09FC"): parse_color("#DD00FF"),
    parse_color("#FF7A1A"): parse_color("#FF8200"),
})


@overload
def current_color(color: Color) -> Color: ...
@overload
def current_color(color: LightColor) -> LightColor: ...
def current_color(color: LightColor) -> LightColor:
    """The color that replaces `color`, or `color` itself when nothing does."""
    return REPLACED.get(color, color) if isinstance(color, Color) else color


def offered_looks(looks: Sequence[Look], *, installed: Collection[str], too_heavy: Collection[str],
                  taken_out: Collection[str]) -> tuple[OfferedLook, ...]:
    """The looks with a theme to show on this PC, in the order given."""
    offered: list[OfferedLook] = []
    for look in looks:
        listed = dict.fromkeys(look.themes)      # one listed twice keeps its first place
        themes = tuple(theme for theme in listed if theme in installed and theme not in too_heavy)
        if themes:
            rotating = tuple(theme for theme in themes if theme not in taken_out)
            offered.append(OfferedLook(look, themes, rotating))
    return tuple(offered)


def pick(offered: OfferedLook, active: str | None) -> str:
    """The theme that pressing this color shows while `active` is showing."""
    videos = offered.rotating or offered.themes      # all taken out: the color still steps through its own
    if active in videos:
        return videos[(videos.index(active) + 1) % len(videos)]
    if active in offered.themes:                     # taken out: carry on from its place
        later = offered.themes[offered.themes.index(active) + 1:]
        return next((theme for theme in later if theme in videos), videos[0])
    return videos[0]

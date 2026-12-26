"""config.json: format 1, read value by value, and the way to it from 0.3.x's file, which has no format number."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Final

from rigtheme.core.document import DocumentError, Fields, JsonObject, Problem, or_default, unknown_key, upgrade
from rigtheme.core.looks import Look
from rigtheme.core.looks_format import look_document, looks_from_0, read_looks

CONFIG_FORMAT: Final = 1

_LEFT_BEHIND: Final = ("hub_url", "hub_token")     # of the separate theme library, which ships with the program now
_LONGEST_HOST: Final = 255
_MOST_PORT: Final = 65_535
_MOST_FPS: Final = 120
_ADDRESS_STARTS: Final = ("http://", "https://")


@dataclass(frozen=True, slots=True, kw_only=True)
class Config:
    """What the builder sets for a PC; what is not said is as 0.3.2 had it."""

    openrgb_host: str = "127.0.0.1"
    openrgb_port: int = 6742
    lhm_url: str = ""                          # LibreHardwareMonitor's web server
    ffmpeg: str = ""                           # empty: look next to the app, then on PATH
    lighting_fps: float = 30.0
    companions: bool = True                    # look after the cooler programs RigTheme does not replace
    looks: tuple[Look, ...] = ()


@dataclass(frozen=True, slots=True)
class ReadConfig:
    """A config, and what was dropped or defaulted on the way to it."""

    config: Config
    problems: tuple[Problem, ...]


def read_config(document: object) -> ReadConfig:
    """The config of a parsed config.json; a bad value takes its default, with a Problem.

    DocumentError when it is no object or has no usable format number; NewerFormatError when it is newer.
    """
    upgraded, dropped = upgrade(document, first=0, steps=(_from_0_to_1,))
    fields = Fields(upgraded)
    fields.skip("schema")
    problems = list(dropped)
    unset = Config()
    config = Config(
        openrgb_host=_if_there(fields, "openrgb_host", partial(fields.text, "openrgb_host", most=_LONGEST_HOST),
                               default=unset.openrgb_host, problems=problems),
        openrgb_port=_if_there(fields, "openrgb_port", partial(fields.whole, "openrgb_port", 1, _MOST_PORT),
                               default=unset.openrgb_port, problems=problems),
        lhm_url=_if_there(fields, "lhm_url", partial(_read_address, fields, "lhm_url"),
                          default=unset.lhm_url, problems=problems),
        ffmpeg=_if_there(fields, "ffmpeg", partial(fields.words, "ffmpeg"),
                         default=unset.ffmpeg, problems=problems),
        lighting_fps=_if_there(fields, "lighting_fps", partial(fields.number, "lighting_fps", 1, _MOST_FPS),
                               default=unset.lighting_fps, problems=problems),
        companions=_if_there(fields, "companions", partial(fields.flag, "companions"),
                             default=unset.companions, problems=problems),
        looks=read_looks(fields, problems),
    )
    problems.extend(unknown_key(path) for path in fields.unread())
    return ReadConfig(config, tuple(problems))


def config_document(config: Config) -> JsonObject:
    """The config as a format 1 config.json, which read_config reads back."""
    looks = [look_document(look) for look in config.looks]
    return {
        "schema": CONFIG_FORMAT, "openrgb_host": config.openrgb_host, "openrgb_port": config.openrgb_port,
        "lhm_url": config.lhm_url, "ffmpeg": config.ffmpeg, "lighting_fps": config.lighting_fps,
        "companions": config.companions, **({"looks": looks} if looks else {}),
    }


def _from_0_to_1(document: JsonObject) -> tuple[JsonObject, tuple[Problem, ...]]:
    kept = {key: value for key, value in document.items() if key not in _LEFT_BEHIND}
    return looks_from_0(kept), ()


def _if_there[T](fields: Fields, key: str, read: Callable[[], T], *, default: T, problems: list[Problem]) -> T:
    """`default` without a word when `key` is not there, else read()'s value or `default` with a Problem."""
    return or_default(read, default, problems) if fields.has(key) else default


def _read_address(fields: Fields, key: str) -> str:
    address = fields.words(key)
    if address and not address.startswith(_ADDRESS_STARTS):
        raise DocumentError(fields.at(key), "nothing, or an address starting with http:// or https://")
    return address

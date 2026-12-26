"""Colors are read from #RRGGBB in any case and written in capitals (S1-AC-002)."""
import pytest
from hypothesis import given
from hypothesis import strategies as st

from rigtheme.core.color import (
    RAINBOW,
    Color,
    ColorError,
    Tint,
    light_color_text,
    parse_color,
    parse_light_color,
    parse_tint,
)

CHANNEL = st.integers(0, 255)
NOT_A_COLOR = "not a #RRGGBB color"
NOT_A_TINT = "not a #RRGGBB or #RRGGBBAA color"


@given(CHANNEL, CHANNEL, CHANNEL, CHANNEL)
def test_colors_round_trip(red, green, blue, alpha):
    color, tint = Color(red, green, blue), Tint(Color(red, green, blue), alpha)
    assert parse_color(color.hex.lower()) == color
    assert parse_tint(tint.hex.lower()) == tint
    assert len(tint.hex) == (7 if alpha == 255 else 9)
    assert parse_light_color(light_color_text(color)) == color
    assert color.hex == color.hex.upper() and tint.hex == tint.hex.upper()


def test_written_in_capitals():
    assert parse_color("#0b9dff").hex == "#0B9DFF"
    assert parse_tint("#0b9dff80").hex == "#0B9DFF80"
    assert parse_tint("#0b9dffff").hex == "#0B9DFF"
    assert parse_light_color("RainBow") == RAINBOW
    assert light_color_text(RAINBOW) == "rainbow"


@pytest.mark.parametrize(("parse", "message"), [
    (parse_color, NOT_A_COLOR), (parse_tint, NOT_A_TINT), (parse_light_color, NOT_A_COLOR),
], ids=["color", "tint", "light"])
@pytest.mark.parametrize("text", [
    "0B9DFF", "#FFF", "#0B9DFG", "", "#0B9DFF0", "#0B9DFF\n", "#\uff10B9DFF",
], ids=["no-hash", "short", "not-hex", "empty", "seven", "newline", "wide-digit"])
def test_other_texts_are_refused(parse, message, text):
    with pytest.raises(ColorError) as refused:
        parse(text)
    assert str(refused.value) == message


def test_only_a_tint_takes_an_opacity():
    for parse in (parse_color, parse_light_color):
        with pytest.raises(ColorError):
            parse("#0B9DFF80")


@pytest.mark.parametrize("build", [
    lambda: Color(256, 0, 0), lambda: Color(0, -1, 0), lambda: Color(0, 0, 256),
    lambda: Tint(Color(0, 0, 0), 256), lambda: Tint(Color(0, 0, 0), -1),
], ids=["red-high", "green-low", "blue-high", "alpha-high", "alpha-low"])
def test_a_channel_out_of_range_is_refused(build):
    with pytest.raises(ColorError):
        build()

"""Shared test setup."""
import pytest

from rigtheme import picture_colors


@pytest.fixture(autouse=True)
def _picture_keys_on_disk_stay_in_the_test(tmp_path, monkeypatch):
    """picture_colors keeps the keys it works out on disk (2026-12-21). Many tests load themes without setting
    RIGTHEME_HOME, which would leave that file in the PC's real RigTheme folder: keep it in the test's own."""
    monkeypatch.setattr(picture_colors, "DISK", tmp_path / "picture-keys.json")

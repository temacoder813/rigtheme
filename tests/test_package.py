"""The package and its metadata agree on what they are."""

import tomllib
from pathlib import Path

import rigtheme

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def test_version_matches_the_package_metadata():
    metadata = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))

    assert rigtheme.__version__ == metadata["project"]["version"]

"""One root for every error raised on purpose (S1-AC-001)."""
import pytest

from rigtheme.core.color import ColorError
from rigtheme.core.document import DocumentError, NewerFormatError
from rigtheme.core.errors import RigThemeError
from rigtheme.devtools.reference import ReferenceRunError


def test_errors_have_one_root():
    for error in (ColorError, DocumentError, NewerFormatError, ReferenceRunError):
        assert issubclass(error, RigThemeError)
    wrong = DocumentError("own_parts[2].leds", "a list")
    assert (wrong.path, wrong.expected) == ("own_parts[2].leds", "a list")
    assert str(wrong) == "own_parts[2].leds: expected a list"
    newer = NewerFormatError(3, 2)
    assert (newer.found, newer.newest, newer.path, newer.expected) == (3, 2, "schema", "format 2 or older")
    assert str(newer) == "made by a newer version (format 3; this one reads up to 2)"
    with pytest.raises(RigThemeError):
        raise newer

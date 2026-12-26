"""Versioned documents are upgraded step by step and read strictly (S1-AC-003, S1-AC-004)."""
import copy

import pytest
from hypothesis import given
from hypothesis import strategies as st

from rigtheme.core.color import parse_color
from rigtheme.core.document import (
    DocumentError,
    Fields,
    NewerFormatError,
    Problem,
    names_nothing,
    no_longer_used,
    or_default,
    over_limit,
    twice,
    unknown_key,
    unusable,
    upgrade,
)


def _step(name):
    def step(document):
        document["done"].append(name)
        document["seen"].append(document["schema"])
        return document, (Problem(name, "not known; left out"),)
    return step


STEPS = (_step("one"), _step("two"))


def _nested(depth):
    value: list[object] = []
    for _ in range(depth):
        value = [value]
    return value


@pytest.mark.parametrize(("given_keys", "first", "done", "schema"), [
    ({}, 0, ["one", "two"], 2),
    ({"schema": 0}, 0, ["one", "two"], 2),
    ({"schema": 1}, 0, ["two"], 2),
    ({"schema": 1.0}, 0, ["two"], 2),
    ({"schema": 2}, 0, [], 2),
    ({}, 1, ["one", "two"], 3),
], ids=["no-schema", "first", "middle", "whole-float", "newest", "first-is-one"])
def test_upgrade_runs_each_step_once(given_keys, first, done, schema):
    document = {**given_keys, "done": [], "seen": []}
    before = copy.deepcopy(document)
    upgraded, problems = upgrade(document, first=first, steps=STEPS)
    assert (upgraded["done"], upgraded["schema"]) == (done, schema)
    assert upgraded["seen"] == list(range(schema - len(done), schema))    # each step saw the format it takes
    assert [problem.path for problem in problems] == done
    assert document == before


@pytest.mark.parametrize(("document", "path", "expected"), [
    ({"schema": 3}, "schema", "format 2 or older"),
    ({"schema": -1}, "schema", "a whole number of at least 0"),
    ({"schema": None}, "schema", "a whole number of at least 0"),
    ({"schema": True}, "schema", "a whole number of at least 0"),
    ({"schema": 1.5}, "schema", "a whole number of at least 0"),
    ([], "the file", "an object"),
], ids=["newer", "below-first", "null", "bool", "fraction", "not-an-object"])
def test_upgrade_refuses(document, path, expected):
    before = copy.deepcopy(document)
    with pytest.raises(DocumentError) as refused:
        upgrade(document, first=0, steps=STEPS)
    assert (refused.value.path, refused.value.expected) == (path, expected)
    assert document == before


def test_upgrade_names_both_formats_of_a_newer_document():
    with pytest.raises(NewerFormatError) as newer:
        upgrade({"schema": 3}, first=0, steps=STEPS)
    assert (newer.value.found, newer.value.newest) == (3, 2)


@pytest.mark.parametrize("steps", [STEPS, ()], ids=["with-steps", "no-step"])
def test_upgrade_refuses_deep_nesting(steps):
    with pytest.raises(DocumentError) as refused:
        upgrade({"deep": _nested(5000)}, first=0, steps=steps)
    assert str(refused.value) == "the file: expected less nesting"


def test_a_failing_step_leaves_the_document_as_it_was():
    def failing(document):
        document["parts"][0]["name"] = "changed"
        raise DocumentError("parts[0]", "a part")

    document = {"parts": [{"name": "fan"}]}
    with pytest.raises(DocumentError):
        upgrade(document, first=0, steps=(failing,))
    assert document == {"parts": [{"name": "fan"}]}


@pytest.mark.parametrize(("entry", "text"), [
    (False, "expected a list; the default is used"),
    (True, "expected a list; left out"),
], ids=["value", "entry"])
def test_an_unusable_value_takes_the_default(entry, text):
    problems: list[Problem] = []
    fields = Fields({"leds": 1}, "own_parts[2]")
    assert or_default(lambda: fields.items("leds"), [], problems, entry=entry) == []
    assert problems == [Problem("own_parts[2].leds", text)]
    assert or_default(lambda: 5, 0, problems) == 5
    assert len(problems) == 1


def test_a_value_is_defaulted_unless_it_is_an_entry():
    problems: list[Problem] = []
    assert or_default(lambda: Fields({}).flag("on"), True, problems) is True
    assert problems == [Problem("on", "expected yes or no; the default is used")]


@pytest.mark.parametrize(("problem", "text"), [
    (unusable("a.b", "a list", entry=False), "expected a list; the default is used"),
    (unusable("a.b", "a list", entry=True), "expected a list; left out"),
    (unknown_key("a.b"), "not known; left out"),
    (no_longer_used("a.b"), "no longer used; left out"),
    (twice("a.b"), "there twice; left out"),
    (over_limit("a.b", 8), "more than 8; left out"),
    (names_nothing("a.b"), "names nothing that is saved; left out"),
], ids=["default", "entry", "unknown", "unused", "twice", "over", "nothing"])
def test_each_problem_has_its_words(problem, text):
    assert problem == Problem("a.b", text)


def test_a_newer_format_takes_no_default():
    def read():
        raise NewerFormatError(3, 2)

    problems: list[Problem] = []
    with pytest.raises(NewerFormatError):
        or_default(read, None, problems)
    assert problems == []


# (read, the values it refuses beside missing and null, the words for what was expected)
REFUSALS = {
    "text": (lambda f: f.text("k"), ["", "  ", 1], "text"),
    "text-most": (lambda f: f.text("k", most=3), ["four"], "text of at most 3 characters"),
    "words": (lambda f: f.words("k"), [1], "text"),
    "words-most": (lambda f: f.words("k", most=3), ["four"], "text of at most 3 characters"),
    "number": (lambda f: f.number("k", 0, 1), [True, "1", -0.1, 1.1, float("nan"), float("inf"), 10**400],
               "a number from 0 to 1"),
    "number-unbounded": (lambda f: f.number("k", float("-inf"), float("inf")), [float("inf"), float("-inf"), 10**400],
                         "a number from -inf to inf"),
    "whole": (lambda f: f.whole("k", 1, 5), [True, 2.5, "3", 0, 6, float("nan"), float("inf")],
              "a whole number from 1 to 5"),
    "number-at-least": (lambda f: f.number("k", 0), [-0.1, float("inf"), 10**400], "a number of at least 0"),
    "number-above": (lambda f: f.number("k", 0, above=True), [0, -1], "a number above 0"),
    "number-above-up-to": (lambda f: f.number("k", 0, 1, above=True), [0, 1.1], "a number above 0, up to 1"),
    "whole-at-least": (lambda f: f.whole("k", 1), [0, 1.5], "a whole number of at least 1"),
    "entries": (lambda f: f.entries("k"), [{}, "a"], "a list"),
    "flag": (lambda f: f.flag("k"), [0, "yes"], "yes or no"),
    "choice": (lambda f: f.choice("k", ("dark", "light")), ["blue", ["dark"]], "one of: dark, light"),
    "items": (lambda f: f.items("k"), [{}, "a"], "a list"),
    "section": (lambda f: f.section("k"), [[], "a"], "an object"),
    "value": (lambda f: f.value("k"), [], "a value"),
    "parsed": (lambda f: f.parsed("k", parse_color), [1], "text"),
    "parsed-refusal": (lambda f: f.parsed("k", parse_color), ["red"], None),
}
MISSING = object()


@pytest.mark.parametrize("name", REFUSALS)
def test_fields_refuse_what_does_not_fit(name):
    read, values, words = REFUSALS[name]
    for value in [MISSING, None, *values]:
        fields = Fields({} if value is MISSING else {"k": value})
        with pytest.raises(DocumentError) as refused:
            read(fields)
        expected = words or ("text" if value in (MISSING, None) else "not a #RRGGBB color")
        assert (refused.value.path, refused.value.expected) == ("k", expected), value
        assert fields.unread() == []


@pytest.mark.parametrize(("read", "value", "result"), [
    (lambda f: f.text("k", most=3), "abc", "abc"),
    (lambda f: f.words("k"), "", ""),
    (lambda f: f.number("k", 0, 1), 0, 0.0),
    (lambda f: f.number("k", 0, 1), 1, 1.0),
    (lambda f: f.whole("k", 1, 5), 3.0, 3),
    (lambda f: f.whole("k", 1, 5), 1, 1),
    (lambda f: f.whole("k", 1, 5), 5, 5),
    (lambda f: f.whole("k", 1), 10**20, 10**20),
    (lambda f: f.number("k", 0), 0, 0.0),
    (lambda f: f.number("k", 0, above=True), 0.1, 0.1),
    (lambda f: f.number("k", 0, 1, above=True), 1, 1.0),
    (lambda f: f.entries("k").keys(), ["a", "b"], ["0", "1"]),
    (lambda f: f.flag("k"), False, False),
    (lambda f: f.choice("k", ("dark", "light")), "light", "light"),
    (lambda f: f.items("k"), [1], [1]),
    (lambda f: f.value("k"), 0, 0),
    (lambda f: f.section("k").path, {}, "k"),
    (lambda f: f.parsed("k", str.upper), "a", "A"),
    (lambda f: f.has("k"), 0, True),
    (lambda f: f.has("k"), None, False),
    (lambda f: f.has("other"), 0, False),
], ids=["text", "words-empty", "number-low", "number-high", "whole-float", "whole-low", "whole-high", "whole-open",
        "number-open", "number-above", "number-above-high", "entries", "flag", "choice", "items", "value", "section",
        "parsed", "has", "has-null", "has-missing"])
def test_fields_read_what_fits(read, value, result):
    got = read(Fields({"k": value}))
    assert got == result
    assert type(got) is type(result)


@given(st.text())
def test_messages_never_show_the_value(text):
    secret = f"SECRET-{text}-SECRET"
    reads = [lambda f, read=read: read(f) for read, _, _ in REFUSALS.values()]
    wrong = [secret, [secret], {"inner": secret}]
    texts: list[str] = []
    for value in wrong:
        for read in reads:
            problems: list[Problem] = []
            fields = Fields({"k": value})
            or_default(lambda read=read, fields=fields: read(fields), None, problems)
            # A read that takes this value as it is makes no problem.
            texts.extend(f"{problem.path} {problem.text}" for problem in problems)
    for document in (secret, {"schema": secret}):
        with pytest.raises(DocumentError) as refused:
            upgrade(document, first=0, steps=())
        texts.append(str(refused.value))
    with pytest.raises(DocumentError) as refused:
        Fields(secret)
    texts.append(str(refused.value))
    assert texts and not [line for line in texts if "SECRET" in line]


def test_unread_keys_are_found():
    fields = Fields({"weather": {"lat": 1, "town": "x", "lon": 2}, "own_parts": [{"leds": 1, "old": 2}], "theme": 3})
    weather = fields.section("weather")
    weather.number("lat", -90, 90)
    assert weather.unread() == ["weather.town", "weather.lon"]
    part = Fields(fields.items("own_parts")[0], f"{fields.at('own_parts')}[0]")
    part.skip("leds")
    assert part.unread() == ["own_parts[0].old"]
    assert fields.unread() == ["theme"]
    assert fields.keys() == ["weather", "own_parts", "theme"]
    with pytest.raises(DocumentError) as refused:
        weather.finish()
    assert str(refused.value) == "weather.town: expected no such field"
    fields.skip("theme")
    fields.finish()


@pytest.mark.parametrize("value", [None, 0], ids=["null", "zero"])
def test_asking_for_a_key_reads_it(value):
    fields = Fields({"k": value})
    fields.has("k")
    assert fields.unread() == []


def test_a_list_is_read_entry_by_entry():
    fields = Fields({"colors": ["#000000", "no", None], "own_parts": [{}, {}, {"leds": 0}]})
    colors = fields.entries("colors")
    assert colors.parsed("0", parse_color).hex == "#000000"
    with pytest.raises(DocumentError) as refused:
        colors.parsed("1", parse_color)
    assert refused.value.path == "colors[1]"
    assert colors.unread() == ["colors[2]"]
    with pytest.raises(DocumentError) as refused:
        fields.entries("own_parts").section("2").whole("leds", 1)
    assert refused.value.path == "own_parts[2].leds"


@pytest.mark.parametrize(("key", "shown"), [
    ("a\nb\x00c\u2028d", "a b c d"),
    ("k" * 60, "k" * 60),
    ("k" * 61, "k" * 60 + "..."),
], ids=["not-printable", "longest", "too-long"])
def test_a_key_is_made_safe_for_a_path(key, shown):
    fields = Fields({key: 1}, "weather")
    assert fields.unread() == [f"weather.{shown}"]
    assert Fields({key: 1}).at(key) == shown

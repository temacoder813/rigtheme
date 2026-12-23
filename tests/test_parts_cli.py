"""The builder's command that fills in a PC's lit parts (rigtheme parts): same list and checks as the owner's app."""
import json

from rigtheme import cli, looks


def run(home, *args):
    return cli.main(["--home", str(home), "parts", *args])


def stored(home):
    return json.loads((home / "state.json").read_text("utf-8")).get("own_parts", [])


def test_set_fills_the_whole_list_and_replaces_what_was_there(tmp_path, capsys):
    assert run(tmp_path, "set", "fan:4", "cooler") == 0
    rows = stored(tmp_path)
    assert [(r["kind"], r["name"]) for r in rows] == [("fan", "")] * 4 + [("cooler", "")]
    assert len({r["id"] for r in rows}) == 5
    assert run(tmp_path, "set", "strip=Under the shroud") == 0
    assert [(r["kind"], r["name"]) for r in stored(tmp_path)] == [("strip", "Under the shroud")]
    assert "1 part(s) set for this PC" in capsys.readouterr().out


def test_a_wrong_list_changes_nothing(tmp_path, capsys):
    run(tmp_path, "set", "fan:2")
    before = stored(tmp_path)
    for bad in (["set", "fan:2", "lamp"], ["set", "fan:x"], ["set"], ["set", "fan:" + str(looks.MOST_PARTS + 1)],
                ["remove", "nope"], ["rename", "nope", "x"], ["add"], ["add", "lamp"]):
        assert run(tmp_path, *bad) == 1
        assert stored(tmp_path) == before
    assert "not a kind of part" in capsys.readouterr().err


def test_add_rename_and_remove_one_part(tmp_path, capsys):
    assert run(tmp_path, "add", "fan", "--count", "2", "--name", "Top fan") == 0
    assert run(tmp_path, "add", "strip", "--device", "Board", "--zone", "D_LED1", "--leds", "30", "--start", "8") == 0
    rows = stored(tmp_path)
    assert [r["name"] for r in rows] == ["Top fan", "Top fan", ""]
    assert (rows[2]["device"], rows[2]["zone"], rows[2]["start"], rows[2]["leds"]) == ("Board", "D_LED1", 8, 30)
    assert run(tmp_path, "rename", rows[0]["id"], "Rear fan") == 0
    assert run(tmp_path, "remove", rows[1]["id"]) == 0
    assert [r["name"] for r in stored(tmp_path)] == ["Rear fan", ""]
    capsys.readouterr()
    assert run(tmp_path) == 0
    out = capsys.readouterr().out
    assert "Rear fan" in out and "D_LED1, lights 8..37" in out and "follows the board" in out
    assert run(tmp_path, "remove", "all") == 0 and stored(tmp_path) == []


def test_every_kind_of_part_can_be_set_and_an_old_cable_is_read_as_a_strimer(tmp_path, capsys):
    assert looks.PART_KINDS == ("fan", "cooler", "gpu_strimer", "board_strimer", "strip")
    assert run(tmp_path, "set", *looks.PART_KINDS) == 0
    assert [r["kind"] for r in stored(tmp_path)] == list(looks.PART_KINDS)
    assert run(tmp_path, "set", "cable=24-pin cable", "cable") == 0          # the name the kind had before 2026-12-15
    assert [r["kind"] for r in looks.own_parts(json.loads((tmp_path / "state.json").read_text("utf-8")))] == ["board_strimer", "gpu_strimer"]
    assert run(tmp_path, "add") == 1
    assert "cooler, gpu_strimer, board_strimer" in capsys.readouterr().err


def test_parts_lit_by_a_controller_of_their_own_are_marked_from_the_command_line(tmp_path, capsys):
    """The kit for a case whose hub RigTheme does not drive: `parts set fan:3 strip:2 --self-lit`. set replaces
    the list; the mark is for parts on no header only; `parts self-lit` switches it on parts already listed."""
    assert run(tmp_path, "set", "fan:3", "strip:2") == 0                          # as the kit set them before
    assert [r["self_lit"] for r in stored(tmp_path)] == [False] * 5
    assert run(tmp_path, "set", "fan:3", "strip:2", "--self-lit") == 0             # the same command with the mark replaces them
    rows = stored(tmp_path)
    assert [(r["kind"], r["self_lit"], r["zone"]) for r in rows] == [("fan", True, "")] * 3 + [("strip", True, "")] * 2
    capsys.readouterr()
    assert run(tmp_path) == 0
    out = capsys.readouterr().out
    assert out.count("lit by its own controller, not by RigTheme") == 5 and "follows the board" not in out
    # a mixed list: one set for the parts that follow the board, one add for the marked ones
    assert run(tmp_path, "set", "fan:1") == 0 and run(tmp_path, "add", "strip", "--count", "2", "--self-lit") == 0
    assert [(r["kind"], r["self_lit"]) for r in stored(tmp_path)] == [("fan", False), ("strip", True), ("strip", True)]
    # switched on parts that are already there, one by one or all, and off again
    fan = stored(tmp_path)[0]["id"]
    assert run(tmp_path, "self-lit", fan) == 0 and [r["self_lit"] for r in stored(tmp_path)] == [True, True, True]
    assert run(tmp_path, "self-lit", "all", "off") == 0 and [r["self_lit"] for r in stored(tmp_path)] == [False, False, False]
    assert run(tmp_path, "self-lit", "all") == 0 and [r["self_lit"] for r in stored(tmp_path)] == [True, True, True]
    before = stored(tmp_path)
    # what cannot be: a part on a header with the mark, an id that is not there, no id at all
    capsys.readouterr()
    for bad in (["add", "fan", "--device", "Board", "--zone", "D_LED1", "--leds", "12", "--self-lit"], ["self-lit", "nope"], ["self-lit"], ["self-lit", "off"]):
        assert run(tmp_path, *bad) == 1 and stored(tmp_path) == before, bad
    assert "run by RigTheme" in capsys.readouterr().err
    # a part on a header stays out of "all"
    assert run(tmp_path, "add", "fan", "--device", "Board", "--zone", "D_LED1", "--leds", "12") == 0
    assert run(tmp_path, "self-lit", "all", "off") == 0 and run(tmp_path, "self-lit", "all") == 0
    assert [r["self_lit"] for r in stored(tmp_path)] == [True, True, True, False]


def test_the_help_names_the_mark_so_a_kit_can_tell_a_build_that_has_it(tmp_path, capsys):
    import pytest
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, "set", "-h")
    assert stop.value.code == 0 and "--self-lit" in capsys.readouterr().out

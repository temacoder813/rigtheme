"""The record of 0.3.2 in reference/ and the tool that makes and checks it (specs/4).

Nothing here starts 0.3.2, git, uv or the network: a stand-in runner plays those programs, and small stand-in modules
play 0.3.2's looks and lighting.
"""
import copy
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest

from rigtheme.devtools import old_program
from rigtheme.devtools.reference import compare, main, run_command

REFERENCE = Path(__file__).resolve().parents[2] / "reference"
COMMIT = "eb7f41a6cbb0e6bf84735162b120e36c3645bf66"
BASELINE = {"repository": "temacoder813/rigtheme", "branch": "baseline-0.3.2", "commit": COMMIT, "python": "3.12.11",
            "suite": {"passed": 1, "failed": 0, "packages": {}, "failures": []}}
LIMITS = {"fetch": 120, "export": 60, "environment": 300, "run": 120}
FRAME = "effect=wave role=fans lights=2 speed=0.3 time=1.7"
OFF_FRAME = "effect=off role=fans lights=1 speed=0 time=0"

# What the stand-in 0.3.2 prints: small, but of the shape of the real thing.
PRINTED = {
    "colors": {"looks": [{"id": "green", "name": "Light green", "color": "#19E62E", "themes": ["ufo-city"]},
                         {"id": "red", "name": "Red", "color": "#FF0000", "themes": ["skull"]}],
               "replaced": {"#FF09FC": "#DD00FF"}},
    "rotation": {"runs": [{"name": "everything", "start": {}, "themes": ["ufo-city", "skull"],
                           "steps": ["ufo-city", "skull", None]}]},
    "lights": {"frames": [{"effect": "wave", "role": "fans", "lights": 2, "speed": 0.3, "time": 1.7,
                           "colors": "102030405060"},
                          {"effect": "off", "role": "fans", "lights": 1, "speed": 0, "time": 0, "colors": "000000"}]},
}


class FakeTools:
    """git, uv and the Python that runs 0.3.2, as one Runner. `fail` names the step that goes wrong, `how`."""

    def __init__(self, *, printed=None, fail="", how="exit", has_commit=True):
        self.output = json.dumps(PRINTED) if printed is None else printed
        self.fail, self.how, self.has_commit = fail, how, has_commit
        self.calls = []

    def __call__(self, command, *, cwd, env, timeout):
        step = _step_of(command)
        home = env.get("RIGTHEME_HOME")
        self.calls.append(SimpleNamespace(step=step, command=command, cwd=cwd, env=env, timeout=timeout,
                                          home_is_empty=home is not None and list(Path(home).iterdir()) == []))
        if step == self.fail and self.how == "timeout":
            raise subprocess.TimeoutExpired(command, timeout)
        if step == self.fail and self.how == "not installed":
            raise FileNotFoundError(f"{command[0]} is not installed")
        if step == self.fail and self.how == "exit":
            return subprocess.CompletedProcess(command, 1, "", "\n".join(f"line {n}." for n in range(1, 26)))
        if "cat-file" in command:
            return subprocess.CompletedProcess(command, 0 if self.has_commit else 1, "", "")
        if "archive" in command:
            self._write_archive(command)
        return subprocess.CompletedProcess(command, 0, self.output if step == "run" else "", "")

    def _write_archive(self, command):
        archive = Path(next(part for part in command if part.startswith("--output=")).removeprefix("--output="))
        if self.fail == "export" and self.how == "broken archive":
            archive.write_bytes(b"not a tar file")
            return
        with tarfile.open(archive, "w") as tar:
            tar.add(__file__, arcname="rigtheme/looks.py")


def _step_of(command):
    if "cat-file" in command or "fetch" in command:
        return "fetch"
    if "archive" in command:
        return "export"
    return "environment" if command[0] == "uv" else "run"


@pytest.fixture
def repo(tmp_path):
    """A repository with what the lead writes by hand: baseline.json and the lock."""
    folder = tmp_path / "reference"
    folder.mkdir()
    (folder / "baseline.json").write_bytes(json.dumps(BASELINE, indent=2).replace("\n", "\r\n").encode())
    (folder / "old-program.lock").write_bytes(b"numpy==2.5.5\n")
    return tmp_path


@pytest.fixture
def recorded(repo):
    """The same repository after `record`."""
    assert main(["record", "--repo", str(repo)], runner=FakeTools()) == 0
    return repo


def _contents(repo):
    return {path.name: path.read_bytes() for path in (repo / "reference").iterdir()}


def _documents():
    return {f"{name}.json": copy.deepcopy(data) for name, data in PRINTED.items()}


def mismatched(folder):
    """The files of `folder` that do not agree with its SHA256SUMS, counted here apart from the tool."""
    listed = [line.split("  ", 1) for line in (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines()]
    names = sorted(path.name for path in folder.iterdir() if path.name != "SHA256SUMS")
    wrong = [name for digest, name in listed
             if hashlib.sha256((folder / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest() != digest]
    return wrong + ([] if names == [name for _, name in listed] else ["SHA256SUMS"])


# --- record and verify -------------------------------------------------------------------------------------------

def test_record_writes_the_reference_files_and_their_hashes(repo):
    (repo / ".reference-new").mkdir()
    (repo / ".reference-new" / "left-over").write_text("from a record that was stopped", encoding="utf-8")

    assert main(["record", "--repo", str(repo)], runner=FakeTools()) == 0

    contents = _contents(repo)
    assert sorted(contents) == ["SHA256SUMS", "baseline.json", "colors.json", "lights.json", "old-program.lock",
                                "rotation.json"]
    colors = PRINTED["colors"]
    assert contents["colors.json"] == (json.dumps(colors, indent=2, sort_keys=True) + "\n").encode()
    assert mismatched(repo / "reference") == []
    assert not (repo / ".reference-new").exists()


def test_old_program_runs_apart_from_the_new_rigtheme(repo, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "src")
    tools = FakeTools(has_commit=False)

    assert main(["record", "--repo", str(repo)], runner=tools) == 0

    assert all(0 < call.timeout <= LIMITS[call.step] for call in tools.calls)
    fetch = next(call for call in tools.calls if "fetch" in call.command)
    assert (fetch.command[-2:], fetch.env["GIT_TERMINAL_PROMPT"]) == (["origin", "baseline-0.3.2"], "0")
    venv, install = [call.command for call in tools.calls if call.step == "environment"]
    assert venv[:4] == ["uv", "venv", "--python", "3.12.11"]
    assert {"--require-hashes", "--no-deps"} <= set(install)
    assert Path(install[-1]) == repo / "reference" / "old-program.lock"
    child = tools.calls[-1]
    assert child.command[1] == "-P"
    assert Path(child.command[2]).name == "old_program.py"
    assert "PYTHONPATH" not in child.env
    assert child.home_is_empty
    assert repo not in child.cwd.parents


def test_a_commit_the_clone_has_is_not_fetched(repo):
    tools = FakeTools()

    assert main(["record", "--repo", str(repo)], runner=tools) == 0

    assert not any("fetch" in call.command for call in tools.calls)


def test_verify_accepts_what_record_wrote_and_writes_nothing(recorded, capsys):
    before = _contents(recorded)

    assert main(["verify", "--repo", str(recorded)], runner=FakeTools()) == 0

    assert capsys.readouterr().out == "reference: ok\n"
    assert _contents(recorded) == before


def test_verify_names_the_frame_of_a_changed_channel(recorded, capsys):
    lights = recorded / "reference" / "lights.json"
    lights.write_text(lights.read_text(encoding="utf-8").replace("102030405060", "102030405260"), encoding="utf-8")

    assert main(["verify", "--repo", str(recorded)], runner=FakeTools()) == 1

    assert capsys.readouterr().out.splitlines() == [
        f"lights: {FRAME} light 1: recorded 405260, now 405060", "reference: 1 differences"]


def test_verify_prints_the_first_twenty_differences_and_the_total(recorded, capsys):
    printed = copy.deepcopy(PRINTED)
    printed["rotation"]["runs"][0]["steps"] = ["ufo-city"] * 30

    assert main(["verify", "--repo", str(recorded)], runner=FakeTools(printed=json.dumps(printed))) == 1

    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 21
    assert lines[-1] == "reference: 29 differences"        # steps 2 and 3 differ, 4 to 30 are not expected


@pytest.mark.parametrize(("name", "content", "said"), [
    pytest.param("colors.json", None, "missing", id="missing"),
    pytest.param("colors.json", b"{", "cannot be read", id="not JSON"),
    pytest.param("rotation.json", b'{"runs": [{"name": "everything"}]}', "cannot be read", id="another shape"),
    pytest.param("lights.json", b"[]", "cannot be read", id="not an object"),
    pytest.param("lights.json", json.dumps({"frames": [PRINTED["lights"]["frames"][0]] * 2}).encode(),
                 "cannot be read", id="one frame twice"),
    pytest.param("lights.json", json.dumps(PRINTED["lights"]).replace("000000", "00000").encode(),
                 "cannot be read", id="a light cut short"),
])
def test_unreadable_files_recorded(recorded, capsys, name, content, said):
    path = recorded / "reference" / name
    path.unlink()
    if content is not None:
        path.write_bytes(content)

    assert main(["verify", "--repo", str(recorded)], runner=FakeTools()) == 1

    assert capsys.readouterr().out.splitlines() == [f"{name}: {said}", "reference: 1 differences"]


@pytest.mark.parametrize(("name", "content", "said"), [
    pytest.param("baseline.json", None, "missing", id="no baseline"),
    pytest.param("baseline.json", b"{", "cannot be read", id="baseline is not JSON"),
    pytest.param("baseline.json", json.dumps({**BASELINE, "commit": "--all"}).encode(), "cannot be read",
                 id="commit is no hash"),
    pytest.param("baseline.json", json.dumps({**BASELINE, "extra": 1}).encode(), "cannot be read", id="unknown key"),
    pytest.param("old-program.lock", None, "missing", id="no lock"),
    pytest.param("old-program.lock", b"\xff\xfe\x00", "cannot be read", id="lock is not text"),
])
def test_unreadable_files(repo, capsys, name, content, said):
    path = repo / "reference" / name
    path.unlink()
    if content is not None:
        path.write_bytes(content)
    tools = FakeTools()

    assert main(["verify", "--repo", str(repo)], runner=tools) == 2

    assert capsys.readouterr().err == f"reference: {name}: {said}\n"
    assert tools.calls == []


def _printed_with(document, old, new):
    return json.dumps({**PRINTED, document: json.loads(json.dumps(PRINTED[document]).replace(old, new))})


@pytest.mark.parametrize(("step", "tools"), [
    *[pytest.param(step, {"fail": step, "how": how}, id=f"{step}: {how}")
      for step in LIMITS for how in ("exit", "timeout", "not installed")],
    pytest.param("export", {"fail": "export", "how": "broken archive"}, id="export: broken archive"),
    pytest.param("read", {"printed": "Traceback"}, id="read: not JSON"),
    pytest.param("read", {"printed": "[]"}, id="read: not an object"),
    pytest.param("read", {"printed": '{"colors": {}}'}, id="read: another shape"),
    pytest.param("check", {"printed": _printed_with("lights", "000000", "100000000")}, id="check: a channel of 256"),
    pytest.param("check", {"printed": _printed_with("rotation", '"skull", null', '"moon", null')},
                 id="check: a theme not in the run"),
])
def test_failed_steps_leave_reference_alone(recorded, capsys, step, tools):
    before = _contents(recorded)

    assert main(["record", "--repo", str(recorded)], runner=FakeTools(**tools)) == 2

    assert capsys.readouterr().err.startswith(f"reference: {step}: ")
    assert _contents(recorded) == before
    assert not (recorded / ".reference-new").exists()


def test_a_failed_program_is_reported_with_its_last_twenty_lines(repo, capsys):
    assert main(["record", "--repo", str(repo)], runner=FakeTools(fail="environment")) == 2

    said = capsys.readouterr().err
    assert "line 6.\n" in said
    assert "line 25." in said
    assert "line 5." not in said


# --- compare -----------------------------------------------------------------------------------------------------

def _set(document, *where, to):
    def change(documents):
        target = documents[document]
        for key in where[:-1]:
            target = target[key]
        target[where[-1]] = to
    return change


def _drop(document, *where):
    def change(documents):
        target = documents[document]
        for key in where[:-1]:
            target = target[key]
        del target[where[-1]]
    return change


def _swap_looks(documents):
    documents["colors.json"]["looks"].reverse()


@pytest.mark.parametrize(("change", "lines"), [
    pytest.param(copy.copy, [], id="equal"),
    pytest.param(_set("lights.json", "frames", 0, "colors", to="11203040505F"), [], id="one step off"),
    pytest.param(_set("lights.json", "frames", 0, "colors", to="102030405260"),
                 [f"lights: {FRAME} light 1: recorded 405060, now 405260"], id="two steps off"),
    pytest.param(_set("lights.json", "frames", 0, "colors", to="0E2030405060"),
                 [f"lights: {FRAME} light 0: recorded 102030, now 0E2030"], id="two steps down"),
    pytest.param(_drop("lights.json", "frames", 1), [f"lights: {OFF_FRAME}: missing"], id="missing frame"),
    pytest.param(_set("lights.json", "frames", 1, "time", to=5),
                 [f"lights: {OFF_FRAME}: missing", f"lights: {OFF_FRAME[:-1]}5: not expected"], id="another frame"),
    pytest.param(_set("rotation.json", "runs", 0, "steps", 1, to="ufo-city"),
                 ["rotation: run everything step 2: recorded skull, now ufo-city"], id="a changed theme id"),
    pytest.param(_drop("rotation.json", "runs", 0, "steps", 2), ["rotation: run everything step 3: missing"],
                 id="a step less"),
    pytest.param(_set("rotation.json", "runs", 0, "start", to={"rotation_skip": ["skull"]}),
                 ['rotation: run everything start: recorded {}, now {"rotation_skip": ["skull"]}'], id="start"),
    pytest.param(_set("rotation.json", "runs", 0, "themes", to=["skull", "ufo-city"]),
                 ['rotation: run everything themes: recorded ["ufo-city", "skull"], now ["skull", "ufo-city"]'],
                 id="themes in another order"),
    pytest.param(_set("rotation.json", "runs", 0, "name", to="other"),
                 ["rotation: run everything: missing", "rotation: run other: not expected"], id="another run"),
    pytest.param(_set("colors.json", "looks", 1, "color", to="#FE0000"),
                 ["colors: looks.red.color: recorded #FF0000, now #FE0000"], id="a color one step off"),
    pytest.param(_drop("colors.json", "looks", 1), ["colors: looks.red: missing"], id="a look less"),
    pytest.param(_swap_looks, ["colors: looks.green.position: recorded 1, now 2",
                               "colors: looks.red.position: recorded 2, now 1"], id="looks in another order"),
    pytest.param(_set("colors.json", "replaced", "#FF09FC", to="#DD00FE"),
                 ["colors: replaced.#FF09FC: recorded #DD00FF, now #DD00FE"], id="a replaced color"),
    pytest.param(_set("colors.json", "replaced", to={}), ["colors: replaced.#FF09FC: missing"], id="one not replaced"),
])
def test_compare(change, lines):
    now = _documents()
    change(now)

    assert compare(_documents(), now) == lines


# --- reading 0.3.2 -----------------------------------------------------------------------------------------------

class FakeLooks:
    """A stand-in for 0.3.2's looks module that logs what is asked of it. `lose` drops state as 0.3.2 would when it
    cannot open state.json."""

    DEFAULT_LOOKS: ClassVar = [
        {"id": "green", "name": "Light green", "color": "#19E62E", "themes": ["ufo-city", "kelp"]},
        {"id": "gold", "name": "Gold", "color": "#FF4500", "themes": ["gold-vortex", "moon-cave"]},
    ]
    RETIRED: ClassVar = {"#FF09FC": "#DD00FF"}

    def __init__(self, home, *, lose=""):
        self.lose, self.state, self.events = lose, {}, []
        self.paths = SimpleNamespace(home=lambda: home, write_json=self._write_json,
                                     get_state=lambda: dict(self.state))

    def _write_json(self, path, data):
        self.events.append(("write", path.name, data))
        self.state = copy.deepcopy(data)

    def looks(self, installed, state):
        self.events.append(("looks", list(installed), state))
        return [{"themes": list(installed)}]

    def rotation_at(self):
        self.events.append(("last",))
        return {}

    def played(self):
        self.events.append(("stamps",))
        return dict(self.state.get("played", {}))

    def next_theme(self, active, rows, last, stamps):
        self.events.append(("next", last, stamps))
        themes = rows[0]["themes"]
        following = themes[(themes.index(active) + 1) % len(themes) if active in themes else 0] if themes else None
        return None if following == active else following

    def step_rotation(self, theme, rows):
        self.events.append(("step", theme, rows))
        stamps = {} if self.lose == "stamps" else self.state.get("played", {})
        self.state["played"] = {**stamps, theme: len(stamps)}
        if self.lose != "active theme":
            self.state["active_theme"] = theme


class FakeLighting:
    def render_effect(self, spec, n, t):
        assert spec["colors"] == ["#FF0000", "#0004FF"]
        return [(len(spec["effect"]), int(t), 255 if spec["_role"] == "strip" else 0)] * n


def test_reads_colors_rotation_and_lights_from_modules(tmp_path):
    looks = FakeLooks(tmp_path)

    colors = old_program.read_colors(looks)
    runs = old_program.read_rotation(looks)["runs"]
    frames = old_program.read_lights(FakeLighting())["frames"]

    assert colors == {"looks": FakeLooks.DEFAULT_LOOKS, "replaced": FakeLooks.RETIRED}
    assert [len(run["steps"]) for run in runs] == [300] * 5
    assert runs[3]["steps"][:3] == ["gold-vortex", None, None]     # one theme: nothing to change to
    assert runs[4]["steps"] == [None] * 300
    assert len(frames) == 2040
    assert all(len(frame["colors"]) == 6 * frame["lights"] for frame in frames)
    assert frames[0] == {"effect": "off", "role": "fans", "lights": 1, "speed": 0, "time": 0, "colors": "030000"}


def test_rotation_runs_start_clean(tmp_path):
    looks = FakeLooks(tmp_path)

    runs = old_program.read_rotation(looks)["runs"]

    skipped = {"rotation_skip": ["ufo-city", "moon-cave", "skull-emblem-red", "sunset-shore"]}
    every = ["ufo-city", "kelp", "gold-vortex", "moon-cave"]
    assert [(run["name"], run["themes"], run["start"]) for run in runs] == [
        ("everything", every, {}), ("some taken out", every, skipped), ("one look", ["ufo-city", "kelp"], {}),
        ("one theme", ["gold-vortex"], {}), ("nothing", [], {})]
    starts = [number for number, event in enumerate(looks.events) if event[0] == "write"]
    for number, run in zip(starts, runs, strict=True):
        assert looks.events[number] == ("write", "state.json", run["start"])
        assert looks.events[number + 1] == ("looks", run["themes"], run["start"])
    kinds = [event[0] for event in looks.events]
    before_each_step = [kinds[number - 2:number] for number, kind in enumerate(kinds) if kind == "next"]
    assert before_each_step == [["last", "stamps"]] * 1500
    assert all(first != second for first, second in pairwise(runs[0]["steps"]))


@pytest.mark.parametrize(("lose", "where"), [("active theme", "run everything step 1"),
                                             ("stamps", "run everything step 2")])
def test_a_step_whose_state_was_lost_ends_the_child(tmp_path, lose, where):
    with pytest.raises(old_program.StateLostError, match=where):
        old_program.read_rotation(FakeLooks(tmp_path, lose=lose))


@pytest.mark.slow
def test_run_command_ends_a_program_at_its_time_limit(tmp_path):
    done = run_command([sys.executable, "-c", "print(7)"], cwd=tmp_path, env={}, timeout=30)

    assert (done.returncode, done.stdout.split()) == (0, ["7"])
    with pytest.raises(subprocess.TimeoutExpired):
        run_command([sys.executable, "-c", "import time; time.sleep(30)"], cwd=tmp_path, env={}, timeout=0.5)


# --- what is in reference/ ---------------------------------------------------------------------------------------

def _reference(name):
    return json.loads((REFERENCE / name).read_text(encoding="utf-8"))


def test_recorded_counts():
    colors, runs, frames = (_reference("colors.json"), _reference("rotation.json")["runs"],
                            _reference("lights.json")["frames"])

    assert (len(colors["looks"]), len(colors["replaced"])) == (13, 3)
    assert [len(run["steps"]) for run in runs] == [300] * 5
    assert len(frames) == 2040
    assert all(len(frame["colors"]) == 6 * frame["lights"] for frame in frames)


def test_recorded_rotation_moves_color_every_step():
    look_of = {theme: look["id"] for look in _reference("colors.json")["looks"] for theme in look["themes"]}
    everything = next(run for run in _reference("rotation.json")["runs"] if run["name"] == "everything")

    shown = [look_of[theme] for theme in everything["steps"]]

    assert len(shown) == 300
    assert all(first != second for first, second in pairwise(shown))
    assert len(set(shown[:13])) == 13


def test_recorded_rotation_plays_the_longest_unplayed_video():
    themes_of = {look["id"]: look["themes"] for look in _reference("colors.json")["looks"]}
    look_of = {theme: look for look, themes in themes_of.items() for theme in themes}
    everything = next(run for run in _reference("rotation.json")["runs"] if run["name"] == "everything")
    last_shown = {}                                            # theme: the step that last showed it

    for step, theme in enumerate(everything["steps"], 1):
        of_the_look = themes_of[look_of[theme]]
        unshown = [other for other in of_the_look if other not in last_shown]
        allowed = unshown or [min(of_the_look, key=last_shown.__getitem__)]
        assert theme in allowed, f"step {step}"
        last_shown[theme] = step


def test_reference_files_match_their_hashes(tmp_path):
    assert mismatched(REFERENCE) == []

    changed = Path(shutil.copytree(REFERENCE, tmp_path / "reference")) / "colors.json"
    data = changed.read_bytes()
    changed.write_bytes(data[:-2] + b"]" + data[-1:])

    assert mismatched(changed.parent) == ["colors.json"]

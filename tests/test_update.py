"""Update files: signing, what a PC refuses, and a whole install run against stand-in folders."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from rigtheme import paths, update
from rigtheme.cli import main

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def keys(tmp_path_factory):
    """A throwaway signing key and a second one nobody trusts. The builder's real key is never touched."""
    folder = tmp_path_factory.mktemp("keys")
    ours, theirs = update.new_key(1024), update.new_key(1024)
    (folder / "private.json").write_text(json.dumps(ours), encoding="utf-8")
    (folder / "public.json").write_text(json.dumps({"n": ours["n"], "e": ours["e"]}), encoding="utf-8")
    return {"folder": folder, "ours": ours, "theirs": theirs}


@pytest.fixture
def pc(tmp_path, monkeypatch, keys):
    """A stand-in PC: its data folder, its program folder (with the installing script), and the test key."""
    home, app = tmp_path / "home", tmp_path / "Program Files" / "RigTheme"
    app.mkdir(parents=True)
    (app / "rigthemew.exe").write_bytes(b"old program")
    (app / "old-only.dll").write_bytes(b"gone after an update")
    (app / "wake_lights.ps1").write_text("# written by the installer for the lighting server\n", encoding="ascii")
    shutil.copyfile(REPO / "phase2" / "apply_update.ps1", app / "apply_update.ps1")
    monkeypatch.setenv("RIGTHEME_HOME", str(home))
    monkeypatch.setenv("RIGTHEME_APP_DIR", str(app))
    monkeypatch.setenv("RIGTHEME_UPDATE_KEY", str(keys["folder"] / "private.json"))
    monkeypatch.setenv("RIGTHEME_UPDATE_PUBLIC", str(keys["folder"] / "public.json"))
    monkeypatch.setenv("RIGTHEME_UPDATE_FEED", "")                       # no test ever asks the builder's real website
    assert main(["install", "glacier-frost", "sakura-drift"]) == 0 and main(["use", "glacier-frost"]) == 0
    return {"home": home, "app": app, "tmp": tmp_path}


def _built(tmp_path, text=b"new program") -> Path:
    built = tmp_path / "RigThemeApp"
    (built / "_internal").mkdir(parents=True, exist_ok=True)
    (built / "rigthemew.exe").write_bytes(text)
    (built / "rigtheme.exe").write_bytes(text)
    (built / "_internal" / "lib.bin").write_bytes(b"x" * 5000)
    return built


def _pack(tmp_path, name="u.rtupdate", **kw) -> Path:
    out = tmp_path / name
    kw.setdefault("themes", [REPO / "themes" / "glacier-frost"])
    update.pack(out, repo=kw.pop("repo", REPO), **kw)
    return out


def _rewrite(src: Path, dest: Path, change) -> Path:
    """Copy an update file entry by entry, letting `change(name, data)` alter, drop (None) or add entries."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w") as zout:
        for info in zin.infolist():
            data = change(info.filename, zin.read(info))
            if data is not None:
                zout.writestr(info.filename, data)
        for name, data in (change(None, None) or {}).items():
            zout.writestr(name, data)
    return dest


# ---------------- the signature ----------------
def test_signature_fits_only_the_signed_bytes_and_the_signing_key(keys):
    ours, theirs = keys["ours"], keys["theirs"]
    pub = (int(ours["n"], 16), ours["e"])
    sig = update.sign(b"manifest", ours)
    assert update.verify(b"manifest", sig, pub)
    assert not update.verify(b"manifesT", sig, pub)
    assert not update.verify(b"manifest", sig[:-1], pub) and not update.verify(b"manifest", sig + b"\0", pub)
    assert not update.verify(b"manifest", bytes(len(sig)), pub) and not update.verify(b"manifest", b"\xff" * len(sig), pub)
    assert not update.verify(b"manifest", update.sign(b"manifest", theirs), pub)
    flipped = bytearray(sig)
    flipped[len(sig) // 2] ^= 1
    assert not update.verify(b"manifest", bytes(flipped), pub)


@pytest.mark.skipif(not shutil.which("openssl"), reason="OpenSSL is not on this PC")
def test_signature_is_the_standard_one_openssl_makes_and_checks(tmp_path, keys):
    import base64

    def length(n):
        return bytes([n]) if n < 128 else bytes([0x80 | len(b := n.to_bytes((n.bit_length() + 7) // 8, "big"))]) + b

    def der(tag, body):
        return bytes([tag]) + length(len(body)) + body

    def integer(v):
        return der(2, v.to_bytes(v.bit_length() // 8 + 1, "big"))
    key = keys["ours"]
    n, e = int(key["n"], 16), key["e"]
    spki = der(0x30, der(0x30, bytes.fromhex("06092a864886f70d0101010500")) + der(3, b"\0" + der(0x30, integer(n) + integer(e))))
    (tmp_path / "pub.pem").write_text("-----BEGIN PUBLIC KEY-----\n" + base64.encodebytes(spki).decode() + "-----END PUBLIC KEY-----\n")
    (tmp_path / "msg").write_bytes(b"what a PC is asked to trust")
    (tmp_path / "sig").write_bytes(update.sign(b"what a PC is asked to trust", key))
    run = subprocess.run(["openssl", "dgst", "-sha256", "-verify", "pub.pem", "-signature", "sig", "msg"], cwd=tmp_path, capture_output=True, text=True)
    assert run.returncode == 0 and "Verified OK" in run.stdout, run.stdout + run.stderr
    # and the other way: a signature OpenSSL makes passes our check
    subprocess.run(["openssl", "genrsa", "-out", "k.pem", "2048"], cwd=tmp_path, capture_output=True, check=True)
    subprocess.run(["openssl", "dgst", "-sha256", "-sign", "k.pem", "-out", "sig2", "msg"], cwd=tmp_path, capture_output=True, check=True)
    mod = subprocess.run(["openssl", "rsa", "-in", "k.pem", "-noout", "-modulus"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout
    theirs = (int(mod.strip().split("=")[1], 16), 65537)
    assert update.verify(b"what a PC is asked to trust", (tmp_path / "sig2").read_bytes(), theirs)
    assert not update.verify(b"what a PC is asked to trusT", (tmp_path / "sig2").read_bytes(), theirs)


def test_the_program_carries_the_builders_public_key_and_no_private_one():
    from rigtheme import _update_key
    assert _update_key.N.bit_length() >= 3072 and _update_key.E == 65537
    source = (REPO / "rigtheme" / "_update_key.py").read_text(encoding="utf-8")
    assert "d =" not in source.lower() and '"d"' not in source
    spec = (REPO / "phase2" / "rigtheme.spec").read_text(encoding="utf-8")
    assert "rigtheme.update" in spec and "rigtheme._update_key" in spec
    assert not list(REPO.glob("**/update-signing-key.json"))             # the private key is not in the project


# ---------------- what a PC accepts ----------------
def test_pack_then_check_and_unpack(pc):
    tmp = pc["tmp"]
    out = _pack(tmp, app=_built(tmp), light_maps=REPO / "deploy" / "builds", notes="  Fixes the lights after sleep ")
    man = update.check(out)
    info = update.summary(man)
    assert info["parts"] == ["app", "themes", "light maps"] and info["themes"] == ["glacier-frost"]
    assert info["notes"] == "Fixes the lights after sleep" and info["serial"] > 20261201000000 and info["version"] == update.__version__
    names = set(man["files"])
    assert {"install_rigtheme.ps1", "RigTheme/app/rigthemew.exe", "RigTheme/app/apply_update.ps1", "RigTheme/app/bench_check.ps1",
            "RigTheme/data/themes/glacier-frost/theme.json"} <= names
    assert not any(n.startswith("RigTheme/data/") and "/themes/" not in n for n in names)        # never the owner's settings files
    got = update.unpack(out, tmp / "x", only_newer=True)
    assert got == man and (tmp / "x" / "RigTheme" / "app" / "_internal" / "lib.bin").read_bytes() == b"x" * 5000
    assert json.loads((tmp / "x" / "manifest.json").read_text(encoding="utf-8")) == man
    with pytest.raises(update.UpdateError, match="already exists"):
        update.unpack(out, tmp / "x")


def test_a_pc_refuses_anything_but_the_builders_untouched_file(pc, keys):
    tmp = pc["tmp"]
    good = _pack(tmp, app=_built(tmp))
    man = update.read(good)

    def refused(path, why):
        for fn in (update.check, lambda p: update.unpack(p, tmp / "out"), update.stage):
            with pytest.raises(update.UpdateError, match=why):
                fn(path)
            assert not (tmp / "out").exists() and not update.pending_path().exists()

    (tmp / "junk.rtupdate").write_bytes(b"not a zip at all")
    refused(tmp / "junk.rtupdate", "not a RigTheme update")
    refused(REPO / "pyproject.toml", "not a RigTheme update")
    # signed by somebody else: a perfectly formed file, made with a key this PC does not trust
    stranger = tmp / "stranger"
    stranger.mkdir()
    (stranger / "k.json").write_text(json.dumps(keys["theirs"]), encoding="utf-8")
    raw = json.dumps(man, indent=1, sort_keys=True).encode()
    refused(_rewrite(good, tmp / "forged.rtupdate", lambda n, d: update.sign(raw, keys["theirs"]) if n == "manifest.sig" else d), "signature does not fit")
    # the list changed after signing (a new note, a later serial)
    for i, edit in enumerate(({"notes": "trust me"}, {"serial": man["serial"] + 1})):
        doctored = json.dumps({**man, **edit}, indent=1, sort_keys=True).encode()
        refused(_rewrite(good, tmp / f"list{i}.rtupdate", lambda n, d: doctored if n == "manifest.json" else d), "signature does not fit")
    # a file changed, with the same length and with another
    refused(_rewrite(good, tmp / "swap.rtupdate", lambda n, d: b"NEW PROGRAM" if n == "RigTheme/app/rigthemew.exe" else d), "damaged")
    refused(_rewrite(good, tmp / "grow.rtupdate", lambda n, d: d + b"!" if n == "RigTheme/app/rigthemew.exe" else d), "damaged")
    # a file added, a file removed, a second file of the same name, a path that climbs out
    refused(_rewrite(good, tmp / "extra.rtupdate", lambda n, d: {"RigTheme/app/evil.exe": b"MZ"} if n is None else d), "damaged")
    refused(_rewrite(good, tmp / "less.rtupdate", lambda n, d: None if n == "RigTheme/app/_internal/lib.bin" else d), "damaged")
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        refused(_rewrite(good, tmp / "twice.rtupdate", lambda n, d: {"install_rigtheme.ps1": b"exit 0"} if n is None else d), "not a RigTheme update")
    refused(_rewrite(good, tmp / "climb.rtupdate", lambda n, d: {"../../evil.ps1": b"x"} if n is None else d), "not a RigTheme update")
    refused(_rewrite(good, tmp / "nosig.rtupdate", lambda n, d: None if n == "manifest.sig" else d), "not a RigTheme update")
    assert update.check(good) == man                                     # and the untouched file still passes


def test_a_pc_takes_only_an_update_later_than_its_last(pc):
    tmp, app = pc["tmp"], pc["app"]
    old = _pack(tmp, "old.rtupdate", serial=20261214120000)
    new = _pack(tmp, "new.rtupdate", serial=20261215120000)
    assert update.installed()["serial"] == 0
    assert update.stage(old)["serial"] == 20261214120000                 # a PC fresh from the bench takes any
    (app / "release.json").write_text(json.dumps({"version": "0.2.0", "serial": 20261214120000}), encoding="utf-8")
    with pytest.raises(update.UpdateError, match="already has this update"):
        update.stage(old)
    with pytest.raises(update.UpdateError, match="already has this update"):
        update.unpack(old, tmp / "x", only_newer=True)
    assert update.stage(new)["serial"] == 20261215120000
    (app / "release.json").write_text(json.dumps({"version": "0.2.0", "serial": 20261216000000}), encoding="utf-8")
    with pytest.raises(update.UpdateError, match="newer update"):
        update.stage(new)
    assert not (tmp / "x").exists()
    # a PC fresh from the bench refuses a file made before its own program was
    (app / "release.json").unlink()
    (app / "built.json").write_text(json.dumps({"serial": 20261215000000, "made": "2026-12-15"}), encoding="utf-8")
    assert update.installed()["serial"] == 20261215000000
    with pytest.raises(update.UpdateError, match="newer update"):
        update.stage(old)
    assert update.stage(new)["serial"] == 20261215120000
    assert "built.json" in (REPO / "phase2" / "build_payload.ps1").read_text("utf-8")


def test_packing_needs_the_trusted_key_and_something_to_send(pc, keys, monkeypatch):
    tmp = pc["tmp"]
    with pytest.raises(update.UpdateError, match="needs something in it"):
        _pack(tmp, themes=[])
    other = tmp / "other.json"
    other.write_text(json.dumps(keys["theirs"]), encoding="utf-8")
    monkeypatch.setenv("RIGTHEME_UPDATE_KEY", str(other))
    with pytest.raises(update.UpdateError, match="PCs would refuse"):
        _pack(tmp)
    monkeypatch.setenv("RIGTHEME_UPDATE_KEY", str(tmp / "missing.json"))
    with pytest.raises(update.UpdateError, match="no signing key"):
        _pack(tmp)
    assert not (tmp / "u.rtupdate").exists()
    monkeypatch.setenv("RIGTHEME_UPDATE_KEY", str(keys["folder"] / "private.json"))
    with pytest.raises(update.UpdateError, match="already exists"):
        update.make_key()                                                # a key PCs trust is never replaced by accident


def test_command_line_checks_and_reports(pc, capsys):
    out = _pack(pc["tmp"], notes="Two reworked themes")
    assert main(["update", "check", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["notes"] == "Two reworked themes"
    assert main(["update", "check", str(REPO / "pyproject.toml")]) == 2 and "not a RigTheme update" in capsys.readouterr().err
    assert main(["update", "status"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["can"] is (os.name == "nt") and st["serial"] == 0 and st["last"] is None
    assert main(["update", "pack", "--no-app", "--themes", "sakura-drift", "--notes", "One theme", "--out", str(pc["tmp"] / "cli.rtupdate")]) == 0
    assert update.summary(update.check(pc["tmp"] / "cli.rtupdate"))["themes"] == ["sakura-drift"]


# ---------------- a whole install, against stand-in folders ----------------
def _apply(pc) -> dict:
    run = subprocess.run(update.sandbox_command(pc["app"] / "apply_update.ps1", pc["app"]), capture_output=True, text=True, timeout=180)
    result = json.loads((pc["app"] / "update-result.json").read_text(encoding="utf-8"))
    assert (run.returncode == 0) is result["ok"], run.stdout + run.stderr
    return result


@pytest.mark.skipif(os.name != "nt", reason="the installer is a Windows script")
def test_an_update_installs_and_the_owners_things_stay(pc):
    tmp, home, app = pc["tmp"], pc["home"], pc["app"]
    themes = home / "themes"
    # the owner has been using this PC: settings, a changed theme, a theme of their own
    with paths.changing_state() as st:
        st.update({"screen_brightness": 40, "styles": {"glacier-frost": {"effect": "pulse"}}})
    state_before = (home / "state.json").read_bytes()
    as_it_came = (themes / "glacier-frost" / "theme.json").read_text(encoding="utf-8")
    shutil.copyfile(themes / "glacier-frost" / "theme.json", themes / "glacier-frost" / "theme.orig.json")
    changed = json.loads(as_it_came)
    changed["name"] = "My Ice"
    paths.write_json(themes / "glacier-frost" / "theme.json", changed)
    mine = json.loads(as_it_came)
    mine.update({"id": "soft-aurora", "name": "Mine", "tags": ["custom"]})
    paths.write_json(themes / "soft-aurora" / "theme.json", mine)
    (themes / "sakura-drift" / "theme.json").write_text(as_it_came.replace('"glacier-frost"', '"sakura-drift"').replace("Glacier Frost", "Old Sakura"), encoding="utf-8")

    out = _pack(tmp, app=_built(tmp), notes="Fixes the lights after sleep", serial=20261215090000,
                themes=[REPO / "themes" / t for t in ("glacier-frost", "sakura-drift", "soft-aurora", "ink-dragons")])
    assert update.stage(out)["parts"] == ["app", "themes"] and update.pending_path().is_file()
    result = _apply(pc)
    assert result["ok"] is True and result["error"] == "" and result["serial"] == 20261215090000, result
    assert result["version"] == update.__version__ and result["notes"] == "Fixes the lights after sleep"
    # the program is the new one, whole, and remembers what it took
    assert (app / "rigthemew.exe").read_bytes() == b"new program" and (app / "_internal" / "lib.bin").is_file()
    assert not (app / "old-only.dll").exists() and (app / "apply_update.ps1").is_file() and (app / "bench_check.ps1").is_file()
    assert (app / "wake_lights.ps1").is_file()                           # the installer's own file for the lights survives
    assert update.installed()["serial"] == 20261215090000 and update.status()["last"]["ok"] is True
    assert not Path(str(app) + ".update").exists()                       # the working folder is gone
    # the owner's settings are exactly as they were
    assert (home / "state.json").read_bytes() == state_before
    # their changed theme stays on the screen; "back to original" now gives the new one
    assert json.loads((themes / "glacier-frost" / "theme.json").read_text(encoding="utf-8"))["name"] == "My Ice"
    assert json.loads((themes / "glacier-frost" / "theme.orig.json").read_text(encoding="utf-8")) == json.loads((REPO / "themes" / "glacier-frost" / "theme.json").read_text(encoding="utf-8"))
    # a theme they made is left alone even though the update has one of that name
    assert json.loads((themes / "soft-aurora" / "theme.json").read_text(encoding="utf-8"))["name"] == "Mine"
    # an untouched theme is replaced, a new one arrives
    assert json.loads((themes / "sakura-drift" / "theme.json").read_text(encoding="utf-8"))["name"] != "Old Sakura"
    assert (themes / "ink-dragons" / "theme.json").is_file() and any((themes / "ink-dragons" / "assets").iterdir())
    # the same file again is refused, by the app and by the installing script itself
    with pytest.raises(update.UpdateError, match="already has this update"):
        update.stage(out)
    again = _apply(pc)                                                   # the file still waits where the app left it
    assert again["ok"] is False and "already has this update" in again["error"], again
    assert update.pending_path().is_file()                               # Windows' task never deletes in the owner's folder
    assert (app / "rigthemew.exe").read_bytes() == b"new program"


@pytest.mark.skipif(os.name != "nt", reason="the installer is a Windows script")
def test_a_failed_install_puts_the_program_back_and_a_bad_file_changes_nothing(pc):
    tmp, home, app = pc["tmp"], pc["home"], pc["app"]
    before = {p.name: p.read_bytes() for p in app.iterdir() if p.is_file()}
    # no file waiting
    result = _apply(pc)
    assert result["ok"] is False and "no update file" in result["error"]
    # a file that is not the builder's, put straight where the installing script looks (as a meddler would)
    good = _pack(tmp, app=_built(tmp), serial=20261215090000)
    update.pending_path().parent.mkdir(parents=True, exist_ok=True)
    _rewrite(good, update.pending_path(), lambda n, d: b"MALWARE!!!!" if n == "RigTheme/app/rigthemew.exe" else d)
    result = _apply(pc)
    assert result["ok"] is False and "damaged" in result["error"], result
    assert {p.name: p.read_bytes() for p in app.iterdir() if p.is_file() and p.name != "update-result.json"} == before
    # the builder's own file, but its installer fails half way: the program comes back as it was
    fake = tmp / "repo"
    (fake / "phase2").mkdir(parents=True)
    (fake / "tools").mkdir()
    for name in ("reset_hook.cmd", "ResetConfig.xml", "apply_update.ps1"):
        shutil.copyfile(REPO / "phase2" / name, fake / "phase2" / name)
    shutil.copyfile(REPO / "tools" / "bench_check.ps1", fake / "tools" / "bench_check.ps1")
    (fake / "phase2" / "install_rigtheme.ps1").write_text(
        "param([string]$Source, [switch]$Update, [string]$AppDir, [string]$DataDir, [switch]$NoSystem)\n"
        "Copy-Item (Join-Path $Source 'RigTheme\\app\\rigthemew.exe') (Join-Path $AppDir 'rigthemew.exe') -Force\n"
        "Remove-Item (Join-Path $AppDir 'old-only.dll') -Force\n"
        "Write-Host 'the disk is full'\nexit 5\n", encoding="ascii")
    update.stage(_pack(tmp, "broken.rtupdate", repo=fake, app=_built(tmp), serial=20261216090000))
    result = _apply(pc)
    assert result["ok"] is False and "did not install" in result["error"] and "the disk is full" in result["error"], result
    assert {p.name: p.read_bytes() for p in app.iterdir() if p.is_file() and p.name != "update-result.json"} == before
    assert update.installed()["serial"] == 0 and not Path(str(app) + ".update").exists()
    assert (home / "themes" / "glacier-frost" / "theme.json").is_file()


# ---------------- the owner's app ----------------
@pytest.mark.skipif(os.name != "nt", reason="the installer is a Windows script")
def test_owner_app_checks_an_update_then_installs_it(pc):
    import time
    from test_ui import Client, _finished
    tmp, app = pc["tmp"], pc["app"]
    good = _pack(tmp, app=_built(tmp), notes="Fixes the lights after sleep", serial=20261215090000)
    bad = _rewrite(good, tmp / "bad.rtupdate", lambda n, d: b"MALWARE!!!!" if n == "RigTheme/app/rigthemew.exe" else d)
    owner = Client("home")
    try:
        st = owner.call("/api/state")[1]["update"]
        assert st == {"can": True, "version": update.__version__, "serial": 0, "last": None, "open": False, "pending": None, "error": "",
                      "online": {"on": False, "look": True, "checked": None, "tried": None, "available": None}}   # built without an address
        assert owner.call("/api/update/file", good.read_bytes(), token=False)[0] == 401
        assert owner.call("/api/update/install", {})[1] == {"ok": False, "errors": ["choose the update file first"]}
        # a file that is not the builder's is refused and nothing is kept
        job = _finished(owner, owner.call("/api/update/file", bad.read_bytes())[1])
        assert job["state"] == "error" and "damaged" in job["log"] and not update.pending_path().exists()
        assert owner.call("/api/update/install", {})[1]["ok"] is False
        # the builder's file is shown for what it is, then installed
        job = _finished(owner, owner.call("/api/update/file", good.read_bytes())[1])
        assert job["state"] == "done" and job["result"]["notes"] == "Fixes the lights after sleep" and job["result"]["parts"] == ["app", "themes"]
        assert owner.call("/api/state")[1]["update"]["pending"]["serial"] == 20261215090000
        assert owner.call("/api/update/install", {})[1] == {"ok": True, "how": "task"}
        for _ in range(240):
            last = owner.call("/api/state")[1]["update"]["last"]
            if last:
                break
            time.sleep(0.25)
        assert last["ok"] is True and last["version"] == update.__version__ and last["new"] is True, last
        assert (app / "rigthemew.exe").read_bytes() == b"new program"
        assert (pc["home"] / "updates" / "reopen").is_file()             # the agent reopens the app after the real thing
        assert owner.call("/api/update/seen", {})[1]["ok"] is True
        st = owner.call("/api/state")[1]["update"]
        assert st["last"]["new"] is False and st["serial"] == 20261215090000 and st["pending"] is None
        assert not update.pending_path().exists()                        # cleared away by the app, as the owner
        assert not list((pc["home"] / "incoming").iterdir())
    finally:
        owner.close()


def test_owner_app_opened_with_an_update_file_has_it_ready(pc):
    from rigtheme.ui.server import serve
    good = _pack(pc["tmp"], serial=20261215090000)
    for path, pending, error in ((good, 20261215090000, ""), (REPO / "pyproject.toml", None, "not a RigTheme update")):
        server, app = serve("home")
        try:
            app.open_update(str(path))
            st = app.state()["update"]
            assert st["open"] is True and (st["pending"] or {}).get("serial") == pending and error in st["error"]
            app.update_open = False
        finally:
            app.closing.set()
            app.sensors.stop()
            server.server_close()


def test_the_agent_reopens_the_app_once_after_an_update(pc, monkeypatch):
    import sys
    from rigtheme import agent as agent_mod
    started = []
    monkeypatch.setattr(agent_mod.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    note = pc["home"] / "updates" / "reopen"
    note.parent.mkdir(parents=True, exist_ok=True)
    a = agent_mod.Agent(sim_screens=[(480, 960)], sim_lighting=True)
    note.write_text("1", encoding="ascii")
    a._reopen_app()                                                      # from source there is no app to open: the note just goes
    assert started == [] and not note.exists()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    a._reopen_app()                                                      # no note, nothing to do
    note.write_text("1", encoding="ascii")
    a._reopen_app()
    assert started == [[sys.executable, "home"]] and not note.exists()
    note.write_text("1", encoding="ascii")
    old = note.stat().st_mtime - 3600
    os.utime(note, (old, old))
    a._reopen_app()                                                      # a note from long ago is not acted on
    assert len(started) == 1 and not note.exists()


def test_the_installer_sets_up_updates_and_the_bench_check_looks_for_them():
    inst = (REPO / "phase2" / "install_rigtheme.ps1").read_text("utf-8")
    # the task that installs update files runs as Windows itself, and a signed-in person may start it (no more)
    assert "-TaskName 'RigTheme-Update'" in inst and "New-ScheduledTaskPrincipal -UserId 'S-1-5-18'" in inst
    assert "'(A;;GRGX;;;BU)'" in inst and "home --update" in inst and ".rtupdate" in inst
    # an update leaves the owner's settings, this PC's update record and the lights' wake script alone
    assert "if (-not $Update) { Copy-Tree (Join-Path $src 'data') $data }" in inst
    assert "$stay = @('release.json', 'update-result.json')" in inst and "if ($Update) { $stay += 'wake_lights.ps1' }" in inst
    assert "elseif (-not $Update) { Unregister-ScheduledTask -TaskName 'RigTheme-Wake'" in inst
    # the script the task runs is in every payload, and protects its working folder before anything is unpacked
    assert "Copy-Item (Join-Path $PSScriptRoot 'apply_update.ps1') $app -Force" in (REPO / "phase2" / "build_payload.ps1").read_text("utf-8")
    apply = (REPO / "phase2" / "apply_update.ps1").read_text("utf-8")
    assert apply.index("icacls $stage /inheritance:r") < apply.index("Copy-Item -LiteralPath $pending") < apply.index("'update', 'unpack'")
    assert "'--newer'" in apply and "'-Update'" in apply
    check = (REPO / "tools" / "bench_check.ps1").read_text("utf-8")
    assert "RigTheme-Update" in check and "GRGX;;;BU" in check and "update status" in check


@pytest.mark.skipif(os.name != "nt", reason="the installer is a Windows script")
def test_the_installing_script_follows_no_link_in_the_owners_folder(pc):
    tmp, home, app = pc["tmp"], pc["home"], pc["app"]
    good = _pack(tmp, serial=20261215090000, themes=[REPO / "themes" / "glacier-frost", REPO / "themes" / "ink-dragons"])
    # the folder the update waits in is a link to somewhere else
    elsewhere = tmp / "elsewhere"
    elsewhere.mkdir()
    shutil.copyfile(good, elsewhere / "pending.rtupdate")
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(home / "updates"), str(elsewhere)], capture_output=True, text=True)
    assert made.returncode == 0, made.stdout + made.stderr
    result = _apply(pc)
    assert result["ok"] is False and "not where it should be" in result["error"], result
    os.rmdir(home / "updates")                                           # removes the link, not what it points at
    # a theme's folder is a link to somewhere else: the update goes in, that theme does not
    target = tmp / "target"
    target.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(home / "themes" / "ink-dragons"), str(target)], capture_output=True, check=True)
    update.stage(good)
    result = _apply(pc)
    assert result["ok"] is True and any("link to somewhere else" in line for line in result["log"]), result
    assert not list(target.iterdir())


# ---------------- the online check ----------------
class _Site:
    """A stand-in for the builder's website on this PC: serves one folder and notes every request it gets."""

    def __init__(self, folder: Path):
        import http.server
        import threading
        site = self
        self.folder, self.seen, self.redirect = folder, [], {}

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **kw):
                super().__init__(*a, directory=str(folder), **kw)

            def do_GET(self):
                site.seen.append((self.path, dict(self.headers)))
                if self.path in site.redirect:
                    self.send_response(302)
                    self.send_header("Location", site.redirect[self.path])
                    self.end_headers()
                    return
                super().do_GET()

            def log_message(self, *a):
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/feed.json"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def site(pc, monkeypatch):
    s = _Site(pc["tmp"] / "site")
    s.folder.mkdir()
    monkeypatch.setenv("RIGTHEME_UPDATE_FEED", s.url)
    yield s
    s.close()


def _refeed(site, change, key):
    """Rewrite the site's feed.json with `change(feed)` applied, signed with `key`."""
    outer = json.loads((site.folder / "feed.json").read_text(encoding="utf-8"))
    feed = json.loads(outer["signed"])
    change(feed)
    signed = json.dumps(feed)
    (site.folder / "feed.json").write_text(json.dumps({"signed": signed, "signature": update.sign(signed.encode(), key).hex()}), encoding="utf-8")


def test_a_pc_finds_fetches_and_stages_what_the_builders_website_names(pc, site, keys):
    tmp = pc["tmp"]
    first = _pack(tmp, "RigTheme-update-1.rtupdate", serial=20261215090000, notes="First")
    update.publish(first, site.folder)
    second = _pack(tmp, "RigTheme-update-2.rtupdate", serial=20261216090000, notes="Fixes the lights after sleep")
    feed = update.publish(second, site.folder)
    assert sorted(p.name for p in site.folder.iterdir()) == ["RigTheme-update-2.rtupdate", "feed.json"]     # the older file is gone
    assert feed.name == "feed.json" and update.wanted()

    found = update.check_online()
    assert found == {"version": update.__version__, "serial": 20261216090000, "notes": "Fixes the lights after sleep",
                     "made": found["made"], "size": second.stat().st_size}
    note = update.online()
    assert note["available"] == found and note["checked"] and not update.pending_path().exists()            # looking fetches nothing
    info = update.download()
    assert info["serial"] == 20261216090000 and info["parts"] == ["themes"] and update.pending_path().read_bytes() == second.read_bytes()
    assert not (pc["home"] / "updates" / "download.part").exists()

    # nothing about the PC or its owner goes out: two plain requests for fixed addresses
    import getpass
    import platform
    asked = [path for path, _ in site.seen]
    assert set(asked) == {"/feed.json", "/RigTheme-update-2.rtupdate"} and not any("?" in p for p in asked)
    for _, headers in site.seen:
        assert {k.lower() for k in headers} <= {"host", "user-agent", "accept-encoding", "connection"}
        assert headers["User-Agent"] == f"RigTheme/{update.__version__}"
        sent = " ".join(headers.values()).lower()
        assert platform.node().lower() not in sent and getpass.getuser().lower() not in sent

    # once this PC has it, the website has nothing new, and what was noted earlier no longer counts
    (pc["app"] / "release.json").write_text(json.dumps({"serial": 20261216090000}), encoding="utf-8")
    assert update.online()["available"] is None and update.check_online() is None
    with pytest.raises(update.UpdateError, match="up to date"):
        update.download()


def test_a_pc_ignores_a_website_that_is_not_the_builders(pc, site, keys):
    tmp = pc["tmp"]
    good = _pack(tmp, "RigTheme-update-2.rtupdate", serial=20261216090000)
    update.publish(good, site.folder)
    feed_text = (site.folder / "feed.json").read_text(encoding="utf-8")

    def refused(why):
        for fn in (update.check_online, update.download):
            with pytest.raises(update.UpdateError, match=why):
                fn()
        assert not update.pending_path().exists() and not (pc["home"] / "updates" / "download.part").exists()
        assert update.online()["available"] is None

    # the announcement changed after signing, signed by somebody else, or not an announcement at all
    outer = json.loads(feed_text)
    (site.folder / "feed.json").write_text(json.dumps({**outer, "signed": outer["signed"].replace("2026121609", "2027121609")}), encoding="utf-8")
    refused("not the builder's")
    _refeed(site, lambda f: None, keys["theirs"])
    refused("not the builder's")
    (site.folder / "feed.json").write_text("<html>this domain is for sale</html>", encoding="utf-8")
    refused("not the builder's")
    (site.folder / "feed.json").write_bytes(b"x" * (update.MAX_FEED + 10))
    refused("not the builder's")
    # even the builder's own signature cannot point a PC at a file somewhere else
    for where in ("../elsewhere/x.rtupdate", "https://example.com/x.rtupdate", "sub/x.rtupdate", "x.exe"):
        (site.folder / "feed.json").write_text(feed_text, encoding="utf-8")
        _refeed(site, lambda f: f.update(file=where), keys["ours"])
        refused("not the builder's")
    (site.folder / "feed.json").unlink()
    refused("could not reach")

    # the announcement is the builder's but the file on the website is not the one it names
    (site.folder / "feed.json").write_text(feed_text, encoding="utf-8")
    assert update.check_online()["serial"] == 20261216090000
    real = (site.folder / good.name).read_bytes()
    for wrong in (real[:-1] + bytes([real[-1] ^ 1]), real + b"more", real[:-10]):
        (site.folder / good.name).write_bytes(wrong)
        with pytest.raises(update.UpdateError, match="did not arrive whole"):
            update.download()
        assert not update.pending_path().exists() and not (pc["home"] / "updates" / "download.part").exists()
    # an announcement that names an older, genuine file under a later serial
    old = _pack(tmp, "RigTheme-update-1.rtupdate", serial=20261215090000)
    shutil.copyfile(old, site.folder / old.name)
    import hashlib
    _refeed(site, lambda f: f.update(file=old.name, size=old.stat().st_size, sha256=hashlib.sha256(old.read_bytes()).hexdigest()), keys["ours"])
    with pytest.raises(update.UpdateError, match="not the builder's"):
        update.download()
    assert not update.pending_path().exists()


def test_updates_come_over_https_only(pc, site, monkeypatch):
    import sys
    good = _pack(pc["tmp"], "RigTheme-update-2.rtupdate", serial=20261216090000)
    update.publish(good, site.folder)
    for bad in ("http://example.com/feed.json", "ftp://example.com/feed.json", "file:///C:/feed.json", "https://user:pw@example.com/feed.json"):
        monkeypatch.setenv("RIGTHEME_UPDATE_FEED", bad)
        with pytest.raises(update.UpdateError, match="only fetched from an https address"):
            update.check_online()
    # the website may not send RigTheme on to a plain-http address
    monkeypatch.setenv("RIGTHEME_UPDATE_FEED", site.url)
    site.redirect["/feed.json"] = "http://example.com/feed.json"
    with pytest.raises(update.UpdateError, match="somewhere it will not go"):
        update.check_online()
    site.redirect.clear()
    assert update.check_online()
    # the packaged program asks only the address built into it, and never over plain http, this PC included
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    from rigtheme import _update_feed
    assert update.feed_url() == (_update_feed.URL or None)
    assert not update._web_ok(site.url) and update._web_ok("https://example.com/rigtheme/feed.json")
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    # the builder's own setting takes an https address of a .json file and nothing else
    for bad in ("http://example.com/feed.json", "https://example.com/", "example.com/feed.json", "https://u:p@example.com/feed.json"):
        with pytest.raises(update.UpdateError, match="https://"):
            update.write_feed_url(bad)
    assert update._web_ok("https://example.com/rigtheme/feed.json", builder=True)


def test_the_agent_looks_once_a_day_and_the_owner_can_switch_it_off(pc, site):
    update.publish(_pack(pc["tmp"], "RigTheme-update-2.rtupdate", serial=20261216090000), site.folder)
    said = []
    w = update.Watch(log=said.append)
    start = w._next
    assert 290 <= start - __import__("time").time() <= 910               # some minutes after sign-in, not the same on every PC
    w.poll(start - 1)
    assert site.seen == []
    with paths.changing_state() as st:
        st["update_check"] = False
    w.poll(start)
    assert site.seen == [] and not update.wanted()                       # the owner said no: nothing is asked
    with paths.changing_state() as st:
        st["update_check"] = True
    w.poll(start + 3600)
    assert len(site.seen) == 1 and "is waiting" in said[-1] and update.online()["available"]["serial"] == 20261216090000
    w.poll(start + 3600 + 23 * 3600)
    assert len(site.seen) == 1                                           # not again within the day
    # a new agent (the PC was restarted) does not ask again when the last look was recent
    again = update.Watch(log=said.append)
    again.poll(again._next)
    assert len(site.seen) == 1
    # a website that is down is tried again later and never stops the agent
    (site.folder / "feed.json").unlink()
    (pc["home"] / "updates" / "online.json").unlink()
    w.poll(start + 100 * 3600)
    assert "could not look" in said[-1] and w._next == start + 101 * 3600
    # a program built without an address never asks
    os.environ["RIGTHEME_UPDATE_FEED"] = ""
    assert update.feed_url() is None and not update.wanted()
    with pytest.raises(update.UpdateError, match="does not look"):
        update.check_online()


@pytest.mark.skipif(os.name != "nt", reason="the installer is a Windows script")
def test_owner_app_offers_the_update_from_the_website_and_installs_it(pc, site):
    import time
    from test_ui import Client, _finished
    update.publish(_pack(pc["tmp"], "RigTheme-update-2.rtupdate", app=_built(pc["tmp"]), serial=20261216090000, notes="Fixes the lights"), site.folder)
    owner = Client("home")
    try:
        on = owner.call("/api/state")[1]["update"]["online"]
        assert on == {"on": True, "look": True, "checked": None, "tried": None, "available": None}
        job = _finished(owner, owner.call("/api/update/look", {})[1])
        assert job["state"] == "done" and job["result"]["available"]["notes"] == "Fixes the lights"
        assert owner.call("/api/state")[1]["update"]["online"]["available"]["serial"] == 20261216090000
        assert owner.call("/api/update/install", {})[1]["ok"] is False   # looking fetched nothing
        job = _finished(owner, owner.call("/api/update/fetch", {})[1])
        assert job["state"] == "done" and job["result"]["parts"] == ["app", "themes"], job
        assert owner.call("/api/update/install", {})[1] == {"ok": True, "how": "task"}
        for _ in range(240):
            st = owner.call("/api/state")[1]["update"]
            if st["last"]:
                break
            time.sleep(0.25)
        assert st["last"]["ok"] is True and (pc["app"] / "rigthemew.exe").read_bytes() == b"new program"
        st = owner.call("/api/state")[1]["update"]
        assert st["online"]["available"] is None and st["pending"] is None
        # the owner's switch
        assert owner.call("/api/update/online", {"on": False})[1]["ok"] is True
        assert owner.call("/api/state")[1]["update"]["online"]["look"] is False and not update.wanted()
        # a website that is down is said plainly
        (site.folder / "feed.json").unlink()
        job = _finished(owner, owner.call("/api/update/look", {})[1])
        assert job["state"] == "error" and "could not reach" in job["log"]
    finally:
        owner.close()

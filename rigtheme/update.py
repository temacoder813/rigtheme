"""Updates for a PC that is already with its owner.

An update is a FILE (name.rtupdate). The builder makes it; the owner opens it in RigTheme, or RigTheme
fetches it from the builder's website (see "the online check" below). Either way it is the same file and
goes through the same checks: where a file came from counts for nothing.

The file is a zip laid out like the folder the installer takes (the installer, RigTheme/app,
RigTheme/data/themes, RigTheme/builds), plus

  manifest.json   what it is (version, serial, notes) and the size and SHA-256 of every file in it
  manifest.sig    the builder's signature over manifest.json's exact bytes (RSA, PKCS#1 v1.5, SHA-256)

A PC installs a file only when the signature fits the builder's public key, which is built into the program
(rigtheme/_update_key.py), every file in it is the one the manifest names, and its serial is later than the
last one the PC installed. The private key stays on the builder's PC (key_path()); whoever holds it can put
software on every PC that trusts it, so it is never copied anywhere else and never shipped.

Installing needs rights the owner's account does not have (the program is in Program Files). The app only
puts the file where Windows' own task (RigTheme-Update, set up by the installer) finds it;
phase2/apply_update.ps1 runs there as Windows itself, has this module check and unpack the file into a
folder only Windows can write, and runs the installer that came inside it.

The signature check is written out here rather than taken from a library so the program on the PC needs
nothing new. It builds the one padded block a valid signature must turn into and compares all of it, which
is the form of the check that has no parsing to get wrong.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from . import __version__, paths

FORMAT = 1
SUFFIX = ".rtupdate"
TASK = "RigTheme-Update"
MAX_FILES = 20000
MAX_BYTES = 3 * 1024 ** 3
RELEASE = "release.json"                 # in the program folder: the last update installed on this PC
RESULT = "update-result.json"            # in the program folder: how the last install went
BUILT = "built.json"                     # in the program folder: when the payload this PC was built from was made
FEED = "feed.json"                       # on the builder's website: the latest update, signed
MAX_FEED = 64 * 1024
CHECK_EVERY = 24 * 3600                  # the agent asks the builder's website this often
USER_AGENT = f"RigTheme/{__version__}"
INSTALLER = ("install_rigtheme.ps1", "reset_hook.cmd", "ResetConfig.xml", "retired_themes.json")
_SHA256_INFO = bytes.fromhex("3031300d060960864801650304020105000420")
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_STORED = {".mp4", ".webm", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".zip"}


class UpdateError(ValueError):
    pass


# ---------------------------------------------------------------- the signature
def public_key() -> tuple[int, int] | None:
    """The builder's public key built into this program, or None when this copy was built without one.
    From source (the bench, the tests) RIGTHEME_UPDATE_PUBLIC names a stand-in; the packaged program on a
    PC trusts the built-in key and nothing else."""
    stand_in = os.environ.get("RIGTHEME_UPDATE_PUBLIC")
    if stand_in and not getattr(sys, "frozen", False):
        key = _json(Path(stand_in))
        return (int(key["n"], 16), int(key["e"])) if key.get("n") else None
    try:
        from . import _update_key
    except ImportError:
        return None
    return (_update_key.N, _update_key.E) if _update_key.N else None


def _block(data: bytes, size: int) -> int:
    """The padded block a signature of `data` must equal, for a key of `size` bytes (EMSA-PKCS1-v1_5)."""
    tail = _SHA256_INFO + hashlib.sha256(data).digest()
    if size < len(tail) + 11:
        raise UpdateError("the key is too short")
    return int.from_bytes(b"\x00\x01" + b"\xff" * (size - len(tail) - 3) + b"\x00" + tail, "big")


def verify(data: bytes, signature: bytes, key: tuple[int, int]) -> bool:
    n, e = key
    size = (n.bit_length() + 7) // 8
    if len(signature) != size:
        return False
    s = int.from_bytes(signature, "big")
    return s < n and pow(s, e, n) == _block(data, size)


def sign(data: bytes, key: dict) -> bytes:
    n, d = int(key["n"], 16), int(key["d"], 16)
    size = (n.bit_length() + 7) // 8
    return pow(_block(data, size), d, n).to_bytes(size, "big")


def _prime(bits: int) -> int:
    small = [p for p in range(3, 2000, 2) if all(p % q for q in range(3, int(p ** 0.5) + 1, 2))]
    while True:
        c = secrets.randbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if any(c % p == 0 for p in small):
            continue
        d, r = c - 1, 0
        while d % 2 == 0:
            d, r = d // 2, r + 1
        for _ in range(40):                              # Miller-Rabin
            x = pow(secrets.randbelow(c - 3) + 2, d, c)
            if x in (1, c - 1):
                continue
            for _ in range(r - 1):
                x = pow(x, 2, c)
                if x == c - 1:
                    break
            else:
                break
        else:
            return c


def new_key(bits: int = 3072) -> dict:
    """A new signing key. Takes a few seconds."""
    e = 65537
    while True:
        p, q = _prime(bits // 2), _prime(bits - bits // 2)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e and (p * q).bit_length() == bits:
            return {"n": "%x" % (p * q), "e": e, "d": "%x" % pow(e, -1, phi)}


def key_path() -> Path:
    """Where the builder's private key lives: in the builder's own Windows account, outside the project."""
    return Path(os.environ.get("RIGTHEME_UPDATE_KEY") or Path.home() / ".rigtheme" / "update-signing-key.json")


def load_key() -> dict:
    try:
        key = json.loads(key_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UpdateError(f"no signing key at {key_path()}; make one once with: rigtheme update key") from None
    if not all(k in key for k in ("n", "e", "d")):
        raise UpdateError(f"{key_path()} is not a signing key")
    return key


def make_key(force: bool = False) -> Path:
    """Create the builder's key (once) and build its public half into the program's source."""
    path = key_path()
    if path.exists() and not force:
        raise UpdateError(f"{path} already exists. PCs already shipped trust that key: keep it")
    key = new_key()
    probe = b"RigTheme"
    if not verify(probe, sign(probe, key), (int(key["n"], 16), key["e"])):
        raise UpdateError("the new key failed its own check")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(key), encoding="utf-8")
    write_public(key)
    return path


def write_public(key: dict) -> Path:
    out = Path(__file__).resolve().parent / "_update_key.py"
    out.write_text('"""The builder\'s public key for update files. Written by `rigtheme update key`; not a secret."""\n'
                   f'N = 0x{key["n"]}\nE = {int(key["e"])}\n', encoding="utf-8")
    return out


# ---------------------------------------------------------------- this PC
def app_dir() -> Path | None:
    """The folder the program is installed in. The packaged program answers with its own folder and nothing
    else; from source (the bench, the tests) RIGTHEME_APP_DIR names a stand-in."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    env = os.environ.get("RIGTHEME_APP_DIR")
    return Path(env) if env else None


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def installed() -> dict:
    """What this PC has: {"serial", "version", ...} of the last update installed, or of the payload the PC
    was built from (built.json, written by build_payload.ps1) when that is later. A PC fresh from the bench
    therefore refuses an update file made before its own program was. Serial 0: neither is known."""
    app = app_dir()
    rel = _json(app / RELEASE) if app else {}
    built = _json(app / BUILT) if app else {}

    def number(d: dict) -> int:
        try:
            return int(d.get("serial") or 0)
        except (TypeError, ValueError, AttributeError):
            return 0
    return {**rel, "serial": max(number(rel), number(built))}


def pending_path() -> Path:
    return paths.home() / "updates" / ("pending" + SUFFIX)


def can_install() -> bool:
    app = app_dir()
    return bool(os.name == "nt" and public_key() and app and (app / "apply_update.ps1").is_file())


def status() -> dict:
    """What the owner's app shows: this program's version, whether it can take an update, how the last went."""
    app = app_dir()
    last = _json(app / RESULT) if app else {}
    return {"can": can_install(), "version": __version__, "serial": installed()["serial"],
            "last": {k: last.get(k) for k in ("ok", "error", "version", "serial", "notes", "when")} if last else None}


# ---------------------------------------------------------------- reading a file
def _safe(name: str) -> bool:
    parts = name.split("/")
    return bool(name) and not name.startswith("/") and "\\" not in name and ":" not in name \
        and all(p and p not in (".", "..") and not p.endswith((" ", ".")) for p in parts)


def read(path: Path | str, key: tuple[int, int] | None = None) -> dict:
    """Open an update file and return its manifest, after checking the builder's signature and that the zip
    holds exactly the files the manifest lists. File contents are checked by `check` and `unpack`."""
    key = key or public_key()
    if not key:
        raise UpdateError("this copy of RigTheme takes no updates (it was built without the builder's key)")
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile):
        raise UpdateError("that file is not a RigTheme update") from None
    with z:
        infos = z.infolist()
        names = [i.filename for i in infos if not i.is_dir()]
        if len(infos) > MAX_FILES or len(names) != len(set(names)) or not all(_safe(n) for n in names):
            raise UpdateError("that file is not a RigTheme update")
        if "manifest.json" not in names or "manifest.sig" not in names:
            raise UpdateError("that file is not a RigTheme update")
        sizes = {i.filename: i.file_size for i in infos}
        if sizes["manifest.json"] > 8 * 1024 * 1024 or sizes["manifest.sig"] > 4096:
            raise UpdateError("that file is not a RigTheme update")
        raw = z.read("manifest.json")
        if not verify(raw, z.read("manifest.sig"), key):
            raise UpdateError("that update was not made by this PC's builder (its signature does not fit)")
        try:
            man = json.loads(raw.decode("utf-8"))
            files = man["files"]
            serial = int(man["serial"])
            ok = man["format"] == FORMAT and man["product"] == "RigTheme" and serial > 0 and isinstance(files, dict)
            ok = ok and all(isinstance(f, dict) and isinstance(f.get("size"), int) and re.fullmatch(r"[0-9a-f]{64}", str(f.get("sha256")))
                            for f in files.values())
        except (ValueError, KeyError, TypeError):
            ok = False
        if not ok:
            raise UpdateError("that update is in a form this RigTheme does not know; it may need a newer RigTheme first")
        if set(names) - {"manifest.json", "manifest.sig"} != set(files) or any(sizes[n] != f["size"] for n, f in files.items()):
            raise UpdateError("that update file is damaged (its contents do not match its list)")
        if sum(f["size"] for f in files.values()) > MAX_BYTES:
            raise UpdateError("that update is too large")
    return man


def summary(man: dict) -> dict:
    parts = [p for p, prefix in (("app", "RigTheme/app/"), ("themes", "RigTheme/data/themes/"), ("light maps", "RigTheme/builds/"))
             if any(n.startswith(prefix) for n in man["files"])]
    themes = sorted({n.split("/")[3] for n in man["files"] if n.startswith("RigTheme/data/themes/") and n.count("/") >= 4})
    return {"version": str(man.get("version", "")), "serial": int(man["serial"]), "notes": str(man.get("notes", ""))[:2000],
            "made": str(man.get("made", "")), "parts": parts, "themes": themes,
            "size": sum(f["size"] for f in man["files"].values())}


def _copy_checked(z: zipfile.ZipFile, name: str, want: dict, out) -> None:
    h, left = hashlib.sha256(), want["size"]
    with z.open(name) as src:
        while True:
            chunk = src.read(1 << 20)
            if not chunk:
                break
            left -= len(chunk)
            if left < 0:
                break
            h.update(chunk)
            if out is not None:
                out.write(chunk)
    if left != 0 or h.hexdigest() != want["sha256"]:
        raise UpdateError(f"that update file is damaged ({name} is not the file its list names)")


def check(path: Path | str, key: tuple[int, int] | None = None) -> dict:
    """Everything `read` checks, and that every file in it is the one the signed list names."""
    man = read(path, key)
    with zipfile.ZipFile(path) as z:
        for name, want in man["files"].items():
            _copy_checked(z, name, want, None)
    return man


def newer(man: dict) -> None:
    """Refuse an update this PC already has, or one older than what it has: nobody can put an old one back."""
    have = installed()["serial"]
    if int(man["serial"]) <= have:
        raise UpdateError("this PC already has this update" if int(man["serial"]) == have
                          else "this PC already has a newer update than that one")


def unpack(path: Path | str, dest: Path | str, key: tuple[int, int] | None = None, only_newer: bool = False) -> dict:
    """Check an update file and unpack it into `dest` (which must not exist). Nothing is left behind unless
    every file checked out."""
    dest = Path(dest)
    man = read(path, key)
    if only_newer:
        newer(man)
    if dest.exists():
        raise UpdateError(f"{dest} already exists")
    try:
        dest.mkdir(parents=True)
        with zipfile.ZipFile(path) as z:
            for name, want in man["files"].items():
                out = dest.joinpath(*name.split("/"))
                out.parent.mkdir(parents=True, exist_ok=True)
                with open(out, "wb") as f:
                    _copy_checked(z, name, want, f)
            (dest / "manifest.json").write_bytes(z.read("manifest.json"))
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return man


# ---------------------------------------------------------------- the owner's side
def stage(path: Path | str) -> dict:
    """The owner chose this file: check all of it, then put it where the installing task looks."""
    man = check(path)
    newer(man)
    dest = pending_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if Path(path).resolve() != dest.resolve():
        tmp = dest.with_suffix(".part")
        shutil.copyfile(path, tmp)
        os.replace(tmp, dest)
    return summary(man)


def start() -> str:
    """Have Windows install the staged update. Returns "task" when Windows' own task took it, "asked" when
    Windows asked the owner for permission instead (a PC whose task could not be started)."""
    app = app_dir()
    if not can_install():
        raise UpdateError("this copy of RigTheme cannot install updates")
    if not pending_path().is_file():
        raise UpdateError("choose the update file first")
    script = app / "apply_update.ps1"
    (paths.home() / "updates" / "reopen").write_text(str(int(time.time())), encoding="ascii")   # the agent reopens the app
    ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if not getattr(sys, "frozen", False):
        # From source there is no installed program to replace: the bench and the tests run the same script
        # against stand-in folders, as the signed-in user.
        subprocess.Popen(sandbox_command(script, app), creationflags=_NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "task"
    if subprocess.run(["schtasks", "/run", "/tn", TASK], capture_output=True, creationflags=_NO_WINDOW).returncode == 0:
        return "task"
    import ctypes
    got = ctypes.windll.shell32.ShellExecuteW(None, "runas", ps, f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{script}"',
                                               None, 0)
    if got <= 32:
        raise UpdateError("Windows did not let the update start")
    return "asked"


def sandbox_command(script: Path, app: Path) -> list[str]:
    """The installing script as the bench and the tests run it: this source tree stands in for the program."""
    exe = paths.home() / "updates" / "rigtheme-from-source.cmd"
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text(f'@set "PYTHONPATH={Path(__file__).resolve().parent.parent}"\r\n@"{sys.executable}" -m rigtheme %*\r\n', encoding="ascii")
    ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Sandbox",
            "-App", str(app), "-Data", str(paths.home()), "-Exe", str(exe)]


# ---------------------------------------------------------------- the online check
# One address is built into the program (rigtheme/_update_feed.py, set once with `rigtheme update host`).
# There the builder keeps two things: feed.json, a few signed lines naming the latest update, and that
# update's file. Once a day the agent fetches feed.json. That is all "checking" is: a plain request for a
# fixed address. Nothing about the PC or its owner is sent, no serial number, no identifier, no list of what
# is installed. As with any website, the host sees the PC's internet address and the words "RigTheme/<version>".
#
# Nothing fetched is trusted for where it came from. The feed must carry the builder's signature or it is
# ignored, so a tampered website can neither announce an update nor point the PC at a file elsewhere. The
# file is then checked against the size and SHA-256 the feed names, and after that goes through stage() like
# a file the owner chose: signature, every file inside, later than what the PC has. Nothing installs by
# itself: the owner sees what the update is and presses Install.
_FEED_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.rtupdate")


def feed_url() -> str | None:
    """The address this program asks for updates, or None when it was built without one (it then never
    looks). From source (the bench, the tests) RIGTHEME_UPDATE_FEED names a stand-in."""
    stand_in = os.environ.get("RIGTHEME_UPDATE_FEED")
    if stand_in is not None and not getattr(sys, "frozen", False):
        return stand_in or None
    try:
        from . import _update_feed
    except ImportError:
        return None
    return _update_feed.URL or None


def write_feed_url(url: str) -> Path:
    """Build the address into the program's source (the builder's side; takes effect in the next build)."""
    url = url.strip()
    if url and not _web_ok(url, builder=True):
        raise UpdateError("the address must start with https:// and name a file, like https://example.com/rigtheme/feed.json")
    out = Path(__file__).resolve().parent / "_update_feed.py"
    out.write_text('"""Where this program asks for updates. Written by `rigtheme update host`; empty = it never asks."""\n'
                   f"URL = {url!r}\n", encoding="utf-8")
    return out


def _web_ok(url: str, builder: bool = False) -> bool:
    """Only https. From source, plain http to this same PC as well (the tests' stand-in website)."""
    from urllib.parse import urlsplit
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    if u.username or u.password or not u.hostname:
        return False
    if u.scheme == "https":
        return not builder or u.path.endswith(".json")
    return u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost") and not builder and not getattr(sys, "frozen", False)


def _open(url: str, timeout: float = 15.0):
    import urllib.request

    class Careful(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not _web_ok(newurl):
                raise UpdateError("the builder's website sent RigTheme somewhere it will not go")
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    if not _web_ok(url):
        raise UpdateError("updates are only fetched from an https address")
    from . import net
    opener = net.opener(Careful)                 # as build_opener, plus a new PC's missing root certificates (net.py)
    return opener.open(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout)


def _reach(what, *args):
    """Run a fetch; whatever goes wrong on the way becomes one plain sentence."""
    try:
        return what(*args)
    except UpdateError:
        raise
    except Exception as e:                       # no connection, no such page, a timeout, a broken answer
        raise UpdateError(f"could not reach the builder's website ({type(e).__name__})") from None


def online_path() -> Path:
    return paths.home() / "updates" / "online.json"


def wanted() -> bool:
    """Whether this PC looks online: the program has an address, it can install, and the owner has not said no."""
    return bool(feed_url()) and can_install() and paths.get_state().get("update_check", True) is not False


def fetch_feed() -> dict:
    """The latest update the builder's website names: {"version", "serial", "notes", "made", "size", "sha256",
    "url"}. Raises UpdateError unless it carries the builder's signature."""
    from urllib.parse import urljoin
    url, key = feed_url(), public_key()
    if not url or key is None:
        raise UpdateError("this copy of RigTheme does not look for updates online")

    def get():
        with _open(url) as r:
            return r.read(MAX_FEED + 1)
    raw = _reach(get)
    try:
        if len(raw) > MAX_FEED:
            raise ValueError
        outer = json.loads(raw.decode("utf-8"))
        signed, signature = outer["signed"], bytes.fromhex(outer["signature"])
        if not isinstance(signed, str) or not verify(signed.encode("utf-8"), signature, key):
            raise ValueError
        feed = json.loads(signed)
        if feed.get("format") != FORMAT or feed.get("product") != "RigTheme" or not _FEED_FILE.fullmatch(str(feed["file"])):
            raise ValueError
        size, serial, digest = int(feed["size"]), int(feed["serial"]), str(feed["sha256"]).lower()
        if not 0 < size <= MAX_BYTES or serial <= 0 or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UpdateError("what the builder's website answered is not the builder's") from None
    return {"version": str(feed.get("version", "")), "serial": serial, "notes": str(feed.get("notes", ""))[:2000],
            "made": str(feed.get("made", "")), "size": size, "sha256": digest, "url": urljoin(url, feed["file"])}


def _shown(feed: dict) -> dict:
    return {k: feed[k] for k in ("version", "serial", "notes", "made", "size")}


def check_online() -> dict | None:
    """Ask once. Returns the update that is waiting on the builder's website, or None when this PC has the
    latest. The answer is noted for the app (updates/online.json); a failed try is noted too and raises."""
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        feed = fetch_feed()
    except UpdateError:
        paths.write_json(online_path(), {**online(), "tried": now})
        raise
    found = _shown(feed) if feed["serial"] > installed()["serial"] else None
    paths.write_json(online_path(), {"checked": now, "tried": now, "available": found})
    return found


def online() -> dict:
    """What the last look found: {"checked", "tried", "available"}. Only ever shown; never acted on."""
    note = paths.read_json(online_path(), {})
    note = note if isinstance(note, dict) else {}
    found = note.get("available")
    try:
        if not isinstance(found, dict) or int(found["serial"]) <= installed()["serial"]:
            found = None
    except (KeyError, TypeError, ValueError):
        found = None
    return {"checked": note.get("checked"), "tried": note.get("tried"), "available": found}


def download(progress=None) -> dict:
    """Fetch the update the builder's website names and leave it ready to install, as stage() does for a file
    the owner chose. The website is asked afresh: nothing noted on this PC earlier is taken on trust."""
    feed = fetch_feed()
    if feed["serial"] <= installed()["serial"]:
        raise UpdateError("RigTheme is up to date")
    part = paths.home() / "updates" / "download.part"
    part.parent.mkdir(parents=True, exist_ok=True)

    def get():
        h, got = hashlib.sha256(), 0
        with _open(feed["url"], timeout=30.0) as r, open(part, "wb") as out:
            while True:
                chunk = r.read(1 << 18)
                if not chunk:
                    break
                got += len(chunk)
                if got > feed["size"]:
                    break                                  # more than was promised: stop taking it
                h.update(chunk)
                out.write(chunk)
                if progress:
                    progress(got, feed["size"])
        return got, h.hexdigest()
    try:
        got, digest = _reach(get)
        if got != feed["size"] or digest != feed["sha256"]:
            raise UpdateError("the update did not arrive whole; try again")
        info = stage(part)
        if info["serial"] != feed["serial"]:
            pending_path().unlink(missing_ok=True)
            raise UpdateError("what the builder's website answered is not the builder's")
        return info
    finally:
        part.unlink(missing_ok=True)


class Watch:
    """The agent's daily look. A first look some minutes after sign-in (not the same minute on every PC),
    then once a day; after a failed try, again in an hour. Never raises, never installs."""

    def __init__(self, log=None):
        self.log = log or (lambda m: None)
        self._next = time.time() + 300 + secrets.randbelow(600)
        self._stop = None
        self._thread = None

    def poll(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if now < self._next:
            return
        self._next = now + 3600
        try:
            if not wanted():
                return
            import calendar
            last = online().get("checked")
            if last:
                try:
                    age = now - calendar.timegm(time.strptime(last, "%Y-%m-%dT%H:%M:%SZ"))
                    if 0 <= age < CHECK_EVERY - 3600:      # looked not long ago (the PC was restarted since)
                        self._next = now + (CHECK_EVERY - age)
                        return
                except ValueError:
                    pass
            found = check_online()
            self._next = now + CHECK_EVERY
            self.log(f"update: {'RigTheme ' + found['version'] + ' is waiting' if found else 'this PC has the latest'}")
        except Exception as e:
            self.log(f"update: could not look ({e})"[:160])

    def start(self) -> "Watch":
        import threading
        self._stop = threading.Event()

        def loop():
            while not self._stop.is_set():
                self.poll()
                self._stop.wait(60)
        self._thread = threading.Thread(target=loop, name="update-watch", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._stop:
            self._stop.set()


def publish(update_file: Path | str, site: Path | str, key: dict | None = None) -> Path:
    """The builder's side: make `site` the folder to put on the website. It holds the update file and
    feed.json naming it; earlier update files in it are removed. Returns feed.json's path."""
    update_file, site = Path(update_file), Path(site)
    man = check(update_file)                               # only a file PCs would accept is announced
    key = key or load_key()
    if public_key() != (int(key["n"], 16), int(key["e"])):
        raise UpdateError("the signing key is not the one this program's source carries (rigtheme/_update_key.py): "
                          "PCs would ignore the website")
    if _FEED_FILE.fullmatch(update_file.name) is None:
        raise UpdateError(f"{update_file.name}: an update file on the website needs a plain name (letters, digits, . _ -)")
    site.mkdir(parents=True, exist_ok=True)
    for old in site.glob("*" + SUFFIX):
        if old.resolve() != update_file.resolve():
            old.unlink()
    target = site / update_file.name
    if target.resolve() != update_file.resolve():
        shutil.copyfile(update_file, target)
    h = hashlib.sha256()
    with open(target, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    signed = json.dumps({"format": FORMAT, "product": "RigTheme", "version": man.get("version", ""), "serial": int(man["serial"]),
                         "notes": man.get("notes", ""), "made": man.get("made", ""), "file": target.name,
                         "size": target.stat().st_size, "sha256": h.hexdigest()}, indent=1, sort_keys=True)
    out = site / FEED
    out.write_text(json.dumps({"signed": signed, "signature": sign(signed.encode("utf-8"), key).hex()}, indent=1), encoding="utf-8")
    return out


# ---------------------------------------------------------------- the builder's side
def pack(out: Path | str, *, repo: Path, app: Path | None = None, themes: list[Path] = (), light_maps: Path | None = None,
         notes: str = "", version: str = __version__, serial: int | None = None, key: dict | None = None) -> dict:
    """Make an update file. `app` is the built program folder (dist/RigThemeApp), `themes` are theme folders,
    `light_maps` is a folder of build profiles (deploy/builds): the installer picks the one that fits each PC."""
    key = key or load_key()
    public = (int(key["n"], 16), int(key["e"]))
    if public_key() != public:
        raise UpdateError("the signing key is not the one this program's source carries (rigtheme/_update_key.py): "
                          "PCs would refuse the file")
    entries: dict[str, Path] = {}
    for name in INSTALLER:
        entries[name] = repo / "phase2" / name
    if app:
        if not (app / "rigthemew.exe").is_file():
            raise UpdateError(f"no built program in {app}")
        for p in sorted(app.rglob("*")):
            if p.is_file() and p.name not in (RELEASE, RESULT):
                entries["RigTheme/app/" + p.relative_to(app).as_posix()] = p
        entries["RigTheme/app/bench_check.ps1"] = repo / "tools" / "bench_check.ps1"
        entries["RigTheme/app/apply_update.ps1"] = repo / "phase2" / "apply_update.ps1"
    from .theme import load_theme
    for folder in themes:
        theme = load_theme(folder)                       # a theme that is not valid stops the build here
        for p in sorted(Path(folder).rglob("*")):
            if p.is_file() and p.name != "theme.orig.json":
                entries[f"RigTheme/data/themes/{theme.id}/" + p.relative_to(folder).as_posix()] = p
    if light_maps:
        for p in sorted(Path(light_maps).glob("*.json")):
            json.loads(p.read_text(encoding="utf-8-sig"))    # a broken profile stops the build here
            entries["RigTheme/builds/" + p.name] = p
    if len(entries) <= len(INSTALLER):
        raise UpdateError("an update needs something in it: the program, themes or light maps")
    missing = [str(p) for p in entries.values() if not p.is_file()]
    if missing or not all(_safe(n) for n in entries):
        raise UpdateError("cannot pack: " + ", ".join(missing or [n for n in entries if not _safe(n)]))
    files = {}
    for name, p in entries.items():
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        files[name] = {"size": p.stat().st_size, "sha256": h.hexdigest()}
    man = {"format": FORMAT, "product": "RigTheme", "version": version,
           "serial": int(serial or time.strftime("%Y%m%d%H%M%S", time.gmtime())),
           "made": time.strftime("%Y-%m-%d", time.gmtime()), "notes": notes.strip(), "files": files}
    raw = json.dumps(man, indent=1, sort_keys=True).encode("utf-8")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        z.writestr("manifest.json", raw)
        z.writestr("manifest.sig", sign(raw, key))
        for name, p in entries.items():
            z.write(p, name, compress_type=zipfile.ZIP_STORED if p.suffix.lower() in _STORED else zipfile.ZIP_DEFLATED)
    if check(tmp, public)["files"] != files:             # what was written is what a PC will accept
        raise UpdateError("the packed file did not read back as written")
    os.replace(tmp, out)
    return man

"""Cooler programs RigTheme does not replace, and must not neglect.

Some screens are still run by their maker's program: the Sudokoo AIO's screen and ring light by MasterCraft.
RigTheme leaves the device alone, but it looks after the program. On 2026-12-12 Windows installed a driver for a
mouse and restarted every USB input device for a few seconds. MasterCraft looked for its screen once, one second
later, did not find it and never looked again: the AIO sat dark until the next sleep or restart. RigTheme's own
screen came back by itself, because the agent keeps looking.

So the agent reads what the maker's program says about its screen in its own log, and when the program has lost
the screen while the screen is plugged in, it restarts the program, the same way Windows starts it at sign-in.
A program the owner closed is left closed.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

KNOWN = [
    {
        "id": "mastercraft",
        "name": "Sudokoo MasterCraft",
        "what": "AIO screen",
        "run_value": "MasterCraft",                     # its sign-in entry under HKCU ...\Run
        "exe": [r"C:\MasterCraft\MasterCraft.exe"],
        "args": "-autoRun",                              # how Windows starts it at sign-in: no window
        "log": r"%APPDATA%\MasterCraft\logs\main.log",
        "ok": r"HID usb device\[[^\]]*\]: \S+ ok",
        "lost": r"HID device not found|Cannot write to hid device|try reload device",
        "usb": [(0x381C, 0x0005)],
    },
]

GRACE = 20.0          # seconds a program gets to find its screen again by itself
COOLDOWN = 120.0      # seconds between two restarts of the same program
PER_HOUR = 3          # restarts of one program in an hour; after that the fault is not one a restart mends
_NO_WINDOW = 0x08000000


def _split(command: str) -> tuple[str, str]:
    """A sign-in command line as (program, arguments)."""
    command = command.strip()
    if command.startswith('"'):
        exe, _, rest = command[1:].partition('"')
        return exe, rest.strip()
    m = re.match(r"(.+?\.exe)\b(.*)", command, re.I)
    return (m.group(1), m.group(2).strip()) if m else (command, "")


class Probe:
    """Everything the guard asks of Windows, in one place, so the tests can stand in for it."""

    def command(self, c: dict) -> tuple[Path, str] | None:
        """The program and its arguments, from its own sign-in entry if it has one. None: not installed."""
        if os.name == "nt" and c.get("run_value"):
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                    exe, args = _split(str(winreg.QueryValueEx(k, c["run_value"])[0]))
                if Path(exe).is_file():
                    return Path(exe), args
            except OSError:
                pass
        for exe in c.get("exe") or []:
            if Path(exe).is_file():
                return Path(exe), c.get("args", "")
        return None

    def running(self, exe: Path) -> list:
        import psutil
        want, found = os.path.normcase(str(exe)), []
        for p in psutil.process_iter(["exe"]):
            try:
                if p.info["exe"] and os.path.normcase(p.info["exe"]) == want:
                    found.append(p)
            except Exception:
                continue
        return found

    def log_path(self, c: dict) -> Path:
        return Path(os.path.expandvars(c["log"]))

    def plugged_in(self, c: dict) -> bool:
        try:
            import hid
            return any(hid.enumerate(vid, pid) for vid, pid in c.get("usb") or [])
        except Exception:
            return True                                  # cannot tell: do not hold a restart back for it

    def stop(self, exe: Path) -> None:
        import psutil
        procs = self.running(exe)
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass
        _, alive = psutil.wait_procs(procs, timeout=8)
        for p in alive:
            try:
                p.kill()
            except Exception:
                pass

    def start(self, exe: Path, args: str) -> None:
        """Start the program outside this one's scheduled task.

        Windows ends everything a task started when the task is stopped, and the agent is stopped at every
        RigTheme update. A program started through Windows' own process service belongs to no task.
        """
        line = f'"{exe}" {args}'.strip()
        env = {**os.environ, "RT_LINE": line, "RT_DIR": str(exe.parent)}
        ps = ("exit (Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
              "-Arguments @{CommandLine=$env:RT_LINE; CurrentDirectory=$env:RT_DIR}).ReturnValue")
        try:
            done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], env=env,
                                  capture_output=True, timeout=40, creationflags=_NO_WINDOW)
            if done.returncode == 0:
                return
        except Exception:
            pass
        subprocess.Popen(line, cwd=str(exe.parent), creationflags=0x00000008 | 0x00000200)   # detached, own group


def last_word(path: Path, ok: str, lost: str, tail: int = 262144) -> tuple[str, str, float]:
    """What the program last said about its screen: ('ok' | 'lost' | '', the line, seconds since it wrote).

    The age is the file's, not the line's: these programs write nothing more once they give up, and the clock
    in their lines is not always the PC's.
    """
    try:
        age = max(0.0, time.time() - path.stat().st_mtime)
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - tail))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return "", "", 0.0
    word, line = "", ""
    for ln in text.splitlines():
        if re.search(lost, ln):
            word, line = "lost", ln
        elif re.search(ok, ln):
            word, line = "ok", ln
    return word, line.strip()[:160], age


def check(c: dict, probe: Probe | None = None) -> dict:
    """One program's state: absent (not installed), closed, ok, lost, unplugged, or running (it has said nothing)."""
    probe = probe or Probe()
    out = {"id": c["id"], "name": c["name"], "what": c.get("what", "screen"), "state": "absent", "detail": "", "age": 0.0}
    cmd = probe.command(c)
    if cmd is None:
        return out
    if not probe.running(cmd[0]):
        return {**out, "state": "closed", "detail": "installed, not running"}
    word, line, age = last_word(probe.log_path(c), c["ok"], c["lost"])
    if word == "lost":
        state = "lost" if probe.plugged_in(c) else "unplugged"
        return {**out, "state": state, "detail": line, "age": age}
    return {**out, "state": "ok" if word == "ok" else "running", "detail": line, "age": age}


def revive(c: dict, probe: Probe | None = None) -> bool:
    """Close the program and start it again the way Windows does at sign-in. False: it is not installed."""
    probe = probe or Probe()
    cmd = probe.command(c)
    if cmd is None:
        return False
    probe.stop(cmd[0])
    probe.start(*cmd)
    return True


class Guard:
    """Called by the agent every few seconds. Restarts a cooler program that lost its screen and gave up."""

    def __init__(self, log=print, known: list[dict] | None = None, probe: Probe | None = None,
                 clock=time.monotonic, every: float = 10.0):
        self.log, self.known, self.probe, self.clock, self.every = log, KNOWN if known is None else known, probe or Probe(), clock, every
        self.states: dict[str, dict] = {}
        self._next = 0.0
        self._restarts: dict[str, list[float]] = {}
        self._owed: dict[str, float] = {}             # stopped by us and not seen running since: start it again
        self._said: dict[str, str] = {}

    def report(self) -> list[dict]:
        return [{k: s[k] for k in ("id", "name", "what", "state")} for s in self.states.values() if s["state"] != "absent"]

    def _say(self, c: dict, key: str, text: str) -> None:
        if self._said.get(c["id"]) != key:
            self._said[c["id"]] = key
            self.log(f"cooler: {c['name']} ({c.get('what', 'screen')}) {text}")

    def tick(self) -> None:
        now = self.clock()
        if now < self._next:
            return
        self._next = now + self.every
        for c in self.known:
            try:
                self._look(c, now)
            except Exception as e:                   # a guard must never take the agent down with it
                self._say(c, f"error {e.__class__.__name__}", f"could not be checked ({e.__class__.__name__}: {e})")

    def _look(self, c: dict, now: float) -> None:
        st = self.states[c["id"]] = check(c, self.probe)
        state, done = st["state"], self._restarts.setdefault(c["id"], [])
        done[:] = [t for t in done if now - t < 3600]
        if state in ("ok", "running"):
            self._owed.pop(c["id"], None)
            self._say(c, state, "is running its screen" if state == "ok" else "is running")
            return
        if state == "closed" and c["id"] in self._owed and now - self._owed[c["id"]] >= 15:
            self._owed[c["id"]] = now                # our own restart left it closed: start it again
            self.probe.start(*self.probe.command(c))
            self.log(f"cooler: {c['name']} was not running after its restart; started it again")
            return
        if state == "unplugged":
            self._say(c, state, "lost its screen and the screen is not plugged in; nothing to restart")
            return
        if state != "lost":
            if state == "closed" and c["id"] not in self._owed:
                self._say(c, state, "is installed but closed; left closed")
            return
        if st["age"] < GRACE or (done and now - done[-1] < COOLDOWN):
            return                                   # give it, or our last restart, time
        if len(done) >= PER_HOUR:
            self._say(c, "gave up", f"lost its screen again after {PER_HOUR} restarts in an hour; left alone until the hour is over")
            return
        done.append(now)
        self._owed[c["id"]] = now
        self._said.pop(c["id"], None)
        self.log(f"cooler: {c['name']} lost its {c.get('what', 'screen')} {st['age']:.0f} s ago and gave up "
                 f"({st['detail'][-60:]}); restarting it")
        revive(c, self.probe)

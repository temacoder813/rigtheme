"""The background program on each PC: keeps the screen and the lights on-theme.

It needs no network. Everything it shows comes from the RigTheme folder on
the PC, which is why a customer's machine keeps working with no hub.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PIL import Image

from . import companions, devices, hardware, layouts, looks, paths, update
from .lighting import LightingRunner, OpenRGBLighting, SimLighting, with_choice
from .render import Compositor, bake_mp4, render_overlay, screen_colors
from .sensors import Sensors, demo_values
from .theme import Theme, ThemeError, list_themes, load_theme
from .weather import Weather

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

FALLBACK = Theme({
    "schema": 1, "id": "fallback", "name": "Fallback",
    "screen": {"fps": 10, "background": {"type": "generated", "generator": "solid", "params": {"color": "#0B0E13"}},
               "widgets": [{"type": "clock", "x": 0.5, "y": 0.5, "size": 0.22, "color": "#FFFFFF", "font": "light"}]},
    "lighting": {"effect": "static", "colors": ["#FFFFFF"], "brightness": 0.6},
})


def make_logger() -> logging.Logger:
    log = logging.getLogger("rigtheme")
    if not log.handlers:
        log.setLevel(logging.INFO)
        fmt = logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S")
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        log.addHandler(stream)
        try:
            fh = RotatingFileHandler(paths.ensure_home() / "rigtheme.log", maxBytes=512_000, backupCount=2,
                                     encoding="utf-8")
            fh.setFormatter(fmt)
            log.addHandler(fh)
        except OSError:
            pass
    return log


class DeviceRunner(threading.Thread):
    """Drives one LCD until it fails or the agent stops."""

    def __init__(self, agent: "Agent", device, key: str):
        super().__init__(name=f"lcd-{key}", daemon=True)
        self.agent, self.device, self.key = agent, device, key
        self.frames = 0
        self.shown = -1                     # the theme change (agent.generation) this panel is showing
        self.error: str | None = None
        self.beat = time.monotonic()        # last moment the panel took something from us
        self.stalled = False

    def _apply_brightness(self, theme: Theme) -> None:
        """The owner's brightness setting wins over the theme's; sent only when it changes."""
        want = self.agent.screen_brightness
        if want is None:
            want = theme.screen.get("brightness")
        if want is not None and want != getattr(self, "_brightness", None):
            self.device.set_brightness(int(want))
            self._brightness = want

    def _logical_size(self) -> tuple[int, int, int]:
        info = self.device.info
        rot = int((self.agent.profile.get("screens") or {}).get(info.serial or info.driver, {}).get("rotate", 0)) % 360
        return (info.height, info.width, rot) if rot in (90, 270) else (info.width, info.height, rot)

    def _stream(self, theme: Theme, generation: int) -> None:
        w, h, rot = self._logical_size()
        comp = Compositor(theme, w, h, self.agent.ffmpeg)
        fps = max(1.0, min(float(theme.screen.get("fps", 24)), self.device.max_fps))
        uses_screen = "screen" in str(theme.lighting)
        try:
            t0 = time.monotonic()
            self.agent.lighting.sync()
            nxt = t0
            while not self.agent.stopping.is_set() and self.agent.generation == generation:
                img = comp.frame(time.monotonic() - t0, self.agent.values())
                if uses_screen and self.frames % 4 == 0:
                    self.agent.lighting.screen = screen_colors(img, 24)
                if rot:
                    img = img.rotate(-rot, expand=True)
                self.device.send_frame(img)
                self.frames += 1
                self.shown = generation
                self.beat = time.monotonic()
                self._apply_brightness(theme)
                nxt += 1.0 / fps
                delay = nxt - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                else:
                    nxt = time.monotonic()        # fell behind: do not try to catch up
        finally:
            comp.close()

    def _upload(self, theme: Theme, generation: int) -> None:
        info, q = self.device.info, getattr(self.device, "quirks", {})
        w, h = info.width, info.height
        cache = paths.home() / "cache"
        cache.mkdir(parents=True, exist_ok=True)
        bg = theme.screen.get("background") or {}
        animated = bg.get("type") == "video" or (bg.get("type") == "generated" and bg.get("generator") != "solid")
        if animated and q.get("video_upload", True) and self.agent.ffmpeg:
            path = cache / f"{theme.id}-v{theme.version}-{w}x{h}.mp4"
            if not path.is_file():
                self.beat = time.monotonic() + 600      # rendering the loop can take minutes on a slow PC
                bake_mp4(theme, w, h, path, self.agent.ffmpeg, max_bytes=getattr(self.device, "max_file", None))
            if path.stat().st_size > getattr(self.device, "max_file", path.stat().st_size):
                self.agent.log.info("%s: the baked loop is too large for this panel, showing a still", info.name)
                animated = False
        if animated and q.get("video_upload", True) and self.agent.ffmpeg:
            self.beat = time.monotonic() + 60           # a few MB over USB HID
            self.device.set_background(path, "video")
            self.agent.lighting.sync()                  # the panel starts its loop now: start the lights with it
        else:
            comp = Compositor(theme.without_overlay(), w, h, self.agent.ffmpeg)
            path = cache / f"{theme.id}-v{theme.version}-{w}x{h}.png"
            comp.frame(0.0, {}).save(path)
            comp.close()
            self.device.set_background(path, "image")
        self.shown = generation                         # the new picture is up: the lights may follow
        every = float(q.get("overlay_seconds", 2.0))
        alive = float(q.get("keepalive_seconds", 20.0))
        last_alive = time.monotonic()
        timed = drawn = False
        while not self.agent.stopping.is_set() and self.agent.generation == generation:
            # `drawn`: the owner can take every readout away while a theme is up; the panel keeps the last
            # overlay it was sent, so it gets one empty overlay to clear it.
            if theme.widgets(w, h) or drawn:
                began = time.monotonic()
                drawn = bool(theme.widgets(w, h))
                self.device.set_overlay(render_overlay(theme, w, h, self.agent.values()))
                last_alive = time.monotonic()
                if not timed:                           # once per theme: how long the panel takes to take an overlay
                    timed = True
                    self.agent.log.info("%s: overlay sent in %.1f s", info.name, last_alive - began)
            elif time.monotonic() - last_alive >= alive:
                self.device.keepalive()
                last_alive = time.monotonic()
            self.frames += 1
            self.beat = time.monotonic()
            self._apply_brightness(theme)
            until = time.monotonic() + every            # sleep in short steps: a new look must not wait for this
            while time.monotonic() < until and self.agent.generation == generation and not self.agent.stopping.is_set():
                self.agent.stopping.wait(0.1)

    def run(self) -> None:
        log = self.agent.log
        try:
            while not self.agent.stopping.is_set():
                theme, generation = self.agent.theme, self.agent.generation
                self._brightness = None
                self._apply_brightness(theme)
                log.info("%s: showing theme %s", self.device.info.name, theme.id)
                (self._stream if self.device.mode == "stream" else self._upload)(theme, generation)
        except Exception as e:                       # unplugged, bad theme asset, driver fault
            self.error = f"{e.__class__.__name__}: {e}"
            log.info("%s: stopped (%s)", self.device.info.name, self.error)
        finally:
            self.device.close()


def _openrgb_running() -> bool:
    """Is an OpenRGB process already there? (Windows only; elsewhere the answer is no.)"""
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OpenRGB.exe", "/NH"], capture_output=True, text=True,
                             timeout=15, creationflags=_NO_WINDOW).stdout
    except Exception:
        return False
    return "openrgb.exe" in out.lower()


class Agent:
    def __init__(self, sim_screens: list[tuple[int, int]] | None = None, sim_lighting: bool = False,
                 preview_dir: Path | None = None):
        self.log = make_logger()
        self.cfg = paths.load_config()
        self.ffmpeg = paths.find_ffmpeg(self.cfg)
        self.sim_screens, self.preview_dir = sim_screens, preview_dir
        self.simulated = bool(sim_screens)
        self.stopping = threading.Event()
        self.generation = 0
        self.theme: Theme = FALLBACK
        self.profile: dict = {}
        self.runners: dict[str, DeviceRunner] = {}
        self.sensors = Sensors(self.cfg.get("lhm_url", ""))
        self.weather = Weather(log=self.log.info)
        self.updates = update.Watch(log=self.log.info)      # once a day: is there an update on the builder's website?
        self.hardware = hardware.Watch(log=self.log.info)   # notes what this PC has: its screen, every light device
        self._light_theme: Theme | None = None       # the theme whose lighting is in force (see sync_lights)
        self._theme_at = 0.0
        self._ready_at: float | None = None
        self.lights_delay = 0.0
        self._lights_down = 0.0                      # when the lighting server was last seen missing
        self._revived = 0.0
        self.rotator = looks.Rotator()
        self.guard = None                            # looks after the cooler maker's own program (companions.py)
        if not self.simulated and self.cfg.get("companions", True):
            self.guard = companions.Guard(self.log.info)
        backend = SimLighting() if sim_lighting else OpenRGBLighting(self.cfg["openrgb_host"], int(self.cfg["openrgb_port"]))
        self.lighting = LightingRunner(backend, float(self.cfg.get("lighting_fps", 30)), log=self.log.info)
        self._stamp = None
        self._settings = None
        self._status = None
        self.screen_brightness: int | None = None
        self._t0 = time.monotonic()

    def values(self) -> dict:
        if self.simulated:
            return demo_values(time.monotonic() - self._t0)
        return {**self.sensors.values, **self.weather.values}

    def _theme_stamp(self):
        tid = paths.get_state().get("active_theme", "")
        tj = paths.themes_dir() / tid / "theme.json"
        bj = paths.home() / "build.json"
        return (tid, *(p.stat().st_mtime_ns if p.is_file() else 0 for p in (tj, bj)))

    def apply_settings(self, force: bool = False) -> None:
        """The owner's own settings (brightness, lights on/off) sit on top of whatever theme is active.

        They change without restarting the screen, so moving a slider never makes a video jump.
        """
        st = paths.get_state()
        source = self._light_theme or self.theme         # during a change the lights wait for the screen
        style = looks.styles(st).get(source.id) or {}    # the owner's style for this theme
        settings = (st.get("screen_brightness"), st.get("light_brightness", 100), st.get("lights_on", True),
                    bool(st.get("identify")), float(st.get("light_test") or 0),
                    style.get("effect") or "", style.get("speed"), style.get("color") or "")
        self.lighting.identify = settings[3]
        self.lighting.hold = bool(st.get("lights_hold"))
        # The clock and gauges contrast with the colour the lights really show: the owner's choice when there
        # is one. The overlay is redrawn every couple of seconds, so this needs no restart of the screen.
        own = (looks.styles(st).get(self.theme.id) or {}).get("color")
        if own:
            self.theme.data["key_color"] = own
        else:
            self.theme.data.pop("key_color", None)
        # Which readouts the owner wants on the screen (time, weather, GPU, CPU); follows the same way.
        shown = layouts.chosen(st.get("readouts"))
        if shown is None:
            self.theme.data.pop("readouts", None)
        else:
            self.theme.data["readouts"] = shown
        if settings == self._settings and not force:
            return
        # Arm the filmed test once per request: only when the request is new, and not one from before a restart.
        if settings[4] != (self._settings or (None,) * 5)[4] and settings[4] > time.time() - 5:
            self.lighting.test_at = settings[4]
        self._settings = settings
        self.screen_brightness = settings[0]
        if settings[2] is False:
            lighting = {"effect": "off"}
        else:
            lighting = with_choice(source.lighting, settings[5],
                                   None if settings[6] is None else float(settings[6]) / 100, settings[7] or None)
            bg = (source.screen.get("background") or {}).get("params") or {}
            lighting.setdefault("loop_seconds", float(bg.get("loop_seconds", 20)))   # lights loop with the video
            lighting["brightness"] = float(lighting.get("brightness", 1.0)) * max(0, min(100, float(settings[1]))) / 100
        self.lighting.set_theme(lighting, self.profile.get("lighting") or {})

    def rotate(self) -> None:
        """Move to the next colour look when the owner's rotation timer says so."""
        try:
            nxt = self.rotator.tick(time.monotonic())
            if nxt:
                paths.set_active_theme(nxt)
                self.log.info("rotation: next look, theme %s", nxt)
        except OSError:
            pass

    def write_status(self) -> None:
        """What the agent is driving right now, for the apps to show. Written only when it changes."""
        # "sent" moves in 10-second steps, so the file shows the screen is being fed without constant rewrites.
        status = {"theme": self.theme.id, "lighting_connected": self.lighting.connected,
                  "board_modes": self.lighting.modes if self.lighting.board_effects else [],
                  "coolers": self.guard.report() if self.guard else [],
                  "screens": [{**r.device.info.as_dict(), "logical": list(r._logical_size()[:2]),
                               "sent": r.frames and int(time.time() - max(0.0, time.monotonic() - r.beat)) // 10 * 10}
                              for r in self.runners.values() if r.is_alive()]}
        if not self.simulated:
            self.hardware.update([{"name": s.get("name"), "size": s.get("logical")} for s in status["screens"]], self.lighting)
        if status != self._status:
            self._status = status
            try:
                paths.write_json(paths.home() / "status.json", status)
            except OSError:
                pass

    def reload_theme(self) -> None:
        stamp = self._theme_stamp()
        if stamp == self._stamp:
            return
        self._stamp = stamp
        tid = stamp[0]
        theme = None
        try:
            if tid:
                theme = load_theme(paths.themes_dir() / tid)
        except ThemeError as e:
            self.log.info("active theme %s is not usable: %s", tid, e)
        if theme is None:
            available = list_themes(paths.themes_dir())
            theme = available[0] if available else FALLBACK
            if tid != theme.id:
                self.log.info("using theme %s", theme.id)
        swapped = self._light_theme is not None and theme.id != self.theme.id
        self.theme = theme
        self.profile = paths.read_json(paths.home() / "build.json", {})
        try:
            self.lights_delay = max(0.0, min(5.0, float(paths.get_state().get("lights_delay", 0))))
        except (TypeError, ValueError):
            self.lights_delay = 0.0
        if swapped:                                  # a new look: screen first, lights once it is up
            self._theme_at, self._ready_at = time.monotonic(), None
        else:                                        # first start, or the same theme edited: nothing to wait for
            self._light_theme = theme
        self.apply_settings(force=True)
        self.generation += 1

    def sync_lights(self, limit: float = 15.0) -> None:
        """The lights follow a new look once a screen has taken its picture, so both change together.

        A panel needs a moment to load a video and the lights change at once, so the lights are held back.
        `lights_delay` (state.json, seconds) adds a wait on top, for panels that show the picture late. With no
        screen, or one that takes longer than `limit`, the lights go ahead.
        """
        if self._light_theme is self.theme:
            return
        now = time.monotonic()
        if self._ready_at is None:
            live = [r for r in self.runners.values() if r.is_alive()]
            if not live or any(r.shown == self.generation for r in live) or now - self._theme_at > limit:
                self._ready_at = now
        if self._ready_at is not None and now - self._ready_at >= self.lights_delay:
            self._light_theme = self.theme
            self.apply_settings(force=True)
            self.log.info("lighting: follows the screen to theme %s, %.1f s after the change began",
                          self.theme.id, now - self._theme_at)

    def _scan_devices(self) -> None:
        for key in [k for k, r in self.runners.items() if not r.is_alive()]:
            del self.runners[key]
        if self.sim_screens is not None:
            from .devices.sim import SimDevice
            for i, (w, h) in enumerate(self.sim_screens):
                key = f"sim{i}"
                if key not in self.runners:
                    out = (self.preview_dir / key) if self.preview_dir else None
                    dev = SimDevice(w, h, out)
                    dev.open()
                    self._launch(key, dev)
            return
        for cand in devices.detect():
            key = str(cand["address"])
            if key in self.runners or cand.get("driver") is None:
                continue
            try:
                dev = devices.open_device(cand)
            except Exception as e:
                self.log.info("%s on %s: could not open (%s)", cand["name"], cand["address"], e)
                continue
            i = dev.info
            self.log.info("opened %s %dx%d firmware %s", i.name, i.width, i.height, i.firmware or "?")
            self._launch(key, dev)

    def _watchdog(self, limit: float = 45.0) -> None:
        """A screen that has taken nothing for a while is reopened (seen after sleep and after a cut-off upload)."""
        for key, r in list(self.runners.items()):
            quiet = time.monotonic() - r.beat
            if not r.is_alive() or quiet < limit:
                continue
            if not r.stalled:
                r.stalled = True
                self.log.info("%s: nothing sent for %d s, reopening", r.device.info.name, quiet)
                r.device.close()                   # a blocked USB call fails once its handle is gone
            elif quiet > limit + 15:
                del self.runners[key]              # the thread never came back: leave it and start fresh
                self.log.info("%s: old connection abandoned", r.device.info.name)

    def _revive_lighting(self, wait: float = 40.0, every: float = 180.0) -> None:
        """Start OpenRGB again when it has gone away (closed from its tray icon, crashed, never started).

        Only when this install carries OpenRGB (the folder next to the app). First through its scheduled task,
        which runs it with the rights it was set up with; if that is refused, directly.
        """
        if self.simulated or self.lighting.connected or self.lighting.hold:
            self._lights_down = 0.0
            return
        now = time.monotonic()
        self._lights_down = self._lights_down or now
        exe = Path(sys.executable).resolve().parent / "OpenRGB" / "OpenRGB.exe"
        if now - self._lights_down < wait or now - self._revived < every or not exe.is_file():
            return
        self._revived = now
        if _openrgb_running():
            # Unreachable is not the same as gone. A second copy would fight the first over the controller.
            self.log.info("lighting: OpenRGB is running but not answering; leaving it alone")
            return
        try:
            done = subprocess.run(["schtasks", "/run", "/tn", "RigTheme-OpenRGB"], capture_output=True, timeout=20,
                                  creationflags=_NO_WINDOW)
            if done.returncode != 0:
                # No window: with a tray icon OpenRGB shows a warning at start, and closing it quits OpenRGB.
                subprocess.Popen([str(exe), "--server"], cwd=str(exe.parent),
                                 creationflags=_NO_WINDOW)
            self.log.info("lighting: OpenRGB was not running, started it again")
        except Exception as e:
            self.log.info("lighting: could not start OpenRGB (%s)", e)

    def _launch(self, key: str, dev) -> None:
        runner = DeviceRunner(self, dev, key)
        self.runners[key] = runner
        runner.start()

    def _reopen_app(self) -> None:
        """An update closes the owner's app along with this program. The app left a note before it went; this
        program is the first thing running in the owner's session again, so it opens the app once more."""
        note = paths.home() / "updates" / "reopen"
        try:
            fresh = time.time() - note.stat().st_mtime < 900
            note.unlink()
        except OSError:
            return
        if fresh and getattr(sys, "frozen", False):
            try:
                subprocess.Popen([sys.executable, "home"], close_fds=True)
            except OSError as e:
                self.log.warning("could not reopen the app after the update: %s", e)

    def run(self, duration: float | None = None) -> None:
        paths.ensure_home()
        self.log.info("RigTheme agent starting (folder %s, ffmpeg %s)", paths.home(), self.ffmpeg or "not found")
        self.reload_theme()
        if not self.simulated:
            self.sensors.start()
            self.weather.start()
            self.updates.start()
            self._reopen_app()
        self.lighting.start()
        end = None if duration is None else time.monotonic() + duration
        last_scan = -1e9
        try:
            while not self.stopping.is_set() and (end is None or time.monotonic() < end):
                self.rotate()
                self.reload_theme()
                self.sync_lights()
                self.apply_settings()
                if time.monotonic() - last_scan >= 5.0:
                    self._watchdog()
                    self._revive_lighting()
                    self._scan_devices()
                    if self.guard:
                        self.guard.tick()
                    last_scan = time.monotonic()
                self.write_status()
                self.stopping.wait(0.3 if self._light_theme is self.theme else 0.05)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def stop(self) -> None:
        self.stopping.set()
        for r in list(self.runners.values()):
            r.join(timeout=5)
        self.lighting.stop()
        self.sensors.stop()
        self.weather.stop()
        self.updates.stop()
        self.log.info("RigTheme agent stopped")

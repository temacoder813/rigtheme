"""The two graphical apps: Studio (builder) and Home (PC owner)."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time

# Home opens tall enough for its three boxes at once: the preview (nine tenths of the window wide, so its height
# follows from the width), a row of themes, and the open Lights and screen panel.
WINDOWS = {"studio": ("RigTheme Studio", 1400, 880, (1100, 700)), "home": ("RigTheme", 1140, 1030, (820, 620))}


def _fits(w: int, h: int) -> tuple[int, int]:
    """The window's size, no larger than the screen has free (the taskbar's part left out)."""
    try:
        import ctypes
        from ctypes import wintypes
        area = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0):      # SPI_GETWORKAREA
            return min(w, area.right - area.left), min(h, area.bottom - area.top)
    except Exception:
        pass
    return w, h


def run(mode: str = "home", port: int = 0, window: bool = True, update_file: str | None = None) -> int:
    """Start the local server and show it in a window. Returns when the window closes.
    update_file: an update the owner opened (double-clicked); the app starts with it ready to install."""
    # One owner app: a second start (the Start menu, the desktop icon) shows the window already in the tray.
    # An update file the owner double-clicked still opens an app of its own, ready to install it.
    if mode == "home" and window and not update_file and show_running():
        return 0
    from .server import serve
    server, app = serve(mode, port)
    if update_file:
        app.open_update(update_file)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        if not window:
            print(f"RigTheme {mode} on {url}", flush=True)
            while True:
                time.sleep(3600)
        _show(url, mode)
    except KeyboardInterrupt:
        pass
    finally:
        app.closing.set()
        app.sensors.stop()
        server.shutdown()
    return 0


def _tray(win):
    """The owner app goes to the tray (see tray.py) instead of closing. None where the tray can't be set up: the
    window then closes as before."""
    try:
        from .tray import Tray, TrayWindow
        tw = TrayWindow(win, told=None if _told() else _tell)
        tw.tray = Tray(on_click=tw.toggle, on_open=tw.show, on_quit=tw.quit).start()
        if not tw.tray.hwnd:
            return None
        win.events.closing += tw.on_closing
        win.events.minimized += tw.on_minimized
        return tw.tray
    except Exception:
        return None


def _told() -> bool:
    from .. import paths
    return bool(paths.get_state().get("tray_told"))


def _tell(tw) -> None:
    """The first time ever the window goes to the tray, a note says where it went. Never again after that."""
    from .. import paths
    from .tray import TrayWindow
    if tw.tray:
        tw.tray.tell(*TrayWindow.TOLD)
    try:
        with paths.changing_state() as st:
            st["tray_told"] = True
    except Exception:
        pass


def show_running() -> bool:
    """A second start of the owner app: the one already running shows its window, and this start ends."""
    try:
        from .tray import already_running
        return already_running()
    except Exception:
        return False


def _show(url: str, mode: str) -> None:
    title, w, h, minimum = WINDOWS[mode]
    w, h = _fits(w, h)
    try:                                   # 1. a real window (WebView2, part of Windows 11)
        import webview
        win = webview.create_window(title, url, width=w, height=h, min_size=minimum, background_color="#F4F5F7")
        tray = _tray(win) if mode == "home" else None
        try:
            webview.start()
        finally:
            if tray:
                tray.stop()
        return
    except Exception:
        pass
    edge = shutil.which("msedge") or next((p for p in (
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe")) if os.path.isfile(p)), None)
    if edge:                               # 2. Edge in app mode: no tabs, no address bar
        from .. import paths
        profile = paths.home() / "window-profile"
        subprocess.run([edge, f"--app={url}", f"--window-size={w},{h}", f"--user-data-dir={profile}",
                        "--no-first-run", "--no-default-browser-check"])
        return
    import webbrowser                      # 3. whatever browser the PC has
    webbrowser.open(url)
    while True:
        time.sleep(3600)

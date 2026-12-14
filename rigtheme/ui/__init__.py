"""The two graphical apps: Studio (builder) and Home (PC owner)."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time

WINDOWS = {"studio": ("RigTheme Studio", 1400, 880, (1100, 700)), "home": ("RigTheme", 1040, 780, (820, 620))}


def run(mode: str = "home", port: int = 0, window: bool = True, update_file: str | None = None) -> int:
    """Start the local server and show it in a window. Returns when the window closes.
    update_file: an update the owner opened (double-clicked); the app starts with it ready to install."""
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


def _show(url: str, mode: str) -> None:
    title, w, h, minimum = WINDOWS[mode]
    try:                                   # 1. a real window (WebView2, part of Windows 11)
        import webview
        webview.create_window(title, url, width=w, height=h, min_size=minimum, background_color="#F4F5F7")
        webview.start()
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

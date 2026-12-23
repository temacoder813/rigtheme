"""The owner app in the tray (rigtheme/ui/tray.py), 2026-12-21. The owner: "rigtheme should have a minimize to tray,
where the app is accessible in the app tray but not actively open and does not need to be relaunched"."""
import sys
import threading
import time
from pathlib import Path

import pytest

from rigtheme.ui import tray

STATIC = Path(__file__).resolve().parent.parent / "rigtheme" / "ui" / "static"


class FakeWindow:
    def __init__(self):
        self.calls, self.js = [], []

    def hide(self): self.calls.append("hide")
    def show(self): self.calls.append("show")
    def restore(self): self.calls.append("restore")
    def destroy(self): self.calls.append("destroy")
    def evaluate_js(self, code): self.js.append(code)


def _settle(cond, wait=2.0):
    end = time.monotonic() + wait
    while not cond() and time.monotonic() < end:
        time.sleep(0.01)
    return cond()


def test_close_and_minimize_go_to_the_tray_and_only_quit_closes():
    win, told = FakeWindow(), []
    tw = tray.TrayWindow(win, told=lambda t: told.append(t))
    assert tw.on_closing() is False                       # the close button keeps the window...
    assert _settle(lambda: "hide" in win.calls)           # ...and hides it
    assert win.js == ["window.rtTray && window.rtTray(true)"] and tw.hidden and len(told) == 1
    tw.toggle()                                           # a click on the icon brings it back
    assert win.calls[-2:] == ["show", "restore"] and win.js[-1] == "window.rtTray && window.rtTray(false)"
    tw.on_minimized()
    assert _settle(lambda: win.calls.count("hide") == 2) and len(told) == 1     # the note only the first time
    tw.quit()
    assert win.calls[-1] == "destroy" and tw.on_closing() is True               # Quit really closes


def test_the_close_handler_never_waits_on_the_page():
    """pywebview runs the closing handler on the window's thread; evaluate_js waits for that thread. So hiding
    must not happen inside the handler."""
    win, gate = FakeWindow(), threading.Event()
    win.evaluate_js = lambda code: gate.wait(5)
    t0 = time.monotonic()
    assert tray.TrayWindow(win).on_closing() is False
    assert time.monotonic() - t0 < 0.5
    gate.set()


def test_the_menu_says_open_and_quit():
    assert tray.MENU_WORDS == ("Open RigTheme", "Quit")
    seen = []
    t = tray.Tray(on_click=lambda: seen.append("click"), on_open=lambda: seen.append("open"), on_quit=lambda: seen.append("quit"))
    t._do(tray.MENU_OPEN)
    t._do(tray.MENU_QUIT)
    t._do(0)                                              # the menu closed with nothing picked
    assert seen == ["open", "quit"]


def test_hidden_the_page_stops_its_previews_and_its_polling():
    js = (STATIC / "home.js").read_text(encoding="utf-8")
    assert "window.rtTray = hidden =>" in js
    assert "if (H.tray) { live.pause(); lights.pause(); ltStop(); } else { live.resume(); lights.resume(); poll(); }" in js
    assert "  if (H.tray) return;" in js.split("async function poll() {")[1].split("try {")[0]


@pytest.mark.skipif(sys.platform != "win32", reason="the tray is Windows' own")
def test_a_second_start_shows_the_first_window():
    assert not tray.already_running()
    opened = threading.Event()
    t = tray.Tray(on_click=lambda: None, on_open=opened.set, on_quit=lambda: None).start()
    try:
        assert t.hwnd
        assert tray.already_running()                     # what a second start does: find it, ask it to show
        assert opened.wait(3)
    finally:
        t.stop()
    assert _settle(lambda: not tray.already_running())    # quit: the icon and its window are gone


def test_the_app_wires_the_tray_for_the_owner_app_only():
    src = (STATIC.parent / "__init__.py").read_text(encoding="utf-8")
    assert 'tray = _tray(win) if mode == "home" else None' in src
    assert 'if mode == "home" and window and not update_file and show_running():' in src
    assert "win.events.closing += tw.on_closing" in src and "win.events.minimized += tw.on_minimized" in src

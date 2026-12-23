"""The owner app in the Windows notification area (the "tray"), 2026-12-21.

The owner: "rigtheme should have a minimize to tray, where the app is accessible in the app tray but not actively
open and does not need to be relaunched". So the window is never closed by its own buttons: minimize and close both
hide it, and its icon in the tray brings the same window straight back (a click), or quits it (right-click, Quit).
That is the common pattern for an app that looks after the PC (Discord, Steam, iCUE). The LCD and the lights are not
the window's: the agent (rigthemew run) keeps driving them whether the window is open, hidden or quit.

While hidden the page costs close to nothing: home.js's rtTray stops both previews and its look at the PC's state.

Only Windows' own calls (Shell_NotifyIconW through ctypes): no package to install. One icon even if the app is
started twice: a second start finds this one's window (by its class) and asks it to show itself, then ends.
"""
from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import wintypes

CLASS = "RigThemeTray"
WM_APP = 0x8000
WM_TRAY = WM_APP + 1                       # the icon was clicked
WM_SHOW = WM_APP + 2                       # a second start of the app: show the window
WM_QUIT_TRAY = WM_APP + 3                  # take the icon down and end the loop
WM_LBUTTONUP, WM_RBUTTONUP, WM_CONTEXTMENU, WM_COMMAND, WM_DESTROY = 0x0202, 0x0205, 0x007B, 0x0111, 0x0002
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 1, 2, 4, 0x10
MENU_OPEN, MENU_QUIT = 1, 2
MENU_WORDS = ("Open RigTheme", "Quit")
TIP = "RigTheme"

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", ctypes.c_wchar * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", ctypes.c_wchar * 256), ("uVersion", wintypes.UINT), ("szInfoTitle", ctypes.c_wchar * 64),
                ("dwInfoFlags", wintypes.DWORD), ("guidItem", GUID), ("hBalloonIcon", wintypes.HICON)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


def _api():
    u, s, k = ctypes.windll.user32, ctypes.windll.shell32, ctypes.windll.kernel32
    u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.DefWindowProcW.restype = LRESULT
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                  wintypes.HINSTANCE, wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u.FindWindowW.restype = wintypes.HWND
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 wintypes.HWND, wintypes.LPVOID]
    u.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    u.CreatePopupMenu.restype = wintypes.HMENU
    u.DestroyMenu.argtypes = [wintypes.HMENU]
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.DestroyWindow.argtypes = [wintypes.HWND]
    u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    s.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    s.ExtractIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT]
    s.ExtractIconW.restype = wintypes.HICON
    k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    k.GetModuleHandleW.restype = wintypes.HMODULE
    return u, s, k


def already_running() -> bool:
    """True when another start of the app has its icon up: it was asked to show its window, so this one ends."""
    if sys.platform != "win32":
        return False
    u, _, _ = _api()
    hwnd = u.FindWindowW(CLASS, None)
    if not hwnd:
        return False
    u.PostMessageW(hwnd, WM_SHOW, 0, 0)
    return True


class Tray:
    """The icon, and a hidden window of its own that hears its clicks, on a thread of its own.
    on_click: a left click (show or hide the app); on_open: "Open RigTheme" and a second start; on_quit: "Quit"."""

    def __init__(self, on_click, on_open, on_quit, icon_from: str | None = None):
        self.on_click, self.on_open, self.on_quit = on_click, on_open, on_quit
        self.icon_from = icon_from or sys.executable
        self.hwnd = None
        self.ready = threading.Event()
        self._proc = WNDPROC(self._wndproc)                 # kept: Windows calls it for as long as the window lives
        self._thread = threading.Thread(target=self._run, name="tray", daemon=True)

    def start(self) -> "Tray":
        self._thread.start()
        self.ready.wait(5)
        return self

    def stop(self) -> None:
        if self.hwnd:
            ctypes.windll.user32.PostMessageW(self.hwnd, WM_QUIT_TRAY, 0, 0)
        self._thread.join(5)

    def tell(self, title: str, text: str) -> None:
        """A note from the icon (a Windows notification), as when the window first goes to the tray."""
        if self.hwnd:
            nid = self._data(NIF_INFO)
            nid.szInfoTitle, nid.szInfo = title[:63], text[:255]
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _data(self, flags: int) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize, nid.hWnd, nid.uID, nid.uFlags = ctypes.sizeof(NOTIFYICONDATAW), self.hwnd, 1, flags
        return nid

    def _run(self) -> None:
        u, s, k = _api()
        try:
            inst = k.GetModuleHandleW(None)
            wc = WNDCLASSW()
            wc.lpfnWndProc, wc.hInstance, wc.lpszClassName = self._proc, inst, CLASS
            u.RegisterClassW(ctypes.byref(wc))                  # 0 when a stopped icon of this run registered it
            self.hwnd = u.CreateWindowExW(0, CLASS, TIP, 0, 0, 0, 0, 0, None, None, inst, None)
            nid = self._data(NIF_MESSAGE | NIF_ICON | NIF_TIP)
            nid.uCallbackMessage = WM_TRAY
            nid.hIcon = s.ExtractIconW(inst, self.icon_from, 0) or u.LoadIconW(None, ctypes.c_void_p(32512))
            nid.szTip = TIP
            s.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        finally:
            self.ready.set()
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))

    def _menu(self) -> None:
        u = ctypes.windll.user32
        menu = u.CreatePopupMenu()
        for i, word in enumerate(MENU_WORDS, 1):
            u.AppendMenuW(menu, 0, i, word)
        pt = wintypes.POINT()
        u.GetCursorPos(ctypes.byref(pt))
        u.SetForegroundWindow(self.hwnd)                    # so the menu closes when the owner clicks elsewhere
        pick = u.TrackPopupMenu(menu, 0x0100 | 0x0020, pt.x, pt.y, 0, self.hwnd, None)   # TPM_RETURNCMD | BOTTOMALIGN
        u.DestroyMenu(menu)
        self._do(pick)

    def _do(self, pick: int) -> None:
        if pick == MENU_OPEN:
            self.on_open()
        elif pick == MENU_QUIT:
            self.on_quit()

    def _wndproc(self, hwnd, msg, wparam, lparam):
        u = ctypes.windll.user32
        try:
            if msg == WM_TRAY:
                if lparam & 0xFFFF == WM_LBUTTONUP:
                    self.on_click()
                elif lparam & 0xFFFF in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._menu()
                return 0
            if msg == WM_SHOW:
                self.on_open()
                return 0
            if msg == WM_QUIT_TRAY:
                ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._data(0)))
                u.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                self.hwnd = None
                u.PostQuitMessage(0)
                return 0
        except Exception:
            return 0                                        # a click must never take the icon down
        return u.DefWindowProcW(hwnd, msg, wparam, lparam)


class TrayWindow:
    """What the app's window does with the tray: minimize and close hide it there (the page is told, so it stops
    its previews); a click on the icon shows it again or hides it; Quit closes it for good."""

    TOLD = ("RigTheme is in the tray", "Click its icon to open it. Right-click it to quit.")

    def __init__(self, window, told=None):
        self.window, self.hidden, self.quitting = window, False, False
        self.told = told                                    # called once: show the note the first time it hides
        self.tray: Tray | None = None

    def hide(self) -> None:
        """Off a thread of its own: the close button's handler runs on the window's thread, and evaluate_js waits
        for that thread to answer, so called from there it would wait forever."""
        self.hidden = True
        threading.Thread(target=self._hide, name="tray-hide", daemon=True).start()

    def _hide(self) -> None:
        try:
            self.window.evaluate_js("window.rtTray && window.rtTray(true)")
        except Exception:
            pass
        self.window.hide()
        if self.told:
            told, self.told = self.told, None
            told(self)

    def show(self) -> None:
        self.hidden = False
        self.window.show()                                  # pywebview's show also brings it to the front
        self.window.restore()
        try:
            self.window.evaluate_js("window.rtTray && window.rtTray(false)")
        except Exception:
            pass

    def toggle(self) -> None:
        (self.show if self.hidden else self.hide)()

    def quit(self) -> None:
        self.quitting = True
        self.window.destroy()

    # pywebview events
    def on_minimized(self) -> None:
        if not self.quitting:
            self.hide()

    def on_closing(self):
        """The window's close button: to the tray. False keeps the window (pywebview: a handler returning False
        stops the close). Only Quit closes it."""
        if self.quitting or _ending():                      # Windows signing out or shutting down: never hold it up
            return True
        self.hide()
        return False


def _ending() -> bool:
    try:
        return bool(ctypes.windll.user32.GetSystemMetrics(0x2000))       # SM_SHUTTINGDOWN
    except Exception:
        return False

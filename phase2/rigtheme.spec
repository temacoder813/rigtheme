# PyInstaller spec: one folder, two programs sharing it.
#   rigtheme.exe   console program for the bench (detect, probe, hub, ...)
#   rigthemew.exe  no console window; the always-on agent and the owner's app (rigthemew home)
# Only the owner's app is packed. Studio's page and script are left out, so a customer PC cannot open it.
# Build:  pyinstaller phase2/rigtheme.spec --noconfirm --distpath dist --workpath build
import os

root = os.path.abspath(os.path.join(SPECPATH, ".."))
a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[root],
    hiddenimports=["serial.tools.list_ports_windows", "hid", "openrgb", "openrgb.utils", "pynvml",
                   "rigtheme.layouts", "rigtheme.ui", "rigtheme.ui.server", "rigtheme.update", "rigtheme.hardware", "rigtheme._update_key", "rigtheme._update_feed", "webview"],
    datas=[(os.path.join(root, "rigtheme", "ui", "static", name), os.path.join("rigtheme", "ui", "static"))
           for name in ("app.css", "common.js", "home.html", "home.js", "icon.svg")],
    excludes=["pytest", "matplotlib", "IPython", "tkinter"],
)
ICON = os.path.join(root, "phase2", "rigtheme.ico")
pyz = PYZ(a.pure)
console = EXE(pyz, a.scripts, [], exclude_binaries=True, name="rigtheme", console=True, icon=ICON)
windowed = EXE(pyz, a.scripts, [], exclude_binaries=True, name="rigthemew", console=False, icon=ICON)
coll = COLLECT(console, windowed, a.binaries, a.datas, name="RigThemeApp")

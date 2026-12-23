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
                   "rigtheme.layouts", "rigtheme.ui", "rigtheme.ui.server", "rigtheme.ui.film", "rigtheme.ui.tray", "rigtheme.update", "rigtheme.hardware", "rigtheme._update_key", "rigtheme._update_feed", "rigtheme.net", "webview"],
    datas=[(os.path.join(root, "rigtheme", "ui", "static", name), os.path.join("rigtheme", "ui", "static"))
           for name in ("app.css", "common.js", "home.html", "home.js", "icon.svg")],
    excludes=["pytest", "matplotlib", "IPython", "tkinter"],
)
# The PC's own list of US towns and ZIP codes, for the weather's town box (rigtheme/places.py; built from the Census
# Gazetteer by tools/build_places.py). Without it the app still finds the PC through Windows location.
_places = os.path.join(root, "rigtheme", "data", "us_places.tsv.gz")
if os.path.isfile(_places):
    a.datas.append((os.path.join("rigtheme", "data", "us_places.tsv.gz"), _places, "DATA"))
else:
    print("WARNING: rigtheme\\data\\us_places.tsv.gz missing: this build cannot look up a typed town or ZIP")
ICON = os.path.join(root, "phase2", "rigtheme.ico")
pyz = PYZ(a.pure)
console = EXE(pyz, a.scripts, [], exclude_binaries=True, name="rigtheme", console=True, icon=ICON)
windowed = EXE(pyz, a.scripts, [], exclude_binaries=True, name="rigthemew", console=False, icon=ICON)

# ==== CPU temperature helper (added 2026-12-21) =====================================================================
# rigtheme-temp.exe: the task RigTheme-Temp runs it as Windows itself; it reads the CPU temperature through the PawnIO
# driver and shares it with the agent (see rigtheme/cputemp.py). Standard library only, so it is small. It lands in
# the same folder by riding on a.binaries, which COLLECT below takes as it is.
# The two PawnIO modules it loads (namazso's signed AMDFamily17.bin and IntelMSR.bin) come from vendor\pawnio, which
# is kept out of the public repository; without them the helper runs and says "module file missing".
temp_an = Analysis([os.path.join(root, "rigtheme", "cputemp.py")], pathex=[root],
                   excludes=["pytest", "matplotlib", "IPython", "tkinter", "PIL", "numpy"])
temp_exe = EXE(PYZ(temp_an.pure), temp_an.scripts, [], exclude_binaries=True, name="rigtheme-temp", console=True,
               icon=ICON)
a.binaries.append((os.path.basename(temp_exe.name), temp_exe.name, "EXECUTABLE"))
a.binaries.extend(temp_exe.dependencies)
a.binaries.extend(temp_an.binaries)
a.datas.extend(d for d in temp_an.datas if d[0] != "base_library.zip")
_pawn = os.path.join(root, "vendor", "pawnio")
for _mod in ("AMDFamily17.bin", "IntelMSR.bin"):
    if os.path.isfile(os.path.join(_pawn, _mod)):
        a.datas.append((os.path.join("pawnio", _mod), os.path.join(_pawn, _mod), "DATA"))
    else:
        print(f"WARNING: {_mod} not in vendor\\pawnio: this build has no CPU temperature")
# ==== end CPU temperature helper ====================================================================================
coll = COLLECT(console, windowed, a.binaries, a.datas, name="RigThemeApp")

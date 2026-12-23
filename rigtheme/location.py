"""Where this PC is, from Windows location: the way a new buyer's weather gets its town without typing anything.

Windows finds the PC from the Wi-Fi networks it can hear (to about 100 m, even on a PC wired to the internet,
as long as it has a Wi-Fi radio) or, failing that, from its internet address (a city or worse). CustomBuild
installs turn Location on. RigTheme asks the way any desktop program does, through Windows' own location service,
from a short PowerShell script; nothing of RigTheme's goes anywhere in the asking.

What it keeps is rounded to two decimals (about a kilometer): enough for a forecast, which covers 2.5 km squares,
and no more than that leaves the PC when the forecast is fetched.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess

ROUGH_M = 5000          # a fix worse than this is an internet-address guess: offered, not trusted
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Devices.Geolocation.Geolocator, Windows.Devices.Geolocation, ContentType = WindowsRuntime]
  $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
  function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); if (-not $task.Wait(25000)) { throw 'timeout' }; $task.Result }
  $access = Await ([Windows.Devices.Geolocation.Geolocator]::RequestAccessAsync()) ([Windows.Devices.Geolocation.GeolocationAccessStatus])
  if ("$access" -ne 'Allowed') { @{ access = "$access" } | ConvertTo-Json -Compress; return }
  $g = New-Object Windows.Devices.Geolocation.Geolocator
  $g.DesiredAccuracyInMeters = 100
  $pos = Await ($g.GetGeopositionAsync([TimeSpan]::FromMinutes(10), [TimeSpan]::FromSeconds(20))) ([Windows.Devices.Geolocation.Geoposition])
  $c = $pos.Coordinate
  @{ access = 'Allowed'; lat = $c.Point.Position.Latitude; lon = $c.Point.Position.Longitude; acc = $c.Accuracy; source = "$($c.PositionSource)" } | ConvertTo-Json -Compress
} catch { @{ access = 'error'; error = "$($_.Exception.Message)" } | ConvertTo-Json -Compress }
"""


def _ask_windows(timeout: float = 45.0) -> dict:
    """What Windows says, as a dict ({"access": "Allowed", "lat": .., ...} or {"access": "Denied"}). Never raises."""
    if os.name != "nt":
        return {"access": "error", "error": "not Windows"}
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                       "powershell.exe")
    code = base64.b64encode(_SCRIPT.encode("utf-16-le")).decode()
    try:
        r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", code],
                           capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
        line = [s for s in (r.stdout or "").splitlines() if s.strip().startswith("{")]
        return json.loads(line[-1]) if line else {"access": "error", "error": (r.stderr or "no answer")[:200]}
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return {"access": "error", "error": f"{type(e).__name__}: {e}"[:200]}


def here(ask=_ask_windows, name=None) -> dict:
    """This PC's place, for the weather:

        {"ok": True, "lat": 39.8, "lon": -89.64, "acc": 78, "place": "Springfield, IL"}
        {"ok": False, "why": "rough", "place": "Chicago, IL", "lat": .., "lon": .., "acc": 20000}   (a guess: ask)
        {"ok": False, "why": "off"}       Location is switched off (for the PC or for desktop programs)
        {"ok": False, "why": "none"}      Location is on but found nothing (no Wi-Fi radio, offline, timed out)

    `name` gives a spot its town ("Springfield, IL"); places.near by default."""
    if name is None:
        from .places import near as name
    w = ask()
    if w.get("access") != "Allowed":
        return {"ok": False, "why": "off" if w.get("access") in ("Denied", "Unspecified") else "none",
                "detail": w.get("error") or w.get("access")}
    try:
        lat, lon, acc = float(w["lat"]), float(w["lon"]), float(w.get("acc") or 0)
    except (KeyError, TypeError, ValueError):
        return {"ok": False, "why": "none", "detail": "no position"}
    lat, lon = round(lat, 2), round(lon, 2)
    out = {"lat": lat, "lon": lon, "acc": round(acc), "place": name(lat, lon)}
    if not (-15 < lat < 72 and -180 < lon < -60) and not (13 < lat < 21 and 144 < lon < 146):
        return {"ok": False, "why": "abroad", **out}         # the US weather service covers the US only
    if acc > ROUGH_M:
        return {"ok": False, "why": "rough", **out}
    return {"ok": True, **out}

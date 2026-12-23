"""Live numbers for the overlay: CPU, memory, GPU, network.

Windows gives no CPU temperature without a hardware-monitor driver, so
cpu_temp comes from LibreHardwareMonitor's local web server when lhm_url
is set, and otherwise from RigTheme's own helper (cputemp.py: a task running
as Windows itself reads it through the PawnIO driver and shares it). With
neither it is None and the screen takes the row away. GPU numbers come
from NVIDIA's own library, falling back to nvidia-smi.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.request

import psutil

from . import cputemp

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
KEYS = ["cpu_load", "cpu_temp", "cpu_freq", "ram_load", "ram_used_gb", "gpu_temp", "gpu_load",
        "gpu_mem_load", "gpu_power", "net_up", "net_down", "gpu_name", "gpu_mem_used_gb", "gpu_mem_total_gb",
        "gpu_power_load", "gpu_fan", "cpu_name", "net_mb", "net_load", "cpu_power", "cpu_power_load", "ram_total_gb"]
# Memory as people know its size (the owner, 2026-12-21: "put the usage out of total"): 32 GB, not the 31.9 Windows
# reports (it keeps some back, more with a graphics chip on the processor); 16 GB, not NVIDIA's 16376 MiB.
RAM_SIZES = (2, 4, 6, 8, 12, 16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256, 384, 512)
VRAM_SIZES = (2, 3, 4, 6, 8, 10, 11, 12, 16, 20, 24, 32, 48, 64, 80, 96)


def sized(gb, sizes) -> float | None:
    """The size a total of `gb` GiB is sold as: the smallest of `sizes` it fits in (rounded past the largest)."""
    if gb is None or gb <= 0:
        return None
    return float(next((s for s in sizes if gb <= s + 0.05), round(gb)))


# The CPU power bar fills to the processor's power limit: the one an Intel part reports (PL1), else a usual one for
# its kind (a Ryzen "X" or X3D: 142 W, the AM4/AM5 105 W class; any other Ryzen: 88 W, the 65 W class; Intel: 125 W),
# and never less than the most it has drawn since RigTheme started, so the bar never runs past its end.
def cpu_power_limit(name, reported=None) -> float:
    if reported:
        return float(reported)
    n = str(name or "").upper()
    if "INTEL" in n or "CORE" in n:
        return 125.0
    return 142.0 if re.search(r"\d{4}X(3D)?\b", n) else 88.0


NET_FULL_MB = 125.0       # a network bar is full at a gigabit a second (125 MB/s) coming in
_CPU_TEMP_NAMES = ("cpu package", "core (tctl/tdie)", "core average", "core max", "cpu")


def demo_values(t: float = 0.0) -> dict:
    """Plausible moving numbers for previews and simulated runs."""
    import math
    s = math.sin(t / 3.0)
    return {"cpu_load": 34 + 20 * s, "cpu_temp": 52 + 9 * s, "cpu_freq": 5.2, "ram_load": 41.0,
            "ram_used_gb": 13.1, "gpu_temp": 61 + 8 * s, "gpu_load": 72 + 20 * s, "gpu_mem_load": 48.0,
            "gpu_power": 240 + 60 * s, "net_up": 120.0, "net_down": 2400.0,
            "gpu_name": "RTX 5060 Ti", "gpu_mem_used_gb": 7.7, "gpu_mem_total_gb": 16.0,
            "cpu_name": "Ryzen 7 9800X3D", "net_mb": 2.3, "net_load": 1.9,
            "cpu_power": 88 + 20 * s, "cpu_power_load": 100 * (88 + 20 * s) / 162, "ram_total_gb": 32.0,
            "gpu_power_load": 100 * (240 + 60 * s) / 320, "gpu_fan": 46.0,
            "weather_temp": 31, "weather_text": "Light Snow", "weather_icon": "snow", "weather_hi": 36,
            "weather_lo": 24, "weather_place": "Linn, KS", "weather_town": "Linn", "weather_unit": "F",
            "weather_wind": "4", "weather_wind_unit": "mph",
            # 7:41 AM and 5:34 PM on the PC's own clock, whatever day it is
            "weather_sunrise": time.mktime(time.localtime()[:3] + (7, 41, 0, 0, 0, -1)),
            "weather_sunset": time.mktime(time.localtime()[:3] + (17, 34, 0, 0, 0, -1))}


def short_cpu_name(name) -> str:
    """'AMD Ryzen 7 5800X 8-Core Processor' -> 'Ryzen 7 5800X'; 'Intel(R) Core(TM) i7-14700K' -> 'Core i7-14700K'."""
    name = re.sub(r"\((R|TM|tm)\)", "", str(name or ""))
    name = re.sub(r"\s+\d+-Core Processor$|\s+Processor$|\s+CPU\b.*$|\s+with Radeon.*$", "", name.strip())
    for lead in ("13th Gen ", "12th Gen ", "14th Gen ", "AMD ", "Intel "):
        if name.startswith(lead):
            name = name[len(lead):]
    return re.sub(r"\s+", " ", name).strip()


def cpu_name() -> str | None:
    """The processor's name as Windows keeps it, shortened. None off Windows or when it cannot be read."""
    if os.name != "nt":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return short_cpu_name(winreg.QueryValueEx(k, "ProcessorNameString")[0]) or None
    except OSError:
        return None


def short_gpu_name(name) -> str:
    """'NVIDIA GeForce RTX 5060 Ti' -> 'RTX 5060 Ti'."""
    name = name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name)
    for lead in ("NVIDIA ", "GeForce ", "AMD ", "Radeon "):
        if name.startswith(lead):
            name = name[len(lead):]
    return name.strip()


def parse_lhm(tree: dict) -> float | None:
    """Pull the CPU temperature out of LibreHardwareMonitor's data.json."""
    best: tuple[int, float] | None = None

    def walk(node: dict, in_cpu: bool):
        nonlocal best
        text = str(node.get("Text", "")).lower()
        image = str(node.get("ImageURL", "")).lower()
        in_cpu = in_cpu or "cpu" in image
        value = str(node.get("Value", ""))
        if in_cpu and "°c" in value.lower() and text in _CPU_TEMP_NAMES:
            m = re.search(r"-?\d+(?:[.,]\d+)?", value)
            if m:
                rank = _CPU_TEMP_NAMES.index(text)
                if best is None or rank < best[0]:
                    best = (rank, float(m.group().replace(",", ".")))
        for child in node.get("Children") or []:
            walk(child, in_cpu)

    walk(tree, False)
    return best[1] if best else None


GONE_AFTER = 5.0      # seconds a reading must stay away before the screen stops keeping a place for it
# ... once it has been seen, though, it keeps its row far longer: a source that comes and goes (a busy
# LibreHardwareMonitor) shows a dash for a moment rather than making the rows under it jump (review r2).
KEPT_AFTER = 120.0


class Sensors:
    def __init__(self, lhm_url: str = "", interval: float = 1.0):
        self.lhm_url, self.interval = lhm_url, interval
        self.values: dict = {k: None for k in KEYS}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._nvml = None
        self._net = None
        self._smi_ok = True
        self._born = time.monotonic()
        self._seen: dict = {}                     # each reading: when it was last there
        try:                                      # the network's first count, so the first reading has a rate
            net = psutil.net_io_counters()
            self._net = (self._born, net.bytes_sent, net.bytes_recv)
        except Exception:
            pass

    def _gpu(self) -> dict:
        try:
            if self._nvml is None:
                import pynvml
                pynvml.nvmlInit()
                self._nvml = (pynvml, pynvml.nvmlDeviceGetHandleByIndex(0))
            nv, h = self._nvml
            util, mem = nv.nvmlDeviceGetUtilizationRates(h), nv.nvmlDeviceGetMemoryInfo(h)
            out = {"gpu_temp": float(nv.nvmlDeviceGetTemperature(h, nv.NVML_TEMPERATURE_GPU)),
                   "gpu_load": float(util.gpu), "gpu_mem_load": 100.0 * mem.used / max(1, mem.total),
                   "gpu_mem_used_gb": mem.used / 2 ** 30, "gpu_mem_total_gb": mem.total / 2 ** 30}
            try:
                out["gpu_power"] = nv.nvmlDeviceGetPowerUsage(h) / 1000.0
                out["gpu_power_load"] = 100.0 * nv.nvmlDeviceGetPowerUsage(h) / max(1, nv.nvmlDeviceGetPowerManagementLimit(h))
            except Exception:
                pass
            try:
                out["gpu_fan"] = float(nv.nvmlDeviceGetFanSpeed(h))
            except Exception:
                pass
            try:
                out["gpu_name"] = short_gpu_name(nv.nvmlDeviceGetName(h))
            except Exception:
                pass
            return out
        except Exception:
            self._nvml = None
        if not self._smi_ok:
            return {}
        try:
            line = subprocess.run(
                ["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw",
                 "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
                creationflags=_NO_WINDOW).stdout.splitlines()[0]
            t, u, used, total, power = [float(x) if x.strip().replace(".", "").isdigit() else None
                                        for x in line.split(",")]
            return {"gpu_temp": t, "gpu_load": u, "gpu_power": power,
                    "gpu_mem_used_gb": used / 1024 if used is not None else None,
                    "gpu_mem_total_gb": total / 1024 if total else None,
                    "gpu_mem_load": 100.0 * used / total if used is not None and total else None}
        except Exception:
            self._smi_ok = False      # no NVIDIA card or tool: stop trying
            return {}

    def read(self) -> dict:
        v = dict(self.values)
        v["cpu_load"] = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        v["ram_load"], v["ram_used_gb"] = vm.percent, vm.used / 2 ** 30
        v["ram_total_gb"] = sized(vm.total / 2 ** 30, RAM_SIZES)
        try:
            f = psutil.cpu_freq()
            v["cpu_freq"] = f.current / 1000.0 if f else None
        except Exception:
            pass
        if not v.get("cpu_name"):
            v["cpu_name"] = cpu_name()
        net, now = psutil.net_io_counters(), time.monotonic()
        if self._net and now - self._net[0] < 0.25 and v.get("net_mb") is None:
            pass                                  # too soon after the first count for a rate: the next read has one
        else:
            if self._net:
                dt = max(1e-3, now - self._net[0])
                v["net_up"] = (net.bytes_sent - self._net[1]) / dt / 1024
                v["net_down"] = (net.bytes_recv - self._net[2]) / dt / 1024
                v["net_mb"] = v["net_down"] / 1024
                v["net_load"] = min(100.0, 100.0 * v["net_mb"] / NET_FULL_MB)
            self._net = (now, net.bytes_sent, net.bytes_recv)
        # The graphics card's readings are read afresh each time: a card that stops answering (an NVML outage)
        # shows dashes, not its last numbers as if they were live (review r2). Its name stays.
        for k in [k for k in v if k.startswith("gpu_") and k != "gpu_name"]:
            v[k] = None
        v.update(self._gpu())
        v["gpu_mem_total_gb"] = sized(v.get("gpu_mem_total_gb"), VRAM_SIZES)
        temp = None
        helper = cputemp.read_all()               # RigTheme-Temp's block: the temperature and the power
        power = (helper or {}).get("power")
        v["cpu_power"], v["cpu_power_load"] = power, None
        if power is not None:
            self._power_top = max(getattr(self, "_power_top", 0.0), power,
                                  cpu_power_limit(v.get("cpu_name"), (helper or {}).get("limit")))
            v["cpu_power_load"] = min(100.0, 100.0 * power / self._power_top)
        if self.lhm_url:
            try:
                with urllib.request.urlopen(self.lhm_url, timeout=1.5) as r:
                    temp = parse_lhm(json.load(r))
            except Exception:
                temp = None
        if temp is None:
            temp = (helper or {}).get("temp")     # RigTheme-Temp's reading; None when it is not there
        v["cpu_temp"] = temp
        # Readings that have stayed away GONE_AFTER seconds (or never came): the screen takes their rows away
        # rather than showing a dash for good (no CPU temperature without the RigTheme-Temp helper or
        # LibreHardwareMonitor, no GPU numbers on a Radeon card). A reading missing for a moment (a slow answer) keeps its place and shows a dash.
        for k in KEYS:
            if v.get(k) is not None:
                self._seen[k] = now
        v["_gone"] = tuple(k for k in KEYS if v.get(k) is None and now - self._seen.get(k, self._born)
                           >= (KEPT_AFTER if k in self._seen else GONE_AFTER))
        self.values = v
        return v

    def start(self) -> "Sensors":
        def loop():
            while not self._stop.is_set():
                try:
                    self.read()
                except Exception:
                    pass
                self._stop.wait(self.interval)
        self._thread = threading.Thread(target=loop, name="sensors", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

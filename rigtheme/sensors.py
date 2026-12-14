"""Live numbers for the overlay: CPU, memory, GPU, network.

Windows gives no CPU temperature without a hardware-monitor driver, so
cpu_temp comes from LibreHardwareMonitor's local web server when lhm_url
is set, and is None otherwise (the overlay prints --). GPU numbers come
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

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
KEYS = ["cpu_load", "cpu_temp", "cpu_freq", "ram_load", "ram_used_gb", "gpu_temp", "gpu_load",
        "gpu_mem_load", "gpu_power", "net_up", "net_down", "gpu_name", "gpu_mem_used_gb", "gpu_mem_total_gb",
        "gpu_power_load", "gpu_fan"]
_CPU_TEMP_NAMES = ("cpu package", "core (tctl/tdie)", "core average", "core max", "cpu")


def demo_values(t: float = 0.0) -> dict:
    """Plausible moving numbers for previews and simulated runs."""
    import math
    s = math.sin(t / 3.0)
    return {"cpu_load": 34 + 20 * s, "cpu_temp": 52 + 9 * s, "cpu_freq": 5.2, "ram_load": 41.0,
            "ram_used_gb": 13.1, "gpu_temp": 61 + 8 * s, "gpu_load": 72 + 20 * s, "gpu_mem_load": 48.0,
            "gpu_power": 240 + 60 * s, "net_up": 120.0, "net_down": 2400.0,
            "gpu_name": "RTX 5060 Ti", "gpu_mem_used_gb": 7.7, "gpu_mem_total_gb": 16.0,
            "gpu_power_load": 100 * (240 + 60 * s) / 320, "gpu_fan": 46.0,
            "weather_temp": 31, "weather_text": "Light Snow", "weather_icon": "snow", "weather_hi": 36,
            "weather_lo": 24, "weather_place": ""}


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


class Sensors:
    def __init__(self, lhm_url: str = "", interval: float = 1.0):
        self.lhm_url, self.interval = lhm_url, interval
        self.values: dict = {k: None for k in KEYS}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._nvml = None
        self._net = None
        self._smi_ok = True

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
        try:
            f = psutil.cpu_freq()
            v["cpu_freq"] = f.current / 1000.0 if f else None
        except Exception:
            pass
        net, now = psutil.net_io_counters(), time.monotonic()
        if self._net:
            dt = max(1e-3, now - self._net[0])
            v["net_up"] = (net.bytes_sent - self._net[1]) / dt / 1024
            v["net_down"] = (net.bytes_recv - self._net[2]) / dt / 1024
        self._net = (now, net.bytes_sent, net.bytes_recv)
        v.update(self._gpu())
        if self.lhm_url:
            try:
                with urllib.request.urlopen(self.lhm_url, timeout=1.5) as r:
                    v["cpu_temp"] = parse_lhm(json.load(r))
            except Exception:
                v["cpu_temp"] = None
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

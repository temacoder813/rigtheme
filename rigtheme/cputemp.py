"""The CPU temperature and power, for PCs with no hardware-monitor program.

Windows has no plain way to read a CPU's temperature: it sits in a register only a kernel driver may read, and the
driver (PawnIO, namazso's signed driver, which the install image already puts on for the lights) only lets
administrators in. RigTheme's agent runs with the owner's ordinary rights, so it cannot ask the driver itself.

So the work is split in two:

- The helper (this file, built as rigtheme-temp.exe) runs as Windows itself from a scheduled task (RigTheme-Temp).
  Once a second it reads the temperature through PawnIO and puts it in a 32-byte block of shared memory named
  Global\\RigThemeCpuTemp. Everyone signed in may read the block; only Windows itself and administrators may write
  it, and only they can make a block of that name at all (an ordinary account cannot make Global names).
- The agent (sensors.py) reads the block with read_shared(). No helper, no PawnIO, an old reading, an unknown CPU:
  None, and the screen takes the CPU temperature row away after a few seconds, as it always has.

The helper only ever READS: the SMN thermal register on AMD Ryzen (AMDFamily17 module), the package thermal status
and the TjMax target on Intel (IntelMSR module); and for the processor's power, the package energy counters both
makers publish (AMD PPR: MSR C001_0299 RAPL_PWR_UNIT and C001_029B PKG_ENERGY_STAT; Intel SDM: MSR 606h
MSR_RAPL_POWER_UNIT, 611h MSR_PKG_ENERGY_STATUS, and 610h MSR_PKG_POWER_LIMIT for the bar's scale). Power is the
energy used between two reads over the time between them (the owner, 2026-12-21: "CPU power (W)" in place of NET). It takes no input from anyone, opens no file but its own two
module files and PawnIO's library (both in folders only administrators can change), and has no network.

    rigtheme-temp.exe           serve (what the task runs)
    rigtheme-temp.exe --once    read once and print the temperature, from an elevated prompt (bench check)
    rigtheme-temp.exe --show    print what the shared block holds now (any prompt)
"""
from __future__ import annotations

import math
import os
import re
import struct
import sys
import time

SECTION = "Global\\RigThemeCpuTemp"
# Windows itself and administrators: everything. Users (everyone signed in): read. Nobody else.
SECTION_SDDL = "D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GR;;;BU)"
LAYOUT_V1 = struct.Struct("<4sIQdII")              # magic, version, written-at (ms since boot), °C, status, spare
LAYOUT = struct.Struct("<4sIQdIIdd")               # version 2: ... and the package power (W) and its limit (W)
MAGIC, VERSION = b"RTCT", 2
STALE_MS = 5000                                    # an older reading is no reading: the helper has stopped

OK, STARTING, NO_DRIVER, NO_MODULE, UNSUPPORTED, READ_FAILED = range(6)
STATUS_TEXT = {OK: "ok", STARTING: "starting", NO_DRIVER: "PawnIO driver not installed or not reachable",
               NO_MODULE: "PawnIO module file missing", UNSUPPORTED: "CPU not supported",
               READ_FAILED: "reading failed"}

MODULES = {"amd": "AMDFamily17.bin", "intel": "IntelMSR.bin"}
LOW, HIGH = 1.0, 125.0                             # outside this a reading is wrong, not hot


# ---------------------------------------------------------------- the numbers
ZEN_TEMP_SMN = 0x00059800                          # THM_TCON_CUR_TMP, the same on Zen 1 to Zen 5
_ZEN_RANGE_SEL = 1 << 19
_ZEN_TJ_SEL = 3 << 16
# Tctl reads higher than the die on these early parts (Linux k10temp's table): subtract to get the die.
_ZEN_OFFSETS = (("1600X", 20.0), ("1700X", 20.0), ("1800X", 20.0), ("2700X", 10.0),
                ("Threadripper 19", 27.0), ("Threadripper 29", 27.0))


def zen_temp(raw: int, cpu_name: str = "") -> float:
    """AMD Zen THM_TCON_CUR_TMP -> °C. Bits 31:21 are 1/8 °C; range-select (bit 19) or TJ-select 3 moves it down 49."""
    t = ((raw >> 21) & 0x7FF) * 0.125
    if raw & _ZEN_RANGE_SEL or (raw & _ZEN_TJ_SEL) == _ZEN_TJ_SEL:
        t -= 49.0
    for part, offset in _ZEN_OFFSETS:
        if part in (cpu_name or ""):
            return t - offset
    return t


def intel_tjmax(target_msr: int) -> float:
    """MSR_TEMPERATURE_TARGET (0x1A2) bits 23:16; 100 °C when the part leaves it empty."""
    tj = (target_msr >> 16) & 0xFF
    return float(tj) if tj else 100.0


def intel_temp(status_msr: int, tjmax: float) -> float:
    """IA32_PACKAGE_THERM_STATUS / IA32_THERM_STATUS bits 22:16 are degrees below TjMax."""
    return tjmax - ((status_msr >> 16) & 0x7F)


# Package energy (see the module notes): (unit register, counter register) by maker; Intel's power limit register.
AMD_ENERGY = (0xC0010299, 0xC001029B)
INTEL_ENERGY = (0x606, 0x611)
INTEL_POWER_LIMIT = 0x610
WATTS_MAX = 1000.0                                 # past this a reading is wrong (a counter read twice in a moment)


def energy_unit(unit_msr: int) -> float:
    """Joules per count: bits 12:8 of either maker's power-unit register (energy status units), 1/2^ESU J."""
    return 1.0 / (1 << ((unit_msr >> 8) & 0x1F))


def power_unit(unit_msr: int) -> float:
    """Watts per count of Intel's power-limit fields: bits 3:0 of MSR_RAPL_POWER_UNIT, 1/2^PU W."""
    return 1.0 / (1 << (unit_msr & 0xF))


def intel_pl1(limit_msr: int, unit_msr: int) -> float | None:
    """MSR_PKG_POWER_LIMIT's long-term limit (PL1, bits 14:0) in W, when it is set and believable."""
    w = (limit_msr & 0x7FFF) * power_unit(unit_msr)
    return w if 5.0 <= w <= 500.0 else None


class Energy:
    """Watts from a 32-bit energy counter read now and then: the counts between two reads over the seconds between
    them. The counter wraps (at 65 kJ for a 1/2^16 J unit, about 10 minutes at 100 W): a smaller count is a wrap."""

    def __init__(self, unit: float):
        self.unit, self._last = unit, None

    def watts(self, count: int, t: float) -> float | None:
        count &= 0xFFFFFFFF
        last, self._last = self._last, (count, t)
        if last is None or t - last[1] < 0.2:
            return None
        used = (count - last[0]) % (1 << 32)
        w = used * self.unit / (t - last[1])
        return w if 0.0 <= w <= WATTS_MAX else None


def sane(t) -> float | None:
    return float(t) if t is not None and not math.isnan(t) and LOW <= t <= HIGH else None


def cpu_identity() -> tuple[str | None, int, str]:
    """('amd' | 'intel' | None, CPU family, processor name) from what Windows keeps about CPU 0."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            vendor = str(winreg.QueryValueEx(k, "VendorIdentifier")[0])
            ident = str(winreg.QueryValueEx(k, "Identifier")[0])
            name = str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
    except (OSError, ImportError):
        return None, 0, ""
    m = re.search(r"Family (\d+)", ident)
    family = int(m.group(1)) if m else 0
    kind = "amd" if vendor == "AuthenticAMD" else "intel" if vendor == "GenuineIntel" else None
    return kind, family, name


# ---------------------------------------------------------------- the shared block
def _nan(v) -> float:
    return float("nan") if v is None else float(v)


def pack(temp: float | None, status: int, tick_ms: int, power: float | None = None, limit: float | None = None) -> bytes:
    return LAYOUT.pack(MAGIC, VERSION, tick_ms, _nan(temp), status, 0, _nan(power), _nan(limit))


def unpack_all(buf: bytes, now_ms: int) -> dict | None:
    """{"temp", "status", "age", "power", "limit"} (None where not known), or None when the block is not ours or is
    old. A version 1 block (a helper from before power) has no power."""
    if len(buf) < LAYOUT_V1.size:
        return None
    magic, version, tick, temp, status, _ = LAYOUT_V1.unpack_from(buf)
    if magic != MAGIC or version not in (1, VERSION):
        return None
    age = now_ms - tick
    if age < -1000 or age > STALE_MS:
        return None
    power = limit = None
    if version == VERSION and len(buf) >= LAYOUT.size:
        power, limit = LAYOUT.unpack_from(buf)[6:8]
        power = None if math.isnan(power) or not 0 <= power <= WATTS_MAX else power
        limit = None if math.isnan(limit) or not 5 <= limit <= WATTS_MAX else limit
    return {"temp": sane(temp), "status": status, "age": max(0, age), "power": power, "limit": limit}


def unpack(buf: bytes, now_ms: int) -> tuple[float | None, int, int] | None:
    """(°C or None, status, age in ms), or None when the block is not ours or is old."""
    got = unpack_all(buf, now_ms)
    return (got["temp"], got["status"], got["age"]) if got else None


def _k32():
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetTickCount64.restype = ctypes.c_uint64
    k.OpenFileMappingW.argtypes = [w.DWORD, w.BOOL, w.LPCWSTR]
    k.OpenFileMappingW.restype = w.HANDLE
    k.CreateFileMappingW.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD, w.DWORD, w.DWORD, w.LPCWSTR]
    k.CreateFileMappingW.restype = w.HANDLE
    k.MapViewOfFile.argtypes = [w.HANDLE, w.DWORD, w.DWORD, w.DWORD, ctypes.c_size_t]
    k.MapViewOfFile.restype = ctypes.c_void_p
    k.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    k.CloseHandle.argtypes = [w.HANDLE]
    k.CreateMutexW.argtypes = [ctypes.c_void_p, w.BOOL, w.LPCWSTR]
    k.CreateMutexW.restype = w.HANDLE
    k.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    k.WaitForSingleObject.restype = w.DWORD
    k.ReleaseMutex.argtypes = [w.HANDLE]
    k.LocalFree.argtypes = [ctypes.c_void_p]
    return k


def now_ms() -> int:
    return int(_k32().GetTickCount64()) if os.name == "nt" else int(time.monotonic() * 1000)


_FILE_MAP_READ, _FILE_MAP_WRITE, _PAGE_READWRITE = 0x0004, 0x0002, 0x04


def read_all(name: str = SECTION) -> dict | None:
    """What the helper last wrote (see unpack_all). None when there is no helper or it has stopped. Never raises."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        k = _k32()
        h = k.OpenFileMappingW(_FILE_MAP_READ, False, name)
        if not h:
            return None
        try:
            buf = None
            for size in (LAYOUT.size, LAYOUT_V1.size):         # a helper from before power made a smaller block
                view = k.MapViewOfFile(h, _FILE_MAP_READ, 0, 0, size)
                if view:
                    try:
                        buf = ctypes.string_at(view, size)
                    finally:
                        k.UnmapViewOfFile(view)
                    break
        finally:
            k.CloseHandle(h)
        return unpack_all(buf, int(k.GetTickCount64())) if buf else None
    except Exception:
        return None


def read_section(name: str = SECTION) -> tuple[float | None, int, int] | None:
    """What the helper last wrote: (°C or None, status, age ms). None when there is no helper or it has stopped."""
    got = read_all(name)
    return (got["temp"], got["status"], got["age"]) if got else None


def read_shared(name: str = SECTION) -> float | None:
    """The CPU temperature in °C, or None. Never raises; cheap enough to call every second."""
    got = read_section(name)
    return got[0] if got else None


class Section:
    """The helper's side: makes the block (readable by Users, see SECTION_SDDL) and writes it."""

    def __init__(self, name: str = SECTION, sddl: str = SECTION_SDDL):
        import ctypes
        from ctypes import wintypes as w
        self._ctypes, self._k = ctypes, _k32()

        class SA(ctypes.Structure):
            _fields_ = [("nLength", w.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p), ("bInheritHandle", w.BOOL)]

        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        conv = adv.ConvertStringSecurityDescriptorToSecurityDescriptorW
        conv.argtypes = [w.LPCWSTR, w.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
        conv.restype = w.BOOL
        sd = ctypes.c_void_p()
        if not conv(sddl, 1, ctypes.byref(sd), None):
            raise OSError(ctypes.get_last_error(), "bad security descriptor")
        try:
            sa = SA(ctypes.sizeof(SA), sd, False)
            self._h = self._k.CreateFileMappingW(w.HANDLE(-1), ctypes.byref(sa), _PAGE_READWRITE, 0, LAYOUT.size, name)
        finally:
            self._k.LocalFree(sd)
        if not self._h:
            raise OSError(ctypes.get_last_error(), f"cannot make {name}")
        self._view = self._k.MapViewOfFile(self._h, _FILE_MAP_WRITE, 0, 0, LAYOUT.size)
        if not self._view:
            err = ctypes.get_last_error()
            self._k.CloseHandle(self._h)
            raise OSError(err, f"cannot map {name}")

    def write(self, temp: float | None, status: int, power: float | None = None, limit: float | None = None) -> None:
        data = pack(temp, status, int(self._k.GetTickCount64()), power, limit)
        self._ctypes.memmove(self._view, data, len(data))

    def close(self) -> None:
        if self._view:
            self._k.UnmapViewOfFile(self._view)
            self._view = None
        if self._h:
            self._k.CloseHandle(self._h)
            self._h = None


# ---------------------------------------------------------------- PawnIO
def app_dir() -> str:
    """The program's own folder (C:\\Program Files\\RigTheme on a customer PC; only administrators may change it)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def module_dir() -> str:
    """Where the two PawnIO module files are: bundled into the program, or vendor\\pawnio on the builder's PC."""
    base = getattr(sys, "_MEIPASS", None)
    return os.path.join(base, "pawnio") if base else os.path.join(app_dir(), "vendor", "pawnio")


def pawnio_lib_paths() -> list[str]:
    """PawnIO's own library first (its installer puts it there), then the copy beside RigTheme's lighting server."""
    pf = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
    return [os.path.join(pf, "PawnIO", "PawnIOLib.dll"), os.path.join(app_dir(), "OpenRGB", "PawnIOLib.dll")]


class PawnIO:
    """One PawnIO executor with one module loaded (PawnIOLib.h: pawnio_open / _load / _execute / _close)."""

    def __init__(self, lib_path: str, blob: bytes):
        import ctypes
        from ctypes import wintypes as w
        self._ctypes = ctypes
        lib = ctypes.WinDLL(lib_path)
        lib.pawnio_open.argtypes = [ctypes.POINTER(w.HANDLE)]
        lib.pawnio_load.argtypes = [w.HANDLE, ctypes.c_char_p, ctypes.c_size_t]
        lib.pawnio_execute.argtypes = [w.HANDLE, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t,
                                       ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        lib.pawnio_close.argtypes = [w.HANDLE]
        for f in (lib.pawnio_open, lib.pawnio_load, lib.pawnio_execute, lib.pawnio_close):
            f.restype = ctypes.c_long                      # HRESULT
        self._lib, self._h = lib, w.HANDLE()
        hr = lib.pawnio_open(ctypes.byref(self._h))
        if hr < 0:
            raise OSError(f"pawnio_open failed (0x{hr & 0xFFFFFFFF:08X})")
        hr = lib.pawnio_load(self._h, blob, len(blob))
        if hr < 0:
            self.close()
            raise OSError(f"pawnio_load failed (0x{hr & 0xFFFFFFFF:08X})")

    def execute(self, name: str, args: list[int], out_count: int) -> list[int]:
        c = self._ctypes
        inp = (c.c_uint64 * max(1, len(args)))(*args)
        out = (c.c_uint64 * max(1, out_count))()
        got = c.c_size_t(0)
        hr = self._lib.pawnio_execute(self._h, name.encode("ascii"), inp, len(args), out, out_count, c.byref(got))
        if hr < 0:
            raise OSError(f"{name} failed (0x{hr & 0xFFFFFFFF:08X})")
        if got.value < out_count:
            raise OSError(f"{name} gave {got.value} of {out_count} values")
        return list(out[:got.value])

    def close(self) -> None:
        if self._h:
            self._lib.pawnio_close(self._h)
            self._h = None


class _PciLock:
    """The Global\\Access_PCI mutex other hardware monitors (LibreHardwareMonitor, HWiNFO) hold while they use the
    PCI index and data registers an SMN read goes through, so two programs never mix their reads."""

    def __init__(self):
        self._k, self._h = None, None
        if os.name == "nt":
            try:
                self._k = _k32()
                self._h = self._k.CreateMutexW(None, False, "Global\\Access_PCI") or None
            except Exception:
                self._h = None

    def __enter__(self):
        self._held = False
        if self._h:
            self._held = self._k.WaitForSingleObject(self._h, 10) in (0x0, 0x80)   # signalled, or left by a dead program
            if not self._held:
                raise TimeoutError("PCI bus busy")
        return self

    def __exit__(self, *exc):
        if self._held:
            self._k.ReleaseMutex(self._h)


class _Power:
    """The package power from the maker's energy counter (see the module notes); None where it cannot be read."""
    ENERGY: tuple = ()
    limit: float | None = None

    def _start_power(self):
        self._energy, self._power_ok = None, True
        try:
            self._unit_raw = self.io.execute("ioctl_read_msr", [self.ENERGY[0]], 1)[0]
            self._energy = Energy(energy_unit(self._unit_raw))
        except OSError:
            self._power_ok = False                          # the module does not let it be read: no power row

    def power(self, t: float | None = None) -> float | None:
        if not self._power_ok or self._energy is None:
            return None
        try:
            count = self.io.execute("ioctl_read_msr", [self.ENERGY[1]], 1)[0]
        except OSError:
            self._power_ok = False
            return None
        return self._energy.watts(count, time.monotonic() if t is None else t)


class AmdZen(_Power):
    ENERGY = AMD_ENERGY

    def __init__(self, io, name: str = ""):
        self.io, self.name, self._lock = io, name, _PciLock()
        self._start_power()

    def read(self) -> float | None:
        with self._lock:
            raw = self.io.execute("ioctl_read_smn", [ZEN_TEMP_SMN], 1)[0]
        return sane(zen_temp(raw, self.name))

    def close(self) -> None:
        self.io.close()


class Intel(_Power):
    PACKAGE, CORE, TARGET = 0x1B1, 0x19C, 0x1A2
    ENERGY = INTEL_ENERGY

    def __init__(self, io):
        self.io = io
        try:
            self.tjmax = intel_tjmax(io.execute("ioctl_read_msr", [self.TARGET], 1)[0])
        except OSError:
            self.tjmax = 100.0
        self._package = True
        self._start_power()
        if self._power_ok:
            try:
                self.limit = intel_pl1(io.execute("ioctl_read_msr", [INTEL_POWER_LIMIT], 1)[0], self._unit_raw)
            except OSError:
                self.limit = None

    def read(self) -> float | None:
        if self._package:
            try:
                return sane(intel_temp(self.io.execute("ioctl_read_msr", [self.PACKAGE], 1)[0], self.tjmax))
            except OSError:
                self._package = False                       # no package sensor on this part: one core's instead
        v = self.io.execute("ioctl_read_msr", [self.CORE], 1)[0]
        return sane(intel_temp(v, self.tjmax)) if v & (1 << 31) else None

    def close(self) -> None:
        self.io.close()


def open_reader(identity=None, lib_paths=None, mod_dir=None, make_io=PawnIO):
    """(reader, OK) or (None, why not). A reader has .read() -> °C or None."""
    kind, family, name = identity or cpu_identity()
    if kind is None or (kind == "amd" and family < 0x17):
        return None, UNSUPPORTED                            # before Ryzen, or not AMD or Intel
    mod = os.path.join(mod_dir or module_dir(), MODULES[kind])
    try:
        with open(mod, "rb") as f:
            blob = f.read()
    except OSError:
        return None, NO_MODULE
    for lib in lib_paths if lib_paths is not None else pawnio_lib_paths():
        if not os.path.isfile(lib):
            continue
        try:
            io = make_io(lib, blob)
        except OSError:
            continue                                        # no driver behind it, or the module refused this CPU
        return (AmdZen(io, name) if kind == "amd" else Intel(io)), OK
    return None, NO_DRIVER


# ---------------------------------------------------------------- the helper
def serve(section=None, interval: float = 1.0, stop=None, opener=open_reader, retry=(10.0, 60.0)) -> int:
    """Write the temperature once a second, for good. Without PawnIO yet (the install image puts it on after
    RigTheme), look again: after 10 s, doubling to once a minute."""
    section = section or Section()
    reader, status, wait, next_try, fails = None, STARTING, retry[0], 0.0, 0
    section.write(None, status)
    while not (stop and stop()):
        now = time.monotonic()
        if reader is None and now >= next_try:
            try:
                reader, status = opener()
            except Exception:
                reader, status = None, NO_DRIVER
            if reader is None:
                next_try, wait = now + wait, min(retry[1], wait * 2)
        temp = power = None
        if reader is not None:
            try:
                power = reader.power() if hasattr(reader, "power") else None
            except Exception:
                power = None
            try:
                temp = reader.read()
                status, fails = (OK, 0) if temp is not None else (READ_FAILED, fails + 1)
            except Exception:
                status, fails = READ_FAILED, fails + 1
            if fails >= 30:                                 # half a minute of nothing: start again from the driver
                try:
                    reader.close()
                except Exception:
                    pass
                reader, fails, next_try = None, 0, now + retry[0]
        section.write(temp, status, power, getattr(reader, "limit", None) if reader is not None else None)
        time.sleep(interval)
    section.close()
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--show" in argv:
        got = read_section()
        if not got:
            print("no CPU temperature helper is running (or it stopped)")
            return 1
        temp, status, age = got
        a = read_all() or {}
        watts = "" if a.get("power") is None else f"  {a['power']:.1f} W" + (f" of {a['limit']:.0f} W" if a.get("limit") else "")
        print(f"{'--' if temp is None else f'{temp:.1f}'} °C{watts}  ({STATUS_TEXT.get(status, status)}, {age} ms old)")
        return 0 if temp is not None else 1
    if "--once" in argv:
        reader, status = open_reader()
        temp = reader.read() if reader else None
        print(f"{temp:.1f} °C" if temp is not None else f"no reading: {STATUS_TEXT.get(status, status)}")
        if reader is not None:
            reader.power()
            time.sleep(1.0)
            w = reader.power()
            print(f"{w:.1f} W" if w is not None else "no power reading")
        return 0 if temp is not None else 1
    try:
        section = Section()
    except OSError as e:
        print(f"cannot make the shared block ({e}); run as Windows itself (the RigTheme-Temp task)", file=sys.stderr)
        return 3
    return serve(section)


if __name__ == "__main__":
    sys.exit(main())

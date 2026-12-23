"""The CPU temperature helper (cputemp.py) and how the agent reads it. No PawnIO driver is needed: the register
decoding is checked against known values, the driver is replaced by a fake, and the shared block is a real one
in this session's own namespace (Local\\), which any account may make."""
import math
import os
import struct
import time

import pytest

from rigtheme import cputemp, sensors

windows = pytest.mark.skipif(os.name != "nt", reason="Windows shared memory")


# ---------------- the numbers
def zen_raw(celsius, range_sel=False):
    t = celsius + (49 if range_sel else 0)
    return (int(round(t / 0.125)) << 21) | ((1 << 19) if range_sel else 0) | 0x1234        # low bits are other fields


def test_zen_register_gives_degrees_with_and_without_the_49_degree_range():
    assert cputemp.zen_temp(zen_raw(45.0)) == 45.0
    assert cputemp.zen_temp(zen_raw(61.375, range_sel=True)) == 61.375
    tj_sel = (int((50 + 49) / 0.125) << 21) | (3 << 16)
    assert cputemp.zen_temp(tj_sel) == 50.0


def test_early_ryzen_parts_read_their_die_not_tctl():
    assert cputemp.zen_temp(zen_raw(70.0), "AMD Ryzen 7 1800X Eight-Core Processor") == 50.0
    assert cputemp.zen_temp(zen_raw(70.0), "AMD Ryzen 7 2700X Eight-Core Processor") == 60.0
    assert cputemp.zen_temp(zen_raw(70.0), "AMD Ryzen 5 5600X3D 6-Core Processor") == 70.0


def test_intel_is_tjmax_less_the_readout():
    target = 100 << 16
    assert cputemp.intel_tjmax(target) == 100.0
    assert cputemp.intel_tjmax(0) == 100.0                                       # empty: the usual 100
    assert cputemp.intel_tjmax(105 << 16 | 0xFF) == 105.0
    assert cputemp.intel_temp(40 << 16 | 0x8800_0000, 100.0) == 60.0


def test_nonsense_is_no_reading():
    assert cputemp.sane(None) is None and cputemp.sane(float("nan")) is None
    assert cputemp.sane(-10) is None and cputemp.sane(200) is None
    assert cputemp.sane(42) == 42.0


# ---------------- the shared block
def test_block_round_trip_and_age():
    buf = cputemp.pack(55.5, cputemp.OK, 10_000)
    assert len(buf) == 48
    assert cputemp.unpack(buf, 10_400) == (55.5, cputemp.OK, 400)
    assert cputemp.unpack(buf, 10_000 + cputemp.STALE_MS + 1) is None             # the helper stopped: no reading
    assert cputemp.unpack(cputemp.pack(None, cputemp.NO_DRIVER, 5), 6) == (None, cputemp.NO_DRIVER, 1)
    assert cputemp.unpack(b"XXXX" + buf[4:], 10_000) is None                         # not ours
    assert cputemp.unpack(buf[:10], 10_000) is None
    assert cputemp.unpack(cputemp.pack(400.0, cputemp.OK, 1), 1)[0] is None         # nonsense never reaches the screen


@windows
def test_helper_block_is_read_by_an_ordinary_account():
    name = f"Local\\RigThemeCpuTempTest-{os.getpid()}"
    assert cputemp.read_shared(name) is None                                        # no helper: None, no error
    sec = cputemp.Section(name)
    try:
        sec.write(48.25, cputemp.OK)
        assert cputemp.read_shared(name) == 48.25
        temp, status, age = cputemp.read_section(name)
        assert status == cputemp.OK and 0 <= age < 1000
        sec.write(None, cputemp.NO_DRIVER)
        assert cputemp.read_section(name)[:2] == (None, cputemp.NO_DRIVER)
    finally:
        sec.close()
    assert cputemp.read_shared(name) is None


@windows
def test_only_windows_itself_and_administrators_may_write_the_real_block():
    # The SDDL the helper uses: protected (no inherited entries), SYSTEM and Administrators all, Users read only.
    assert cputemp.SECTION_SDDL == "D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GR;;;BU)"
    assert cputemp.SECTION.startswith("Global\\")              # ordinary accounts cannot make Global names


# ---------------- the readers, with a fake driver
class FakeIO:
    def __init__(self, answers):
        self.answers, self.calls, self.closed = answers, [], False

    def execute(self, name, args, out_count):
        self.calls.append((name, args[0]))
        a = self.answers.get((name, args[0]))
        if isinstance(a, Exception):
            raise a
        if a is None:
            raise OSError("no such register")
        return [a]

    def close(self):
        self.closed = True


def test_amd_reader_reads_the_smn_thermal_register():
    io = FakeIO({("ioctl_read_smn", 0x59800): zen_raw(52.0)})
    r = cputemp.AmdZen(io, "AMD Ryzen 5 5600X3D")
    io.calls.clear()
    assert r.read() == 52.0
    assert io.calls == [("ioctl_read_smn", 0x59800)]


def test_intel_reader_uses_the_package_sensor_and_falls_back_to_a_core():
    io = FakeIO({("ioctl_read_msr", 0x1A2): 100 << 16, ("ioctl_read_msr", 0x1B1): 37 << 16})
    r = cputemp.Intel(io)
    assert r.read() == 63.0
    io2 = FakeIO({("ioctl_read_msr", 0x1A2): 95 << 16, ("ioctl_read_msr", 0x19C): (1 << 31) | (30 << 16)})
    r2 = cputemp.Intel(io2)
    assert r2.read() == 65.0 and r2.read() == 65.0
    assert io2.calls.count(("ioctl_read_msr", 0x1B1)) == 1                       # tried once, then the core's
    io3 = FakeIO({("ioctl_read_msr", 0x19C): 30 << 16})                           # no TjMax, core not valid
    r3 = cputemp.Intel(io3)
    assert r3.tjmax == 100.0 and r3.read() is None


def test_open_reader_picks_the_module_for_the_cpu(tmp_path):
    for n in cputemp.MODULES.values():
        (tmp_path / n).write_bytes(b"blob:" + n.encode())
    lib = tmp_path / "PawnIOLib.dll"
    lib.write_bytes(b"")
    made = []

    def make_io(path, blob):
        made.append((path, blob))
        return FakeIO({})

    r, st = cputemp.open_reader(("amd", 25, "AMD Ryzen 5 5600X3D"), [str(lib)], str(tmp_path), make_io)
    assert st == cputemp.OK and isinstance(r, cputemp.AmdZen) and made[-1][1] == b"blob:AMDFamily17.bin"
    r, st = cputemp.open_reader(("intel", 6, "Intel Core i7"), [str(lib)], str(tmp_path), make_io)
    assert st == cputemp.OK and isinstance(r, cputemp.Intel) and made[-1][1] == b"blob:IntelMSR.bin"


def test_open_reader_says_why_not(tmp_path):
    lib = tmp_path / "PawnIOLib.dll"
    lib.write_bytes(b"")
    (tmp_path / "AMDFamily17.bin").write_bytes(b"x")

    def refuses(path, blob):
        raise OSError("no driver")

    assert cputemp.open_reader((None, 0, ""), [str(lib)], str(tmp_path), refuses) == (None, cputemp.UNSUPPORTED)
    assert cputemp.open_reader(("amd", 16, "Phenom"), [str(lib)], str(tmp_path), refuses) == (None, cputemp.UNSUPPORTED)
    assert cputemp.open_reader(("intel", 6, ""), [str(lib)], str(tmp_path), refuses) == (None, cputemp.NO_MODULE)
    assert cputemp.open_reader(("amd", 25, ""), [str(lib)], str(tmp_path), refuses) == (None, cputemp.NO_DRIVER)
    assert cputemp.open_reader(("amd", 25, ""), [str(tmp_path / "none.dll")], str(tmp_path), refuses) == (None, cputemp.NO_DRIVER)


# ---------------- the helper's loop
class FakeSection:
    def __init__(self):
        self.writes, self.closed = [], False

    def write(self, temp, status, power=None, limit=None):
        self.writes.append((temp, status))
        self.power = getattr(self, "power", []) + [(power, limit)]

    def close(self):
        self.closed = True


def test_helper_waits_for_the_driver_then_reads():
    sec, tries = FakeSection(), []

    class Reader:
        def read(self):
            return 47.0

    def opener():
        tries.append(1)
        return (None, cputemp.NO_DRIVER) if len(tries) < 2 else (Reader(), cputemp.OK)

    ticks = iter(range(6))
    cputemp.serve(sec, interval=0, stop=lambda: next(ticks) >= 5, opener=opener, retry=(0.0, 0.0))
    assert sec.writes[0] == (None, cputemp.STARTING)
    assert (None, cputemp.NO_DRIVER) in sec.writes and sec.writes[-1] == (47.0, cputemp.OK)
    assert sec.closed


def test_helper_survives_a_reader_that_breaks():
    sec = FakeSection()

    class Broken:
        closed = False

        def read(self):
            raise OSError("bus busy")

        def close(self):
            Broken.closed = True

    def opener():
        raise RuntimeError("driver went away")

    ticks = iter(range(4))
    cputemp.serve(sec, interval=0, stop=lambda: next(ticks) >= 3, opener=opener, retry=(0.0, 0.0))
    assert all(t is None for t, _ in sec.writes) and sec.writes[-1][1] == cputemp.NO_DRIVER
    sec2, ticks2 = FakeSection(), iter(range(40))
    cputemp.serve(sec2, interval=0, stop=lambda: next(ticks2) >= 35, opener=lambda: (Broken(), cputemp.OK),
                  retry=(0.0, 0.0))
    assert sec2.writes[-1] == (None, cputemp.READ_FAILED) and Broken.closed         # dropped and opened afresh


# ---------------- the agent
def test_agent_shows_the_helpers_temperature(monkeypatch):
    monkeypatch.setattr(cputemp, "read_all", lambda name=cputemp.SECTION: {"temp": 58.0, "power": None})
    v = sensors.Sensors().read()
    assert v["cpu_temp"] == 58.0 and "cpu_temp" not in v["_gone"]


def test_agent_hides_the_row_when_there_is_no_helper(monkeypatch):
    monkeypatch.setattr(cputemp, "read_all", lambda name=cputemp.SECTION: None)
    s = sensors.Sensors()
    assert s.read()["cpu_temp"] is None
    s._born -= sensors.GONE_AFTER + 1
    assert "cpu_temp" in s.read()["_gone"]


def test_libre_hardware_monitor_still_comes_first_and_the_helper_covers_for_it(monkeypatch):
    monkeypatch.setattr(cputemp, "read_all", lambda name=cputemp.SECTION: {"temp": 51.0})
    s = sensors.Sensors(lhm_url="http://127.0.0.1:9/data.json")                     # nothing listens there
    assert s.read()["cpu_temp"] == 51.0


def test_a_silent_card_shows_dashes_and_a_flapping_source_keeps_its_row(monkeypatch):
    """Review r2: frozen GPU numbers were shown as live, and CPU rows jumped when LibreHardwareMonitor flapped."""
    from rigtheme import sensors
    clock = [1000.0]
    monkeypatch.setattr(sensors.time, "monotonic", lambda: clock[0])
    s = sensors.Sensors()
    gpu = [{"gpu_temp": 50.0, "gpu_load": 40.0, "gpu_name": "RTX"}]
    temp = [60.0]
    monkeypatch.setattr(s, "_gpu", lambda: gpu[0])
    monkeypatch.setattr(sensors.cputemp, "read_all", lambda: {"temp": temp[0]})
    s.lhm_url = ""
    v = s.read()
    assert v["gpu_temp"] == 50.0 and v["cpu_temp"] == 60.0
    gpu[0], temp[0] = {}, None
    clock[0] += 30
    v = s.read()
    assert v["gpu_temp"] is None and v["gpu_load"] is None and v["gpu_name"] == "RTX"
    assert "cpu_temp" not in v["_gone"] and "gpu_temp" not in v["_gone"]          # seen before: the row stays
    clock[0] += sensors.KEPT_AFTER
    assert "cpu_temp" in s.read()["_gone"]                                          # gone for good: the row goes


# ---- the package power (the owner, 2026-12-21: "CPU power (W)" in place of NET) --------------------------------
def test_power_is_energy_over_time_and_survives_the_counter_wrapping():
    e = cputemp.Energy(1 / 2 ** 16)
    assert e.watts(1000, 10.0) is None                                           # the first read has no rate
    assert e.watts(1000 + 40 * 2 ** 16, 11.0) == 40.0                            # 40 J in a second
    near_top = (1 << 32) - 10 * 2 ** 16
    e2 = cputemp.Energy(1 / 2 ** 16)
    e2.watts(near_top, 0.0)
    assert e2.watts(20 * 2 ** 16, 1.0) == 30.0                                   # wrapped past 2^32
    assert e2.watts(20 * 2 ** 16 + 5, 1.01) is None                              # too soon to mean anything


def test_the_units_and_intels_limit_come_from_the_published_registers():
    assert cputemp.energy_unit(0xA1003) == 1 / 2 ** 16                           # what the Trofeo's 5600X3D reports
    assert cputemp.intel_pl1(0x00DD8000 | 125 * 8, 0xA0E03) == 125.0             # PL1 125 W at 1/8 W
    assert cputemp.intel_pl1(0, 0xA0E03) is None


def test_amd_and_intel_readers_give_power_and_a_module_that_refuses_gives_none():
    unit = 0xA1003
    io = FakeIO({("ioctl_read_smn", 0x59800): zen_raw(52.0), ("ioctl_read_msr", 0xC0010299): unit,
                 ("ioctl_read_msr", 0xC001029B): 5 * 2 ** 16})
    r = cputemp.AmdZen(io, "AMD Ryzen 5 5600X3D")
    assert r.power(0.0) is None
    io.answers[("ioctl_read_msr", 0xC001029B)] = 5 * 2 ** 16 + 38 * 2 ** 16
    assert r.power(1.0) == 38.0 and r.limit is None
    intel = FakeIO({("ioctl_read_msr", 0x1A2): 100 << 16, ("ioctl_read_msr", 0x606): 0xA0E03,
                    ("ioctl_read_msr", 0x611): 0, ("ioctl_read_msr", 0x610): 125 * 8})
    ri = cputemp.Intel(intel)
    assert ri.limit == 125.0 and ri.power(0.0) is None
    intel.answers[("ioctl_read_msr", 0x611)] = 65 * 2 ** 14
    assert ri.power(1.0) == 65.0
    bare = cputemp.AmdZen(FakeIO({("ioctl_read_smn", 0x59800): zen_raw(50.0)}), "")
    assert bare.power(0.0) is None and bare.power(1.0) is None and bare.read() == 50.0


def test_the_block_carries_the_power_and_reads_an_older_helpers_block():
    buf = cputemp.pack(55.0, cputemp.OK, 100, 38.5, 142.0)
    assert cputemp.unpack_all(buf, 200) == {"temp": 55.0, "status": cputemp.OK, "age": 100, "power": 38.5, "limit": 142.0}
    old = cputemp.LAYOUT_V1.pack(cputemp.MAGIC, 1, 100, 55.0, cputemp.OK, 0)
    assert cputemp.unpack_all(old, 200) == {"temp": 55.0, "status": cputemp.OK, "age": 100, "power": None, "limit": None}
    assert cputemp.unpack_all(cputemp.pack(55.0, cputemp.OK, 100, 5000.0), 200)["power"] is None


def test_agent_shows_the_power_on_a_bar_to_the_limit_and_hides_it_without_a_reading(monkeypatch):
    got = [{"temp": 50.0, "power": 38.0, "limit": None}]
    monkeypatch.setattr(cputemp, "read_all", lambda name=cputemp.SECTION: got[0])
    s = sensors.Sensors()
    s.values["cpu_name"] = "Ryzen 5 5600X3D"
    v = s.read()
    assert v["cpu_power"] == 38.0 and round(v["cpu_power_load"]) == round(100 * 38 / 142)
    got[0] = {"temp": 50.0, "power": 200.0, "limit": None}                     # past the usual limit: the bar grows
    assert s.read()["cpu_power_load"] == 100.0
    got[0] = {"temp": 50.0, "power": 100.0, "limit": None}
    assert s.read()["cpu_power_load"] == 50.0
    got[0] = None                                                                # no helper
    s2 = sensors.Sensors()
    assert s2.read()["cpu_power"] is None
    s2._born -= sensors.GONE_AFTER + 1
    assert "cpu_power" in s2.read()["_gone"]                                     # the row hides, no dash for good


def test_memory_totals_are_the_sizes_people_know():
    assert sensors.sized(31.9, sensors.RAM_SIZES) == 32 and sensors.sized(27.8, sensors.RAM_SIZES) == 32
    assert sensors.sized(16376 / 1024, sensors.VRAM_SIZES) == 16 and sensors.sized(31.84, sensors.VRAM_SIZES) == 32
    assert sensors.sized(23.9, sensors.RAM_SIZES) == 24 and sensors.sized(None, sensors.RAM_SIZES) is None
    assert sensors.cpu_power_limit("Ryzen 5 5600") == 88 and sensors.cpu_power_limit("Core i9-14900KF") == 125
    assert sensors.cpu_power_limit("Core i9-14900KF", 253.0) == 253

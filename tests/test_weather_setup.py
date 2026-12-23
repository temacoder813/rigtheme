"""The new buyer's weather (the owner, 2026-12-21: "yes" to the design): Windows location first, a typed town or ZIP
from a list on the PC itself, No weather; the screen says where to set it until the owner has chosen."""
from __future__ import annotations

import csv
import gzip
import io
import zipfile

import numpy as np
import time

import pytest

from rigtheme import layouts, location, paths, places, render
from rigtheme.sensors import demo_values
from rigtheme.theme import Theme

TOWNS = [  # name, state, lat, lon, km2, kind
    ("Richland", "GA", 32.0533, -84.8422, 60.0, "c"),
    ("Richland", "OH", 39.4251, -81.4580, 22.0, "c"),
    ("Richland", "PA", 40.0570, -76.5524, 1.0, "c"),
    ("Richland-Alderwood", "WA", 48.7900, -122.5600, 5.0, "p"),
    ("Vernon", "GA", 31.9700, -84.8150, 40.0, "c"),
    ("Twin Oaks", "GA", 32.0180, -84.8470, 5.0, "p"),       # a small community nearer Richland's ZIP middle
    ("St. Louis", "MO", 38.6358, -90.2451, 160.0, "c"),
    ("Linn", "KS", 39.6800, -97.0850, 1.0, "c"),
]
ZIPS = [("31825", 32.0250, -84.8380), ("66953", 39.6800, -97.0800)]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RIGTHEME_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def lst(tmp_path):
    p = tmp_path / "us_places.tsv.gz"
    with gzip.open(p, "wt", encoding="utf-8") as f:
        for t in TOWNS:
            f.write("P\t" + "\t".join(str(x) for x in t) + "\n")
        for z in ZIPS:
            f.write("Z\t" + "\t".join(str(x) for x in z) + "\n")
    return p


def names(found):
    return [p["place"] for p in found]


# ---- the list ---------------------------------------------------------------------------------------------------

def test_a_zip_is_found_and_named_after_its_town_not_the_nearest_small_community(lst):
    got = places.find("31825", path=lst)
    assert names(got) == ["Richland, GA"] and got[0]["lat"] == 32.025 and got[0]["zip"] == "31825"
    assert names(places.find("31825-1234", path=lst)) == ["Richland, GA"]
    assert places.find("99999", path=lst) == []


@pytest.mark.parametrize("typed", ["Richland, GA", "richland ga", "Richland, Georgia", "RICHLAND GEORGIA"])
def test_a_town_with_its_state_is_that_one(lst, typed):
    assert names(places.find(typed, path=lst)) == ["Richland, GA"]


def test_a_town_alone_lists_every_one_of_that_name_cities_first_then_larger(lst):
    assert names(places.find("Richland", path=lst)) == ["Richland, GA", "Richland, OH", "Richland, PA"]


def test_a_name_started_finds_the_towns_it_begins(lst):
    assert names(places.find("Richla", path=lst))[:3] == ["Richland, GA", "Richland, OH", "Richland, PA"]
    assert "Richland-Alderwood, WA" in names(places.find("Richla", path=lst))


def test_saint_and_st_are_one_and_a_wrong_state_falls_back_to_the_name(lst):
    assert names(places.find("Saint Louis", path=lst)) == ["St. Louis, MO"]
    assert names(places.find("st louis mo", path=lst)) == ["St. Louis, MO"]
    assert places.find("", path=lst) == [] and places.find("Nowhere", path=lst) == []


def test_no_list_means_no_typed_places_and_no_error(tmp_path):
    missing = tmp_path / "none.tsv.gz"
    assert places.find("31825", path=missing) == [] and not places.ready(missing) and places.near(32, -85, path=missing) == ""


def test_the_list_is_built_from_the_census_files(tmp_path):
    from tools import build_places

    def census(name, head, rows):
        buf = io.StringIO()
        w = csv.writer(buf, delimiter="\t", lineterminator="\n")
        w.writerow(head)
        w.writerows(rows)
        p = tmp_path / name
        with zipfile.ZipFile(p, "w") as z:
            z.writestr(name.replace(".zip", ".txt"), buf.getvalue())
        return p

    place = census("2024_Gaz_place_national.zip",
                   ["USPS", "GEOID", "GEOIDFQ", "ANSICODE", "NAME", "LSAD", "FUNCSTAT", "ALAND", "AWATER",
                    "ALAND_SQMI", "AWATER_SQMI", "INTPTLAT", "INTPTLONG                     "],
                   [["GA", "1365000", "x", "1", "Richland city", "25", "A", "0", "0", "23.2", "0", "32.053", "-84.842"],
                    ["GA", "1377000", "x", "1", "Twin Oaks CDP", "57", "S", "0", "0", "2", "0", "32.018", "-84.847"],
                    ["TN", "4752006", "x", "1", "Nashville-Davidson metropolitan government (balance)", "00", "A",
                     "0", "0", "475", "0", "36.17", "-86.78"],
                    ["PR", "7276770", "x", "1", "San Juan zona urbana", "62", "S", "0", "0", "30", "0", "18.4", "-66.06"]])
    zcta = census("2024_Gaz_zcta_national.zip",
                  ["GEOID", "ALAND", "AWATER", "ALAND_SQMI", "AWATER_SQMI", "INTPTLAT", "INTPTLONG"],
                  [["31825", "0", "0", "0", "0", "32.025", "-84.838"]])
    out = tmp_path / "out.tsv.gz"
    assert build_places.main(str(place), str(zcta), str(out)) == 0
    assert names(places.find("Richland, GA", path=out)) == ["Richland, GA"]
    assert names(places.find("Nashville", path=out)) == ["Nashville-Davidson, TN"]
    assert names(places.find("San Juan PR", path=out)) == ["San Juan, PR"]
    assert names(places.find("Twin Oaks", path=out)) == ["Twin Oaks, GA"]
    assert names(places.find("31825", path=out)) == ["Richland, GA"]


# ---- Windows location -------------------------------------------------------------------------------------------

def fix(**w):
    return lambda: w


def test_windows_location_gives_a_rounded_place_and_its_town(lst):
    near = lambda lat, lon: places.near(lat, lon, path=lst)
    got = location.here(fix(access="Allowed", lat=32.08734, lon=-84.76412, acc=78, source="WiFi"), near)
    assert got == {"ok": True, "lat": 32.09, "lon": -84.76, "acc": 78, "place": "Richland, GA"}


def test_a_rough_guess_is_offered_not_trusted_and_off_or_nothing_says_so(lst):
    near = lambda lat, lon: places.near(lat, lon, path=lst)
    rough = location.here(fix(access="Allowed", lat=32.05, lon=-84.84, acc=25000), near)
    assert rough["ok"] is False and rough["why"] == "rough" and rough["place"] == "Richland, GA"
    assert location.here(fix(access="Denied"), near) == {"ok": False, "why": "off", "detail": "Denied"}
    assert location.here(fix(access="error", error="timeout"), near)["why"] == "none"
    assert location.here(fix(access="Allowed"), near)["why"] == "none"              # allowed, but no position
    assert location.here(fix(access="Allowed", lat=51.5, lon=-0.12, acc=50), near)["why"] == "abroad"


# ---- the weather service ----------------------------------------------------------------------------------------

def test_until_the_owner_chooses_the_screen_says_where_and_after_no_weather_it_does_not():
    from rigtheme.weather import Weather
    w = Weather(get=lambda *a, **k: pytest.fail("nothing is fetched without a place"))
    w.poll(now=1000.0)
    assert w.values["weather_hint"] == "set" and w.values["weather_temp"] is None
    paths.write_json(paths.home() / "state.json", {"weather": {"off": True, "unit": "F"}})
    w.poll(now=1001.0)
    assert w.values["weather_hint"] is None


def test_a_place_windows_found_moves_with_the_pc_and_a_typed_one_never_does():
    from rigtheme.weather import Weather
    looked = []

    def locate():
        looked.append(1)
        return {"ok": True, "lat": 39.68, "lon": -97.08, "acc": 90, "place": "Linn, KS"}

    def get(url, timeout=10.0):
        raise OSError("offline")

    w = Weather(get=get, locate=locate)
    paths.write_json(paths.home() / "state.json",
                     {"weather": {"lat": 32.09, "lon": -84.76, "place": "Richland, GA", "from": "windows"}})
    w.poll(now=1000.0)
    assert paths.get_state()["weather"]["place"] == "Linn, KS" and len(looked) == 1
    w.poll(now=2000.0)
    assert len(looked) == 1                                                     # once a day, not every pass
    # typed: Windows is never asked
    paths.write_json(paths.home() / "state.json",
                     {"weather": {"lat": 32.09, "lon": -84.76, "place": "Richland, GA", "from": "typed"}})
    w2 = Weather(get=get, locate=locate)
    w2.poll(now=1000.0)
    assert len(looked) == 1 and paths.get_state()["weather"]["place"] == "Richland, GA"


def test_a_small_move_is_no_move():
    from rigtheme.weather import Weather
    w = Weather(get=lambda *a, **k: (_ for _ in ()).throw(OSError("offline")),
                locate=lambda: {"ok": True, "lat": 34.0, "lon": -84.77, "acc": 80, "place": "Somewhere, GA"})
    paths.write_json(paths.home() / "state.json",
                     {"weather": {"lat": 32.09, "lon": -84.76, "place": "Richland, GA", "from": "windows"}})
    w.poll(now=1000.0)
    assert paths.get_state()["weather"]["place"] == "Richland, GA"


# ---- the app ----------------------------------------------------------------------------------------------------

def test_the_app_saves_a_place_rounded_or_no_weather():
    from rigtheme.theme import ThemeError
    from rigtheme.ui.server import set_weather
    assert set_weather({"lat": 32.08734, "lon": -84.76412, "place": "Richland, GA", "from": "windows"}) == \
        {"lat": 32.09, "lon": -84.76, "place": "Richland, GA", "unit": "F", "from": "windows"}
    assert set_weather({"lat": 39.68, "lon": -97.08, "place": "Linn, KS", "from": "nonsense"})["from"] == "typed"
    paths.write_json(paths.home() / "state.json", {"weather": {"lat": 1, "lon": 2, "unit": "C"}})
    assert set_weather({"off": True}) == {"off": True, "unit": "C"}
    with pytest.raises(ThemeError):
        set_weather({"place": "Nowhere"})
    with pytest.raises(ThemeError):
        set_weather({"lat": 200, "lon": 0})


# ---- the screen -------------------------------------------------------------------------------------------------

def test_the_screen_says_where_to_set_the_town_and_nothing_else_of_the_weather():
    seen = []
    real = render._text_draw

    def spy(d, xy, text, font, fill, anchor, tab=False):
        seen.append(text)
        return real(d, xy, text, font, fill, anchor, tab)

    t = Theme({"schema": 1, "id": "t-pods", "name": "T", "version": 1, "lighting": {"effect": "off"},
               "screen": {"background": {"type": "generated", "generator": "solid"}, "overlay": {"layout": "gpu"}},
               "readouts": ["time", "weather", "gpu", "cpu"]})
    unset = {**{k: None for k in demo_values(0) if k.startswith("weather_")}, "weather_hint": "set"}
    mp = pytest.MonkeyPatch()
    mp.setattr(render, "_text_draw", spy)
    try:
        img = render.render_overlay(t, 1280, 480, {**demo_values(0), **unset})
    finally:
        mp.undo()
    assert {"Set your town", "in the RigTheme app"} <= set(seen) and "—" not in seen and "Linn" not in seen
    assert np.asarray(img.getchannel("A"))[16:128, 832:1264].max() > 0        # on its panel


# ---- the strip's sunrise, sunset and wind (2026-12-21) ----------------------------------------------------------

def test_sunrise_and_sunset_are_worked_out_on_the_pc():
    import datetime
    from rigtheme.weather import sun_times
    utc = lambda t: time.strftime("%H:%M", time.gmtime(t))
    # Washington, DC, 2026-12-21: 7:23 and 4:49 PM EST (NOAA), 12:23 and 21:49 UTC; within two minutes
    rise, down = sun_times(38.8951, -77.0364, datetime.date(2026, 12, 21))
    assert abs(rise - time.mktime(time.strptime("2026-12-21 12:23", "%Y-%m-%d %H:%M")) + time.timezone) <= 120 or \
        utc(rise) in ("12:22", "12:23", "12:24")
    assert utc(rise) in ("12:22", "12:23", "12:24") and utc(down) in ("21:48", "21:49", "21:50")
    # Linn, KS, midsummer: 6:00 AM and 9:00 PM CDT, 11:00 and 02:00 UTC (the next day)
    rise, down = sun_times(39.7456, -97.0892, datetime.date(2026, 6, 21))
    assert utc(rise) in ("10:59", "11:00", "11:01") and utc(down) in ("01:58", "01:59", "02:00", "02:01")
    assert down > rise
    assert sun_times(78.22, 15.65, datetime.date(2026, 12, 21)) == (None, None)     # polar night: none
    assert sun_times(78.22, 15.65, datetime.date(2026, 6, 21)) == (None, None)      # midnight sun: none


def test_the_wind_reads_as_the_screen_shows_it():
    from rigtheme.weather import wind
    assert wind("5 mph") == ("5", "mph") and wind("5 to 10 mph") == ("5\u201310", "mph")
    assert wind("5 to 10 mph", "C") == ("8\u201316", "km/h") and wind("0 mph") == ("0", "mph")
    assert wind({"value": 16.1, "unitCode": "wmoUnit:km_h-1"}) == ("10", "mph")
    assert wind({"value": 16.1, "unitCode": "wmoUnit:km_h-1"}, "C") == ("16", "km/h")
    assert wind(None) == (None, None) and wind("") == (None, None) and wind({"value": None}) == (None, None)
    assert wind("10 to 10 mph") == ("10", "mph")


def test_the_poll_adds_sunrise_and_sunset_without_asking_anyone(monkeypatch, tmp_path):
    from rigtheme import weather as wx
    asked = []
    w = wx.Weather(get=lambda url, timeout=10.0: asked.append(url) or (_ for _ in ()).throw(OSError("offline")))
    monkeypatch.setattr(wx.paths, "get_state", lambda: {"weather": {"lat": 39.7456, "lon": -97.0892,
                                                                     "place": "Linn, KS", "unit": "F"}})
    w.poll(now=time.mktime((2026, 12, 21, 12, 0, 0, 0, 0, -1)))
    v = w.values
    assert v["weather_town"] == "Linn" and v["weather_temp"] is None                 # offline: waiting
    assert v["weather_sunrise"] and v["weather_sunset"] and v["weather_sunset"] > v["weather_sunrise"]
    assert all("api.weather.gov" in u for u in asked)                               # no other service asked

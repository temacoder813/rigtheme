"""Weather for the overlay: temperature now, a short condition, today's high and low, the wind, sunrise and sunset.

The source is the US National Weather Service (api.weather.gov): free for any use, no key, United States only.
It was chosen over Open-Meteo, whose free service does not allow commercial use, and these PCs are sold.

The place is a latitude and longitude kept in state.json:

    "weather": {"lat": 39.7456, "lon": -97.0892, "place": "Linn, KS", "unit": "F"}

No place set means no forecast. Until the owner has chosen (the app's weather card: Windows location, a typed town
or ZIP, or No weather) the panel says where to set it ("weather_hint"); after No weather ("weather": {"off": true})
it stays hidden and nothing is sent anywhere. Once a place is set its town is published at
once (from the saved name, or the service's own name for the spot), before any forecast, so the screen can show
that it is waiting for that town rather than nothing (JUDGE-WX M4). Nothing about the PC or its owner is sent,
only the coordinates.

Sunrise and sunset are worked out on the PC from the place's latitude and longitude (sun_times, NOAA's solar
equations): no other service is asked (the owner's strip, 2026-12-21).
"""
from __future__ import annotations

import datetime
import json
import math
import re
import threading
import time
import urllib.request

from . import net, paths

USER_AGENT = "RigTheme/1.0 (desktop weather readout)"
REFRESH = 20 * 60           # seconds between forecasts
STALE = 3 * 3600            # after this long without a good answer the readout is hidden
KEYS = ["weather_temp", "weather_text", "weather_icon", "weather_hi", "weather_lo", "weather_place", "weather_town",
        "weather_unit", "weather_hint", "weather_wind", "weather_wind_unit", "weather_sunrise", "weather_sunset"]
FOLLOW = 24 * 3600          # a place found by Windows location is looked at again this often (a PC that moves house)
MOVED_KM = 3.0              # ...and moves when Windows puts the PC this far from it
ICONS = ("clear-day", "clear-night", "partly-day", "partly-night", "cloud", "fog", "rain", "snow", "storm")


def town(place) -> str:
    """The town alone, for the screen: "Springfield, IL" -> "Springfield". The owner, 2026-12-21: "no st, just town,
    like normal weather apps". The app shows the whole place, so a buyer can tell two towns of one name apart."""
    return str(place or "").split(",")[0].strip()


def _get(url: str, timeout: float = 10.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/geo+json"})
    with net.opener().open(req, timeout=timeout) as r:      # not urlopen: see net.py (new PCs, late root certificates)
        return json.load(r)


def icon_for(text: str, is_day: bool = True) -> str:
    """One of ICONS for a forecast phrase such as 'Chance Light Snow' or 'Mostly Clear'.

    It reads the phrase's first clause only, the part the screen shows (short_text): "Mostly Sunny then Chance
    Thunderstorms" is a sunny hour, not a storm (JUDGE-WX M1). Severe weather is a storm, whatever its name;
    what hides the sky (fog, smoke, dust) is fog; a phrase it does not know is a cloud, never a sun."""
    t = re.sub(r"\s+", " ", (text or "").lower().split(" then ")[0]).strip()
    sun = "day" if is_day else "night"
    has = lambda *words: any(k in t for k in words)
    if has("thunder", "tstm", "hurricane", "tropical storm", "tornado", "hail", "severe"):
        return "storm"
    if has("snow", "flurr", "sleet", "ice pellets", "wintry", "blizzard", "freezing rain", "freezing drizzle",
           "freezing spray"):
        return "snow"
    if has("rain", "shower", "drizzle"):
        return "rain"
    if has("fog", "haze", "mist", "smoke", "dust", "sand", "ash"):
        return "fog"
    if has("partly", "mostly sunny", "mostly clear"):
        return f"partly-{sun}"
    if has("cloud", "overcast"):
        return "cloud"
    if has("sunny", "clear", "fair", "hot", "frost"):
        return f"clear-{sun}"
    return "cloud"


# Words that say how likely or how widespread, not what: the screen shows what (the owner reads the sky in the icon).
_QUALIFIERS = re.compile(r"^(?:slight chance(?: of)?|chance(?: of)?|isolated|scattered|widely scattered|numerous|occasional|"
                         r"periods of|patchy|areas of|widespread)\s+|\s+(?:likely|possible)$", re.I)
# What only dims the sky (fog, smoke, blowing snow): when it comes after "And", the first part is the weather.
_SECONDARY = re.compile(r"\b(?:fog|haze|mist|smoke|dust|sand|ash|blowing|frost)\b", re.I)
# A phrase never ends on these: they need the word after them ("Light Rain And" was round 1's).
_DANGLING = {"and", "or", "of", "then", "with", "in", "light", "heavy", "freezing", "blowing", "very", "slight",
             "chance", "areas", "patchy", "isolated", "scattered", "severe", "drifting", "mostly", "partly"}


def _plain(part: str) -> tuple[str, bool]:
    """A part of a phrase without its qualifiers, and whether it had one ("Patchy Fog" -> "Fog", True)."""
    t, had = part.strip(), False
    while True:
        u = _QUALIFIERS.sub("", t, count=1).strip()
        if u == t or not u:
            return t, had
        t, had = u, True


def short_text(text: str, limit: int = 26) -> str:
    """A forecast phrase as the screen shows it: what the weather is, in whole words (JUDGE-WX B1).

    The first clause only (up to " then "), without its qualifiers ("Slight Chance", "Areas Of", "Likely"); of
    "A And B" the B goes when it only dims the sky or was itself qualified ("Light Rain And Patchy Fog" ->
    "Light Rain", "Heavy Snow And Areas Of Blowing Snow" -> "Heavy Snow"), and stays when it is weather of its own
    ("Freezing Rain And Sleet", "Showers And Thunderstorms"). Past `limit` (the panel's two lines) whole words go
    from the end, and it never ends on a word that needs the next one ("And", "Light", "Freezing")."""
    first, _ = _plain(re.sub(r"\s+", " ", (text or "").split(" then ")[0]))       # "... Likely" is the whole's
    if not first:
        return ""
    parts = [_plain(p) for p in re.split(r"\s+and\s+", first, flags=re.I)]
    keep = [parts[0][0]] + [p for p, had in parts[1:] if not had and not _SECONDARY.search(p)]
    t = " And ".join(keep)
    if len(t) > limit:
        t = keep[0]
    words = t.split()
    while len(" ".join(words)) > limit and len(words) > 1:
        words.pop()
    while len(words) > 1 and words[-1].lower() in _DANGLING:
        words.pop()
    return " ".join(words)


def _convert(f: float | None, unit: str) -> float | None:
    if f is None:
        return None
    return round((f - 32) * 5 / 9) if unit.upper() == "C" else round(f)


def sun_times(lat: float, lon: float, day: datetime.date) -> tuple[float | None, float | None]:
    """Sunrise and sunset on `day` at this place, as times since the epoch (None where the sun does not rise or set
    that day: a polar winter or summer). NOAA's general solar position equations, worked at noon: good to a minute
    or two, enough for a readout that shows minutes."""
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g)
                       - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    phi = math.radians(lat)
    arg = math.cos(math.radians(90.833)) / (math.cos(phi) * math.cos(decl)) - math.tan(phi) * math.tan(decl)
    if not -1.0 <= arg <= 1.0:
        return None, None
    ha = math.degrees(math.acos(arg))
    midnight = datetime.datetime(day.year, day.month, day.day, tzinfo=datetime.timezone.utc).timestamp()
    return (midnight + 60 * (720 - 4 * (lon + ha) - eqtime), midnight + 60 * (720 - 4 * (lon - ha) - eqtime))


def wind(speed, unit: str = "F") -> tuple[str | None, str | None]:
    """The forecast's wind ("5 mph", "5 to 10 mph", or {"value": 8, "unitCode": "wmoUnit:km_h-1"}) as the screen
    shows it: ("5", "mph") or ("5–10", "mph"), in km/h for a place set to Celsius."""
    if isinstance(speed, dict):
        v = speed.get("value")
        if v is None:
            return None, None
        nums, kmh = [float(v)], "km" in str(speed.get("unitCode", ""))
    else:
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(speed or ""))][:2]
        kmh = "km" in str(speed or "")
        if not nums:
            return None, None
    metric = str(unit).upper() == "C"
    if metric and not kmh:
        nums = [x * 1.609344 for x in nums]
    elif kmh and not metric:
        nums = [x / 1.609344 for x in nums]
    shown = [str(round(x)) for x in nums]
    if len(shown) == 2 and shown[0] == shown[1]:
        shown = shown[:1]
    return "–".join(shown), "km/h" if metric else "mph"


def point(lat: float, lon: float, get=_get) -> dict:
    """The two forecast addresses for a place, and the service's own name for it ("Linn, KS")."""
    p = get(f"https://api.weather.gov/points/{lat:.4f},{lon:.4f}")["properties"]
    near = (p.get("relativeLocation") or {}).get("properties") or {}
    return {"hourly": p["forecastHourly"], "daily": p["forecast"],
            "near": ", ".join(x for x in (near.get("city"), near.get("state")) if x)}


def read_nws(lat: float, lon: float, unit: str = "F", get=_get, grid: dict | None = None) -> tuple[dict, dict]:
    """(values, grid). `grid` holds the two forecast addresses for this place; pass it back in to skip one request."""
    grid = grid or point(lat, lon, get)
    now = get(grid["hourly"])["properties"]["periods"][0]
    days = get(grid["daily"])["properties"]["periods"]

    def temp_f(p: dict) -> float | None:
        v = p.get("temperature")
        if isinstance(v, dict):                     # newer responses wrap the number
            v = v.get("value")
        if v is None:
            return None
        return float(v) * 9 / 5 + 32 if str(p.get("temperatureUnit", "F")).upper() == "C" else float(v)

    hi = next((temp_f(p) for p in days if p.get("isDaytime")), None)
    lo = next((temp_f(p) for p in days if not p.get("isDaytime")), None)
    text = now.get("shortForecast") or ""
    shown = short_text(text)
    gust, gust_unit = wind(now.get("windSpeed"), unit)
    return ({"weather_temp": _convert(temp_f(now), unit), "weather_text": shown,
             "weather_wind": gust, "weather_wind_unit": gust_unit,
             "weather_icon": icon_for(shown or text, bool(now.get("isDaytime", True))),   # the words it shows
             "weather_hi": _convert(hi, unit), "weather_lo": _convert(lo, unit),
             "weather_place": grid.get("near") or ""}, grid)


class Weather:
    """Keeps `values` current in the background. Everything is None until a place is set; then the town (and the
    unit) at once, and the rest when a forecast arrives."""

    def __init__(self, log=None, get=_get, locate=None):
        self.values: dict = {k: None for k in KEYS}
        self.log, self.get = log or (lambda m: None), get
        self.locate = locate                        # Windows location (location.here); only once start()ed
        self._look = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._place: tuple | None = None
        self._grid: dict | None = None
        self._good = 0.0
        self._next = 0.0

    def _waiting(self, saved, unit: str) -> dict:
        """The values of a place that has no forecast (yet, or for too long): its name and unit only."""
        name = str(saved or (self._grid or {}).get("near") or "") or None
        return {**{k: None for k in KEYS}, "weather_place": name, "weather_town": town(name) or None,
                "weather_unit": unit}

    def poll(self, now: float | None = None) -> None:
        """One pass: notice a changed place, fetch when due. Never raises."""
        now = time.time() if now is None else now
        w = paths.get_state().get("weather") or {}
        try:
            place = (round(float(w["lat"]), 4), round(float(w["lon"]), 4), str(w.get("unit", "F")).upper())
        except (KeyError, TypeError, ValueError):
            place = None
        if place != self._place:
            self._place, self._grid, self._next, self._good = place, None, 0.0, 0.0
            self.values = self._waiting(w.get("place"), place[2]) if place else self._unset(w)
        if place is None:
            self.values = self._unset(w)            # the owner may have chosen No weather since
            return
        if now < self._next:
            self._sun(place, now)
            self._follow(w, now)
            return
        try:
            if not self._grid:
                self._grid = point(place[0], place[1], self.get)
                if not self._good:                  # the service's name for it, while the forecast is on its way
                    self.values = self._waiting(w.get("place"), place[2])
            values, self._grid = read_nws(place[0], place[1], place[2], self.get, self._grid)
            if w.get("place"):
                values["weather_place"] = str(w["place"])
            values["weather_town"] = town(values.get("weather_place"))
            values["weather_unit"] = place[2]
            self.values, self._good, self._next = values, now, now + REFRESH
        except Exception as e:
            self._next = now + 120                  # try again in two minutes
            self._grid = None
            if self._good and now - self._good > STALE:      # the last forecast is too old: back to waiting
                self.values = self._waiting(w.get("place") or self.values.get("weather_place"), place[2])
            self.log(f"weather: no forecast ({type(e).__name__}: {e})"[:160])
        self._sun(place, now)
        self._follow(w, now)

    def _sun(self, place: tuple, now: float) -> None:
        """Sunrise and sunset for the place on the PC's own date: worked out here, nothing asked of the service."""
        rise, down = sun_times(place[0], place[1], datetime.date.fromtimestamp(now))
        self.values = {**self.values, "weather_sunrise": rise, "weather_sunset": down}

    @staticmethod
    def _unset(w: dict) -> dict:
        """No place: nothing, and until the owner has chosen, a word on the screen about where to choose."""
        return {**{k: None for k in KEYS}, "weather_hint": None if w.get("off") else "set"}

    def _follow(self, w: dict, now: float) -> None:
        """A place Windows found is looked at again once a day (and when the agent starts): a PC that has moved
        house gets its new town. A place the owner typed is theirs and never moves."""
        if self.locate is None or w.get("from") != "windows" or now < self._look:
            return
        self._look = now + FOLLOW
        try:
            fix = self.locate()
            if not fix.get("ok"):
                return
            from .places import km
            if km(float(w["lat"]), float(w["lon"]), fix["lat"], fix["lon"]) < MOVED_KM:
                return
            with paths.changing_state() as st:
                cur = st.get("weather") or {}
                if cur.get("from") == "windows":    # still Windows' (the owner may have typed one meanwhile)
                    st["weather"] = {**cur, "lat": fix["lat"], "lon": fix["lon"], "place": fix.get("place") or ""}
            self.log(f"weather: this PC is now near {fix.get('place') or 'a new place'}")
        except Exception as e:                      # never the weather's undoing
            self.log(f"weather: Windows location not read ({type(e).__name__}: {e})"[:160])

    def start(self) -> "Weather":
        if self.locate is None:
            from .location import here
            self.locate = here
        def loop():
            while not self._stop.is_set():
                self.poll()
                self._stop.wait(15)
        self._thread = threading.Thread(target=loop, name="weather", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

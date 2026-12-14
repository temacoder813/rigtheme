"""Weather for the overlay: temperature now, a short condition, today's high and low.

The source is the US National Weather Service (api.weather.gov): free for any use, no key, United States only.
It was chosen over Open-Meteo, whose free service does not allow commercial use, and these PCs are sold.

The place is a latitude and longitude kept in state.json:

    "weather": {"lat": 39.7456, "lon": -97.0892, "place": "Linn, KS", "unit": "F"}

No place set means no weather: the widgets that need it stay hidden. Nothing about the PC or its owner is sent,
only the coordinates.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request

from . import paths

USER_AGENT = "RigTheme/1.0 (desktop weather readout)"
REFRESH = 20 * 60           # seconds between forecasts
STALE = 3 * 3600            # after this long without a good answer the readout is hidden
KEYS = ["weather_temp", "weather_text", "weather_icon", "weather_hi", "weather_lo", "weather_place"]
ICONS = ("clear-day", "clear-night", "partly-day", "partly-night", "cloud", "fog", "rain", "snow", "storm")


def _get(url: str, timeout: float = 10.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def icon_for(text: str, is_day: bool = True) -> str:
    """One of ICONS for a forecast phrase such as 'Chance Light Snow' or 'Mostly Clear'."""
    t = (text or "").lower()
    sun = "day" if is_day else "night"
    if "thunder" in t or "tstm" in t:
        return "storm"
    if any(k in t for k in ("snow", "flurr", "sleet", "ice", "wintry", "blizzard", "freezing")):
        return "snow"
    if any(k in t for k in ("rain", "shower", "drizzle")):
        return "rain"
    if any(k in t for k in ("fog", "haze", "mist", "smoke")):
        return "fog"
    if any(k in t for k in ("partly", "mostly sunny", "mostly clear")):
        return f"partly-{sun}"
    if "cloud" in t or "overcast" in t:
        return "cloud"
    return f"clear-{sun}"


def short_text(text: str, limit: int = 20) -> str:
    """A forecast phrase that fits one line: 'Slight Chance Rain Showers then Mostly Cloudy' -> 'Rain Showers'."""
    t = (text or "").split(" then ")[0].strip()
    for lead in ("Slight Chance ", "Chance ", "Areas Of ", "Patchy ", "Isolated ", "Scattered "):
        if t.startswith(lead) and len(t) > limit:
            t = t[len(lead):]
    while len(t) > limit and " " in t:
        t = t.rsplit(" ", 1)[0]
    return t


def _convert(f: float | None, unit: str) -> float | None:
    if f is None:
        return None
    return round((f - 32) * 5 / 9) if unit.upper() == "C" else round(f)


def read_nws(lat: float, lon: float, unit: str = "F", get=_get, grid: dict | None = None) -> tuple[dict, dict]:
    """(values, grid). `grid` holds the two forecast addresses for this place; pass it back in to skip one request."""
    if not grid:
        point = get(f"https://api.weather.gov/points/{lat:.4f},{lon:.4f}")["properties"]
        near = (point.get("relativeLocation") or {}).get("properties") or {}
        grid = {"hourly": point["forecastHourly"], "daily": point["forecast"],
                "near": ", ".join(x for x in (near.get("city"), near.get("state")) if x)}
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
    return ({"weather_temp": _convert(temp_f(now), unit), "weather_text": short_text(text),
             "weather_icon": icon_for(text, bool(now.get("isDaytime", True))),
             "weather_hi": _convert(hi, unit), "weather_lo": _convert(lo, unit),
             "weather_place": grid.get("near") or ""}, grid)


class Weather:
    """Keeps `values` current in the background. Everything is None until a place is set and a forecast arrives."""

    def __init__(self, log=None, get=_get):
        self.values: dict = {k: None for k in KEYS}
        self.log, self.get = log or (lambda m: None), get
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._place: tuple | None = None
        self._grid: dict | None = None
        self._good = 0.0
        self._next = 0.0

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
            self.values = {k: None for k in KEYS}
        if place is None or now < self._next:
            return
        try:
            values, self._grid = read_nws(place[0], place[1], place[2], self.get, self._grid)
            if w.get("place"):
                values["weather_place"] = str(w["place"])
            self.values, self._good, self._next = values, now, now + REFRESH
        except Exception as e:
            self._next = now + 120                  # try again in two minutes
            self._grid = None
            if self._good and now - self._good > STALE:
                self.values = {k: None for k in KEYS}
            self.log(f"weather: no forecast ({type(e).__name__}: {e})"[:160])

    def start(self) -> "Weather":
        def loop():
            while not self._stop.is_set():
                self.poll()
                self._stop.wait(15)
        self._thread = threading.Thread(target=loop, name="weather", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

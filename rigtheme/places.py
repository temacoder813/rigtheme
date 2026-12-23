"""Towns and ZIP codes of the United States, on the PC itself: a typed town or ZIP becomes a place for the weather
without asking anyone on the internet (api.weather.gov stays RigTheme's only outside connection).

The list is built from the US Census Bureau's Gazetteer files (public domain) by tools/build_places.py into
rigtheme/data/us_places.tsv.gz, two kinds of line:

    P <name> <state> <lat> <lon> <km2> <kind>     a town: "Springfield", "IL", ...; kind c = a city, town or village,
                                                   p = a named community without a town government (a Census CDP)
    Z <zip> <lat> <lon>                            a ZIP code's middle

No list (a build without it) means no typed places: Windows location still works.
"""
from __future__ import annotations

import gzip
import math
import re
import threading
from pathlib import Path

DATA = Path(__file__).with_name("data") / "us_places.tsv.gz"

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "PR": "Puerto Rico",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin",
    "WY": "Wyoming"}
_BY_NAME = {v.lower(): k for k, v in STATES.items()}

_lock = threading.Lock()
_cache: dict = {}


def _key(name: str) -> str:
    """A town's name as it is compared: no case, dots or doubled spaces; "Saint" and "St" alike, "Fort" and "Ft"."""
    t = re.sub(r"[.'’]", "", str(name).lower())
    t = re.sub(r"[^a-z0-9ñ]+", " ", t).strip()
    t = re.sub(r"^saint\b", "st", t)
    t = re.sub(r"^fort\b", "ft", t)
    return re.sub(r"\bsaint\b", "st", t)


def load(path: Path | None = None) -> dict:
    """{"towns": [...], "zips": {...}} from the list, read once. An empty one when the list is missing."""
    path = Path(path or DATA)
    with _lock:
        if str(path) in _cache:
            return _cache[str(path)]
        towns, zips = [], {}
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    if p[0] == "P" and len(p) >= 7:
                        towns.append({"name": p[1], "state": p[2], "lat": float(p[3]), "lon": float(p[4]),
                                      "km2": float(p[5]), "kind": p[6], "key": _key(p[1])})
                    elif p[0] == "Z" and len(p) >= 4:
                        zips[p[1]] = (float(p[2]), float(p[3]))
        except OSError:
            pass
        out = {"towns": towns, "zips": zips}
        _cache[str(path)] = out
        return out


def ready(path: Path | None = None) -> bool:
    """Whether town search can work: the list is there (or was read and held towns). Cheap: the app asks on every
    state, and reading the whole list costs about 0.1 s and 23 MB (performance review, 2026-12-21), so the list
    is only read when a town is looked up."""
    path = Path(path or DATA)
    got = _cache.get(str(path))
    if got is not None:
        return bool(got["towns"])
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """The distance between two places, in kilometers."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, a)))


def _label(t: dict) -> str:
    return f"{t['name']}, {t['state']}"


def near(lat: float, lon: float, path: Path | None = None) -> str:
    """The name a weather app would give a spot: the town it is in or beside ("Springfield, IL"), "" when none is close.

    The nearest town's middle is not always it: a ZIP's middle can sit nearer a small community than the city it
    belongs to. So a town counts as nearer by the width of its own land (a city 60 km² wide reaches about 4 km)."""
    best, score = None, 30.0                      # nothing more than about 30 km away names a spot
    for t in load(path)["towns"]:
        if abs(t["lat"] - lat) > 0.5 or abs(t["lon"] - lon) > 0.7:
            continue
        d = km(lat, lon, t["lat"], t["lon"]) - math.sqrt(t["km2"]) / 2
        if d < score:
            best, score = t, d
    return _label(best) if best else ""


def _readings(text: str) -> list[tuple[str, str | None]]:
    """The ways typed words can name a town: (town, state) with a state at the end ("GA", "Georgia", after a comma
    or not), then the words whole as a town anywhere. Empty town words are no reading."""
    out = []
    parts = [s.strip() for s in text.split(",") if s.strip()]
    if len(parts) > 1:
        tail = parts[-1]
        s = tail.upper() if tail.upper() in STATES else _BY_NAME.get(_key(tail))
        if s:
            out.append((_key(",".join(parts[:-1])), s))
    words = _key(text)
    for name, code in sorted(list(_BY_NAME.items()) + [(c.lower(), c) for c in STATES], key=lambda kv: -len(kv[0])):
        if words.endswith(" " + name):
            out.append((words[: -len(name) - 1].strip(), code))
            break
    out.append((words, None))
    return [(w, s) for w, s in out if w]


def find(text: str, limit: int = 6, path: Path | None = None) -> list[dict]:
    """The places a typed ZIP or town could mean, best first: [{"place": "Springfield, IL", "lat": .., "lon": ..}].

    A ZIP: "62701" (or "62701-1234"). A town: "Springfield", "Springfield, IL", "springfield illinois". Several towns of one
    name come in order: cities before communities, larger before smaller. A name started but not finished
    ("Springf") finds the towns it begins when no town has it whole."""
    text = str(text or "").strip()
    data = load(path)
    z = re.fullmatch(r"(\d{5})(?:-\d{4})?", text)
    if z:
        spot = data["zips"].get(z.group(1))
        if not spot:
            return []
        return [{"place": near(*spot, path=path) or f"ZIP {z.group(1)}", "lat": spot[0], "lon": spot[1],
                 "zip": z.group(1)}]
    hits: list = []
    for words, state in _readings(text):          # "Springfield IL": the town Springfield in Illinois, else a town of that name
        pool = [t for t in data["towns"] if state is None or t["state"] == state]
        hits = [t for t in pool if t["key"] == words] or [t for t in pool if t["key"].startswith(words)]
        if hits:
            break
    hits.sort(key=lambda t: (t["kind"] != "c", -t["km2"]))
    seen, out = set(), []
    for t in hits:
        if _label(t) in seen:
            continue
        seen.add(_label(t))
        out.append({"place": _label(t), "lat": t["lat"], "lon": t["lon"]})
        if len(out) >= limit:
            break
    return out

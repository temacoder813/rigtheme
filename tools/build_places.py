"""Build rigtheme/data/us_places.tsv.gz, the PC's own list of US towns and ZIP codes (see rigtheme/places.py).

From the US Census Bureau's Gazetteer files, which are public domain:
    https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_place_national.zip
    https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_zcta_national.zip

    python tools/build_places.py <place zip> <zcta zip> [out]
"""
from __future__ import annotations

import csv
import gzip
import io
import re
import sys
import zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "rigtheme" / "data" / "us_places.tsv.gz"
SQMI_KM2 = 2.589988
# What the Census adds after a name ("Richland city", "San Juan zona urbana", "Nashville-Davidson metropolitan
# government (balance)"): lowercase words, "(balance)" and "CDP". Names themselves start their words with capitals.
TAIL = re.compile(r"(?:\s+(?:[a-z]+|\(balance\)|CDP))+$")


def rows(path: str):
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.endswith(".txt"))
        raw = z.read(name)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    r = csv.reader(io.StringIO(text), delimiter="\t")
    head = [h.strip() for h in next(r)]
    for line in r:
        yield dict(zip(head, (c.strip() for c in line)))


def main(place_zip: str, zcta_zip: str, out: str | None = None) -> int:
    out_path = Path(out or OUT)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    towns = zips = 0
    with gzip.open(out_path, "wt", encoding="utf-8", compresslevel=9, newline="\n") as f:
        for p in rows(place_zip):
            if p.get("FUNCSTAT") == "F":              # a place on paper only
                continue
            name = TAIL.sub("", p["NAME"]).strip()
            if not name:
                continue
            km2 = float(p.get("ALAND_SQMI") or 0) * SQMI_KM2
            kind = "p" if p.get("LSAD") == "57" else "c"
            f.write(f"P\t{name}\t{p['USPS']}\t{float(p['INTPTLAT']):.4f}\t{float(p['INTPTLONG']):.4f}\t{km2:.1f}\t{kind}\n")
            towns += 1
        for z in rows(zcta_zip):
            f.write(f"Z\t{z['GEOID']}\t{float(z['INTPTLAT']):.4f}\t{float(z['INTPTLONG']):.4f}\n")
            zips += 1
    print(f"{out_path}: {towns} towns, {zips} ZIP codes, {out_path.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))

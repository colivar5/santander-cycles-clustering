"""Download the basemap tiles for the maps (notes/maps.md D29).

OpenStreetMap standard raster tiles (tile.openstreetmap.org) at zoom 13,
covering the BikePoint coordinates of the trip stations plus a margin. Each
tile is kept exactly as downloaded.

    python src/basemap.py

Reads ``data/interim/bikepoint_stations.csv``. Writes a new folder
``data/external/basemap/osm_standard_z13_<UTC>/`` with one PNG per tile
(``<x>_<y>.png``) and ``manifest.csv`` (file, URL, size, SHA-256, download
time), a row in ``data/external/SOURCES.csv`` for the manifest, and
``output/runs/basemap/<UTC>/run.json``. Nothing is replaced: a second run
writes a second folder.
"""
from __future__ import annotations

import argparse
import csv
import io
import math
import sys
import time
import urllib.request
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import EXTERNAL, INTERIM, Run, rel, sha256_file, utc_iso, utc_stamp, write_bytes, write_text  # noqa: E402

URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
STYLE = "osm_standard"
ZOOM = 13
MARGIN_DEG = 0.01
USER_AGENT = "santander-cycles-clustering/0.1 (course project)"
BASEMAPS = EXTERNAL / "basemap"
SOURCES = EXTERNAL / "SOURCES.csv"
SOURCES_FIELDS = ["file", "url", "retrieved_at_utc", "size_bytes", "sha256", "used_for"]
STATIONS = INTERIM / "bikepoint_stations.csv"
MANIFEST_FIELDS = ["file", "url", "size_bytes", "sha256", "retrieved_at_utc"]


def tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    """Web Mercator tile containing a point."""
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n)
    return x, y


def tile_range(lon_min: float, lat_min: float, lon_max: float, lat_max: float, z: int) -> list[tuple[int, int]]:
    """Every tile touching the box, row by row (y grows southwards)."""
    x0, y0 = tile_xy(lon_min, lat_max, z)
    x1, y1 = tile_xy(lon_max, lat_min, z)
    return [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]


def station_box(stations: pd.DataFrame, margin: float = MARGIN_DEG) -> tuple[float, float, float, float]:
    s = stations.dropna(subset=["lat", "lon"])
    return (float(s["lon"].min()) - margin, float(s["lat"].min()) - margin,
            float(s["lon"].max()) + margin, float(s["lat"].max()) + margin)


def fetch(url: str, attempts: int = 4) -> bytes:
    """One tile; one request at a time, as the OpenStreetMap tile usage policy asks."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for i in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except OSError as e:
            if i == attempts - 1:
                raise
            wait = 2 ** (i + 1)
            print(f"retry {i + 1} for {url} after error: {e}; waiting {wait}s")
            time.sleep(wait)
    raise AssertionError("unreachable")


def manifest_text(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=MANIFEST_FIELDS, lineterminator="\n")
    w.writeheader(); w.writerows(rows)
    return buf.getvalue()


def record_source(manifest: Path, retrieved: str) -> None:
    new = not SOURCES.exists()
    with open(SOURCES, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SOURCES_FIELDS, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow({"file": rel(manifest), "url": URL, "retrieved_at_utc": retrieved,
                    "size_bytes": manifest.stat().st_size, "sha256": sha256_file(manifest),
                    "used_for": "basemap tiles for the maps (brief §6, notes/maps.md); "
                                "© OpenStreetMap contributors (ODbL)"})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args(argv)
    box = station_box(pd.read_csv(STATIONS))
    tiles = tile_range(*box, ZOOM)
    out = BASEMAPS / f"{STYLE}_z{ZOOM}_{utc_stamp()}"
    if out.exists():
        raise SystemExit(f"{rel(out)} already exists")
    run = Run("basemap")
    rows = []
    for x, y in tiles:
        url = URL.format(z=ZOOM, x=x, y=y)
        data = fetch(url)
        path = write_bytes(out / f"{x}_{y}.png", data, quiet=True)
        rows.append({"file": path.name, "url": url, "size_bytes": len(data),
                     "sha256": sha256_file(path), "retrieved_at_utc": utc_iso()})
    manifest = write_text(out / "manifest.csv", manifest_text(rows))
    retrieved = rows[0]["retrieved_at_utc"]
    record_source(manifest, retrieved)
    print(f"{len(rows)} tiles at zoom {ZOOM} in {rel(out)}; box lon {box[0]:.3f} to {box[2]:.3f}, "
          f"lat {box[1]:.3f} to {box[3]:.3f}")
    run.finish({"folder": rel(out), "zoom": ZOOM, "style": STYLE, "box": box, "tiles": len(rows),
                "manifest_sha256": sha256_file(manifest)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

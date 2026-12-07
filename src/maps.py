"""Draw the report's maps on a real basemap (notes/maps.md D29; brief §6).

Five maps of the stations on OpenStreetMap tiles, drawn in faded grey so the
Okabe–Ito station colours stand out (notes/maps.md, amendment of 2026-12-07):
1. k-means clusters; 2. SBM blocks with K = 3; 3. sending vs receiving
(log departures/arrivals); 4. anomalies, part-year stations ringed;
5. SBM level 3, blocks under 10 stations as named black crosses.

    python src/maps.py                       # latest basemap folder and runs
    python src/maps.py --tiles DIR --main DIR --fixed DIR

Reads the tiles of the latest ``data/external/basemap/*/`` folder, checked
against its ``manifest.csv``, itself checked against
``data/external/SOURCES.csv``; ``data/interim/clusters.csv``; the latest
``profiles`` run (``station_facts.csv``, ``anomalies.csv``); the latest main
and fixed-K ``sbm`` runs (``blocks.csv``). Writes in
``output/runs/maps/<UTC>/``: ``map_kmeans``, ``map_sbm_k3``,
``map_send_receive``, ``map_anomalies``, ``map_sbm_level3`` (PNG and PDF),
``run.json``; a row in ``logs/runs.csv``.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import EXTERNAL, INTERIM, Run, latest_run, rel, save_figure, sha256_file  # noqa: E402
from plotting import OKABE_ITO, colours, setup  # noqa: E402

import matplotlib.image as mpimg  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

BASEMAPS = EXTERNAL / "basemap"
SOURCES = EXTERNAL / "SOURCES.csv"
CLUSTERS = INTERIM / "clusters.csv"
R = 6378137.0  # Web Mercator sphere radius, metres
TILE = 256
FIXED_K = 3
MAIN_LEVEL = 3
SMALL_BLOCK = 10
PART_YEAR_FIRST = "2025-02-01"  # first trip on or after this date
PART_YEAR_LAST = "2025-11-30"   # or last trip on or before this date
CLIP_PCT = 98
SCALE_KM = 2
ATTRIBUTION = "Basemap © OpenStreetMap contributors"
BASEMAP_ALPHA = 0.45  # the tiles are drawn in grey at this opacity over white; their files are not changed
DOT_SIZE = 18
INDICATORS = {  # anomalies.csv indicator: legend label
    "dep_arr_ratio_extreme": "extreme departures/arrivals",
    "activity_lowest": "lowest activity",
    "activity_highest": "highest activity",
    "hourly_profile_atypical": "atypical hourly profile",
    "unlike_neighbours_lof": "unlike neighbours (LOF)",
    "badly_represented_by_cluster": "badly represented by cluster",
    "daily_variability_unusual": "unusual daily variability",
}


# --- Web Mercator ---------------------------------------------------------------

def mercator(lon, lat):
    """Longitude/latitude in degrees to Web Mercator metres."""
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    return R * np.radians(lon), R * np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))


def tile_bounds(x: int, y: int, z: int) -> tuple[float, float, float, float]:
    """Web Mercator bounds (west, south, east, north) of tile x, y at zoom z."""
    size = 2 * math.pi * R / 2 ** z
    west = -math.pi * R + x * size
    north = math.pi * R - y * size
    return west, north - size, west + size, north


# --- Tiles ---------------------------------------------------------------------

def check_tiles(folder: Path, sources: Path = SOURCES) -> list[dict]:
    """Manifest rows of a basemap folder, after checking the manifest against SOURCES.csv and every tile against the manifest."""
    manifest = folder / "manifest.csv"
    with open(sources, newline="") as f:
        recorded = [r for r in csv.DictReader(f) if r["file"] == rel(manifest)]
    if not recorded or recorded[-1]["sha256"] != sha256_file(manifest):
        raise SystemExit(f"{rel(manifest)} is not recorded in {rel(sources)} with its current SHA-256")
    with open(manifest, newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        if sha256_file(folder / r["file"]) != r["sha256"]:
            raise SystemExit(f"tile {r['file']} in {rel(folder)} does not match its manifest")
    return rows


def stitch(folder: Path, rows: list[dict]) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    """One RGB(A) image of all tiles, and its Web Mercator extent (left, right, bottom, top)."""
    zxy = []
    for r in rows:
        z, x, y = (int(p) for p in r["url"].removesuffix(".png").split("/")[-3:])
        zxy.append((z, x, y, r["file"]))
    zs = {t[0] for t in zxy}
    if len(zs) != 1:
        raise SystemExit("tiles of more than one zoom level")
    z = zs.pop()
    xs = sorted({t[1] for t in zxy})
    ys = sorted({t[2] for t in zxy})
    if len(zxy) != len(xs) * len(ys):
        raise SystemExit("the tiles do not form a full rectangle")
    first = mpimg.imread(folder / zxy[0][3])
    img = np.zeros((len(ys) * TILE, len(xs) * TILE, first.shape[2]), dtype=first.dtype)
    for _, x, y, name in zxy:
        t = mpimg.imread(folder / name)
        i, j = ys.index(y), xs.index(x)
        img[i * TILE:(i + 1) * TILE, j * TILE:(j + 1) * TILE] = t
    west, _, _, north = tile_bounds(xs[0], ys[0], z)
    _, south, east, _ = tile_bounds(xs[-1], ys[-1], z)
    return img, (west, east, south, north)


def latest_basemap() -> Path:
    folders = sorted(p for p in BASEMAPS.glob("*") if (p / "manifest.csv").is_file())
    if not folders:
        raise SystemExit(f"no basemap folder in {rel(BASEMAPS)}; run src/basemap.py")
    return folders[-1]


# --- Drawing -------------------------------------------------------------------

def greyscale(img: np.ndarray) -> np.ndarray:
    """Luminance (ITU-R BT.601 weights) of an RGB or RGBA image with values in [0, 1]."""
    return img[..., :3] @ np.array([0.299, 0.587, 0.114])


def base_axes(img: np.ndarray, extent, xy: pd.DataFrame, note: str, figsize=(7.5, 5.2)):
    fig, ax = plt.subplots(figsize=figsize)
    ax.imshow(greyscale(img), extent=extent, cmap="gray", vmin=0, vmax=1, interpolation="lanczos",
              alpha=BASEMAP_ALPHA, zorder=0)
    pad = 600.0
    ax.set_xlim(xy["x"].min() - pad, xy["x"].max() + pad)
    ax.set_ylim(xy["y"].min() - pad, xy["y"].max() + pad)
    ax.set_aspect("equal")
    ax.set_xticks([]); ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    scale_bar(ax)
    ax.text(0.995, 0.005, ATTRIBUTION, transform=ax.transAxes, ha="right", va="bottom", fontsize=5.5,
            color="0.25", bbox=dict(facecolor="white", alpha=0.7, lw=0, pad=1.5))
    ax.text(0.005, 0.005, note, transform=ax.transAxes, ha="left", va="bottom", fontsize=5.5, color="0.25",
            bbox=dict(facecolor="white", alpha=0.7, lw=0, pad=1.5))
    return fig, ax


def scale_bar(ax, km: float = SCALE_KM, lat: float = 51.5) -> None:
    """A bar of ``km`` on the ground (Web Mercator stretches distances by 1 / cos(latitude))."""
    length = km * 1000 / math.cos(math.radians(lat))
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    left, base = x0 + 0.03 * (x1 - x0), y0 + 0.06 * (y1 - y0)
    ax.plot([left, left + length], [base, base], color="black", lw=2, solid_capstyle="butt", zorder=5)
    ax.text(left + length / 2, base + 0.012 * (y1 - y0), f"{km:g} km", ha="center", va="bottom", fontsize=7, zorder=5)


def dots(ax, xy: pd.DataFrame, color, s=DOT_SIZE, zorder=2, **kw):
    return ax.scatter(xy["x"], xy["y"], c=color, s=s, linewidths=0.35, edgecolors="0.15", zorder=zorder, **kw)


def categorical(ax, xy: pd.DataFrame, labels: pd.Series, prefix: str) -> None:
    lab = labels.reindex(xy.index)
    col = colours(int(lab.max()) + 1)
    for k in sorted(lab.unique()):
        part = xy[lab == k]
        dots(ax, part, col[int(k)], label=f"{prefix} {int(k)} (n={len(part)})")
    ax.legend(loc="lower right", bbox_to_anchor=(1, 0.04), frameon=True, framealpha=0.9, fontsize=7, markerscale=1.6)


LABEL_OFFSETS = [(6, 4), (6, -11), (-6, 4), (-6, -11), (6, 16), (6, -23), (-6, 16), (-6, -23), (10, 28), (10, -35)]


def place_labels(ax, pts: pd.DataFrame, texts: list[str], fontsize: float = 5.5) -> None:
    """Name labels beside points, each at the first offset whose box clears the labels already placed.

    Boxes are estimated in points (character width about 0.55 of the font size), which is enough to
    keep a dozen labels apart."""
    placed: list[tuple[float, float, float, float]] = []
    to_pt = 72.0 / ax.figure.dpi
    for (_, r), text in sorted(zip(pts.iterrows(), texts), key=lambda t: -t[0][1]["y"]):
        px, py = ax.transData.transform((r["x"], r["y"])) * to_pt
        w, h = 0.55 * fontsize * len(text), 1.3 * fontsize
        for dx, dy in LABEL_OFFSETS:
            x0 = px + dx if dx > 0 else px + dx - w
            box = (x0, py + dy, x0 + w, py + dy + h)
            if all(box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3] for b in placed):
                break
        placed.append(box)
        ax.annotate(text, (r["x"], r["y"]), xytext=(dx, dy), textcoords="offset points", fontsize=fontsize,
                    ha="left" if dx > 0 else "right", va="bottom", zorder=5,
                    arrowprops=dict(arrowstyle="-", lw=0.4, color="0.3", shrinkA=0, shrinkB=2)
                    if abs(dy) > 12 else None,
                    bbox=dict(facecolor="white", alpha=0.8, lw=0, pad=0.5))


def map_send_receive(img, extent, xy, facts, note):
    f = facts.reindex(xy.index)
    ratio = np.log(f["departures"] / f["arrivals"])
    c = float(np.percentile(np.abs(ratio), CLIP_PCT))
    size = 2 + 28 * np.sqrt(f["departures"] / f["departures"].max())
    fig, ax = base_axes(img, extent, xy, note)
    order = np.argsort(np.abs(ratio.to_numpy()))
    sc = ax.scatter(xy["x"].to_numpy()[order], xy["y"].to_numpy()[order], c=ratio.to_numpy()[order],
                    s=size.to_numpy()[order], cmap="PuOr", vmin=-c, vmax=c, linewidths=0.3,
                    edgecolors="0.3", zorder=2)
    cb = fig.colorbar(sc, ax=ax, fraction=0.035, pad=0.01)
    cb.set_label("log(departures / arrivals)\nreceives more  ←  →  sends more", fontsize=7)
    cb.ax.tick_params(labelsize=6)
    return fig


def map_anomalies(img, extent, xy, facts, anomalies, note):
    fig, ax = base_axes(img, extent, xy, note)
    dots(ax, xy, "0.8", s=7, zorder=1)
    col = [c for c in OKABE_ITO if c != "#000000"]
    for (ind, label), c in zip(INDICATORS.items(), col):
        ids = anomalies.loc[anomalies["indicator"] == ind, "station_id"]
        part = xy[xy.index.isin(ids)]
        dots(ax, part, c, s=30, zorder=3, label=f"{label} ({len(part)})")
    f = facts.reindex(xy.index)
    part_year = (f["first_trip"] >= PART_YEAR_FIRST) | (f["last_trip"] <= PART_YEAR_LAST)
    py = xy[part_year.to_numpy()]
    ax.scatter(py["x"], py["y"], s=110, facecolors="none", edgecolors="black", linewidths=1.0, zorder=4,
               label=f"open only part of 2025 ({len(py)})")
    place_labels(ax, py, [f["name"].get(sid, sid).split(",")[0] for sid in py.index])
    ax.legend(loc="lower right", bbox_to_anchor=(1, 0.04), frameon=True, framealpha=0.9, fontsize=6, markerscale=1.0)
    return fig, int(part_year.sum())


def map_level3(img, extent, xy, level3, facts, note):
    lab = level3.reindex(xy.index)
    sizes = level3.value_counts()
    big = sorted(sizes[sizes >= SMALL_BLOCK].index)
    fig, ax = base_axes(img, extent, xy, note)
    col = colours(len(big))
    for c, k in zip(col, big):
        part = xy[lab == k]
        dots(ax, part, c, label=f"block {int(k)} (n={int(sizes[k])})")
    small = xy[~lab.isin(big)]
    ax.scatter(small["x"], small["y"], marker="x", s=40, c="black", linewidths=1.3, zorder=4,
               label=f"blocks of fewer than {SMALL_BLOCK} stations ({len(small)} stations)")
    names = facts["name"]
    place_labels(ax, small, [f"{names.get(sid, sid).split(',')[0]} [{int(lab[sid])}]" for sid in small.index])
    ax.legend(loc="lower right", bbox_to_anchor=(1, 0.04), frameon=True, framealpha=0.9, fontsize=6.5, markerscale=1.4)
    return fig, len(small)


def read_level(run_dir: Path, fit: str, level: int) -> pd.Series:
    b = pd.read_csv(run_dir / "blocks.csv", dtype={"station_id": str})
    b = b[(b["fit"] == fit) & (b["level"] == level)]
    if b.empty:
        raise SystemExit(f"no fit {fit} level {level} in {rel(run_dir / 'blocks.csv')}")
    return b.set_index("station_id")["block"].astype(int)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tiles", type=Path, help="basemap folder (default: the latest)")
    ap.add_argument("--main", type=Path, help="main SBM run (default: the latest)")
    ap.add_argument("--fixed", type=Path, help=f"fixed-K SBM run (default: the latest with K = {FIXED_K})")
    args = ap.parse_args(argv)
    tiles = (args.tiles or latest_basemap()).resolve()
    rows = check_tiles(tiles)
    img, extent = stitch(tiles, rows)
    main_dir = (args.main or latest_run("sbm", mode="main")).resolve()
    fixed_dir = (args.fixed or latest_run("sbm", mode="fixed_k", k=FIXED_K)).resolve()
    msum = json.loads((main_dir / "run.json").read_text())["summary"]
    fsum = json.loads((fixed_dir / "run.json").read_text())["summary"]
    profiles_dir = latest_run("profiles")
    facts = pd.read_csv(profiles_dir / "station_facts.csv", dtype={"station_id": str}).set_index("station_id")
    anomalies = pd.read_csv(profiles_dir / "anomalies.csv", dtype={"station_id": str})
    km = pd.read_csv(CLUSTERS, dtype={"station_id": str}).set_index("station_id")["cluster"]
    fixed = read_level(fixed_dir, f"fixed_k_{FIXED_K}_{fsum['model']}", 0)
    level3 = read_level(main_dir, msum["main_model"], MAIN_LEVEL)

    located = facts.dropna(subset=["lat", "lon"])
    x, y = mercator(located["lon"], located["lat"])
    xy = pd.DataFrame({"x": x, "y": y}, index=located.index)
    missing = len(facts) - len(located)
    note = f"{len(xy)} stations; {missing} without BikePoint coordinates not shown"

    setup()
    run = Run("maps")
    fig, ax = base_axes(img, extent, xy, note)
    categorical(ax, xy, km, "k-means cluster")
    save_figure(fig, run.dir / "map_kmeans"); plt.close(fig)
    fig, ax = base_axes(img, extent, xy, note)
    categorical(ax, xy, fixed, "SBM block")
    save_figure(fig, run.dir / "map_sbm_k3"); plt.close(fig)
    fig = map_send_receive(img, extent, xy, facts, note)
    save_figure(fig, run.dir / "map_send_receive"); plt.close(fig)
    fig, n_part_year = map_anomalies(img, extent, xy, facts, anomalies, note)
    save_figure(fig, run.dir / "map_anomalies"); plt.close(fig)
    fig, n_small = map_level3(img, extent, xy, level3, facts, note)
    save_figure(fig, run.dir / "map_sbm_level3"); plt.close(fig)
    print(f"5 maps of {len(xy)} stations ({missing} without coordinates) on {len(rows)} tiles from {rel(tiles)}; "
          f"{n_part_year} part-year stations ringed; {n_small} stations in blocks under {SMALL_BLOCK} at level {MAIN_LEVEL}")
    run.finish({"tiles": rel(tiles), "manifest_sha256": sha256_file(tiles / "manifest.csv"),
                "profiles_run": rel(profiles_dir), "main_run": rel(main_dir), "fixed_run": rel(fixed_dir),
                "clusters_sha256": sha256_file(CLUSTERS), "stations_shown": len(xy), "stations_missing": missing,
                "part_year_stations": n_part_year, "level3_small_block_stations": n_small})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

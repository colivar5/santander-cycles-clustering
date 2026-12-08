"""Compare the station-profile clustering with the SBM (brief §4.3).

The k-means clusters of ``src/profiles.py`` (K by silhouette, notes/station-profiles.md S6)
are compared with:
- the fixed-K SBM fit (same K, notes/graph-and-sbm.md G7): the like-for-like comparison;
- every level of the kept main SBM fit (level 2 is the SBM partition, D25).
Scores are NMI and ARI (``partitions.py``), with contingency tables.

    python src/compare.py                       # latest main and fixed-K SBM runs
    python src/compare.py --main DIR --fixed DIR

Reads ``data/interim/clusters.csv``, ``data/interim/profiles.csv``,
``data/interim/bikepoint_stations.csv`` and the two SBM runs' ``blocks.csv``
and ``run.json``. Writes in ``output/runs/compare/<UTC>/``: ``scores.csv``,
``contingency_fixed_k.csv``, ``contingency_level2.csv``,
``sbm_fixed_k_means.csv`` (mean profile of each fixed-K block), figures as
PNG and PDF (``fig_maps``, ``fig_contingency``, ``fig_sbm_hourly``),
``run.json``; a row in ``logs/runs.csv``.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import INTERIM, Run, latest_run, rel, save_figure, sha256_file, write_csv  # noqa: E402
from partitions import ari, nmi  # noqa: E402
from plotting import colours, setup  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402

CLUSTERS = INTERIM / "clusters.csv"
PROFILES = INTERIM / "profiles.csv"
BIKEPOINT = INTERIM / "bikepoint_stations.csv"
HOURS = range(24)


def read_blocks(run_dir: Path, fit: str) -> pd.DataFrame:
    """Wide table: station_id, then one column per level of ``fit`` in ``blocks.csv``."""
    b = pd.read_csv(run_dir / "blocks.csv", dtype={"station_id": str})
    b = b[b["fit"] == fit]
    if b.empty:
        raise SystemExit(f"no fit {fit} in {rel(run_dir / 'blocks.csv')}")
    return b.pivot(index="station_id", columns="level", values="block").sort_index()


def scores(km: pd.Series, main_levels: pd.DataFrame, fixed: pd.Series, k: int) -> pd.DataFrame:
    rows = [{"compared_with": f"sbm_fixed_k_{k}", "level": 0, "sbm_blocks": int(fixed.nunique()),
             "kmeans_clusters": int(km.nunique()), "nmi": nmi(km, fixed), "ari": ari(km, fixed)}]
    for lvl in main_levels.columns:
        b = main_levels[lvl]
        rows.append({"compared_with": "sbm_main", "level": int(lvl), "sbm_blocks": int(b.nunique()),
                     "kmeans_clusters": int(km.nunique()), "nmi": nmi(km, b), "ari": ari(km, b)})
    return pd.DataFrame(rows)


def long_table(a: pd.Series, b: pd.Series, a_name: str, b_name: str) -> pd.DataFrame:
    t = pd.crosstab(a, b)
    out = t.stack().rename("stations").reset_index()
    out.columns = [a_name, b_name, "stations"]
    return out[out["stations"] > 0].reset_index(drop=True)


def labelled_table(a: pd.Series, b: pd.Series) -> pd.DataFrame:
    """Stations by label of ``a`` (rows) and of ``b`` (columns), keeping the labels themselves.

    Unlike ``partitions.contingency``, which renumbers labels by first appearance (enough for
    NMI and ARI), the rows and columns here are the cluster and block numbers used everywhere else.
    """
    t = pd.crosstab(a, b)
    return t.reindex(index=range(int(a.max()) + 1), columns=range(int(b.max()) + 1), fill_value=0)


def figures(out: Path, km: pd.Series, fixed: pd.Series, level2: pd.Series, coords: pd.DataFrame,
            X: pd.DataFrame, k: int) -> None:
    setup()
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8), sharex=True, sharey=True)
    for ax, (title, lab) in zip(axes, [("k-means on profiles", km), (f"SBM, fixed K = {k}", fixed),
                                       (f"SBM main fit, level 2 ({level2.nunique()} blocks)", level2)]):
        n = int(lab.max()) + 1
        col = colours(n)
        g = coords.join(lab.rename("lab"), how="inner").dropna(subset=["lat", "lon"])
        ax.scatter(g["lon"], g["lat"], c=[col[int(i)] for i in g["lab"]], s=5, linewidths=0)
        ax.set_title(title)
        ax.set_aspect(1 / np.cos(np.radians(51.5)))
        ax.set_xlabel("longitude")
    axes[0].set_ylabel("latitude")
    save_figure(fig, out / "fig_maps"); plt.close(fig)

    fig, ax = plt.subplots(figsize=(4, 3.2))
    tab = labelled_table(km, fixed)
    t = tab.to_numpy()
    ax.imshow(t, cmap="Blues")
    for (i, j), v in np.ndenumerate(t):
        ax.text(j, i, str(v), ha="center", va="center", fontsize=9,
                color="white" if v > t.max() / 2 else "black")
    ax.set_xlabel(f"SBM block (fixed K = {k})"); ax.set_ylabel("k-means cluster")
    ax.set_xticks(range(t.shape[1]), [str(c) for c in tab.columns])
    ax.set_yticks(range(t.shape[0]), [str(r) for r in tab.index])
    save_figure(fig, out / "fig_contingency"); plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(8, 3), sharey=True)
    col = colours(int(fixed.max()) + 1)
    for i in sorted(fixed.unique()):
        m = X.loc[fixed.index[fixed == i]].mean()
        axes[0].plot(list(HOURS), m[[f"dep_h{h:02d}" for h in HOURS]].to_numpy(), color=col[int(i)],
                     label=f"SBM block {int(i)} (n={int((fixed == i).sum())})")
        axes[1].plot(list(HOURS), m[[f"arr_h{h:02d}" for h in HOURS]].to_numpy(), color=col[int(i)])
    axes[0].set_title("weekday departures"); axes[1].set_title("weekday arrivals")
    for a in axes:
        a.set_xticks(range(0, 24, 3)); a.set_xlabel("hour")
    axes[0].set_ylabel("mean share of the station's trips")
    axes[0].legend(frameon=False, fontsize=6)
    save_figure(fig, out / "fig_sbm_hourly"); plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--main", type=Path, help="main SBM run (default: the latest)")
    ap.add_argument("--fixed", type=Path, help="fixed-K SBM run (default: the latest with K = the k-means K)")
    args = ap.parse_args(argv)
    km = pd.read_csv(CLUSTERS, dtype={"station_id": str}).set_index("station_id")["cluster"].sort_index()
    k = int(km.nunique())
    main_dir = (args.main or latest_run("sbm", mode="main")).resolve()
    fixed_dir = (args.fixed or latest_run("sbm", mode="fixed_k", k=k)).resolve()
    msum = json.loads((main_dir / "run.json").read_text())["summary"]
    fsum = json.loads((fixed_dir / "run.json").read_text())["summary"]
    if fsum.get("k") != k:
        raise SystemExit(f"{rel(fixed_dir)} has K = {fsum.get('k')}, k-means has {k}")
    main_levels = read_blocks(main_dir, msum["main_model"])
    fixed = read_blocks(fixed_dir, f"fixed_k_{k}_{fsum['model']}")[0]
    if not (main_levels.index.equals(km.index) and fixed.index.equals(km.index)):
        raise SystemExit("station ids differ between clusters.csv and the SBM runs")

    run = Run("compare")
    sc = scores(km, main_levels, fixed, k)
    write_csv(run.dir / "scores.csv", sc)
    write_csv(run.dir / "contingency_fixed_k.csv", long_table(km, fixed, "kmeans_cluster", "sbm_block"))
    write_csv(run.dir / "contingency_level2.csv", long_table(km, main_levels[2], "kmeans_cluster", "sbm_level2_block"))
    X = pd.read_csv(PROFILES, dtype={"station_id": str}).set_index("station_id").sort_index()
    write_csv(run.dir / "sbm_fixed_k_means.csv", X.groupby(fixed).mean().rename_axis("sbm_block").reset_index())
    bp = pd.read_csv(BIKEPOINT, dtype={"TerminalName": str})[["TerminalName", "lat", "lon"]]
    coords = bp.drop_duplicates("TerminalName").set_index("TerminalName").reindex(km.index)
    figures(run.dir, km, fixed, main_levels[2], coords, X, k)
    for r in sc.itertuples():
        print(f"k-means (K={k}) vs {r.compared_with} level {r.level} ({r.sbm_blocks} blocks): "
              f"NMI {r.nmi:.3f}, ARI {r.ari:.3f}")
    run.finish({"k": k, "main_run": rel(main_dir), "fixed_run": rel(fixed_dir),
                "clusters_sha256": sha256_file(CLUSTERS),
                "fixed_k": {"nmi": float(sc.iloc[0]["nmi"]), "ari": float(sc.iloc[0]["ari"])}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

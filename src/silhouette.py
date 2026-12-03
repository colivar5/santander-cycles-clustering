"""Which stations the k-means clusters fit badly, and which cluster they lean towards.

For every station, the silhouette of its k-means cluster (computed as in
``src/profiles.py``: Euclidean distance on the kept PCA components) and its
nearest other cluster (the other cluster with the smallest mean distance to
it). A negative silhouette means the station is, on average, closer to that
other cluster than to its own.

    python src/silhouette.py               # latest profiles run
    python src/silhouette.py --run DIR

Reads ``pca_scores.csv`` and ``station_facts.csv`` of a ``profiles`` run.
Writes in ``output/runs/silhouette/<UTC>/``: ``silhouette.csv`` (station,
name, cluster, silhouette, nearest other cluster), ``fig_silhouette`` (PNG
and PDF), ``run.json`` with counts per cluster; a row in ``logs/runs.csv``.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import silhouette_samples

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Run, latest_run, rel, save_figure, write_csv  # noqa: E402
from plotting import colours, setup  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402


def nearest_other(Z: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """For each point, the other cluster with the smallest mean Euclidean distance to it."""
    ks = np.unique(labels)
    D = np.sqrt(((Z[:, None, :] - Z[None, :, :]) ** 2).sum(-1))
    mean_to = np.stack([D[:, labels == k].mean(axis=1) for k in ks], axis=1)
    mean_to[np.arange(len(labels)), np.searchsorted(ks, labels)] = np.inf
    return ks[mean_to.argmin(axis=1)]


def table(scores: pd.DataFrame, facts: pd.DataFrame) -> pd.DataFrame:
    Z = scores.to_numpy()
    labels = facts.loc[scores.index, "cluster"].to_numpy()
    sil = silhouette_samples(Z, labels)
    if not np.allclose(sil, facts.loc[scores.index, "silhouette"].to_numpy(), atol=1e-9):
        raise SystemExit("silhouettes differ from the profiles run's station_facts.csv")
    return pd.DataFrame({"station_id": scores.index, "name": facts.loc[scores.index, "name"].to_numpy(),
                         "cluster": labels, "silhouette": sil, "nearest_other_cluster": nearest_other(Z, labels)})


def figure(t: pd.DataFrame, out: Path) -> None:
    setup()
    ks = sorted(t["cluster"].unique())
    col = colours(len(ks))
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(9, 4.2), gridspec_kw={"width_ratios": [2.2, 1]})
    y = 0
    for k in ks:
        s = t.loc[t["cluster"] == k, "silhouette"].sort_values(ascending=False).to_numpy()
        ax.barh(np.arange(y, y + len(s)), s, height=1.0, color=col[k], linewidth=0)
        neg = int((s < 0).sum())
        ax.text(max(s.max(), 0) + 0.02, y + len(s) / 2,
                f"cluster {k}\n{len(s)} stations\n{neg} negative ({neg / len(s):.0%})", va="center", fontsize=7)
        y += len(s) + 15
    ax.axvline(0, color="black", lw=0.8)
    ax.axvline(t["silhouette"].mean(), color="0.4", lw=0.8, ls="--")
    ax.text(t["silhouette"].mean(), -8, f" mean {t['silhouette'].mean():.3f}", fontsize=7, color="0.3", va="bottom")
    ax.set_ylim(y - 15, -14)  # cluster 0 at the top, as in the right panel
    ax.set_yticks([]); ax.set_xlabel("silhouette of each station (sorted within its cluster)")
    ax.spines["left"].set_visible(False)
    neg = t[t["silhouette"] < 0]
    counts = pd.crosstab(neg["cluster"], neg["nearest_other_cluster"]).reindex(index=ks, columns=ks, fill_value=0)
    left = np.zeros(len(ks))
    for j in ks:
        v = counts[j].to_numpy()
        if not v.any():
            continue
        bx.barh(range(len(ks)), v, left=left, color=col[j], label=f"closer to cluster {j}")
        for i, n in enumerate(v):
            if n >= 5:
                bx.text(left[i] + n / 2, i, str(n), ha="center", va="center", fontsize=8, color="white")
            elif n:
                bx.text(left[i] + n + 1, i, str(n), ha="left", va="center", fontsize=8)
        left += v
    bx.set_yticks(range(len(ks)), [f"cluster {k}" for k in ks])
    bx.invert_yaxis()
    bx.set_xlabel("stations with a negative silhouette")
    bx.legend(frameon=False, fontsize=7, loc="lower right")
    fig.tight_layout()
    save_figure(fig, out / "fig_silhouette"); plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=Path, help="profiles run (default: the latest)")
    args = ap.parse_args(argv)
    prof = (args.run or latest_run("profiles")).resolve()
    scores = pd.read_csv(prof / "pca_scores.csv", dtype={"station_id": str}).set_index("station_id")
    facts = pd.read_csv(prof / "station_facts.csv", dtype={"station_id": str}).set_index("station_id")
    t = table(scores, facts)
    run = Run("silhouette")
    write_csv(run.dir / "silhouette.csv", t)
    figure(t, run.dir)
    neg = t[t["silhouette"] < 0]
    by_cluster = {str(k): {"stations": int((t["cluster"] == k).sum()), "negative": int((neg["cluster"] == k).sum()),
                           "mean_silhouette": float(t.loc[t["cluster"] == k, "silhouette"].mean())}
                  for k in sorted(t["cluster"].unique())}
    leaning = {f"{a}->{b}": int(n) for (a, b), n in neg.groupby(["cluster", "nearest_other_cluster"]).size().items()}
    for k, v in by_cluster.items():
        print(f"cluster {k}: {v['stations']} stations, {v['negative']} negative, mean {v['mean_silhouette']:.3f}")
    print("negative stations by cluster -> nearest other cluster: " + ", ".join(f"{k}: {v}" for k, v in leaning.items()))
    run.finish({"profiles_run": rel(prof), "by_cluster": by_cluster, "negative_total": len(neg),
                "negative_cluster_to_nearest": leaning})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

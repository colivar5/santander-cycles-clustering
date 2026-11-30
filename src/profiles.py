"""Station profiles, PCA, t-SNE, k-means and anomalies (brief §3, notes/station-profiles.md S2–S8).

    python src/profiles.py

Reads ``data/interim/trips_clean.parquet`` and ``data/interim/bikepoint_stations.csv``.
Writes ``data/interim/profiles.csv`` (71 features per station) and
``data/interim/clusters.csv`` (station_id, cluster); in
``output/runs/profiles/<UTC>/``: ``features.csv``, ``pca_variance.csv``,
``pca_loadings.csv``, ``pca_scores.csv``, ``block_pca_variance.csv``,
``tsne.csv``, ``k_choice.csv``, ``clusters.csv``, ``cluster_means.csv``,
``anomalies.csv``, ``station_facts.csv``, figures as PNG and PDF, ``run.json``;
a row in ``logs/runs.csv``.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering, KMeans
from sklearn.decomposition import PCA
from sklearn.manifold import TSNE
from sklearn.metrics import adjusted_rand_score, silhouette_samples, silhouette_score
from sklearn.neighbors import LocalOutlierFactor
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import INTERIM, SEED, Run, rel, save_figure, sha256_file, write_csv  # noqa: E402
from describe import station_labels  # noqa: E402
from plotting import OKABE_ITO, colours, setup  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402

CLEAN = INTERIM / "trips_clean.parquet"
BIKEPOINT = INTERIM / "bikepoint_stations.csv"
PROFILES = INTERIM / "profiles.csv"
CLUSTERS = INTERIM / "clusters.csv"
COLUMNS = ["start_time", "end_time", "start_station_id", "start_station_name", "end_station_id",
           "end_station_name", "duration_ms", "is_round_trip"]
VARIANCE_KEPT = 0.80
K_RANGE = range(3, 13)
N_INIT = 50
PERPLEXITY = 30
LOF_NEIGHBOURS = 20
TOP = 10
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
BLOCKS = {
    "hourly": [f"dep_h{h:02d}" for h in range(24)] + [f"arr_h{h:02d}" for h in range(24)],
    "day_of_week": [f"dep_{d}" for d in DAYS],
    "monthly": [f"dep_m{m:02d}" for m in range(1, 13)],
    "global": ["log_departures", "log_dep_arr_ratio", "round_trip_share", "median_duration_min"],
}


def shares(keys: pd.Series, groups: pd.Series, categories: list[int], stations: pd.Index) -> pd.DataFrame:
    """Share of each station's rows in each category; stations with no rows get 0 everywhere."""
    counts = pd.crosstab(keys.to_numpy(), groups.to_numpy()).reindex(index=stations, columns=categories, fill_value=0)
    total = counts.sum(axis=1).replace(0, np.nan)
    return counts.div(total, axis=0).fillna(0.0)


def features(t: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    stations = pd.Index(sorted(set(t["start_station_id"]) | set(t["end_station_id"])), name="station_id")
    s, e = t["start_time"], t["end_time"]
    wd_dep, wd_arr = s.dt.day_of_week < 5, e.dt.day_of_week < 5
    dep_h = shares(t.loc[wd_dep, "start_station_id"], s[wd_dep].dt.hour, list(range(24)), stations)
    arr_h = shares(t.loc[wd_arr, "end_station_id"], e[wd_arr].dt.hour, list(range(24)), stations)
    dow = shares(t["start_station_id"], s.dt.day_of_week, list(range(7)), stations)
    mon = shares(t["start_station_id"], s.dt.month, list(range(1, 13)), stations)
    dep_h.columns, arr_h.columns = BLOCKS["hourly"][:24], BLOCKS["hourly"][24:]
    dow.columns, mon.columns = BLOCKS["day_of_week"], BLOCKS["monthly"]
    dep = t["start_station_id"].value_counts().reindex(stations, fill_value=0)
    arr = t["end_station_id"].value_counts().reindex(stations, fill_value=0)
    rt = t.loc[t["is_round_trip"], "start_station_id"].value_counts().reindex(stations, fill_value=0)
    med = (t.groupby("start_station_id")["duration_ms"].median().astype("float64") / 60000).reindex(stations)
    glob = pd.DataFrame({
        "log_departures": np.log(dep + 1),
        "log_dep_arr_ratio": np.log((dep + 1) / (arr + 1)),
        "round_trip_share": (rt / dep.replace(0, np.nan)).fillna(0.0),
        "median_duration_min": med.fillna(med.median()),
    })
    X = pd.concat([dep_h, arr_h, dow, mon, glob], axis=1)
    X.index.name = "station_id"
    notes = {"stations_without_departures": int((dep == 0).sum()),
             "stations_without_weekday_departures": int((dep_h.sum(axis=1) == 0).sum()),
             "stations_without_weekday_arrivals": int((arr_h.sum(axis=1) == 0).sum())}
    return X, {"departures": dep, "arrivals": arr, **notes}


def choose_k(Z: np.ndarray) -> tuple[int, pd.DataFrame, dict]:
    rows, models = [], {}
    for k in K_RANGE:
        km = KMeans(n_clusters=k, init="k-means++", n_init=N_INIT, random_state=SEED).fit(Z)
        ward = AgglomerativeClustering(n_clusters=k, linkage="ward").fit_predict(Z)
        rows.append({"k": k, "silhouette": silhouette_score(Z, km.labels_), "inertia": km.inertia_,
                     "ari_ward_vs_kmeans": adjusted_rand_score(km.labels_, ward)})
        models[k] = km
    table = pd.DataFrame(rows)
    best = table.sort_values(["silhouette", "k"], ascending=[False, True]).iloc[0]
    return int(best["k"]), table, models


def relabel_by_size(labels: np.ndarray) -> np.ndarray:
    """Cluster 0 is the largest; ties by original label."""
    sizes = pd.Series(labels).value_counts()
    order = sorted(sizes.index, key=lambda c: (-sizes[c], c))
    return np.array([order.index(c) for c in labels])


def daily_cv(t: pd.DataFrame, stations: pd.Index) -> pd.Series:
    """Coefficient of variation of daily departures over the days the station had any trip start or end."""
    dep = t.groupby([t["start_station_id"], t["start_time"].dt.date]).size()
    dep.index.names = ["s", "d"]
    active = pd.concat([pd.DataFrame({"s": t["start_station_id"].to_numpy(), "d": t["start_time"].dt.date.to_numpy()}),
                        pd.DataFrame({"s": t["end_station_id"].to_numpy(), "d": t["end_time"].dt.date.to_numpy()})]
                       ).drop_duplicates()
    series = dep.reindex(pd.MultiIndex.from_frame(active), fill_value=0)
    g = series.groupby(level="s")
    return (g.std(ddof=0) / g.mean()).reindex(stations)


def anomalies(facts: pd.DataFrame) -> pd.DataFrame:
    spec = [
        ("dep_arr_ratio_extreme", "abs_log_dep_arr_ratio", False),
        ("activity_lowest", "log_departures", True),
        ("activity_highest", "log_departures", False),
        ("hourly_profile_atypical", "hourly_distance", False),
        ("unlike_neighbours_lof", "lof_score", False),
        ("badly_represented_by_cluster", "silhouette", True),
        ("daily_variability_unusual", "daily_cv", False),
    ]
    out = []
    for name, col, ascending in spec:
        top = facts.sort_values([col, "station_id"], ascending=[ascending, True]).head(TOP)
        for r, (_, row) in enumerate(top.iterrows(), start=1):
            out.append({"indicator": name, "rank": r, "station_id": row["station_id"], "name": row["name"],
                        "value": row[col], "departures": row["departures"], "arrivals": row["arrivals"],
                        "cluster": row["cluster"], "first_trip": row["first_trip"], "last_trip": row["last_trip"],
                        "lat": row["lat"], "lon": row["lon"]})
    return pd.DataFrame(out)


def figures(out: Path, X: pd.DataFrame, pca: PCA, scores: np.ndarray, loadings: pd.DataFrame, n_keep: int,
            tsne: np.ndarray, labels: np.ndarray, k_table: pd.DataFrame, k: int, facts: pd.DataFrame) -> None:
    setup()
    col = colours(k)
    c = [col[i] for i in labels]

    fig, ax = plt.subplots(figsize=(5, 2.8))
    ev = pca.explained_variance_ratio_[:20]
    ax.bar(range(1, len(ev) + 1), ev, color=OKABE_ITO[0])
    ax.plot(range(1, len(ev) + 1), np.cumsum(ev), color=OKABE_ITO[5], marker="o", ms=3)
    ax.axhline(VARIANCE_KEPT, color="grey", lw=0.6, ls="--")
    ax.axvline(n_keep + 0.5, color="grey", lw=0.6, ls=":")
    ax.set_xlabel("component"); ax.set_ylabel("share of variance (bars), cumulative (line)")
    save_figure(fig, out / "fig_scree"); plt.close(fig)

    fig, ax = plt.subplots(figsize=(5.5, 5.5))
    ax.add_patch(plt.Circle((0, 0), 1, fill=False, color="grey", lw=0.6))
    block_of = {f: b for b, fs in BLOCKS.items() for f in fs}
    bcol = dict(zip(BLOCKS, OKABE_ITO))
    for f, (x, y) in loadings[["PC1_corr", "PC2_corr"]].iterrows():
        ax.arrow(0, 0, x, y, color=bcol[block_of[f]], lw=0.5, head_width=0.012, length_includes_head=True)
        if np.hypot(x, y) > 0.6:
            ax.text(x * 1.06, y * 1.06, f, fontsize=6, ha="center", va="center")
    for b, cc in bcol.items():
        ax.plot([], [], color=cc, label=b)
    ax.legend(frameon=False, fontsize=7, loc="lower left")
    ax.set_xlim(-1.1, 1.1); ax.set_ylim(-1.1, 1.1); ax.set_aspect("equal")
    ax.set_xlabel(f"PC1 ({pca.explained_variance_ratio_[0]:.1%})")
    ax.set_ylabel(f"PC2 ({pca.explained_variance_ratio_[1]:.1%})")
    save_figure(fig, out / "fig_correlation_circle"); plt.close(fig)

    for name, xy, xl, yl in [("fig_pca_clusters", scores[:, :2], "PC1", "PC2"),
                             ("fig_tsne_clusters", tsne, "t-SNE 1", "t-SNE 2")]:
        fig, ax = plt.subplots(figsize=(5, 4.2))
        ax.scatter(xy[:, 0], xy[:, 1], c=c, s=7, linewidths=0)
        for i in range(k):
            ax.scatter([], [], color=col[i], label=f"cluster {i}", s=12)
        ax.legend(frameon=False, fontsize=7, markerscale=1.2, loc="best")
        ax.set_xlabel(xl); ax.set_ylabel(yl)
        save_figure(fig, out / name); plt.close(fig)

    fig, ax1 = plt.subplots(figsize=(5, 2.8))
    ax1.plot(k_table["k"], k_table["silhouette"], marker="o", color=OKABE_ITO[0])
    ax1.axvline(k, color="grey", lw=0.6, ls=":")
    ax1.set_xlabel("K"); ax1.set_ylabel("mean silhouette")
    save_figure(fig, out / "fig_k_silhouette"); plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(8, 3), sharey=True)
    for i in range(k):
        m = X[labels == i].mean()
        axes[0].plot(range(24), m[BLOCKS["hourly"][:24]].to_numpy(), color=col[i],
                     label=f"cluster {i} (n={int((labels == i).sum())})")
        axes[1].plot(range(24), m[BLOCKS["hourly"][24:]].to_numpy(), color=col[i])
    axes[0].set_title("weekday departures"); axes[1].set_title("weekday arrivals")
    for a in axes:
        a.set_xticks(range(0, 24, 3)); a.set_xlabel("hour")
    axes[0].set_ylabel("mean share of the station's trips")
    axes[0].legend(frameon=False, fontsize=6)
    save_figure(fig, out / "fig_cluster_hourly"); plt.close(fig)

    fig, ax = plt.subplots(figsize=(6, 4.5))
    g = facts.dropna(subset=["lat", "lon"])
    ax.scatter(g["lon"], g["lat"], c=[col[i] for i in g["cluster"]], s=8, linewidths=0)
    for i in range(k):
        ax.scatter([], [], color=col[i], label=f"cluster {i}", s=12)
    ax.legend(frameon=False, fontsize=7, loc="best")
    ax.set_aspect(1 / np.cos(np.radians(51.5)))
    ax.set_xlabel("longitude"); ax.set_ylabel("latitude")
    ax.text(0.01, 0.01, f"{int(facts['lat'].isna().sum())} stations without BikePoint coordinates not shown",
            transform=ax.transAxes, fontsize=7)
    save_figure(fig, out / "fig_cluster_map"); plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args(argv)
    run = Run("profiles")
    t = pd.read_parquet(CLEAN, columns=COLUMNS)
    X, info = features(t)
    stations = X.index
    write_csv(PROFILES, X.reset_index())
    write_csv(run.dir / "features.csv", X.reset_index())

    Zfull = StandardScaler().fit_transform(X.to_numpy())
    pca = PCA(svd_solver="full", random_state=SEED).fit(Zfull)
    scores_all = pca.transform(Zfull)
    cum = np.cumsum(pca.explained_variance_ratio_)
    n_keep = int(np.searchsorted(cum, VARIANCE_KEPT) + 1)
    Z = scores_all[:, :n_keep]
    corr = pca.components_.T * np.sqrt(pca.explained_variance_)
    loadings = pd.DataFrame({f"PC{i + 1}_corr": corr[:, i] for i in range(max(n_keep, 2))}, index=X.columns)
    loadings.index.name = "feature"
    write_csv(run.dir / "pca_variance.csv", pd.DataFrame({"component": range(1, len(cum) + 1),
                                                          "variance_share": pca.explained_variance_ratio_,
                                                          "cumulative": cum}))
    write_csv(run.dir / "pca_loadings.csv", loadings.reset_index())
    write_csv(run.dir / "pca_scores.csv", pd.DataFrame(Z, index=stations,
                                                       columns=[f"PC{i + 1}" for i in range(n_keep)]).reset_index())
    block_rows = []
    for b, cols in BLOCKS.items():
        bp = PCA(svd_solver="full").fit(StandardScaler().fit_transform(X[cols].to_numpy()))
        r = bp.explained_variance_ratio_
        block_rows.append({"block": b, "features": len(cols), "pc1": r[0], "pc2": r[1] if len(r) > 1 else 0.0,
                           "pc1_pc2": r[:2].sum()})
    write_csv(run.dir / "block_pca_variance.csv", pd.DataFrame(block_rows))

    tsne = TSNE(n_components=2, perplexity=PERPLEXITY, init="pca", random_state=SEED).fit_transform(Z)
    write_csv(run.dir / "tsne.csv", pd.DataFrame(tsne, index=stations, columns=["tsne1", "tsne2"]).reset_index())

    k, k_table, models = choose_k(Z)
    write_csv(run.dir / "k_choice.csv", k_table)
    labels = relabel_by_size(models[k].labels_)
    sil = silhouette_samples(Z, labels)
    clusters = pd.DataFrame({"station_id": stations, "cluster": labels})
    write_csv(CLUSTERS, clusters)
    write_csv(run.dir / "clusters.csv", clusters)
    write_csv(run.dir / "cluster_means.csv", X.groupby(labels).mean().rename_axis("cluster").reset_index())

    bp = pd.read_csv(BIKEPOINT, dtype={"TerminalName": str})[["TerminalName", "lat", "lon"]]
    bp = bp.drop_duplicates("TerminalName").set_index("TerminalName")
    first = pd.concat([t.groupby("start_station_id")["start_time"].min(),
                       t.groupby("end_station_id")["end_time"].min()], axis=1).min(axis=1)
    last = pd.concat([t.groupby("start_station_id")["start_time"].max(),
                      t.groupby("end_station_id")["end_time"].max()], axis=1).max(axis=1)
    hourly_z = Zfull[:, [X.columns.get_loc(f) for f in BLOCKS["hourly"]]]
    lof = LocalOutlierFactor(n_neighbors=LOF_NEIGHBOURS).fit(Z)
    facts = pd.DataFrame({
        "station_id": stations, "name": station_labels(t).reindex(stations).to_numpy(),
        "departures": info["departures"].to_numpy(), "arrivals": info["arrivals"].to_numpy(),
        "log_departures": X["log_departures"].to_numpy(),
        "abs_log_dep_arr_ratio": X["log_dep_arr_ratio"].abs().to_numpy(),
        "hourly_distance": np.sqrt((hourly_z ** 2).sum(axis=1)),
        "lof_score": -lof.negative_outlier_factor_, "silhouette": sil, "cluster": labels,
        "daily_cv": daily_cv(t, stations).to_numpy(),
        "first_trip": first.reindex(stations).dt.date.astype(str).to_numpy(),
        "last_trip": last.reindex(stations).dt.date.astype(str).to_numpy(),
        "lat": bp["lat"].reindex(stations).to_numpy(), "lon": bp["lon"].reindex(stations).to_numpy(),
    })
    write_csv(run.dir / "station_facts.csv", facts)
    write_csv(run.dir / "anomalies.csv", anomalies(facts))
    figures(run.dir, X, pca, scores_all, loadings, n_keep, tsne, labels, k_table, k, facts)

    sizes = pd.Series(labels).value_counts().sort_index()
    sil_k = float(k_table.set_index("k").loc[k, "silhouette"])
    print(f"stations {len(stations)}, features {X.shape[1]}, components kept {n_keep} ({cum[n_keep - 1]:.1%})")
    print(f"K = {k} (silhouette {sil_k:.3f}); sizes {sizes.tolist()}")
    run.finish({"input": rel(CLEAN), "input_sha256": sha256_file(CLEAN), "stations": len(stations),
                "features": int(X.shape[1]), "components_kept": n_keep, "variance_kept": float(cum[n_keep - 1]),
                "k": k, "k_range": [K_RANGE.start, K_RANGE.stop - 1], "silhouette": sil_k,
                "cluster_sizes": sizes.tolist(), "stations_without_coordinates": int(facts["lat"].isna().sum()),
                **{key: v for key, v in info.items() if key.startswith("stations_")}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

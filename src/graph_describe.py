"""Describe the origin–destination graph and the flows between SBM blocks (notes/graph-and-sbm.md D28).

Brief §4.1 (degrees, edge weights, central stations, in/out imbalance),
§4.2 (block sizes, trips between blocks, blocks sending or receiving more)
and the station counts of §2.3. Self-loops (round trips) are left out of
every measure and counted separately.

    python src/graph_describe.py                       # latest main and fixed-K SBM runs
    python src/graph_describe.py --main DIR --fixed DIR

Reads ``data/interim/edges.csv``, ``data/interim/bikepoint_stations.csv``,
``stations.csv`` of the latest describe run (station names) and the two SBM
runs' ``blocks.csv`` and ``run.json``. Writes in
``output/runs/graph_describe/<UTC>/``:
- ``stations.csv``: per station, degrees, weighted degrees, out minus in,
  round trips, PageRank;
- ``central.csv``: top 10 by weighted out-degree, weighted in-degree, PageRank;
- ``distributions.csv``: quantiles of degrees and edge weights;
- ``block_flows_fixed_k.csv``, ``block_flows_level3.csv``: trips from block a to block b;
- ``blocks_fixed_k.csv``, ``blocks_level3.csv``: per block, stations, trips out,
  in, inside, out minus in;
- figures ``fig_degrees``, ``fig_edge_weights``, ``fig_block_flows`` (PNG and PDF);
- ``run.json`` (graph and §2.3 counts); a row in ``logs/runs.csv``.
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
from plotting import setup  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402

EDGES = INTERIM / "edges.csv"
BIKEPOINT = INTERIM / "bikepoint_stations.csv"
DAMPING = 0.85
TOL = 1e-12
TOP = 10
FIXED_K = 3
MAIN_LEVEL = 3
QUANTILES = [0.0, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99, 1.0]


def read_edges(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype={"source": str, "target": str})


def station_table(e: pd.DataFrame) -> pd.DataFrame:
    """Degrees and weighted degrees without self-loops, and round trips, for every station in ``e``."""
    stations = sorted(set(e["source"]) | set(e["target"]))
    loops = e[e["is_self_loop"]].set_index("source")["weight"]
    g = e[~e["is_self_loop"]]
    t = pd.DataFrame(index=pd.Index(stations, name="station_id"))
    t["out_degree"] = g.groupby("source").size()
    t["in_degree"] = g.groupby("target").size()
    t["out_trips"] = g.groupby("source")["weight"].sum()
    t["in_trips"] = g.groupby("target")["weight"].sum()
    t = t.fillna(0).astype("int64")
    t["out_minus_in"] = t["out_trips"] - t["in_trips"]
    t["round_trips"] = loops.reindex(t.index).fillna(0).astype("int64")
    return t


def pagerank(e: pd.DataFrame, stations: list[str], damping: float = DAMPING, tol: float = TOL) -> np.ndarray:
    """Weighted PageRank without self-loops; a station with no outgoing trip jumps uniformly."""
    g = e[~e["is_self_loop"]]
    idx = {s: i for i, s in enumerate(stations)}
    n = len(stations)
    W = np.zeros((n, n))
    np.add.at(W, (g["source"].map(idx).to_numpy(), g["target"].map(idx).to_numpy()), g["weight"].to_numpy())
    out = W.sum(axis=1)
    dangling = out == 0
    P = np.divide(W, out[:, None], out=np.zeros_like(W), where=~dangling[:, None])
    r = np.full(n, 1.0 / n)
    for _ in range(10_000):
        nxt = damping * (r @ P + r[dangling].sum() / n) + (1 - damping) / n
        if np.abs(nxt - r).sum() < tol:
            return nxt
        r = nxt
    raise RuntimeError("PageRank did not converge")


def top(t: pd.DataFrame, names: pd.Series, k: int = TOP) -> pd.DataFrame:
    """Top ``k`` stations by weighted out-degree, weighted in-degree and PageRank; ``t`` has a station_id column."""
    parts = []
    for col in ["out_trips", "in_trips", "pagerank"]:
        s = t.sort_values([col, "station_id"], ascending=[False, True]).head(k)
        parts.append(s.assign(ranking=col, rank=range(1, len(s) + 1)))
    out = pd.concat(parts)
    out["name"] = out["station_id"].map(names)
    return out[["ranking", "rank", "station_id", "name", "out_trips", "in_trips", "out_minus_in", "pagerank"]]


def distributions(t: pd.DataFrame, e: pd.DataFrame) -> pd.DataFrame:
    w = e.loc[~e["is_self_loop"], "weight"]
    cols = {"out_degree": t["out_degree"], "in_degree": t["in_degree"], "out_trips": t["out_trips"],
            "in_trips": t["in_trips"], "edge_weight": w}
    rows = []
    for name, s in cols.items():
        q = s.quantile(QUANTILES)
        rows.append({"measure": name, "count": int(len(s)), "mean": float(s.mean()),
                     **{f"q{int(p * 100):02d}": float(v) for p, v in q.items()}})
    return pd.DataFrame(rows)


def block_flows(e: pd.DataFrame, blocks: pd.Series) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Trips from block a to block b (no self-loops), and per-block totals."""
    g = e[~e["is_self_loop"]]
    a = g["source"].map(blocks)
    b = g["target"].map(blocks)
    if a.isna().any() or b.isna().any():
        raise SystemExit("some stations in edges.csv have no block")
    flows = (g.assign(from_block=a.astype(int), to_block=b.astype(int))
             .groupby(["from_block", "to_block"])["weight"].sum().rename("trips").reset_index())
    out_tot = flows.groupby("from_block")["trips"].sum()
    flows["share_of_from_block_out"] = flows["trips"] / flows["from_block"].map(out_tot)
    ks = sorted(blocks.unique())
    per = pd.DataFrame(index=pd.Index(ks, name="block"))
    per["stations"] = blocks.value_counts()
    per["trips_out"] = out_tot
    per["trips_in"] = flows.groupby("to_block")["trips"].sum()
    per["trips_inside"] = flows[flows["from_block"] == flows["to_block"]].set_index("from_block")["trips"]
    per = per.fillna(0).astype("int64")
    per["out_minus_in"] = per["trips_out"] - per["trips_in"]
    per["inside_share_of_out"] = per["trips_inside"] / per["trips_out"].where(per["trips_out"] > 0)
    return flows, per.reset_index()


def read_level(run_dir: Path, fit: str, level: int) -> pd.Series:
    b = pd.read_csv(run_dir / "blocks.csv", dtype={"station_id": str})
    b = b[(b["fit"] == fit) & (b["level"] == level)]
    if b.empty:
        raise SystemExit(f"no fit {fit} level {level} in {rel(run_dir / 'blocks.csv')}")
    return b.set_index("station_id")["block"].astype(int)


def station_counts(e: pd.DataFrame, bikepoint: pd.DataFrame) -> dict:
    dep, arr = set(e["source"]), set(e["target"])
    seen = dep | arr
    terminals = set(bikepoint["TerminalName"].dropna().astype(str))
    return {"stations_with_a_trip": len(seen), "stations_with_a_departure": len(dep),
            "stations_with_an_arrival": len(arr), "stations_with_both": len(dep & arr),
            "bikepoint_snapshot_stations": len(terminals),
            "bikepoint_stations_with_a_trip_in_2025": len(terminals & seen),
            "stations_with_a_trip_not_in_bikepoint_snapshot": len(seen - terminals)}


def figures(out: Path, t: pd.DataFrame, e: pd.DataFrame, flows: dict[str, tuple[pd.DataFrame, int]]) -> None:
    setup()
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    bins = np.arange(0, max(t["out_degree"].max(), t["in_degree"].max()) + 11, 10)
    axes[0].hist([t["out_degree"], t["in_degree"]], bins=bins, label=["out-degree", "in-degree"])
    axes[0].set_xlabel("distinct stations linked"); axes[0].set_ylabel("stations")
    axes[0].legend(frameon=False)
    lo = max(1, min(t["out_trips"].min(), t["in_trips"].min()))
    lbins = np.logspace(np.log10(lo), np.log10(max(t["out_trips"].max(), t["in_trips"].max()) + 1), 30)
    axes[1].hist([t["out_trips"].clip(lower=lo), t["in_trips"].clip(lower=lo)], bins=lbins,
                 label=["trips out", "trips in"])
    axes[1].set_xscale("log"); axes[1].set_xlabel("trips in 2025 (log scale)")
    axes[1].legend(frameon=False)
    fig.tight_layout()
    save_figure(fig, out / "fig_degrees"); plt.close(fig)

    w = np.sort(e.loc[~e["is_self_loop"], "weight"].to_numpy())
    ccdf = 1.0 - np.arange(len(w)) / len(w)
    fig, ax = plt.subplots(figsize=(4.5, 3.2))
    ax.loglog(w, ccdf, lw=1)
    ax.set_xlabel("trips on the edge, w_ij (log scale)")
    ax.set_ylabel("share of edges with at least w_ij")
    fig.tight_layout()
    save_figure(fig, out / "fig_edge_weights"); plt.close(fig)

    fig, axes = plt.subplots(1, len(flows), figsize=(4.2 * len(flows), 3.8))
    for ax, (title, (f, k)) in zip(np.atleast_1d(axes), flows.items()):
        m = np.zeros((k, k))
        m[f["from_block"], f["to_block"]] = f["share_of_from_block_out"]
        im = ax.imshow(m, cmap="Blues", vmin=0, vmax=1)
        if k <= 5:
            for (i, j), v in np.ndenumerate(m):
                ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=8,
                        color="white" if v > 0.5 else "black")
        ax.set_xticks(range(k)); ax.set_yticks(range(k))
        ax.set_xlabel("to block"); ax.set_ylabel("from block"); ax.set_title(title)
        fig.colorbar(im, ax=ax, fraction=0.046, label="share of the from-block's trips out")
    fig.tight_layout()
    save_figure(fig, out / "fig_block_flows"); plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--main", type=Path, help="main SBM run (default: the latest)")
    ap.add_argument("--fixed", type=Path, help=f"fixed-K SBM run (default: the latest with K = {FIXED_K})")
    args = ap.parse_args(argv)
    main_dir = (args.main or latest_run("sbm", mode="main")).resolve()
    fixed_dir = (args.fixed or latest_run("sbm", mode="fixed_k", k=FIXED_K)).resolve()
    msum = json.loads((main_dir / "run.json").read_text())["summary"]
    fsum = json.loads((fixed_dir / "run.json").read_text())["summary"]
    describe_dir = latest_run("describe")

    e = read_edges(EDGES)
    t = station_table(e)
    t["pagerank"] = pagerank(e, list(t.index))
    names = pd.read_csv(describe_dir / "stations.csv", dtype={"station_id": str}).set_index("station_id")["name"]
    t["name"] = names.reindex(t.index)
    fixed = read_level(fixed_dir, f"fixed_k_{FIXED_K}_{fsum['model']}", 0)
    level3 = read_level(main_dir, msum["main_model"], MAIN_LEVEL)
    t["sbm_fixed_k_block"] = fixed.reindex(t.index)
    t["sbm_level3_block"] = level3.reindex(t.index)
    tt = t.reset_index()

    run = Run("graph_describe")
    write_csv(run.dir / "stations.csv", tt)
    write_csv(run.dir / "central.csv", top(tt, names))
    write_csv(run.dir / "distributions.csv", distributions(t, e))
    flows = {}
    for tag, blocks, title in [("fixed_k", fixed, f"SBM, fixed K = {FIXED_K}"),
                               ("level3", level3, f"SBM main fit, level {MAIN_LEVEL}")]:
        f, per = block_flows(e, blocks)
        write_csv(run.dir / f"block_flows_{tag}.csv", f)
        write_csv(run.dir / f"blocks_{tag}.csv", per)
        flows[f"{title} ({blocks.nunique()} blocks)"] = (f, int(blocks.max()) + 1)
        print(f"{title}:")
        for r in per.itertuples():
            print(f"  block {r.block}: {r.stations} stations, out {r.trips_out}, in {r.trips_in}, "
                  f"inside {r.inside_share_of_out:.1%} of out, out-in {r.out_minus_in:+d}")
    figures(run.dir, t, e, flows)

    counts = station_counts(e, pd.read_csv(BIKEPOINT, dtype={"TerminalName": str}))
    g = e[~e["is_self_loop"]]
    graph = {"nodes": len(t), "edges_without_self_loops": len(g), "trips_without_self_loops": int(g["weight"].sum()),
             "round_trips": int(e.loc[e["is_self_loop"], "weight"].sum()),
             "density": len(g) / (len(t) * (len(t) - 1)),
             "stations_with_no_outgoing_trip": int((t["out_trips"] == 0).sum()),
             "stations_with_no_incoming_trip": int((t["in_trips"] == 0).sum())}
    print("graph: " + ", ".join(f"{k} {v:.4f}" if isinstance(v, float) else f"{k} {v}" for k, v in graph.items()))
    print("stations: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    print("top 5 by PageRank: " + "; ".join(f"{r.station_id} {r.name}" for r in
                                            tt.sort_values("pagerank", ascending=False).head(5).itertuples()))
    run.finish({"edges_sha256": sha256_file(EDGES), "main_run": rel(main_dir), "fixed_run": rel(fixed_dir),
                "describe_run": rel(describe_dir), "damping": DAMPING, "tolerance": TOL,
                "main_level": MAIN_LEVEL, "fixed_k": FIXED_K, "graph": graph, "stations": counts})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

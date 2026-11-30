"""Descriptive statistics of the cleaned trips (brief §2.3, notes/station-profiles.md S1).

    python src/describe.py

Reads ``data/interim/trips_clean.parquet``. Writes in
``output/runs/describe/<UTC>/``: ``daily.csv``, ``monthly.csv``,
``hourly.csv``, ``weekday.csv``, ``durations.csv``, ``stations.csv``,
``top10.csv``, figures as PNG and PDF (``fig_daily``, ``fig_monthly``,
``fig_hourly``, ``fig_weekday``, ``fig_durations``, ``fig_stations``),
``run.json``; a row in ``logs/runs.csv``.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import INTERIM, Run, rel, save_figure, sha256_file, write_csv  # noqa: E402
from plotting import OKABE_ITO, setup  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402

CLEAN = INTERIM / "trips_clean.parquet"
COLUMNS = ["start_time", "end_time", "start_station_id", "start_station_name", "end_station_id",
           "end_station_name", "duration_ms", "is_round_trip"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
HIST_MAX_MIN = 120


def station_labels(t: pd.DataFrame) -> pd.Series:
    """Most frequent name of each station id over starts and ends; ties alphabetical (as R8)."""
    names = pd.concat([t[["start_station_id", "start_station_name"]].set_axis(["station_id", "name"], axis=1),
                       t[["end_station_id", "end_station_name"]].set_axis(["station_id", "name"], axis=1)])
    counts = names.value_counts().rename("n").reset_index()
    counts = counts.sort_values(["station_id", "n", "name"], ascending=[True, False, True])
    return counts.drop_duplicates("station_id").set_index("station_id")["name"]


def tables(t: pd.DataFrame) -> dict[str, pd.DataFrame]:
    start = t["start_time"]
    weekend = start.dt.day_of_week >= 5
    daily = start.dt.date.value_counts().sort_index().rename_axis("date").rename("trips").reset_index()
    monthly = start.dt.month.value_counts().sort_index().rename_axis("month").rename("trips").reset_index()
    hourly = pd.DataFrame({
        "hour": range(24),
        "weekday_departures": start[~weekend].dt.hour.value_counts().reindex(range(24), fill_value=0).to_numpy(),
        "weekend_departures": start[weekend].dt.hour.value_counts().reindex(range(24), fill_value=0).to_numpy(),
    })
    n_weekdays = pd.Series(pd.to_datetime(daily["date"])).dt.day_of_week.lt(5).sum()
    hourly["weekday_per_day"] = hourly["weekday_departures"] / n_weekdays
    hourly["weekend_per_day"] = hourly["weekend_departures"] / (len(daily) - n_weekdays)
    weekday = (start.dt.day_of_week.value_counts().reindex(range(7), fill_value=0)
               .rename_axis("day_number").rename("trips").reset_index())
    weekday["day"] = [DAYS[i] for i in weekday["day_number"]]
    minutes = t["duration_ms"].astype("float64") / 60000
    q = minutes.quantile([0.05, 0.25, 0.5, 0.75, 0.95]).to_numpy()
    durations = pd.DataFrame([{
        "trips": len(t), "mean_min": minutes.mean(), "p05_min": q[0], "p25_min": q[1], "median_min": q[2],
        "p75_min": q[3], "p95_min": q[4], "over_2h": int((minutes > HIST_MAX_MIN).sum()),
        "over_24h": int((minutes > 24 * 60).sum()), "round_trips": int(t["is_round_trip"].sum()),
        "round_trip_share": float(t["is_round_trip"].mean())}])
    labels = station_labels(t)
    stations = pd.DataFrame({"departures": t["start_station_id"].value_counts(),
                             "arrivals": t["end_station_id"].value_counts()}).fillna(0).astype("int64")
    stations.index.name = "station_id"
    stations["name"] = labels.reindex(stations.index)
    stations = stations.reset_index().sort_values(["departures", "station_id"], ascending=[False, True])
    top = pd.concat([
        stations.nlargest(10, "departures").assign(ranking="departures"),
        stations.sort_values(["arrivals", "station_id"], ascending=[False, True]).head(10).assign(ranking="arrivals")])
    top["rank"] = list(range(1, 11)) * 2
    return {"daily": daily, "monthly": monthly, "hourly": hourly, "weekday": weekday, "durations": durations,
            "stations": stations.reset_index(drop=True), "top10": top[["ranking", "rank", "station_id", "name",
                                                                      "departures", "arrivals"]]}


def figures(tb: dict[str, pd.DataFrame], minutes: pd.Series, out: Path) -> list[Path]:
    setup()
    files = []
    fig, ax = plt.subplots(figsize=(7, 2.6))
    d = tb["daily"]
    ax.plot(pd.to_datetime(d["date"]), d["trips"], lw=0.8, color=OKABE_ITO[0])
    ax.set_ylabel("trips per day")
    files += save_figure(fig, out / "fig_daily"); plt.close(fig)

    fig, ax = plt.subplots(figsize=(5, 2.6))
    m = tb["monthly"]
    ax.bar(m["month"], m["trips"], color=OKABE_ITO[0])
    ax.set_xticks(range(1, 13), ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"])
    ax.set_ylabel("trips per month")
    files += save_figure(fig, out / "fig_monthly"); plt.close(fig)

    fig, ax = plt.subplots(figsize=(5, 2.6))
    h = tb["hourly"]
    ax.plot(h["hour"], h["weekday_per_day"], marker="o", ms=3, label="weekdays", color=OKABE_ITO[0])
    ax.plot(h["hour"], h["weekend_per_day"], marker="s", ms=3, label="weekends", color=OKABE_ITO[1])
    ax.set_xticks(range(0, 24, 3)); ax.set_xlabel("hour of departure"); ax.set_ylabel("departures per day")
    ax.legend(frameon=False)
    files += save_figure(fig, out / "fig_hourly"); plt.close(fig)

    fig, ax = plt.subplots(figsize=(5, 2.6))
    w = tb["weekday"]
    ax.bar([s[:3] for s in w["day"]], w["trips"], color=[OKABE_ITO[0]] * 5 + [OKABE_ITO[1]] * 2)
    ax.set_ylabel("trips")
    files += save_figure(fig, out / "fig_weekday"); plt.close(fig)

    fig, ax = plt.subplots(figsize=(5, 2.6))
    ax.hist(minutes[minutes <= HIST_MAX_MIN], bins=np.arange(0, HIST_MAX_MIN + 1, 2), color=OKABE_ITO[0])
    ax.set_xlabel("trip duration (minutes)"); ax.set_ylabel("trips")
    ax.text(0.98, 0.95, f"{int(tb['durations']['over_2h'].iloc[0]):,} trips over {HIST_MAX_MIN} min not shown",
            transform=ax.transAxes, ha="right", va="top", fontsize=8)
    files += save_figure(fig, out / "fig_durations"); plt.close(fig)

    fig, ax = plt.subplots(figsize=(5, 2.6))
    s = tb["stations"]["departures"].to_numpy()
    ax.plot(np.arange(1, len(s) + 1), s, color=OKABE_ITO[0])
    ax.set_yscale("log"); ax.set_xlabel("station rank by departures"); ax.set_ylabel("departures (log scale)")
    files += save_figure(fig, out / "fig_stations"); plt.close(fig)
    return files


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args(argv)
    run = Run("describe")
    t = pd.read_parquet(CLEAN, columns=COLUMNS)
    tb = tables(t)
    for name, df in tb.items():
        write_csv(run.dir / f"{name}.csv", df)
    figures(tb, t["duration_ms"].astype("float64") / 60000, run.dir)
    dur = tb["durations"].iloc[0].to_dict()
    run.finish({"input": rel(CLEAN), "input_sha256": sha256_file(CLEAN), "trips": len(t), "days": len(tb["daily"]),
                "stations": len(tb["stations"]), **{k: (float(v) if isinstance(v, float) else int(v))
                                                    for k, v in dur.items()}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

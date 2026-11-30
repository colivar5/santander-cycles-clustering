import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import profiles  # noqa: E402


def trips():
    t = pd.DataFrame({
        "start_time": pd.to_datetime(["2025-01-06 08:10", "2025-01-06 08:20", "2025-01-07 17:00", "2025-01-11 12:00"]),
        "end_time": pd.to_datetime(["2025-01-06 08:30", "2025-01-06 08:40", "2025-01-07 17:20", "2025-01-11 12:30"]),
        "start_station_id": ["A", "A", "B", "A"], "end_station_id": ["B", "B", "A", "A"],
        "start_station_name": ["a", "a", "b", "a"], "end_station_name": ["b", "b", "a", "a"],
        "duration_ms": pd.array([20 * 60000, 20 * 60000, 20 * 60000, 30 * 60000], dtype="Int64"),
        "is_round_trip": [False, False, False, True]})
    return t


def test_features_are_shares_within_station():
    X, info = profiles.features(trips())
    assert list(X.index) == ["A", "B"] and X.shape[1] == 71
    assert X.loc["A", "dep_h08"] == 1.0          # A's two weekday departures are both at 8
    assert X.loc["B", "arr_h08"] == 1.0
    assert X.loc["A", "dep_sat"] == 1 / 3         # one of A's three departures is on Saturday
    assert X.loc["A", "round_trip_share"] == 1 / 3
    assert X.loc["A", "median_duration_min"] == 20.0
    assert np.isclose(X.loc["B", "log_dep_arr_ratio"], np.log(2 / 3))
    assert info["departures"].tolist() == [3, 1]


def test_relabel_by_size_makes_cluster_0_largest():
    assert profiles.relabel_by_size(np.array([5, 2, 2, 2, 5, 9])).tolist() == [1, 0, 0, 0, 1, 2]


def test_daily_cv_counts_active_days_with_no_departures_as_zero():
    cv = profiles.daily_cv(trips(), pd.Index(["A", "B"]))
    # A: departures 2 (6 Jan), 0 (7 Jan, arrival only), 1 (11 Jan) -> mean 1, std sqrt(2/3)
    assert np.isclose(cv["A"], np.sqrt(2 / 3))

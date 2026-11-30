import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import graph_describe as gd  # noqa: E402


def edges(rows):
    e = pd.DataFrame(rows, columns=["source", "target", "weight"])
    e["is_self_loop"] = e["source"] == e["target"]
    return e


E = edges([("a", "a", 5), ("a", "b", 3), ("b", "a", 1), ("b", "c", 2), ("c", "a", 4)])


def test_station_table_leaves_out_self_loops():
    t = gd.station_table(E)
    assert t.loc["a"].to_dict() == {"out_degree": 1, "in_degree": 2, "out_trips": 3, "in_trips": 5,
                                    "out_minus_in": -2, "round_trips": 5}
    assert t.loc["c", "round_trips"] == 0
    assert t["out_trips"].sum() == t["in_trips"].sum() == 10


def test_pagerank_uniform_on_a_symmetric_cycle():
    cyc = edges([("a", "b", 2), ("b", "c", 2), ("c", "a", 2)])
    np.testing.assert_allclose(gd.pagerank(cyc, ["a", "b", "c"]), [1 / 3] * 3, atol=1e-10)


def test_pagerank_sums_to_one_with_a_dangling_station():
    e = edges([("a", "b", 1), ("c", "b", 3), ("b", "b", 9)])  # b only has a self-loop out
    r = gd.pagerank(e, ["a", "b", "c"])
    assert r.sum() == pytest.approx(1.0)
    assert r[1] > r[0] and r[1] > r[2]
    assert r[0] == pytest.approx(r[2])


def test_pagerank_matches_a_dense_solve():
    r = gd.pagerank(E, ["a", "b", "c"])
    W = np.array([[0, 3, 0], [1, 0, 2], [4, 0, 0]], float)
    P = W / W.sum(1, keepdims=True)
    G = 0.85 * P + 0.15 / 3
    vals, vecs = np.linalg.eig(G.T)
    v = np.real(vecs[:, np.argmax(np.real(vals))])
    np.testing.assert_allclose(r, v / v.sum(), atol=1e-10)


def test_block_flows():
    blocks = pd.Series({"a": 0, "b": 0, "c": 1})
    f, per = gd.block_flows(E, blocks)
    got = {(r.from_block, r.to_block): r.trips for r in f.itertuples()}
    assert got == {(0, 0): 4, (0, 1): 2, (1, 0): 4}
    assert per.set_index("block").loc[0].to_dict() == pytest.approx(
        {"stations": 2, "trips_out": 6, "trips_in": 8, "trips_inside": 4, "out_minus_in": -2,
         "inside_share_of_out": 4 / 6})


def test_block_flows_refuses_a_station_without_block():
    with pytest.raises(SystemExit):
        gd.block_flows(E, pd.Series({"a": 0, "b": 0}))


def test_station_counts():
    e = edges([("a", "b", 1), ("b", "b", 1), ("c", "b", 1)])
    c = gd.station_counts(e, pd.DataFrame({"TerminalName": ["a", "b", "z"]}))
    assert c["stations_with_a_departure"] == 3 and c["stations_with_an_arrival"] == 1
    assert c["stations_with_both"] == 1
    assert c["bikepoint_stations_with_a_trip_in_2025"] == 2
    assert c["stations_with_a_trip_not_in_bikepoint_snapshot"] == 1

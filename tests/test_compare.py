import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import compare  # noqa: E402


def test_labelled_table_keeps_cluster_and_block_numbers():
    # first station is in cluster 2: renumbering by first appearance would call it row 0
    km = pd.Series([2, 2, 0, 1, 0], index=list("abcde"))
    sbm = pd.Series([1, 0, 0, 2, 2], index=list("abcde"))
    t = compare.labelled_table(km, sbm)
    assert list(t.index) == [0, 1, 2] and list(t.columns) == [0, 1, 2]
    assert t.loc[2, 1] == 1 and t.loc[2, 0] == 1
    assert t.loc[0, 0] == 1 and t.loc[0, 2] == 1 and t.loc[1, 2] == 1
    assert t.to_numpy().sum() == 5


def test_labelled_table_keeps_an_empty_row():
    km = pd.Series([0, 2], index=["a", "b"])
    sbm = pd.Series([0, 1], index=["a", "b"])
    t = compare.labelled_table(km, sbm)
    assert list(t.index) == [0, 1, 2] and t.loc[1].sum() == 0

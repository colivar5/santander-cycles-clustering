import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import silhouette  # noqa: E402


def test_nearest_other_cluster():
    Z = np.array([[0.0], [0.2], [5.0], [5.2], [2.4], [10.0], [10.2]])
    labels = np.array([0, 0, 1, 1, 0, 2, 2])
    near = silhouette.nearest_other(Z, labels)
    assert list(near) == [1, 1, 0, 0, 1, 1, 1]


def test_table_checks_against_profiles_silhouette():
    Z = pd.DataFrame({"PC1": [0.0, 0.2, 5.0, 5.2, 3.0]}, index=list("abcde"))
    facts = pd.DataFrame({"cluster": [0, 0, 1, 1, 0], "name": list("ABCDE")}, index=list("abcde"))
    from sklearn.metrics import silhouette_samples
    facts["silhouette"] = silhouette_samples(Z.to_numpy(), facts["cluster"].to_numpy())
    t = silhouette.table(Z, facts)
    assert t.loc[t["station_id"] == "e", "silhouette"].item() < 0
    assert t.loc[t["station_id"] == "e", "nearest_other_cluster"].item() == 1
    facts["silhouette"] = 0.0
    with pytest.raises(SystemExit):
        silhouette.table(Z, facts)

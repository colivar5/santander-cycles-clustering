import csv
import hashlib
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import basemap  # noqa: E402
import maps  # noqa: E402


def test_tile_xy_known_tile():
    # Waterloo area, as served by tile.openstreetmap.org at zoom 13
    assert basemap.tile_xy(-0.11, 51.50, 13) == (4093, 2724)


def test_tile_range_is_a_full_rectangle_rows_first():
    t = basemap.tile_range(-0.25, 51.44, 0.02, 51.56, 13)
    xs = sorted({x for x, _ in t}); ys = sorted({y for _, y in t})
    assert len(t) == len(xs) * len(ys)
    assert t[0] == (xs[0], ys[0]) and t[1] == (xs[1], ys[0])


def test_mercator_matches_tile_bounds():
    x, y = basemap.tile_xy(-0.11, 51.50, 13)
    w, s, e, n = maps.tile_bounds(x, y, 13)
    px, py = maps.mercator(-0.11, 51.50)
    assert w <= px <= e and s <= py <= n


def test_tile_bounds_cover_the_world_at_zoom_0():
    w, s, e, n = maps.tile_bounds(0, 0, 0)
    assert w == pytest.approx(-math.pi * maps.R) and e == pytest.approx(math.pi * maps.R)
    assert s == pytest.approx(-math.pi * maps.R) and n == pytest.approx(math.pi * maps.R)


def make_tiles(tmp_path, monkeypatch, tamper=False):
    import matplotlib.image as mpimg
    folder = tmp_path / "data" / "external" / "basemap" / "t"
    folder.mkdir(parents=True)
    monkeypatch.setattr(maps, "rel", lambda p: str(Path(p).relative_to(tmp_path)))
    rows = []
    for x in (10, 11):
        for y in (20, 21):
            name = f"{x}_{y}.png"
            img = np.zeros((256, 256, 3), dtype=np.float32)
            img[..., 0] = (x - 10) * 0.5 + 0.25
            img[..., 1] = (y - 20) * 0.5 + 0.25
            mpimg.imsave(folder / name, img)
            rows.append({"file": name, "url": f"https://t/5/{x}/{y}.png", "size_bytes": 1,
                         "sha256": hashlib.sha256((folder / name).read_bytes()).hexdigest(), "retrieved_at_utc": "x"})
    if tamper:
        rows[0]["sha256"] = "0" * 64
    with open(folder / "manifest.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader(); w.writerows(rows)
    sources = tmp_path / "SOURCES.csv"
    with open(sources, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file", "sha256"], lineterminator="\n")
        w.writeheader()
        w.writerow({"file": str((folder / "manifest.csv").relative_to(tmp_path)),
                    "sha256": hashlib.sha256((folder / "manifest.csv").read_bytes()).hexdigest()})
    return folder, sources


def test_stitch_places_tiles_and_extent(tmp_path, monkeypatch):
    folder, sources = make_tiles(tmp_path, monkeypatch)
    rows = maps.check_tiles(folder, sources)
    img, (left, right, bottom, top) = maps.stitch(folder, rows)
    assert img.shape[:2] == (512, 512)
    assert img[0, 0, 0] == pytest.approx(0.25, abs=0.01) and img[0, 300, 0] == pytest.approx(0.75, abs=0.01)
    assert img[300, 0, 1] == pytest.approx(0.75, abs=0.01)
    w, s, e, n = maps.tile_bounds(10, 20, 5)
    assert left == pytest.approx(w) and top == pytest.approx(n)
    assert right - left == pytest.approx(2 * (e - w))


def test_check_tiles_refuses_a_tile_not_matching_its_manifest(tmp_path, monkeypatch):
    folder, sources = make_tiles(tmp_path, monkeypatch, tamper=True)
    with pytest.raises(SystemExit):
        maps.check_tiles(folder, sources)


def test_check_tiles_refuses_an_unrecorded_manifest(tmp_path, monkeypatch):
    folder, sources = make_tiles(tmp_path, monkeypatch)
    sources.write_text("file,sha256\n")
    with pytest.raises(SystemExit):
        maps.check_tiles(folder, sources)


def test_place_labels_keeps_close_labels_apart():
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    ax.set_xlim(0, 100); ax.set_ylim(0, 100)
    pts = pd.DataFrame({"x": [50, 50.5, 51], "y": [50, 50.2, 50.4]})
    maps.place_labels(ax, pts, ["first station", "second station", "third station"])
    offsets = [a.xyann for a in ax.texts]
    assert len(set(offsets)) == 3
    plt.close(fig)


def test_greyscale_uses_luminance_weights():
    img = np.zeros((1, 3, 4), dtype=float)
    img[0, 0, :3] = [1, 0, 0]; img[0, 1, :3] = [0, 1, 0]; img[0, 2, :3] = [1, 1, 1]
    g = maps.greyscale(img)
    assert g.shape == (1, 3)
    assert g[0, 0] == pytest.approx(0.299) and g[0, 1] == pytest.approx(0.587) and g[0, 2] == pytest.approx(1.0)

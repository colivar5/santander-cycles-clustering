"""Build the submission ZIP (brief §5): the committed code and notes plus the run records of record.

    python src/make_zip.py

Contents:
- every file git tracks at HEAD (code, tests, notes, README, manifests,
  the BikePoint snapshot); refused if tracked files have uncommitted changes;
- the latest finished run folder of each stage in ``RUN_STAGES`` from
  ``output/runs/`` (for ``sbm``: the latest main run and the latest fixed-K run);
- ``logs/runs.csv``;
- ``ZIP_MANIFEST.csv`` inside the ZIP: every file with its size and SHA-256.
Not included: ``data/raw/`` trip files (``src/download.py`` fetches them) and
``data/interim/`` (rebuilt by the stages).

Writes ``dist/santander-cycles-clustering_<UTC>.zip`` (a new file; nothing is
replaced) and stops if it is larger than 25 MB.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import LOGS, ROOT, RUNS, latest_run, rel, utc_stamp, write_with  # noqa: E402

RUN_STAGES = ["download", "load", "clean", "bikepoint", "describe", "profiles", "silhouette", "graph",
              "sbm_compare", "sbm_coassign", "compare", "graph_describe", "maps"]
LIMIT = 25 * 1024 * 1024
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def tracked_files() -> list[Path]:
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                           capture_output=True, text=True, check=True).stdout.strip()
    if dirty:
        raise SystemExit(f"tracked files have uncommitted changes; commit first:\n{dirty}")
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return [ROOT / p for p in out.decode().split("\0") if p]


def run_folders() -> list[Path]:
    dirs = [latest_run(s) for s in RUN_STAGES]
    dirs += [latest_run("sbm", mode="main"), latest_run("sbm", mode="fixed_k")]
    return sorted(dirs)


def collect() -> list[Path]:
    files = tracked_files()
    for d in run_folders():
        files += sorted(p for p in d.rglob("*") if p.is_file())
    if (LOGS / "runs.csv").is_file():
        files.append(LOGS / "runs.csv")
    return sorted(set(files))


def build(files: list[Path], dest: Path) -> list[dict]:
    rows = []
    for p in files:
        data = p.read_bytes()
        rows.append({"file": rel(p), "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["file", "size_bytes", "sha256"], lineterminator="\n")
    w.writeheader(); w.writerows(rows)

    def write(tmp: Path) -> None:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for r, p in zip(rows, files):
                info = zipfile.ZipInfo(f"santander-cycles-clustering/{r['file']}", FIXED_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, p.read_bytes())
            info = zipfile.ZipInfo("santander-cycles-clustering/ZIP_MANIFEST.csv", FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, buf.getvalue())

    write_with(dest, write)
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args(argv)
    files = collect()
    dest = ROOT / "dist" / f"santander-cycles-clustering_{utc_stamp()}.zip"
    rows = build(files, dest)
    size = dest.stat().st_size
    print(f"{len(rows)} files, {sum(r['size_bytes'] for r in rows) / 1e6:.1f} MB before compression, "
          f"ZIP {size / 1e6:.2f} MB: {rel(dest)}")
    for d in run_folders():
        print(f"  run folder included: {rel(d)}")
    if size > LIMIT:
        raise SystemExit(f"ZIP is {size / 1e6:.1f} MB, over the 25 MB limit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

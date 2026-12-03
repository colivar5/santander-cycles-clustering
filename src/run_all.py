"""Run every stage in order, each in its own process, stopping at the first failure.

    python src/run_all.py                  # all stages
    python src/run_all.py --from <stage>   # from this stage onwards

Output of each run goes to the terminal and to ``output/run_all/<UTC stamp>.log``.

Every stage runs on this script's Python (env_311) except ``sbm`` and
``sbm_fixed`` (both ``src/sbm.py``), which run on the Python that has
graph-tool (decision D23): ``SBM_PYTHON`` below, or the ``SBM_PYTHON``
environment variable if set. ``sbm_fixed`` is the fixed-K fit of
notes/graph-and-sbm.md G7, with the K and model written there.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUTPUT, ROOT, rel, utc_stamp  # noqa: E402

BIKEPOINT_SNAPSHOT = "data/external/bikepoint/BikePoint_20261122T125026Z.json"
FIXED_K = "3"
FIXED_K_DEG_CORR = "no"
STAGES = {  # stage: (script in src/, arguments)
    "download": ("download", []),
    "load": ("load", []),
    "clean": ("clean", []),
    "bikepoint": ("bikepoint", ["--file", BIKEPOINT_SNAPSHOT]),
    "describe": ("describe", []),
    "profiles": ("profiles", []),
    "silhouette": ("silhouette", []),
    "graph": ("graph", []),
    "sbm": ("sbm", []),
    "sbm_compare": ("sbm_compare", []),
    "sbm_coassign": ("sbm_coassign", []),
    "sbm_fixed": ("sbm", ["--fixed-k", FIXED_K, "--deg-corr", FIXED_K_DEG_CORR]),
    "compare": ("compare", []),
    "graph_describe": ("graph_describe", []),
    "maps": ("maps", []),
}
SBM_PYTHON = "/opt/homebrew/opt/python@3.15/bin/python3.15"


def interpreter(script: str) -> str:
    return os.environ.get("SBM_PYTHON", SBM_PYTHON) if script == "sbm" else sys.executable


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    names = list(STAGES)
    ap.add_argument("--from", dest="start", choices=names, default=names[0])
    args = ap.parse_args(argv)
    stages = names[names.index(args.start):]

    log_dir = OUTPUT / "run_all"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{utc_stamp()}.log"
    with open(log_path, "x") as log:
        for stage in stages:
            header = f"=== {stage} ===\n"
            print(header, end="")
            log.write(header)
            script, stage_args = STAGES[stage]
            proc = subprocess.Popen([interpreter(script), str(ROOT / "src" / f"{script}.py"), *stage_args], cwd=ROOT,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    env={**os.environ, "PYTHONUNBUFFERED": "1"})
            for line in proc.stdout:
                print(line, end="")
                log.write(line)
            code = proc.wait()
            if code != 0:
                msg = f"FAILED {stage} (exit {code}); stopping. Log: {rel(log_path)}\n"
                print(msg, end="")
                log.write(msg)
                return code
        msg = f"all {len(stages)} stage(s) done. Log: {rel(log_path)}\n"
        print(msg, end="")
        log.write(msg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

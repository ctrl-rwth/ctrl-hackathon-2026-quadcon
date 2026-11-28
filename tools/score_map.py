#!/usr/bin/env python3
"""Score a map built from a SIMULATED drive against the simulator's truth.

    python tools/score_map.py out/nav/default/teach --site default

Prints how far the map's path is from the true one (after one rotation and one shift) and
which share of the grid's occupied cells lie within 0.2 m of a true obstacle.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sim import generate, score  # noqa: E402
from ssp.mapping import Map  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run", help="folder of tools/sim_teach.py")
    ap.add_argument("--map", help="default: <run>/map")
    ap.add_argument("--site", default="default")
    a = ap.parse_args()
    built = Map.load(a.map or Path(a.run) / "map")
    frame, fit = score.map_frame(built, a.run)
    out = {"map": a.map or str(Path(a.run) / "map"), **fit, "grid": score.grid_score(built, generate.get_site(a.site), frame),
           "end_to_start_m": built.meta.get("end_to_start_m"), "rotation_from": built.meta.get("rotation_from")}
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Score tools/localize_run.py on a SIMULATED drive against the simulator's truth.

    python tools/score_localization.py out/nav/default/drive2 --teach out/nav/default/teach

--teach is the drive the map was built from: its true path fixes where the map lies in the
world (one rotation and one shift). The errors therefore include the map's own distortion.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sim import score  # noqa: E402
from ssp.mapping import Map  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run", help="the drive that was localised (folder of tools/sim_teach.py)")
    ap.add_argument("--teach", required=True, help="the drive the map was built from")
    ap.add_argument("--map", help="default: <teach>/map")
    ap.add_argument("--csv", help="default: <run>/localization.csv")
    a = ap.parse_args()
    built = Map.load(a.map or Path(a.teach) / "map")
    frame, fit = score.map_frame(built, a.teach)
    result = score.localization_score(a.csv or Path(a.run) / "localization.csv", a.run, frame)
    print(json.dumps({"map_distortion_m": fit["trajectory_error_m"], **result}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

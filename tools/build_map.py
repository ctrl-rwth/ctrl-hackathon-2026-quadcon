#!/usr/bin/env python3
"""Build the map of one recorded drive: trajectory, point map, occupancy grid, picture.

    python tools/build_map.py out/bag/<name>                 # -> out/bag/<name>/map/
    python tools/build_map.py out/bag/<name> --end 18 --out out/bag/<name>/map_first_half

Input: a folder from tools/extract_frames.py (real bag) or from the simulator's recorder
(tools/sim_teach.py): clouds.csv, cloud/*.npy with a time per point, and imu.csv if there is one.
Output: points.npy, grid.npz, meta.json (start pose, LiDAR height, what was used),
trajectory.csv, top_view.png. Method and limits: ssp/mapping.py. Nothing here knows the truth.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp import mapping  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run", help="folder of an extracted or simulated drive")
    ap.add_argument("--out", help="default: <run>/map")
    ap.add_argument("--start", type=float, help="use only scans from this many seconds after the first")
    ap.add_argument("--end", type=float, help="... and before this many seconds")
    ap.add_argument("--lidar-height", type=float, help="metres; only needed if the first scan does not show the floor")
    ap.add_argument("--no-imu", action="store_true", help="ignore imu.csv: turn guessed from the last scan, as plain KISS-ICP does")
    a = ap.parse_args()
    run = mapping.Run.load(a.run, a.start, a.end)
    if a.no_imu:
        run.imu = None
    t0 = time.perf_counter()
    built = mapping.build(run, a.lidar_height)
    built.meta.update(seconds=round(time.perf_counter() - t0, 1), window_s=[a.start, a.end])
    out = built.save(a.out or Path(a.run) / "map")
    keep = ("source", "scans", "duration_s", "path_m", "end_to_start_m", "rotation_from", "imu_gravity_from", "lidar_height_seen_m",
            "grid_scans_without_floor", "seconds")
    print(json.dumps({"map": str(out), "points": len(built.points), "lidar_height_m": round(built.lidar_height_m, 3),
                      **{k: built.meta[k] for k in keep}}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

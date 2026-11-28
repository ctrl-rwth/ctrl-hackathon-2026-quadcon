#!/usr/bin/env python3
"""KISS-ICP over the clouds of an extracted bag or a simulated run.

    python tools/run_odometry.py out/bag/<name> [--no-deskew] [--max-range 20]

Reads <folder>/cloud/*.npy and clouds.csv, writes into <folder>/odometry/:
    trajectory.csv    stamp, x y z, yaw and the 3x4 pose of the LiDAR in the first LiDAR frame
    map_top.png       top view of all deskewed scans with the path (green dot start, red dot end)
    summary.json      path length, total rotation, end-to-start distance, map sharpness, run time
If the folder has poses.csv (simulator ground truth) the summary also holds the absolute
trajectory error after rigid 2D alignment and the final drift.

Map sharpness: the number of 5 cm cells that the accumulated scans occupy. The same walls drawn
twice, or smeared, occupy more cells, so for the same data a smaller number means a more
consistent map. It compares two runs on the same clouds; it is not an error in metres.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp import odometry  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    ap.add_argument("--no-deskew", action="store_true")
    ap.add_argument("--max-range", type=float, default=20.0)
    ap.add_argument("--min-ring", type=int, default=0, help="leave out LiDAR rings below this index")
    ap.add_argument("--out", default="odometry")
    a = ap.parse_args()
    root = Path(a.folder)
    rows = list(csv.DictReader(open(root / "clouds.csv", encoding="utf-8")))
    files = [root / "cloud" / f"{r['cloud']}.npy" for r in rows]
    stamps = [float(r["stamp"]) for r in rows]
    out = root / a.out
    out.mkdir(exist_ok=True)

    t0 = time.perf_counter()
    traj, world = odometry.run_kiss_icp(files, stamps, max_range=a.max_range, deskew=not a.no_deskew, keep_points=True,
                                        min_ring=a.min_ring)
    seconds = time.perf_counter() - t0
    traj.save(out / "trajectory.csv")
    cv2.imwrite(str(out / "map_top.png"), odometry.top_view(world, traj))
    xyz = traj.xyz
    summary = {"scans": len(files), "duration_s": stamps[-1] - stamps[0], "deskew": not a.no_deskew,
               "path_length_m": traj.path_length(), "total_rotation_deg": float(np.degrees(traj.total_rotation())),
               "end_to_start_m": float(np.linalg.norm(xyz[-1] - xyz[0])),
               "z_range_m": [float(xyz[:, 2].min()), float(xyz[:, 2].max())],
               "largest_step_m": float(np.linalg.norm(np.diff(xyz, axis=0), axis=1).max()),
               "occupied_5cm_cells": int(len(np.unique(np.floor(np.concatenate(world) / 0.05).astype(np.int32), axis=0))),
               "points_in_map": int(sum(len(w) for w in world)),
               "run_time_s": seconds, "scans_per_second": len(files) / seconds}
    truth_file = root / "poses.csv"
    if truth_file.is_file():
        truth = {r["cloud"]: (float(r["x"]), float(r["y"])) for r in csv.DictReader(open(truth_file, encoding="utf-8"))}
        start_xy = np.array([truth[r["cloud"]] for r in rows])
        # poses.csv holds the pose at the START of each scan; the end of scan k is the start of
        # scan k+1. A deskewed estimate belongs to the end of its scan, a raw one to its middle.
        if a.no_deskew:
            t_xy, est_xy = (start_xy[:-1] + start_xy[1:]) / 2, xyz[:-1, :2]
        else:
            t_xy, est_xy = start_xy[1:], xyz[:-1, :2]
        _, err = odometry.align_2d(est_xy, t_xy)
        est_rel = np.linalg.norm(est_xy[-1] - est_xy[0])
        true_rel = np.linalg.norm(t_xy[-1] - t_xy[0])
        summary.update(ate_rmse_m=float(np.sqrt((err ** 2).mean())), ate_max_m=float(err.max()),
                       true_path_length_m=float(np.linalg.norm(np.diff(t_xy, axis=0), axis=1).sum()),
                       final_drift_m=float(abs(est_rel - true_rel)))
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

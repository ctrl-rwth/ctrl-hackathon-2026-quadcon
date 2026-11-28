#!/usr/bin/env python3
"""Localise a recorded drive in a map that was built before, scan by scan.

    python tools/localize_run.py out/nav/default/drive2 --map out/nav/default/teach/map
    python tools/localize_run.py out/bag/<name> --map out/bag/<name>/map_first_half --start 18.2 --start-pose map-end

Input: a folder like the one tools/build_map.py takes (clouds, per-point times, IMU), and a map
folder. The map is not changed. Output: <run>/localization.csv with one row per scan (pose,
VALID or not and why, inlier share, mean residual, runtime) and a summary on the screen.
Method and limits: ssp/localize.py. Nothing here knows the truth.

The start pose (where the LiDAR is at the first scan used) comes from config/nav.yaml,
`localisation.start_pose`; --start-pose overrides it for one run:
    map-start   where the map's drive started (the robot is put on the same spot)
    map-end     where the map's drive ended (for localising the second half of the same recording)
    X Y YAW     metres and degrees in the map frame
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp import localize, mapping, navconfig  # noqa: E402

FIELDS = ("scan", "stamp", "x", "y", "yaw", "valid", "why", "inlier_share", "mean_residual_m", "points", "jump_m", "jump_deg",
          "runtime_ms", "rotation_from", "searching", "age_s")


def localise(run: mapping.Run, built: mapping.Map, pose: np.ndarray, limits: localize.Limits | None = None) -> list[dict]:
    loc = localize.Localizer.from_map(built, pose, run.imu, limits)
    rows = []
    for scan in run.scans():
        f = loc.update(scan.xyz, scan.t)
        rows.append({"scan": scan.name, "stamp": f"{f.stamp:.6f}", "x": f"{f.x:.4f}", "y": f"{f.y:.4f}", "yaw": f"{f.yaw:.5f}",
                     "valid": int(f.valid), "why": f.why, "inlier_share": f"{f.inlier_share:.4f}",
                     "mean_residual_m": f"{f.mean_residual_m:.4f}", "points": f.n_points, "jump_m": f"{f.jump_m:.4f}",
                     "jump_deg": f"{f.jump_deg:.3f}", "runtime_ms": f"{f.runtime_ms:.2f}", "rotation_from": f.rotation_from,
                     "searching": int(f.searching), "age_s": f"{f.age_s:.3f}"})
    return rows


def summary(rows: list[dict]) -> dict:
    col = lambda k: np.array([float(r[k]) for r in rows])
    valid = col("valid") > 0
    ms, inl, res = col("runtime_ms"), col("inlier_share"), col("mean_residual_m")
    reasons: dict[str, int] = {}
    for r in rows:
        if not int(r["valid"]):
            key = r["why"].split(":")[0]
            key = "too few inliers" if "matches the map" in key else "inliers too far off" if "off on average" in key else \
                "too far from the guess" if "from the guess" in key else key
            reasons[key] = reasons.get(key, 0) + 1
    pct = lambda v, q: float(np.nanpercentile(v, q)) if len(v) else float("nan")
    return {"scans": len(rows), "valid": int(valid.sum()), "invalid": int((~valid).sum()),
            "invalid_share": float((~valid).mean()) if len(rows) else 0.0, "invalid_because": reasons,
            "inlier_share": {"median": pct(inl, 50), "5th_percentile": pct(inl, 5), "min": pct(inl, 0)},
            "mean_residual_m": {"median": pct(res, 50), "95th_percentile": pct(res, 95), "max": pct(res, 100)},
            "jump_of_valid_fixes": {"m_95th": pct(col("jump_m")[valid], 95), "m_max": pct(col("jump_m")[valid], 100),
                                    "deg_95th": pct(col("jump_deg")[valid], 95), "deg_max": pct(col("jump_deg")[valid], 100)},
            "runtime_ms": {"mean": float(ms.mean()), "median": pct(ms, 50), "95th_percentile": pct(ms, 95), "max": pct(ms, 100)},
            "rotation_from": {k: sum(r["rotation_from"] == k for r in rows) for k in sorted({r["rotation_from"] for r in rows})}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run")
    ap.add_argument("--map", required=True, help="folder written by tools/build_map.py")
    ap.add_argument("--start", type=float, help="use only scans from this many seconds after the run's first")
    ap.add_argument("--end", type=float)
    ap.add_argument("--config", default=str(navconfig.DEFAULT_PATH), help="settings file (default: config/nav.yaml)")
    ap.add_argument("--start-pose", nargs="+", metavar="SPEC", help="default: localisation.start_pose of the settings file")
    ap.add_argument("--no-imu", action="store_true")
    ap.add_argument("--out", help="default: <run>/localization.csv")
    a = ap.parse_args()
    built = mapping.Map.load(a.map)
    run = mapping.Run.load(a.run, a.start, a.end)
    if a.no_imu:
        run.imu = None
    spec = a.start_pose if a.start_pose else navconfig.load(a.config)["localisation"]["start_pose"]
    rows = localise(run, built, localize.start_pose(spec, built))
    out = Path(a.out) if a.out else Path(a.run) / "localization.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(json.dumps({"csv": str(out), "map": a.map, "start_pose": spec, **summary(rows)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

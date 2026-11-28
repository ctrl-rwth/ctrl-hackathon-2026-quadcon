#!/usr/bin/env python3
"""Run the scripted patrol in the MuJoCo mock site and record the sensors.

    python tools/sim_tour.py out/sim/run [--camera-hz 2] [--lidar-hz 2] [--lidar 1615|5515]

Writes rgb/, depth/, cloud/, frames.csv, meta.json, ground_truth.json (layout: sim/recorder.py),
a top view with the driven path, and prints which ladders' ArUco tags were seen.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "egl")          # off-screen rendering without a window
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402

from sim.recorder import Recorder  # noqa: E402
from sim.robot import SimRobot  # noqa: E402
from sim.tour import DT, patrol  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir")
    ap.add_argument("--camera-hz", type=float, default=2.0)
    ap.add_argument("--lidar-hz", type=float, default=2.0, help="0 = no point clouds")
    ap.add_argument("--lidar", choices=("1615", "5515"), default="1615",
                    help="Helios-32 variant (vertical FOV). CONFIRM on the robot")
    a = ap.parse_args()

    robot = SimRobot(lidar_variant=a.lidar)
    rec = Recorder(robot, Path(a.out_dir), a.lidar)
    cam_every = max(1, round(1 / (a.camera_hz * DT)))
    lidar_every = max(1, round(1 / (a.lidar_hz * DT))) if a.lidar_hz > 0 else 0
    tick, path = 0, []

    def on_tick(note: str) -> None:
        nonlocal tick
        tick += 1
        path.append((robot.pose.x, robot.pose.y))
        if note or tick % cam_every == 0:
            want_cloud = lidar_every and (note or tick % lidar_every == 0)
            rec.save(robot.capture(), robot.lidar_scan() if want_cloud else None, note)

    visits = patrol(robot, on_tick)
    rec.close()

    # Top view with the path: metres -> pixels through the overview camera (looks straight down).
    top = cv2.cvtColor(robot.overview(1600, 1000), cv2.COLOR_RGB2BGR)
    cam = robot.model.camera("overview")
    f = 500 / math.tan(math.radians(float(cam.fovy[0]) / 2))
    px = lambda x, y: (int(800 + f * (x - cam.pos[0]) / cam.pos[2]), int(500 - f * (y - cam.pos[1]) / cam.pos[2]))
    for p, q in zip(path, path[1:]):
        cv2.line(top, px(*p), px(*q), (40, 170, 60), 2, cv2.LINE_AA)
    cv2.imwrite(str(Path(a.out_dir) / "tour_top_view.png"), top)

    report = []
    for lad, v in zip(sorted(robot.site.ladders, key=lambda l: l.ladder_id),
                      sorted(visits, key=lambda v: v["ladder_id"])):
        frames = rec.sightings.get(lad.aruco_id, [])
        report.append({**v, "state": lad.state, "aruco_id": lad.aruco_id, "frames_with_tag": len(frames)})
        print(f"{lad.ladder_id}  tag {lad.aruco_id}  {'seen in ' + str(len(frames)) + ' frames' if frames else 'NOT SEEN':20s}"
              f"  standoff {v.get('standoff_m', '-')} m  [{lad.state}]")
    (Path(a.out_dir) / "tour_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    missed = [r["ladder_id"] for r in report if not r["frames_with_tag"]]
    print(f"\n{len(report) - len(missed)}/{len(report)} ladders seen, {tick * DT:.0f} s simulated, "
          f"{len(path) and sum(((p[0]-q[0])**2 + (p[1]-q[1])**2) ** 0.5 for p, q in zip(path, path[1:])):.1f} m driven -> {a.out_dir}")
    robot.close()
    return 1 if missed else 0


if __name__ == "__main__":
    raise SystemExit(main())

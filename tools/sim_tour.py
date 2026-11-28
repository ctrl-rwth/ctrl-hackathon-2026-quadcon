#!/usr/bin/env python3
"""Run the scripted patrol in the MuJoCo mock site and record the sensors.

    python tools/sim_tour.py out/sim/run [--camera-hz 2] [--no-lidar] [--no-labels]

The folder has the same layout as an extracted bag (tools/extract_frames.py), plus the
simulator's ground truth (sim/recorder.py). Also writes a top view with the driven path and
prints, per ladder, in how many frames it was in view. Sensor preset: SSP_SIM_SENSORS=bag|sheet.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")          # off-screen rendering without a window
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402

from sim.recorder import Recorder  # noqa: E402
from sim.robot import SimRobot  # noqa: E402
from sim.tour import DT, patrol  # noqa: E402

IN_VIEW_PIXELS = 1500      # a ladder counts as "in view" when at least this many of its pixels are in the image


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir")
    ap.add_argument("--camera-hz", type=float, default=2.0, help="camera frames kept per second (real camera: 30)")
    ap.add_argument("--no-lidar", action="store_true", help="skip the point clouds (10 Hz, about 0.8 MB each)")
    ap.add_argument("--no-labels", action="store_true", help="skip the per-pixel ground-truth label images")
    a = ap.parse_args()

    robot = SimRobot()
    out = Path(a.out_dir)
    rec = Recorder(robot, out, labels=not a.no_labels)
    cam_every = max(1, round(1 / (a.camera_hz * DT)))
    tick, path = 0, []

    def on_tick(note: str) -> None:
        nonlocal tick
        tick += 1
        path.append((robot.pose.x, robot.pose.y))
        rec.tick(note, camera=bool(note) or tick % cam_every == 0, lidar=not a.no_lidar)

    visits = patrol(robot, on_tick)
    rec.close()

    # Top view with the path: metres -> pixels through the overview camera (looks straight down).
    top = cv2.cvtColor(robot.overview(1600, 1000), cv2.COLOR_RGB2BGR)
    cam = robot.model.camera("overview")
    f = 500 / math.tan(math.radians(float(cam.fovy[0]) / 2))
    px = lambda x, y: (int(800 + f * (x - cam.pos[0]) / cam.pos[2]), int(500 - f * (y - cam.pos[1]) / cam.pos[2]))
    for p, q in zip(path, path[1:]):
        cv2.line(top, px(*p), px(*q), (40, 170, 60), 2, cv2.LINE_AA)
    cv2.imwrite(str(out / "tour_top_view.png"), top)

    in_view: dict[str, int] = {}
    truth_file = out / "truth" / "frames.csv"
    if truth_file.is_file() and not a.no_labels:
        for row in csv.DictReader(open(truth_file, encoding="utf-8")):
            for item in row["ladder_pixels"].split():
                ladder_id, pixels = item.split(":")
                if int(pixels) >= IN_VIEW_PIXELS:
                    in_view[ladder_id] = in_view.get(ladder_id, 0) + 1
    report = []
    by_id = {v["ladder_id"]: v for v in visits}
    for lad in sorted(robot.site.ladders, key=lambda l: l.ladder_id):
        v = by_id.get(lad.ladder_id, {})
        n = in_view.get(lad.ladder_id, 0)
        report.append({**v, "ladder_id": lad.ladder_id, "state": lad.state, "frames_in_view": n})
        print(f"{lad.ladder_id:4s} in view in {n:3d} frames   standoff {v.get('standoff_m', '-')} m   [{lad.state}]")
    (out / "tour_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    length = sum(math.hypot(p[0] - q[0], p[1] - q[1]) for p, q in zip(path, path[1:]))
    unreached = [r["ladder_id"] for r in report if not r.get("reached")]
    print(f"\n{len(report) - len(unreached)}/{len(report)} ladders reached, {tick * DT:.0f} s simulated, {length:.1f} m driven, "
          f"sensor preset '{robot.sensors.name}' -> {out}")
    robot.close()
    return 1 if unreached else 0


if __name__ == "__main__":
    raise SystemExit(main())

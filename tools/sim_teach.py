#!/usr/bin/env python3
"""The teleoperator's stand-in: drive a tour of a simulated site and record LiDAR and IMU.

    python tools/sim_teach.py out/nav/default/teach --site default

On the real robot a person does this with a joystick. Like that person, this script can see:
it uses the site's floor plan and the simulator's true pose to drive. Nothing that comes after
it (tools/build_map.py, the localiser, the mission) is given either.

The tour: points spread over the free floor, nearest first, with a full turn at each one (so
that the cameras see every wall once), then back to the start. Output: the same folder layout
as tools/extract_frames.py (clouds.csv, cloud/, imu.csv) plus poses.csv with the TRUE pose of
the LiDAR at the start of every scan, for scoring only.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "egl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sim import generate, mission, nav  # noqa: E402
from sim.adapters import SimBase  # noqa: E402
from sim.recorder import Recorder  # noqa: E402
from sim.robot import SimRobot  # noqa: E402

TURN_STEPS = 6               # the full turn at each point is made in this many parts


def record(out: Path, site_name: str = "default", seed: int = 0, turns: bool = True) -> dict:
    """Drive the tour of `site_name` and record it into `out`. Returns what teach.json holds."""
    out = Path(out)
    site = generate.get_site(site_name)
    cfg = mission.MissionConfig()
    robot = SimRobot(site=site, seed=seed, build_dir=out / "sim_build")
    rec = Recorder(robot, out, labels=False)
    base = SimBase(robot)
    tick = lambda: rec.tick(camera=False, lidar=True)
    grid = nav.Grid(site, cfg.teach_inflate_m)                          # wide berth: the nose stays off the walls
    navi = mission.Navigator(robot, base, grid, cfg, on_tick=tick)
    tight = mission.Navigator(robot, base, nav.Grid(site, cfg.plan_inflate_m), cfg, on_tick=tick)   # through narrow doors
    start = (robot.pose.x, robot.pose.y, robot.pose.yaw)
    navi.settle(5)                                         # stand for a moment: the map's frame is fixed by the first scan
    points = mission.survey_points(grid, start[:2], cfg.survey_spacing_m)
    reached = 0
    for x, y in points:
        if not (navi.go_to(x, y) or tight.go_to(x, y)):
            continue
        reached += 1
        if turns:
            yaw0 = robot.pose.yaw
            for k in range(1, TURN_STEPS + 1):
                navi.turn_to(yaw0 + k * 2 * math.pi / TURN_STEPS)
    navi.go_to(*start[:2], yaw=start[2]) or tight.go_to(*start[:2], yaw=start[2])
    navi.settle(5)
    rec.close()
    info = {"site": site_name, "seed": seed, "points": len(points), "points_reached": reached, "seconds": robot.time,
            "driver": "scripted, with the true pose and the floor plan (stands in for a person with a joystick)"}
    (out / "teach.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    robot.close()
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir")
    ap.add_argument("--site", default="default")
    ap.add_argument("--seed", type=int, default=0, help="sensor noise")
    ap.add_argument("--no-turns", action="store_true", help="do not turn around at the tour's points")
    a = ap.parse_args()
    print(json.dumps(record(Path(a.out_dir), a.site, a.seed, not a.no_turns)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

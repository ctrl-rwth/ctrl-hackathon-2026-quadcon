#!/usr/bin/env python3
"""Teach a route, build a map from the LiDAR, replay the route on that map (simulation).

    python tools/teach_and_replay.py out/sim/teach [--site default]

1. teach    the robot is driven along a route (here: the survey route, standing in for a
            teleoperated tour) while the LiDAR is recorded at 10 Hz
2. odometry KISS-ICP on the recorded clouds; compared with the simulator's true poses
3. map      2D occupancy grid from the clouds and the ESTIMATED poses (ssp/gridmap.py);
            compared with the true floor plan
4. taught waypoints: one every metre along the estimated path
5. replay   a fresh robot plans with A* on the built map and drives waypoint to waypoint with
            the go-to-goal law of sim/mission.py (speed limits, watchdog, obstacle stop)

What this does not test: localisation during the replay. The replaying robot knows its true
pose; on the real robot the pose would come from odometry against the map and would drift.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "cgl" if sys.platform == "darwin" else "egl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from sim import generate, mission, nav, scene  # noqa: E402
from sim.adapters import SimBase  # noqa: E402
from sim.recorder import Recorder  # noqa: E402
from sim.robot import SimRobot  # noqa: E402
from ssp import gridmap, odometry  # noqa: E402

WAYPOINT_EVERY_M = 1.0
REACHED_M = 0.20
ROBOT_INFLATE_M = 0.5


class BuiltGrid:
    """ssp.gridmap behind the small interface the Navigator expects from a grid."""

    def __init__(self, grid: gridmap.GridMap, inflate_m: float):
        self.grid, self.blocked = grid, grid.blocked(inflate_m)
        self.shape = self.blocked.shape

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return self.grid.index(x, y)

    def plan(self, start, goal):
        path = gridmap.plan(self.grid, self.blocked, start, goal)
        return gridmap.shorten(self.grid, self.blocked, path) if path else None

    def line_free(self, a, b) -> bool:
        return gridmap.line_free(self.grid, self.blocked, a, b)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir")
    ap.add_argument("--site", default="default")
    a = ap.parse_args()
    out = Path(a.out_dir)
    site = generate.get_site(a.site)
    cfg = mission.MissionConfig()

    # 1. teach ------------------------------------------------------------------------------
    robot = SimRobot(site=site, build_dir=out / "sim_build")
    rec = Recorder(robot, out, labels=False)
    base = SimBase(robot)
    plan_grid = nav.Grid(site, cfg.plan_inflate_m)
    navi = mission.Navigator(robot, base, plan_grid, cfg, on_tick=lambda: rec.tick(camera=False, lidar=True))
    start = (robot.pose.x, robot.pose.y, robot.pose.yaw)
    route = mission.survey_points(plan_grid, start[:2], cfg.survey_spacing_m)
    for x, y in route:
        navi.go_to(x, y)
    navi.go_to(*start[:2], yaw=start[2])
    rec.close()
    robot.close()

    # 2. odometry -----------------------------------------------------------------------------
    rows = list(csv.DictReader(open(out / "clouds.csv", encoding="utf-8")))
    files = [out / "cloud" / f"{r['cloud']}.npy" for r in rows]
    traj, _ = odometry.run_kiss_icp(files, [float(r["stamp"]) for r in rows])
    truth = np.array([[float(r["x"]), float(r["y"]), float(r["yaw"])] for r in csv.DictReader(open(out / "poses.csv", encoding="utf-8"))])
    # Estimated LiDAR poses in the world. KISS-ICP deskews every scan to its END, so its frame of
    # reference is the LiDAR pose at the end of the first scan = the start of the second.
    x0, y0, yaw0 = truth[1]
    c, s = math.cos(yaw0), math.sin(yaw0)
    est = np.column_stack([x0 + c * traj.xyz[:, 0] - s * traj.xyz[:, 1], y0 + s * traj.xyz[:, 0] + c * traj.xyz[:, 1],
                           traj.yaw + yaw0])
    err = np.linalg.norm(est[:-1, :2] - truth[1:, :2], axis=1)          # estimate k belongs to the end of scan k
    # The first scan is taken while the robot is already turning, so the odometry frame is a few
    # degrees off the true start pose and every error grows with the distance from the start.
    # The robot that replays the route has to know where it is IN THE MAP. Here that is done by
    # fitting the estimated path onto the true one (one rotation, one shift) and building the
    # map in that frame; what is left is the map's own distortion.
    aligned_xy, residual = odometry.align_2d(est[:-1, :2], truth[1:, :2])
    turn = float(np.median(np.arctan2(np.sin(truth[1:, 2] - est[:-1, 2]), np.cos(truth[1:, 2] - est[:-1, 2]))))
    est = np.column_stack([np.vstack([aligned_xy, aligned_xy[-1:]]), est[:, 2] + turn])
    summary = {"site": a.site, "scans": len(files), "taught_path_m": float(np.linalg.norm(np.diff(truth[:, :2], axis=0), axis=1).sum()),
               "odometry_error_from_true_start_m": {"rmse": float(np.sqrt((err ** 2).mean())), "max": float(err.max()), "final": float(err[-1])},
               "odometry_error_after_alignment_m": {"rmse": float(np.sqrt((residual ** 2).mean())), "max": float(residual.max())},
               "frame_rotation_deg": float(np.degrees(turn))}

    # 3. map ----------------------------------------------------------------------------------
    use = range(0, len(files) - 1, 3)
    scans = [odometry.load_cloud(files[k])[0] for k in use]
    grid = gridmap.build(scans, [tuple(est[k]) for k in use], lidar_height_m=robot.sensors.lidar_height_m)
    built = BuiltGrid(grid, ROBOT_INFLATE_M)
    # Compare with the floor plan: is every built wall cell near a true obstacle, and every true obstacle cell on the map?
    true_grid = nav.Grid(site, 0.1)
    occ = np.argwhere(grid.cells == gridmap.OCCUPIED)
    near_true = 0
    for i, j in occ:
        x, y = grid.centre(i, j)
        ci, cj = true_grid.cell(x, y)
        near_true += int(0 <= ci < true_grid.shape[0] and 0 <= cj < true_grid.shape[1] and
                         true_grid.blocked[max(0, ci - 2):ci + 3, max(0, cj - 2):cj + 3].any())
    summary["map"] = {"cells_m": grid.cell_m, "occupied_cells": int(len(occ)), "free_cells": int((grid.cells == gridmap.FREE).sum()),
                      "occupied_cells_within_0.2m_of_a_true_obstacle": near_true / max(1, len(occ))}
    img = cv2.cvtColor(cv2.resize(grid.image(), None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)
    px = lambda x, y: (int((x - grid.origin[0]) / grid.cell_m * 4), int(img.shape[0] - (y - grid.origin[1]) / grid.cell_m * 4))
    for p, q in zip(est[:-1], est[1:]):
        cv2.line(img, px(p[0], p[1]), px(q[0], q[1]), (40, 170, 60), 1, cv2.LINE_AA)

    # 4. waypoints ----------------------------------------------------------------------------
    body = est[:, :2] - scene.HEAD_X * np.column_stack([np.cos(est[:, 2]), np.sin(est[:, 2])])
    waypoints, last = [tuple(body[0])], body[0]
    for p in body[1:]:
        if np.linalg.norm(p - last) >= WAYPOINT_EVERY_M:
            waypoints.append((float(p[0]), float(p[1])))
            last = p
    waypoints.append((float(body[-1][0]), float(body[-1][1])))
    (out / "waypoints.json").write_text(json.dumps(waypoints), encoding="utf-8")

    # 5. replay -------------------------------------------------------------------------------
    robot = SimRobot(site=site, build_dir=out / "sim_build")
    base = SimBase(robot)
    ticks = [0]
    replay_path = []

    def on_tick() -> None:
        ticks[0] += 1
        replay_path.append((robot.pose.x, robot.pose.y))

    navi = mission.Navigator(robot, base, built, cfg, on_tick)
    reached, no_plan, gave_up = 0, 0, 0
    for wx, wy in waypoints[1:]:
        if not built.plan((robot.pose.x, robot.pose.y), (wx, wy)):
            no_plan += 1
            continue
        ok = navi.go_to(wx, wy)
        d = math.hypot(robot.pose.x - wx, robot.pose.y - wy)
        reached += int(d <= REACHED_M)
        gave_up += int(not ok)
    for p, q in zip(replay_path, replay_path[1:]):
        cv2.line(img, px(*p), px(*q), (220, 90, 30), 1, cv2.LINE_AA)
    for wx, wy in waypoints:
        cv2.circle(img, px(wx, wy), 3, (30, 30, 220), -1)
    cv2.imwrite(str(out / "map_built.png"), img)
    summary["replay"] = {"waypoints": len(waypoints) - 1, "reached_within_0.2m": reached, "no_plan_on_built_map": no_plan,
                         "legs_given_up": gave_up, "sim_seconds": ticks[0] * mission.DT,
                         "driven_m": float(sum(math.dist(p, q) for p, q in zip(replay_path, replay_path[1:]))),
                         "end_to_last_waypoint_m": float(math.hypot(robot.pose.x - waypoints[-1][0], robot.pose.y - waypoints[-1][1])),
                         "pose_source": "simulator truth; map frame fixed by fitting the estimated path to the true one "
                                        "(localisation in the map is not tested)"}
    robot.close()
    (out / "teach_and_replay.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

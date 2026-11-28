#!/usr/bin/env python3
"""Teach a route, build a map from the LiDAR, replay the route on that map (simulation).

    python tools/teach_and_replay.py out/sim/teach [--site default] [--pose estimated|truth]
    python tools/teach_and_replay.py out/sim/teach --replay-only --pose truth
    python tools/teach_and_replay.py out/sim/teach --replay-only --start-error 0.14 0.14 10

1. teach    the robot is driven along a route (here: the survey route, standing in for a
            teleoperated tour) while the LiDAR is recorded at 10 Hz
2. odometry KISS-ICP on the recorded clouds; compared with the simulator's true poses
3. maps     a 2D occupancy grid for planning (ssp/gridmap.py) and a 3D point map for
            localisation (ssp/localize.py), both from the clouds and the ESTIMATED poses.
            Saved as taught_map.npz, so that a replay needs nothing else from the teach run.
4. taught waypoints: one every metre along the estimated path
5. replay   a fresh robot plans with A* on the grid and drives waypoint to waypoint with the
            go-to-goal law of sim/mission.py (speed limits, watchdog, obstacle stop)

--pose estimated (default): the navigator's pose comes from ssp.localize, one scan every 0.1 s
registered against the taught point map, starting from the taught start pose. The map is not
updated. The simulator's true pose casts the LiDAR rays, moves the body and scores the result;
the navigator never sees it. When a fix is refused the robot stops, stands and tries again
with the next scans; if none of them is accepted the replay ends there.

--pose truth: the navigator uses the simulator's pose. The localiser runs alongside and is
scored, but nothing depends on it.

--start-error DX DY DYAW: the robot is put down that far (metres ahead, metres to the left,
degrees) from the taught start, and is still told that it stands at the taught start.

The rotation during each scan comes from the simulated gyroscope (rates at 100 Hz, exact in
the simulator, so a constant error and noise are added here: GYRO_BIAS_DPS, GYRO_NOISE_DPS).
--no-gyro: without it; the localiser then deskews with the motion of the previous scan.

The map frame: the odometry frame turned and shifted (one rotation, one shift, fitted over the
whole taught path) onto the simulator's frame, so that estimated and true poses can be
compared directly. The fit uses truth; a real robot would use the odometry frame as it is.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "egl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from sim import generate, mission, nav, scene  # noqa: E402
from sim.adapters import SimBase  # noqa: E402
from sim.recorder import Recorder  # noqa: E402
from sim.robot import Pose2D, SimRobot, wrap_angle  # noqa: E402
from ssp import gridmap, localize, odometry  # noqa: E402

WAYPOINT_EVERY_M = 1.0
REACHED_M = 0.20
ROBOT_INFLATE_M = 0.5
START_SCANS = 5              # scans taken standing still before the first move
RETRY_SCANS = 10             # after a refused fix: this many scans standing still before giving up. CONFIRM
STOPS_PER_WAYPOINT = 3       # refused fixes on the way to one waypoint before the replay ends. CONFIRM
BLOCKED_TICKS = 30           # the base refused to move for this long (3 s): something is in the way
GYRO_BIAS_DPS = 0.2          # constant rate error on each axis, deg/s. Not the Xsens' data sheet: CONFIRM
GYRO_NOISE_DPS = 0.1         # per 100 Hz sample, deg/s. CONFIRM


class QualityStop(Exception):
    """The localiser refused a fix: the robot must not go on."""


class Blocked(Exception):
    """The base has refused to move for BLOCKED_TICKS."""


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


class PoseView:
    """All the navigator may know about the robot: a pose, here the estimated one."""

    def __init__(self, pose: Pose2D):
        self.pose = pose


class ReplayNavigator(mission.Navigator):
    """The same control law; a leg ends when the base has refused to move for 3 s. (The parent
    notices a blocked robot by its pose standing still, which an estimated pose never does.)"""
    blocked = 0

    def _tick(self) -> None:
        moved = self.base.step(mission.DT)
        self.blocked = 0 if moved else self.blocked + 1
        self.on_tick()
        if self.blocked > BLOCKED_TICKS:
            self.blocked = 0
            raise Blocked()


def body_of(lidar_xyyaw: tuple[float, float, float]) -> Pose2D:
    x, y, yaw = lidar_xyyaw
    return Pose2D(x - scene.HEAD_X * math.cos(yaw), y - scene.HEAD_X * math.sin(yaw), yaw)


def stats(values, scale: float = 1.0) -> dict:
    v = np.asarray(values, float) * scale
    return {"rms": float(np.sqrt((v ** 2).mean())), "max": float(v.max())} if len(v) else {}


# ------------------------------------------------------------------ teach
def teach(out: Path, site, cfg: mission.MissionConfig) -> float:
    """Drive the survey route and record the LiDAR. Returns the LiDAR's height above the floor."""
    robot = SimRobot(site=site, build_dir=out / "sim_build")
    rec = Recorder(robot, out, labels=False)
    base = SimBase(robot)
    plan_grid = nav.Grid(site, cfg.plan_inflate_m)
    navi = mission.Navigator(robot, base, plan_grid, cfg, on_tick=lambda: rec.tick(camera=False, lidar=True))
    start = (robot.pose.x, robot.pose.y, robot.pose.yaw)
    for x, y in mission.survey_points(plan_grid, start[:2], cfg.survey_spacing_m):
        navi.go_to(x, y)
    navi.go_to(*start[:2], yaw=start[2])
    rec.close()
    height = robot.sensors.lidar_height_m
    robot.close()
    return height


def build_maps(out: Path, site, lidar_height_m: float) -> dict:
    """Odometry, the two maps and the waypoints from the recorded clouds. Writes taught_map.npz
    and waypoints.json; returns the numbers for the summary."""
    rows = list(csv.DictReader(open(out / "clouds.csv", encoding="utf-8")))
    files = [out / "cloud" / f"{r['cloud']}.npy" for r in rows]
    builder = localize.MapBuilder()
    traj, _ = odometry.run_kiss_icp(files, [float(r["stamp"]) for r in rows], sink=builder.add)
    truth = np.array([[float(r["x"]), float(r["y"]), float(r["yaw"])] for r in csv.DictReader(open(out / "poses.csv", encoding="utf-8"))])

    # KISS-ICP deskews every scan to its END: estimate k belongs to the start of scan k + 1.
    # Error when the odometry frame is simply put on the true pose at that moment (includes drift
    # and the few degrees the first scan is off because the robot is already turning):
    x0, y0, yaw0 = truth[1]
    c, s = math.cos(yaw0), math.sin(yaw0)
    placed = np.column_stack([x0 + c * traj.xyz[:, 0] - s * traj.xyz[:, 1], y0 + s * traj.xyz[:, 0] + c * traj.xyz[:, 1]])
    err = np.linalg.norm(placed[:-1] - truth[1:, :2], axis=1)
    # The map frame: the odometry frame fitted onto the simulator's frame over the whole path.
    R, t = odometry.fit_2d(traj.xyz[:-1, :2], truth[1:, :2])
    T_map_odom = localize.pose_from_2d(float(t[0]), float(t[1]), math.atan2(R[1, 0], R[0, 0]), lidar_height_m)
    poses = np.array([T_map_odom @ T for T in traj.poses])
    est = np.array([localize.pose_to_2d(T) for T in poses])                 # LiDAR (x, y, yaw) in the map frame
    residual = np.linalg.norm(est[:-1, :2] - truth[1:, :2], axis=1)
    points = builder.points()
    points = (points @ T_map_odom[:3, :3].T + T_map_odom[:3, 3]).astype(np.float32)

    use = range(0, len(files) - 1, 3)
    grid = gridmap.build([odometry.load_cloud(files[k])[0] for k in use], [tuple(est[k]) for k in use], lidar_height_m=lidar_height_m)
    true_grid = nav.Grid(site, 0.1)
    occ = np.argwhere(grid.cells == gridmap.OCCUPIED)
    near_true = 0
    for i, j in occ:
        ci, cj = true_grid.cell(*grid.centre(i, j))
        near_true += int(0 <= ci < true_grid.shape[0] and 0 <= cj < true_grid.shape[1] and
                         true_grid.blocked[max(0, ci - 2):ci + 3, max(0, cj - 2):cj + 3].any())

    body = np.array([[b.x, b.y] for b in map(body_of, est)])
    waypoints, last = [tuple(map(float, body[0]))], body[0]
    for p in body[1:]:
        if np.linalg.norm(p - last) >= WAYPOINT_EVERY_M:
            waypoints.append((float(p[0]), float(p[1])))
            last = p
    waypoints.append((float(body[-1][0]), float(body[-1][1])))
    (out / "waypoints.json").write_text(json.dumps(waypoints), encoding="utf-8")
    np.savez_compressed(out / "taught_map.npz", points=points, start_pose=poses[0], taught_path=est,
                        grid_cells=grid.cells, grid_origin=np.array(grid.origin), grid_cell_m=grid.cell_m)
    return {"scans": len(files), "taught_path_m": float(np.linalg.norm(np.diff(truth[:, :2], axis=0), axis=1).sum()),
            "odometry_error_from_true_start_m": {**stats(err), "final": float(err[-1])},
            "odometry_error_after_alignment_m": stats(residual),
            "map": {"cells_m": grid.cell_m, "occupied_cells": int(len(occ)), "free_cells": int((grid.cells == gridmap.FREE).sum()),
                    "occupied_cells_within_0.2m_of_a_true_obstacle": near_true / max(1, len(occ)),
                    "localisation_map_points": int(len(points))}}


# ------------------------------------------------------------------ replay
def replay(out: Path, site, cfg: mission.MissionConfig, pose_mode: str, start_error: tuple[float, float, float],
           use_gyro: bool = True) -> dict:
    taught = np.load(out / "taught_map.npz")
    waypoints = json.loads((out / "waypoints.json").read_text(encoding="utf-8"))
    grid = gridmap.GridMap(tuple(float(v) for v in taught["grid_origin"]), taught["grid_cells"], float(taught["grid_cell_m"]))
    built = BuiltGrid(grid, ROBOT_INFLATE_M)
    tracker = localize.PoseTracker(localize.MapLocalizer(taught["points"]), taught["start_pose"])

    robot = SimRobot(site=site, build_dir=out / "sim_build")
    if any(start_error):
        p, (dx, dy, dyaw) = robot.pose, start_error
        x = p.x + dx * math.cos(p.yaw) - dy * math.sin(p.yaw)
        y = p.y + dx * math.sin(p.yaw) + dy * math.cos(p.yaw)
        if robot.collides(x, y):
            raise SystemExit("the robot does not fit there")
        robot.set_pose(x, y, p.yaw + math.radians(dyaw))
    base = SimBase(robot)
    estimated = pose_mode == "estimated"
    view = PoseView(body_of(localize.pose_to_2d(tracker.pose))) if estimated else robot
    log, ms = [], []
    last = {"true": Pose2D(**vars(robot.pose))}
    rng = np.random.default_rng(0)
    robot.imu_since_last_call()                            # forget what happened before the replay

    def gyro_turn() -> np.ndarray | None:
        """Rotation of the body during the last 0.1 s: the gyroscope's rates, summed. In the
        simulator the IMU frame is the body frame and the LiDAR is mounted level in it."""
        rows = robot.imu_since_last_call()
        if not use_gyro or not rows:
            return None
        rates = np.array([r[5:8] for r in rows]) + math.radians(GYRO_BIAS_DPS) + rng.normal(0.0, math.radians(GYRO_NOISE_DPS), (len(rows), 3))
        return localize.rotation_from_vector(rates.sum(axis=0) * mission.DT / len(rows))

    def sense(wide: bool = False) -> localize.Fix:
        """The LiDAR revolution that ran during the last 0.1 s, registered against the map."""
        scan = robot.lidar_scan(last["true"], robot.pose)
        last["true"] = Pose2D(**vars(robot.pose))
        turn = gyro_turn()
        t0 = time.perf_counter()
        fix = tracker.update(scan["xyz"], scan["t"], turn=turn, wide=wide)
        ms.append((time.perf_counter() - t0) * 1e3)
        est = body_of(localize.pose_to_2d(tracker.pose))
        if estimated:
            view.pose = est
        p = robot.pose
        log.append({"t": robot.time, "true_x": p.x, "true_y": p.y, "true_yaw": p.yaw, "est_x": est.x, "est_y": est.y,
                    "est_yaw": est.yaw, "inlier_share": fix.inlier_share, "mean_residual_m": fix.mean_residual_m,
                    "points": fix.n_points, "ok": int(fix.ok), "why": fix.why, "ms": ms[-1]})
        return fix

    def on_tick() -> None:
        # With the true pose nothing stops the robot after a refused fix; the localiser, which
        # only runs alongside, then gets the wider search that a stopped robot would get.
        fix = sense(wide=not estimated and last.get("refused", False))
        last["refused"] = not fix.ok
        if estimated and not fix.ok:
            raise QualityStop(fix.why)

    def stand_and_look(scans: int) -> bool:
        """Stand still for up to `scans` revolutions; True as soon as one fix is accepted."""
        for _ in range(scans):
            base.stop()
            base.step(mission.DT)
            if sense(wide=True).ok:
                return True
        return False

    navi = ReplayNavigator(view, base, built, cfg, on_tick)
    reached = no_plan = gave_up = stops = 0
    lost, lost_why = False, ""
    for _ in range(START_SCANS):                           # the first fixes, before any move
        base.stop()
        base.step(mission.DT)
        first = sense()
    start_error_after = math.hypot(log[-1]["est_x"] - log[-1]["true_x"], log[-1]["est_y"] - log[-1]["true_y"])
    start_yaw_after = abs(math.degrees(wrap_angle(log[-1]["est_yaw"] - log[-1]["true_yaw"])))
    if estimated and not first.ok:
        lost, lost_why = True, f"no fix at the start: {first.why}"
    for wx, wy in waypoints[1:]:
        if lost:
            break
        for attempt in range(STOPS_PER_WAYPOINT + 1):
            try:
                if not built.plan((view.pose.x, view.pose.y), (wx, wy)):
                    no_plan += 1
                elif not navi.go_to(wx, wy):
                    gave_up += 1
                break
            except Blocked:
                base.stop()
                gave_up += 1
                break
            except QualityStop as stop:
                stops += 1
                if attempt == STOPS_PER_WAYPOINT or not stand_and_look(RETRY_SCANS):
                    lost, lost_why = True, f"{stop} (at {robot.time:.1f} s, waypoint {waypoints.index([wx, wy])})"
                    break
        reached += int(math.hypot(robot.pose.x - wx, robot.pose.y - wy) <= REACHED_M)       # scored with the true pose
    base.stop()

    with open(out / f"replay_{pose_mode}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(log[0]))
        w.writeheader()
        w.writerows(log)
    moving = log[START_SCANS:]                              # the error after the first fixes, i.e. while it is used
    pos_err = [math.hypot(r["est_x"] - r["true_x"], r["est_y"] - r["true_y"]) for r in moving]
    yaw_err = [math.degrees(wrap_angle(r["est_yaw"] - r["true_yaw"])) for r in moving]
    inl = np.array([r["inlier_share"] for r in log])
    res = np.array([r["mean_residual_m"] for r in log])
    img = cv2.cvtColor(cv2.resize(grid.image(), None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)
    px = lambda x, y: (int((x - grid.origin[0]) / grid.cell_m * 4), int(img.shape[0] - (y - grid.origin[1]) / grid.cell_m * 4))
    for a, b in zip(log, log[1:]):
        cv2.line(img, px(a["true_x"], a["true_y"]), px(b["true_x"], b["true_y"]), (220, 90, 30), 1, cv2.LINE_AA)      # true path
        cv2.line(img, px(a["est_x"], a["est_y"]), px(b["est_x"], b["est_y"]), (0, 140, 255), 1, cv2.LINE_AA)          # estimated path
    for wx, wy in waypoints:
        cv2.circle(img, px(wx, wy), 3, (30, 30, 220), -1)
    cv2.imwrite(str(out / f"map_replay_{pose_mode}.png"), img)
    result = {"pose_source": "ssp.localize against the taught map; truth only for scoring" if estimated
                             else "simulator truth; the localiser runs alongside and is only scored",
              "start_error_given": {"ahead_m": start_error[0], "left_m": start_error[1], "yaw_deg": start_error[2]},
              "pose_error_after_the_first_fixes": {"m": start_error_after, "deg": start_yaw_after},
              "waypoints": len(waypoints) - 1, "reached_within_0.2m": reached, "no_plan_on_built_map": no_plan,
              "legs_given_up": gave_up, "quality_stops": stops if estimated else 0,
              "refused_fixes": tracker.refused, "lost": lost, "lost_why": lost_why,
              "gyroscope": f"simulated rates + {GYRO_BIAS_DPS} deg/s constant error + {GYRO_NOISE_DPS} deg/s noise" if use_gyro
                           else "not used: deskewing with the motion of the previous scan",
              "pose_error_m": stats(pos_err), "yaw_error_deg": stats(yaw_err),
              "inlier_share": {"median": float(np.median(inl)), "min": float(inl.min())},
              "mean_residual_m": {"median": float(np.nanmedian(res)), "max": float(np.nanmax(res))},
              "runtime_per_scan_ms": {"mean": float(np.mean(ms)), "median": float(np.median(ms)),
                                      "p95": float(np.percentile(ms, 95)), "max": float(np.max(ms))},
              "scans": len(log), "sim_seconds": len(log) * mission.DT,
              "driven_m": float(sum(math.hypot(b["true_x"] - a["true_x"], b["true_y"] - a["true_y"]) for a, b in zip(log, log[1:]))),
              "end_to_last_waypoint_m": float(math.hypot(robot.pose.x - waypoints[-1][0], robot.pose.y - waypoints[-1][1]))}
    robot.close()
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir")
    ap.add_argument("--site", default="default")
    ap.add_argument("--pose", choices=("estimated", "truth"), default="estimated", help="what the navigator steers by during the replay")
    ap.add_argument("--replay-only", action="store_true", help="use taught_map.npz and waypoints.json of an earlier run")
    ap.add_argument("--start-error", type=float, nargs=3, default=(0.0, 0.0, 0.0), metavar=("AHEAD_M", "LEFT_M", "YAW_DEG"))
    ap.add_argument("--no-gyro", action="store_true", help="do not use the gyroscope for the rotation during a scan")
    ap.add_argument("--keep-clouds", action="store_true", help="do not delete the recorded clouds after the maps are built")
    a = ap.parse_args()
    out = Path(a.out_dir)
    site = generate.get_site(a.site)
    cfg = mission.MissionConfig()
    summary_path = out / "teach_and_replay.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if a.replay_only and summary_path.is_file() else {"site": a.site}
    if not a.replay_only:
        height = teach(out, site, cfg)
        summary.update(build_maps(out, site, height))
        if not a.keep_clouds:
            shutil.rmtree(out / "cloud", ignore_errors=True)
    key = f"replay_{a.pose}" + ("_start_error" if any(a.start_error) else "") + ("_no_gyro" if a.no_gyro else "")
    summary[key] = replay(out, site, cfg, a.pose, tuple(a.start_error), use_gyro=not a.no_gyro)
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in summary if not k.startswith("replay_") or k == key}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

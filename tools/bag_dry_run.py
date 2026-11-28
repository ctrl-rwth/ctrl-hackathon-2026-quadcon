#!/usr/bin/env python3
"""Offline proof for the hand-over: a recorded drive through the localiser and the follower, dry.

    python tools/bag_dry_run.py out/bag/<name> [--map out/bag/<name>/map] [--out out/bag/<name>/dry_run]

The recording is replayed scan by scan through the very code the two ROS nodes run
(ros/core.py): IMU samples and scans go to the localiser, its poses and the scans go to the
follower, and the follower's commands are written down. Nothing is sent anywhere.

The route the follower is given is the taught route of the map, and the map was built from
this same drive. So the question the replay answers is: standing where the robot really
stood, with the next taught waypoint ahead, does the stack command a motion that points the
way the robot really went next? The robot in the recording was driven by a person and does
not obey these commands, so the follower is told at every scan which waypoint the robot
really reached next (it cannot find that out by arriving); each command is then judged on
its own, against what happened.

Per scan, while the robot was moving:
    walking     the command has a translation: the angle between its direction and the
                direction the robot really moved in over the next half second (body frame)
    turning     the follower withholds translation because the next waypoint is not ahead
                ("turning first"): does its turn go towards where the robot really went?
    zero        the command is zero: counted by reason (obstacle in the stop zone, INVALID, ...)

Writes into --out: dry_run.csv (one row per scan), dry_run.json (the numbers printed) and
dry_run.png (the walked path on the map with every fifth command as an arrow).
Not shown by this: that the robot would arrive. For that it has to obey, and it did not.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ros import core  # noqa: E402
from ssp import follow, mapping, mission, navconfig  # noqa: E402

AHEAD_S = 0.5                    # "where the robot went next": its displacement over this time
MOVING_MPS = 0.10                # slower than this it counts as standing: a direction of travel means nothing


def actual_motion(path: np.ndarray, stamps: np.ndarray, k: int) -> tuple[float, float, float] | None:
    """(speed in m/s, direction of travel in the body frame in rad, yaw rate in rad/s) of the
    body centre from pose k over the next AHEAD_S, or None at the end of the recording."""
    j = int(np.searchsorted(stamps, stamps[k] + AHEAD_S))
    if j >= len(path):
        return None
    dt = stamps[j] - stamps[k]
    dx, dy = path[j, 0] - path[k, 0], path[j, 1] - path[k, 1]
    c, s = math.cos(path[k, 2]), math.sin(path[k, 2])
    bx, by = c * dx + s * dy, -s * dx + c * dy
    return math.hypot(bx, by) / dt, math.atan2(by, bx), follow.wrap(path[j, 2] - path[k, 2]) / dt


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run", help="folder of tools/extract_frames.py (or of the simulator's recorder)")
    ap.add_argument("--map", help="default: <run>/map")
    ap.add_argument("--config", help="settings file (default: config/nav.yaml)")
    ap.add_argument("--out", help="default: <run>/dry_run")
    ap.add_argument("--latency-s", type=float, help="time from the end of a scan to its command (default: the measured runtime of "
                                                    "each fix on this machine; give a number when the machine is busy with other work)")
    a = ap.parse_args()
    run_dir, map_dir = Path(a.run), Path(a.map) if a.map else Path(a.run) / "map"
    out = Path(a.out) if a.out else run_dir / "dry_run"
    out.mkdir(parents=True, exist_ok=True)
    settings = navconfig.load(a.config)
    cfg = navconfig.section(settings, "ros", core.RosConfig)
    locate, follower = core.LocalizeCore(map_dir, settings), core.FollowCore(map_dir, settings, cfg.limits)
    topic = core.command_topic(cfg, armed=False)

    run = mapping.Run.load(run_dir)
    imu_rows = np.loadtxt(run_dir / "imu.csv", delimiter=",", skiprows=1) if (run_dir / "imu.csv").is_file() else np.zeros((0, 11))
    walked = mission.centre_path(follower.built.path, follower.geometry)        # where the body centre really went (the map's own drive)
    walked_t = follower.built.stamps
    # When the robot really was at each taught waypoint: every waypoint is one pose of the walked path.
    reached_at, j = [], 0
    for wp in follower.route:
        while j < len(walked) - 1 and not np.allclose(walked[j], wp, atol=1e-9):
            j += 1
        reached_at.append(float(walked_t[j]))
    reached_at = np.array(reached_at)
    rows, next_imu = [], 0
    for scan in run.scans():
        t_end = float(scan.t.max())
        while next_imu < len(imu_rows) and imu_rows[next_imu, 0] <= t_end:      # what has arrived by the end of the scan
            r = imu_rows[next_imu]
            locate.on_imu(r[0], r[1:5], r[5:8], r[8:11])
            next_imu += 1
        fix = locate.on_scan(scan.xyz, scan.t)
        if fix.valid:
            follower.on_pose(fix.stamp, fix.x, fix.y, fix.yaw, True)
        else:
            follower.valid, follower.why = False, fix.why
        follower.on_scan(t_end, scan.xyz)
        now = t_end + (fix.runtime_ms / 1000.0 if a.latency_s is None else a.latency_s)     # the command is made when the pose is ready
        follower.index, follower.goals = int(np.searchsorted(reached_at, t_end + 0.05)), []  # the waypoint the robot really reached next
        cmd = follower.tick(now)
        k = int(np.argmin(np.abs(walked_t - t_end)))
        actual = actual_motion(walked, walked_t, k)
        rows.append({"scan": scan.name, "stamp": f"{t_end:.3f}", "valid": int(fix.valid), "x": f"{fix.x:.3f}", "y": f"{fix.y:.3f}", "yaw": f"{fix.yaw:.4f}",
                     "runtime_ms": f"{fix.runtime_ms:.1f}", "waypoint": min(follower.index + 1, len(follower.route)),
                     "vx": f"{cmd.vx:.3f}", "vy": f"{cmd.vy:.3f}", "wz": f"{cmd.wz:.3f}", "stop": cmd.stop, "held": cmd.held, "detail": cmd.detail,
                     "actual_speed": "" if actual is None else f"{actual[0]:.3f}", "actual_bearing_deg": "" if actual is None else f"{math.degrees(actual[1]):.1f}",
                     "actual_yaw_rate": "" if actual is None else f"{actual[2]:.3f}"})
    with open(out / "dry_run.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    # ---------------- the numbers
    walking, turning, zero = [], [], Counter()
    moving = 0
    for r in rows:
        if not r["actual_speed"] or float(r["actual_speed"]) < MOVING_MPS:
            continue
        moving += 1
        vx, vy, wz, went = float(r["vx"]), float(r["vy"]), float(r["wz"]), math.radians(float(r["actual_bearing_deg"]))
        if r["stop"]:
            zero[r["stop"]] += 1
        elif vx or vy:
            walking.append(abs(math.degrees(follow.wrap(math.atan2(vy, vx) - went))))
        elif wz:
            turning.append(wz * went > 0 if abs(math.degrees(went)) > 10.0 else None)
    walking = np.array(walking)
    judged = [t for t in turning if t is not None]
    share = lambda n: round(n / moving, 3) if moving else None
    summary = {
        "run": str(run_dir), "map": str(map_dir), "commands_would_go_to": topic,
        "scans": len(rows), "valid_poses": sum(int(r["valid"]) for r in rows), "route_waypoints": len(follower.route),
        "latency_s": "measured runtime of each fix" if a.latency_s is None else a.latency_s,
        "runtime_ms": {"mean": float(np.mean([float(r["runtime_ms"]) for r in rows])), "max": float(np.max([float(r["runtime_ms"]) for r in rows]))},
        "scans_with_the_robot_moving": moving,
        "walking": {"scans": int(len(walking)), "share": share(len(walking)),
                    "angle_between_command_and_real_motion_deg": {"median": float(np.median(walking)), "p90": float(np.percentile(walking, 90)),
                                                                  "max": float(walking.max())} if len(walking) else {},
                    "within_20_deg": float((walking <= 20).mean()) if len(walking) else None,
                    "within_45_deg": float((walking <= 45).mean()) if len(walking) else None},
        "turning_first": {"scans": len(turning), "share": share(len(turning)),
                          "turn_towards_where_the_robot_went": float(np.mean(judged)) if judged else None, "judged": len(judged)},
        "zero_command": {"scans": int(sum(zero.values())), "share": share(sum(zero.values())), "by_reason": dict(zero)},
        "largest_command": {"vx": max(abs(float(r["vx"])) for r in rows), "vy": max(abs(float(r["vy"])) for r in rows),
                            "wz": max(abs(float(r["wz"])) for r in rows)},
        "limits_used": [follower.follower.max_vx, follower.follower.max_vy, follower.follower.max_wz],
    }
    (out / "dry_run.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")

    # ---------------- the picture: the map, the walked path, every fifth command as an arrow
    import cv2
    built, scale = follower.built, 6
    img = cv2.cvtColor(cv2.resize(built.grid.image(), None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)
    px = lambda x, y: (int((x - built.grid.origin[0]) / built.grid.cell_m * scale), int(img.shape[0] - (y - built.grid.origin[1]) / built.grid.cell_m * scale))
    for p, q in zip(walked[:-1], walked[1:]):
        cv2.line(img, px(p[0], p[1]), px(q[0], q[1]), (60, 160, 40), 2, cv2.LINE_AA)                 # walked: green
    f = follower.geometry.lidar_forward_m
    for r in rows[::5]:
        x, y, yaw = float(r["x"]), float(r["y"]), float(r["yaw"])
        cx, cy = x - f * math.cos(yaw), y - f * math.sin(yaw)
        vx, vy = float(r["vx"]), float(r["vy"])
        if r["stop"]:
            cv2.circle(img, px(cx, cy), 4, (40, 40, 220), -1)                                        # zero command: red dot
        elif vx or vy:
            wx, wy = math.cos(yaw) * vx - math.sin(yaw) * vy, math.sin(yaw) * vx + math.cos(yaw) * vy
            cv2.arrowedLine(img, px(cx, cy), px(cx + 2.0 * wx, cy + 2.0 * wy), (0, 140, 255), 2, cv2.LINE_AA, tipLength=0.3)   # command: orange
        else:
            cv2.circle(img, px(cx, cy), 4, (0, 200, 220), 1)                                         # turning first: ring
    cv2.putText(img, "green: walked   orange: command (2 s of it)   ring: turning first   red: zero command", (8, 16),
                cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.imwrite(str(out / "dry_run.png"), img)
    print(json.dumps(summary, indent=1))
    print(f"wrote {out / 'dry_run.csv'}, dry_run.json, dry_run.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Closed-loop test of the guard in Oguz's MuJoCo site simulator (branch oguz/sim-e2e).

His simulator has real ladders, walls and pallets and a LiDAR with the bag's real 32 rings.
Its robot moves kinematically (no leg physics), which is enough here: we want to know what
the guard does with realistic LiDAR data, not how the legs walk.

The same scripted "navigation" runs twice on the same site:
  without guard: the command goes straight to the robot  -> does it hit the step ladder?
  with guard:    the command goes through MotionGuard     -> where does it stop?

    PYTHONPATH=<oguz checkout>:<this package> python oguz_sim_check.py out.json

No ROS needed: guard_core and cloud_utils are plain Python on purpose.
"""
import json
import math
import sys

import numpy as np

from motion_guard.cloud_utils import side_distances
from motion_guard.guard_core import Distances, GuardConfig, Inputs, MotionGuard, Velocity, tilt_from_quaternion
from sim import layout as L
from sim.robot import SimRobot

DT = 0.1             # s, one LiDAR revolution per step (10 Hz)
B2_HALF_LENGTH = 0.55  # m, real body; the guard uses 0.60 to include the head
GUARD = dict(half_length=0.60, half_width=0.25, z_min=-0.45, z_max=0.40, margin=0.15, ignore=2)

# Scripted navigation: (seconds, forward m/s, turn rad/s, lidar works?, what it means)
SCRIPT = [
    (12.0, 0.5, 0.0, True, "Walk the aisle between a column and ladder L4, towards step ladder L5"),
    (1.5, -0.3, 0.0, True, "Back away from L5"),
    (3.2, 0.0, -0.5, True, "Turn right on the spot"),
    (2.0, 0.5, 0.0, True, "Walk on towards the outer wall"),
    (1.0, 0.5, 0.0, False, "LiDAR cable loose: no scan for 1 s"),
    (5.0, 0.5, 0.0, True, "LiDAR back: walk on, the wall comes closer"),
]
START = (4.0, 2.6, 0.0)  # x, y, yaw: column 25 cm on the left, L4 on the right, L5 straight ahead


def finite(value):
    """Rounded metres; inf (nothing there) becomes None, because JSON has no Infinity."""
    return None if math.isinf(value) else round(value, 3)


def rect_distance(x, y, footprint):
    """Distance from a point to a rotated rectangle (0 inside)."""
    (cx, cy), (sx, sy), yaw = footprint
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    dx, dy = x - cx, y - cy
    lx, ly = c * dx + s * dy, -s * dx + c * dy
    ex, ey = max(abs(lx) - sx / 2, 0.0), max(abs(ly) - sy / 2, 0.0)
    return math.hypot(ex, ey)


def true_front_gap(robot, site):
    """Real gap between the B2's nose and the nearest thing straight ahead (simulator truth)."""
    p = robot.pose
    best = math.inf
    for k in range(0, 300):  # walk forward along the heading in 1 cm steps, 3 m
        d = B2_HALF_LENGTH + k * 0.01
        for lateral in (-0.22, 0.0, 0.22):  # nose corners and centre
            x = p.x + d * math.cos(p.yaw) - lateral * math.sin(p.yaw)
            y = p.y + d * math.sin(p.yaw) + lateral * math.cos(p.yaw)
            if any(rect_distance(x, y, f) < 1e-3 for f in site.footprints()):
                return k * 0.01
    return best


def scan_in_body_frame(robot):
    """One LiDAR revolution, moved into the body frame (x forward, y left, z up)."""
    s = robot.lidar_scan()
    world = s["origin_world"] + s["xyz"] @ s["R_world_lidar"].T
    base = robot.data.xpos[robot.base_id]
    R = robot.data.xmat[robot.base_id].reshape(3, 3)
    return (world - base) @ R


def run(use_guard):
    site = L.default_site()
    robot = SimRobot(site=site, build_dir="/tmp/simbuild", seed=1)
    robot.set_pose(*START)
    guard = MotionGuard(GuardConfig())
    frames, t, contact_at = [], 0.0, None
    inputs = Inputs(now=0.0)
    for seconds, vx, wz, lidar_ok, phase in SCRIPT:
        for _ in range(round(seconds / DT)):
            t = round(t + DT, 3)
            points = scan_in_body_frame(robot)
            dist = side_distances(points, GUARD["half_length"], GUARD["half_width"],
                                  GUARD["z_min"], GUARD["z_max"], GUARD["margin"], GUARD["ignore"])
            asked = Velocity(vx, 0.0, wz)
            if use_guard:
                inputs.now = t
                inputs.cmd, inputs.cmd_time = asked, t
                if lidar_ok:
                    inputs.distances, inputs.cloud_time = dist, t
                w, x, y, z = robot.data.xquat[robot.base_id]
                inputs.tilt_deg, inputs.state_time = tilt_from_quaternion(w, x, y, z), t
                decision = guard.step(inputs)
                out, level, reasons = decision.cmd, decision.level, decision.reasons
            else:
                out, level, reasons = asked, "NO GUARD", []
            before = (robot.pose.x, robot.pose.y)
            moved = robot.drive(out.x, out.wz, DT, lateral=out.y)
            blocked = out.x != 0.0 and math.hypot(robot.pose.x - before[0], robot.pose.y - before[1]) < 0.5 * abs(out.x) * DT
            if blocked and contact_at is None:
                contact_at = t
            # A light top view of what the LiDAR sees: obstacle-height points within 3 m, 10 cm grid.
            band = points[(points[:, 2] > GUARD["z_min"]) & (points[:, 2] < GUARD["z_max"])
                          & (np.abs(points[:, 0]) < 3.0) & (np.abs(points[:, 1]) < 3.0)]
            cells = np.unique(np.round(band[:, :2] / 0.1).astype(int), axis=0) if lidar_ok else np.empty((0, 2))
            frames.append({
                "t": t, "phase": phase, "x": round(robot.pose.x, 3), "y": round(robot.pose.y, 3),
                "yaw": round(robot.pose.yaw, 4), "asked": [vx, 0.0, wz],
                "got": [round(out.x, 3), round(out.y, 3), round(out.wz, 3)], "level": level,
                "reasons": reasons, "lidar_ok": lidar_ok, "blocked": bool(blocked),
                "front": finite(dist.front),
                "left": finite(dist.left),
                "right": finite(dist.right),
                "true_gap": finite(true_front_gap(robot, site)),
                "cells": cells.tolist(),
            })
    robot.close()
    return {"use_guard": use_guard, "contact_at": contact_at, "frames": frames}


def main():
    site = L.default_site()
    geometry = []
    for (c, s, yaw), kind in zip(site.footprints(), footprint_kinds(site)):
        geometry.append({"center": [round(c[0], 3), round(c[1], 3)], "size": [round(s[0], 3), round(s[1], 3)],
                         "yaw": round(yaw, 2), "kind": kind})
    ladders = [{"id": l.ladder_id, "type": l.ladder_type, "xy": [round(l.xy[0], 2), round(l.xy[1], 2)]}
               for l in site.ladders]
    result = {"site": site.name, "bounds": site.bounds, "geometry": geometry, "ladders": ladders,
              "start": START, "dt": DT, "runs": [run(False), run(True)]}
    with open(sys.argv[1], "w") as f:
        json.dump(result, f, separators=(",", ":"))
    for r in result["runs"]:
        fr = r["frames"]
        stop = next((f for f in fr if f["level"] == "STOP" and "OBSTACLE" in " ".join(f["reasons"])), None)
        print(("WITH guard   " if r["use_guard"] else "WITHOUT guard"),
              "| first contact:", r["contact_at"],
              "| min true gap: %.2f m" % min(f["true_gap"] for f in fr if f["true_gap"] is not None),
              "| first obstacle stop:", stop and (stop["t"], stop["front"], stop["true_gap"]))


def footprint_kinds(site):
    """Same order as site.footprints(): boxes, distractors, ladders, then fixtures."""
    kinds = ([b.kind for b in site.boxes] + ["distractor"] * len(site.distractors)
             + ["ladder"] * len(site.ladders))
    return kinds + ["fixture"] * (len(site.footprints()) - len(kinds))


if __name__ == "__main__":
    main()

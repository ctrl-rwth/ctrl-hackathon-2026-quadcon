"""A synthetic room and LiDAR scans of it, shared by the navigation tests. No simulator involved."""
import csv
import math
from pathlib import Path

import numpy as np

LIDAR_Z = 0.72
PERIOD = 0.1


def patch(origin, a, b, step=0.05):
    """Points on the parallelogram origin + s a + t b, one every `step` metres."""
    na, nb = max(2, int(np.linalg.norm(a) / step)), max(2, int(np.linalg.norm(b) / step))
    s, t = np.meshgrid(np.linspace(0, 1, na), np.linspace(0, 1, nb))
    return np.asarray(origin, float) + np.outer(s.ravel(), a) + np.outer(t.ravel(), b)


def room(extra=()):
    """An 8 x 6 m room, 2.5 m high, with two boxes that make it look different from every side."""
    parts = [patch([0, 0, 0], [8, 0, 0], [0, 6, 0]),                                       # floor
             patch([0, 0, 0], [8, 0, 0], [0, 0, 2.5]), patch([0, 6, 0], [8, 0, 0], [0, 0, 2.5]),
             patch([0, 0, 0], [0, 6, 0], [0, 0, 2.5]), patch([8, 0, 0], [0, 6, 0], [0, 0, 2.5]),
             patch([2.0, 4.0, 0], [1.0, 0, 0], [0, 0, 1.2]), patch([2.0, 4.0, 0], [0, 1.0, 0], [0, 0, 1.2]),
             patch([3.0, 4.0, 0], [0, 1.0, 0], [0, 0, 1.2]), patch([2.0, 5.0, 0], [1.0, 0, 0], [0, 0, 1.2]),
             patch([6.0, 1.0, 0], [0.6, 0, 0], [0, 0, 0.9]), patch([6.0, 1.0, 0], [0, 0.8, 0], [0, 0, 0.9]),
             *extra]
    return np.vstack(parts)


def skewed_scan(world, start, end, rng, keep=0.25, noise=0.01):
    """A revolution taken while the LiDAR moves from pose `start` to pose `end` (x, y, yaw) at a
    steady rate: every point is in the LiDAR frame of the moment it was measured. Everything is
    visible (no occlusion). Returns xyz and the fraction of the revolution at which each point was taken."""
    pts = world[rng.random(len(world)) < keep]
    s = rng.random(len(pts))
    (x0, y0, a0), (x1, y1, a1) = start, end
    x, y, a = x0 + s * (x1 - x0), y0 + s * (y1 - y0), a0 + s * (a1 - a0)
    dx, dy = pts[:, 0] - x, pts[:, 1] - y
    local = np.column_stack([np.cos(a) * dx + np.sin(a) * dy, -np.sin(a) * dx + np.cos(a) * dy, pts[:, 2] - LIDAR_Z])
    return local + rng.normal(0, noise, local.shape), s


def quaternion(R):
    """Rotation matrix -> x y z w (for matrices with a positive trace term; enough for the tests)."""
    w = math.sqrt(max(0.0, 1.0 + R[0, 0] + R[1, 1] + R[2, 2])) / 2.0
    return (R[2, 1] - R[1, 2]) / (4 * w), (R[0, 2] - R[2, 0]) / (4 * w), (R[1, 0] - R[0, 1]) / (4 * w), w


def imu_rows(path, t0=100.0, hz=100.0, mount=None, with_orientation=True, bias=0.0):
    """IMU samples for a LiDAR that follows `path` (one pose per PERIOD): stamp, q, w, a. `mount`
    is how the IMU sits in the body (3 x 3, IMU axes in the body frame); the rows do not say."""
    mount = np.eye(3) if mount is None else mount
    rows = []
    n = int(round((len(path) - 1) * PERIOD * hz))
    for k in range(n + 1):
        t = k / hz
        i = min(int(t / PERIOD), len(path) - 2)
        rate = (path[i + 1][2] - path[i][2]) / PERIOD
        yaw = path[i][2] + rate * (t - i * PERIOD)
        c, s = math.cos(yaw), math.sin(yaw)
        R_world_imu = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]]) @ mount
        q = quaternion(R_world_imu) if with_orientation else (0.0, 0.0, 0.0, 0.0)
        w = mount.T @ np.array([0.0, 0.0, rate + bias])
        acc = mount.T @ np.array([0.0, 0.0, 9.81])
        rows.append([t0 + t, *q, *w, *acc])
    return np.array(rows)


def write_run(folder: Path, world, path, rng, t0=100.0, imu=True, **imu_args) -> Path:
    """A drive along `path` in the layout of tools/extract_frames.py: clouds.csv, cloud/, imu.csv."""
    (folder / "cloud").mkdir(parents=True)
    rows = []
    for k, (a, b) in enumerate(zip(path, path[1:])):
        xyz, s = skewed_scan(world, a, b, rng)
        arr = np.zeros(len(xyz), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("intensity", "<f4"), ("ring", "<u2"), ("t", "<f4")])
        arr["x"], arr["y"], arr["z"], arr["t"] = xyz[:, 0], xyz[:, 1], xyz[:, 2], s * PERIOD
        np.save(folder / "cloud" / f"{k:06d}.npy", arr)
        rows.append({"cloud": f"{k:06d}", "stamp": f"{t0 + k * PERIOD:.6f}", "points": len(arr)})
    with open(folder / "clouds.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    if imu:
        with open(folder / "imu.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["stamp", "qx", "qy", "qz", "qw", "wx", "wy", "wz", "ax", "ay", "az"])
            w.writerows(imu_rows(path, t0, **imu_args).tolist())
    return folder


def turning_drive():
    """Stand, drive and turn left at 4 deg per scan, drive straight, turn right: turns that start, stop and reverse."""
    step = math.radians(4.0)
    path = [(2.0, 2.0, 0.0)] * 3
    path += [(2.0 + 0.05 * k, 2.0, k * step) for k in range(1, 9)]
    x, y, yaw = path[-1]
    path += [(x + 0.05 * k * math.cos(yaw), y + 0.05 * k * math.sin(yaw), yaw) for k in range(1, 9)]
    x, y, yaw = path[-1]
    path += [(x + 0.03 * k, y + 0.03 * k, yaw - k * step) for k in range(1, 9)]
    return path

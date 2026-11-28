"""Scoring against the simulator's truth. Used by tools and reports only: nothing in the
navigation stack (ssp/) imports this module.

A map lives in its own frame (origin where the drive started). To compare it with the truth,
its taught path is laid onto the true path of the same drive with one rotation and one shift
(least squares over all poses). What is left after that fit is the map's own distortion, and
it is part of every pose error measured in the map later.
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ssp import gridmap
from ssp.mapping import Map
from ssp.odometry import fit_2d



@dataclass
class Frame:
    """world = R @ map + t on the floor plan; yaw_world = yaw_map + turn."""
    R: np.ndarray
    t: np.ndarray

    @property
    def turn(self) -> float:
        return math.atan2(self.R[1, 0], self.R[0, 0])

    def to_world(self, xy: np.ndarray) -> np.ndarray:
        return np.asarray(xy, float) @ self.R.T + self.t

    def to_map(self, xy: np.ndarray) -> np.ndarray:
        return (np.asarray(xy, float) - self.t) @ self.R


def true_lidar_poses(run: str | Path) -> np.ndarray:
    """(N, 4) stamp, x, y, yaw of the LiDAR at the START of every scan (poses.csv of a simulated run)."""
    with open(Path(run) / "poses.csv", encoding="utf-8") as f:
        return np.array([[float(r["stamp"]), float(r["x"]), float(r["y"]), float(r["yaw"])] for r in csv.DictReader(f)])


def true_at(truth: np.ndarray, stamps: np.ndarray) -> np.ndarray:
    """True (x, y, yaw) at the given times, interpolated."""
    yaw = np.unwrap(truth[:, 3])
    return np.column_stack([np.interp(stamps, truth[:, 0], truth[:, k]) for k in (1, 2)] + [np.interp(stamps, truth[:, 0], yaw)])


def map_frame(built: Map, run: str | Path) -> tuple[Frame, dict]:
    """Where the map lies in the world, from the drive it was built from, and how well it fits."""
    truth = true_at(true_lidar_poses(run), built.stamps)
    inside = (built.stamps >= true_lidar_poses(run)[0, 0]) & (built.stamps <= true_lidar_poses(run)[-1, 0])
    est = built.path
    R, t = fit_2d(est[inside, :2], truth[inside, :2])
    frame = Frame(R, t)
    err = np.linalg.norm(frame.to_world(est[inside, :2]) - truth[inside, :2], axis=1)
    yaw_err = np.degrees(np.arctan2(np.sin(est[inside, 2] + frame.turn - truth[inside, 2]), np.cos(est[inside, 2] + frame.turn - truth[inside, 2])))
    return frame, {"poses": int(inside.sum()), "trajectory_error_m": {"rms": float(np.sqrt((err ** 2).mean())), "max": float(err.max())},
                   "heading_error_deg": {"rms": float(np.sqrt((yaw_err ** 2).mean())), "max": float(np.abs(yaw_err).max())},
                   "true_path_m": float(np.linalg.norm(np.diff(truth[inside, :2], axis=0), axis=1).sum())}


def distance_to_obstacles(site, xy: np.ndarray) -> np.ndarray:
    """Distance from each point (world) to the nearest footprint of the floor plan: walls,
    columns, obstacles, ladders, fixtures. 0 inside one."""
    xy = np.asarray(xy, float).reshape(-1, 2)
    best = np.full(len(xy), np.inf)
    for (cx, cy), (sx, sy), yaw in site.footprints():
        c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        dx, dy = xy[:, 0] - cx, xy[:, 1] - cy
        ex = np.maximum(np.abs(c * dx + s * dy) - sx / 2, 0.0)
        ey = np.maximum(np.abs(-s * dx + c * dy) - sy / 2, 0.0)
        best = np.minimum(best, np.hypot(ex, ey))
    return best


def grid_score(built: Map, site, frame: Frame, near_m: float = 0.2) -> dict:
    """How much of the built grid is true: the share of its occupied cells whose centre lies
    within `near_m` of an obstacle of the floor plan."""
    g = built.grid
    occ = np.argwhere(g.cells == gridmap.OCCUPIED)
    centres = np.array([g.centre(i, j) for i, j in occ]).reshape(-1, 2)
    d = distance_to_obstacles(site, frame.to_world(centres))
    return {"occupied_cells": int(len(occ)), "free_cells": int((g.cells == gridmap.FREE).sum()),
            "occupied_within_%.1fm_of_a_true_obstacle" % near_m: float((d <= near_m).mean()) if len(d) else 0.0,
            "occupied_further_than_0.5m": int((d > 0.5).sum())}


def localization_score(csv_path: str | Path, run: str | Path, frame: Frame) -> dict:
    """Poses written by tools/localize_run.py against the true path of that drive. A pose in the
    file belongs to the END of its scan. Errors include the map's own distortion."""
    with open(csv_path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    est = np.array([[float(r["stamp"]), float(r["x"]), float(r["y"]), float(r["yaw"]), float(r["valid"])] for r in rows])
    truth_all = true_lidar_poses(run)
    inside = (est[:, 0] >= truth_all[0, 0]) & (est[:, 0] <= truth_all[-1, 0])
    est = est[inside]
    truth = true_at(truth_all, est[:, 0])
    pos = np.linalg.norm(frame.to_world(est[:, 1:3]) - truth[:, :2], axis=1)
    yaw = np.degrees(np.arctan2(np.sin(est[:, 3] + frame.turn - truth[:, 2]), np.cos(est[:, 3] + frame.turn - truth[:, 2])))
    valid = est[:, 4] > 0
    stat = lambda v: {"rms": float(np.sqrt((v ** 2).mean())), "max": float(np.abs(v).max())} if len(v) else {}
    return {"scans_scored": int(len(est)), "valid": int(valid.sum()), "invalid": int((~valid).sum()),
            "position_error_m": stat(pos[valid]), "heading_error_deg": stat(yaw[valid]),
            "position_error_of_the_pose_given_out_while_invalid_m": stat(pos[~valid])}

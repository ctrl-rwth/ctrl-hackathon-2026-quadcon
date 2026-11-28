"""The simulated robot as the mission sees a robot, and what a closed-loop run is scored with.

    io = SimIO(robot)                     # ssp.mission.RobotIO: scans, IMU samples, images in; velocity commands out
    ...the mission runs...
    pose_errors(mission.track_log, io.truth, frame)

Nothing that `SimIO` hands to the mission holds the simulator's pose or its floor plan. (An
image still carries `truth` for the stand-in readers of sim/standins.py, as before: they
stand in for a model that looks at the picture, and the mission never reads that field.)
`SimIO.truth` keeps the true pose of the LiDAR at every tick, for scoring afterwards.

The two comparison modes of tools/run_patrol.py live here too, on the simulator's side of
the fence, because both need the truth:

    TruthLocalizer    answers like ssp.localize.Localizer, with the simulator's own pose
    floorplan_grid    the site's floor plan on the cells of the built grid
"""
from __future__ import annotations

import math

import numpy as np

from ssp import gridmap
from ssp.interfaces import CameraMount, Observation
from ssp.localize import Fix
from ssp.motion import pose_from_2d

from . import scene
from .adapters import SimBase, SimSource
from .robot import Pose2D, SimRobot
from .score import Frame, distance_to_obstacles


class SimIO:
    def __init__(self, robot: SimRobot, base: SimBase | None = None):
        self.robot = robot
        self.base = base or SimBase(robot)
        self._source = SimSource(robot)
        self._scan: tuple | None = None
        self._imu: list[tuple] = []
        self.rings: np.ndarray | None = None      # ring of every point of the last scan (for a viewer)
        self.truth: list[tuple] = []              # per tick: time, x, y, yaw of the LiDAR in the world. For scoring only
        self.refused = 0                          # ticks in which the simulator refused a commanded move: something was in the way
        robot.imu_since_last_call()               # the run starts now: drop what came before

    def lidar_truth(self) -> tuple[float, float, float]:
        p = self.robot.pose
        return p.x + scene.HEAD_X * math.cos(p.yaw), p.y + scene.HEAD_X * math.sin(p.yaw), p.yaw

    # ------------------------------------------------------------------ ssp.mission.RobotIO
    def advance(self, dt: float) -> None:
        """One step of the simulator with the command that is in force, and the LiDAR revolution
        that ran meanwhile (skewed by the motion, as a real one is)."""
        robot = self.robot
        before, t0 = Pose2D(**vars(robot.pose)), robot.time
        commanded = self.base.watchdog.command() != (0.0, 0.0, 0.0)
        if not self.base.step(dt) and commanded:
            self.refused += 1
        scan = robot.lidar_scan(before, robot.pose)
        self._scan = (scan["xyz"].astype(np.float64), t0 + scan["t"].astype(np.float64))
        self.rings = scan["ring"]
        self._imu.extend(robot.imu_since_last_call())
        self.truth.append((robot.time, *self.lidar_truth()))

    def now(self) -> float:
        return self.robot.time

    def scan(self) -> tuple[np.ndarray, np.ndarray] | None:
        scan, self._scan = self._scan, None
        return scan

    def imu(self) -> list[tuple]:
        rows, self._imu = self._imu, []
        return rows

    def image(self) -> Observation:
        obs = self._source.grab()
        obs.pose, obs.mount, obs.yaw_rate = None, CameraMount(), 0.0       # the mission puts in what its own stack knows
        return obs

    def move(self, vx: float, vy: float, wz: float) -> None:
        self.base.move(vx, vy, wz)

    def stop(self) -> None:
        self.base.stop()


class TruthLocalizer:
    """`--pose truth`: the simulator's pose of the LiDAR, expressed in the map frame, in the
    shape of a localiser's answer. Always valid, no delay, no error: the comparison case."""

    def __init__(self, io: SimIO, frame: Frame, lidar_height_m: float):
        self.io, self.frame, self.height = io, frame, lidar_height_m
        self.last_frame = None
        self.valid_count = self.invalid_count = 0

    def update(self, xyz: np.ndarray, t: np.ndarray) -> Fix:
        x, y, yaw = self.io.lidar_truth()
        mx, my = self.frame.to_map(np.array([[x, y]]))[0]
        self.valid_count += 1
        return Fix(float(np.max(t)) if len(t) else self.io.now(), pose_from_2d(float(mx), float(my), yaw - self.frame.turn, self.height),
                   True, "", 1.0, 0.0, int(len(xyz)), 0.0, 0.0, 0.0, "truth", False)


def floorplan_grid(site, frame: Frame, like: gridmap.GridMap) -> gridmap.GridMap:
    """`--map floorplan`: the site's floor plan on the cells of `like` (the grid built from the
    mapping drive, so that both live in the same frame). A cell is occupied if its centre lies
    in a wall, an obstacle or a ladder, or outside the building; every other cell is free."""
    nx, ny = like.cells.shape
    i, j = np.meshgrid(np.arange(nx), np.arange(ny), indexing="ij")
    centres = np.column_stack([like.origin[0] + (i.ravel() + 0.5) * like.cell_m, like.origin[1] + (j.ravel() + 0.5) * like.cell_m])
    world = frame.to_world(centres)
    x0, y0, x1, y1 = site.bounds
    outside = (world[:, 0] < x0) | (world[:, 0] > x1) | (world[:, 1] < y0) | (world[:, 1] > y1)
    occupied = (distance_to_obstacles(site, world) <= 0.5 * like.cell_m) | outside
    cells = np.where(occupied, gridmap.OCCUPIED, gridmap.FREE).astype(np.uint8).reshape(nx, ny)
    return gridmap.GridMap(like.origin, cells, like.cell_m)


def pose_errors(track_log: list[tuple], truth: list[tuple], frame: Frame) -> dict:
    """The localiser's poses of a run (ssp.mission.Mission.track_log: time, x, y, yaw of the LiDAR
    in the map, valid) against the true ones at the same times. `frame` says where the map lies
    in the world (sim.score.map_frame), so the errors include the map's own distortion. Poses
    handed out while INVALID are scored apart: nothing is steered by them."""
    if not track_log or not truth:
        return {"fixes": 0}
    est, tru = np.array(track_log, float), np.array(truth, float)
    yaw_true = np.interp(est[:, 0], tru[:, 0], np.unwrap(tru[:, 3]))
    xy_true = np.column_stack([np.interp(est[:, 0], tru[:, 0], tru[:, 1]), np.interp(est[:, 0], tru[:, 0], tru[:, 2])])
    pos = np.linalg.norm(frame.to_world(est[:, 1:3]) - xy_true, axis=1)
    d = est[:, 3] + frame.turn - yaw_true
    yaw = np.degrees(np.arctan2(np.sin(d), np.cos(d)))
    valid = est[:, 4] > 0
    stat = lambda v: {"rms": float(np.sqrt((v ** 2).mean())), "max": float(np.abs(v).max())} if len(v) else {}
    return {"fixes": int(len(est)), "valid": int(valid.sum()), "invalid": int((~valid).sum()),
            "position_error_m": stat(pos[valid]), "heading_error_deg": stat(yaw[valid]),
            "position_error_while_invalid_m": stat(pos[~valid])}


BODY_LENGTH_M, BODY_WIDTH_M = 1.10, 0.45         # the B2 standing, Unitree's data sheet (1098 x 450 mm). CONFIRM on the robot


def body_contacts(truth: list[tuple], site, every_m: float = 0.05) -> dict:
    """Scoring, from the true poses of a run: where did the robot's BODY touch something?

    The simulator stops the robot with a disc of 0.42 m around the body centre (sim/robot.py):
    wider than the B2 by 0.2 m on either side, shorter by 0.13 m at nose and tail. This looks
    at the same run with the B2's own outline, a rectangle of its length and width centred on
    the body centre: a tick counts if a point of that outline (one every `every_m`) lies in a
    wall, an obstacle or a ladder footprint, or outside the building. `contacts` counts the
    starts of such stretches, `ticks` every tick in one. `least_clearance_m` is the smallest
    distance from the outline to anything, over the whole run."""
    if not truth:
        return {"ticks_scored": 0}
    t = np.array(truth, float)
    cx, cy = t[:, 1] - scene.HEAD_X * np.cos(t[:, 3]), t[:, 2] - scene.HEAD_X * np.sin(t[:, 3])
    hl, hw = BODY_LENGTH_M / 2, BODY_WIDTH_M / 2
    along = np.arange(-hl, hl + 1e-9, every_m)
    across = np.arange(-hw, hw + 1e-9, every_m)
    outline = np.vstack([np.column_stack([along, np.full(len(along), hw)]), np.column_stack([along, np.full(len(along), -hw)]),
                         np.column_stack([np.full(len(across), hl), across]), np.column_stack([np.full(len(across), -hl), across])])
    c, s = np.cos(t[:, 3])[:, None], np.sin(t[:, 3])[:, None]
    wx = cx[:, None] + c * outline[:, 0] - s * outline[:, 1]
    wy = cy[:, None] + s * outline[:, 0] + c * outline[:, 1]
    d = distance_to_obstacles(site, np.column_stack([wx.ravel(), wy.ravel()])).reshape(wx.shape)
    x0, y0, x1, y1 = site.bounds
    outside = (wx < x0) | (wx > x1) | (wy < y0) | (wy > y1)
    touching = ((d <= 0.0) | outside).any(axis=1)
    starts = touching & ~np.concatenate([[False], touching[:-1]])
    return {"ticks_scored": int(len(t)), "contacts": int(starts.sum()), "ticks": int(touching.sum()),
            "least_clearance_m": float(np.where(outside, 0.0, d).min()), "outline_m": [BODY_LENGTH_M, BODY_WIDTH_M],
            "first_at_s": [round(float(v), 1) for v in t[starts, 0][:10]]}


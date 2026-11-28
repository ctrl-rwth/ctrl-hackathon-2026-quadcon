"""A scripted patrol of the simulated site: visit every ladder's label, record what the sensors see.

The route comes from the known layout (see nav.py), so this is a data generator and a regression
test for perception code. It says nothing about how well the real robot can navigate.
"""
from __future__ import annotations

import math
from typing import Callable, Iterator

from . import layout as L
from . import nav
from .robot import SimRobot, wrap_angle

DT = 0.1                      # s per tick
SPEED = 0.5                   # m/s
TURN_RATE = 0.9               # rad/s
PLAN_INFLATE = 0.5            # m: robot radius 0.42 + margin
STANDOFFS = (1.0, 1.2, 0.9, 1.5, 0.8)   # camera-to-tag distances to try, in this order


def base_pose_for(ladder: L.Ladder, distance_m: float, camera_offset: float) -> tuple[float, float, float]:
    """Body pose that puts the camera `distance_m` in front of the ladder's tag, looking at it.
    `camera_offset` is how far the camera sits ahead of the body centre (SimRobot.camera_offset)."""
    cx, cy, yaw = ladder.inspection_pose(distance_m)
    return cx - camera_offset * math.cos(yaw), cy - camera_offset * math.sin(yaw), yaw


def _turn(robot: SimRobot, yaw: float) -> Iterator[None]:
    while abs(err := wrap_angle(yaw - robot.pose.yaw)) > 1e-3:
        step = max(-TURN_RATE * DT, min(TURN_RATE * DT, err))
        robot.move_to(robot.pose.x, robot.pose.y, robot.pose.yaw + step, DT, check=False)
        yield


def _go(robot: SimRobot, x: float, y: float) -> Iterator[None]:
    yield from _turn(robot, math.atan2(y - robot.pose.y, x - robot.pose.x))
    while (d := math.hypot(x - robot.pose.x, y - robot.pose.y)) > 1e-3:
        s = min(SPEED * DT, d)
        nx, ny = robot.pose.x + (x - robot.pose.x) * s / d, robot.pose.y + (y - robot.pose.y) * s / d
        if not robot.move_to(nx, ny, robot.pose.yaw, DT):
            raise RuntimeError(f"tour blocked at ({nx:.2f}, {ny:.2f})")
        yield


def patrol(robot: SimRobot, on_tick: Callable[[str], None]) -> list[dict]:
    """Drive start -> every ladder (nearest first) -> start. `on_tick(note)` is called after every
    tick; note is "" while driving and "inspect:<ladder_id>" when standing in front of a label.
    Returns one entry per ladder with the pose used, or the reason it was skipped."""
    grid = nav.Grid(robot.site, PLAN_INFLATE)
    todo, visits = list(robot.site.ladders), []
    while todo:
        here = (robot.pose.x, robot.pose.y)
        lad = min(todo, key=lambda l: math.hypot(l.xy[0] - here[0], l.xy[1] - here[1]))
        todo.remove(lad)
        for dist in STANDOFFS:
            bx, by, yaw = base_pose_for(lad, dist, robot.camera_offset)
            path = grid.plan(here, (bx, by))
            if path:
                break
        else:
            visits.append({"ladder_id": lad.ladder_id, "reached": False, "why": "no free standoff pose"})
            continue
        for wx, wy in [*path[1:-1], (bx, by)]:
            for _ in _go(robot, wx, wy):
                on_tick("")
        for _ in _turn(robot, yaw):
            on_tick("")
        on_tick(f"inspect:{lad.ladder_id}")
        visits.append({"ladder_id": lad.ladder_id, "reached": True, "standoff_m": dist,
                       "pose": [round(bx, 3), round(by, 3), round(yaw, 4)]})
    sx, sy, syaw = robot.site.start_pose
    for wx, wy in (grid.plan((robot.pose.x, robot.pose.y), (sx, sy)) or [])[1:]:
        for _ in _go(robot, wx, wy):
            on_tick("")
    for _ in _turn(robot, syaw):
        on_tick("")
    return visits

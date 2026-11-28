"""The teleoperator's stand-in: drives the simulated robot the way a person with a joystick would.

The patrol itself is ssp/mission.py and gets nothing from here. What is left in this module
can see, like the person it stands in for: `Navigator` steers by the simulator's TRUE pose
and plans on the site's FLOOR PLAN, and `survey_points` spreads the points of the tour over
the free floor. tools/sim_teach.py uses both to record the mapping drive; nothing else does.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import numpy as np

from . import nav
from .adapters import SimBase
from .robot import SimRobot, wrap_angle

DT = 0.1


@dataclass
class MissionConfig:
    survey_spacing_m: float = 2.5
    plan_inflate_m: float = 0.5
    # The mapping drive keeps this much between the body centre and anything: half the B2's length
    # (0.55 m) plus 0.2 m, so that the nose stays off the walls in the full turns. A person with a
    # joystick does the same. Where a door is too narrow for it, plan_inflate_m is used. CONFIRM
    teach_inflate_m: float = 0.75
    speed: float = 0.5
    turn_rate: float = 0.9


class Navigator:
    """Go-to-goal on top of velocity commands.

    Path: A* on the occupancy grid, corners cut where a straight line is free.
    Control law, per waypoint, with e = heading error to the waypoint and d = distance to it:

        wz = clip(2.0 * e, +-turn_rate)                 turn towards the waypoint
        vx = 0                      if |e| > 0.35 rad    first turn on the spot ...
        vx = clip(1.5 * d, speed) * cos(e)   otherwise   ... then drive, slower near the goal

    The cos(e) term slows the robot down while it is still correcting its heading, so that it
    does not cut into obstacles next to the path. Every command goes through the base's
    watchdog and speed limits. Obstacle stop: the base refuses moves into an obstacle; if the
    robot makes less than 2 cm of progress in 3 s the leg is given up.

    Fails when: the goal is not reachable on the grid; something that is not on the grid stands
    in the way (the leg is given up, there is no replanning); the pose is wrong (it trusts it).
    """

    def __init__(self, robot: SimRobot, base: SimBase, grid: nav.Grid, cfg: MissionConfig, on_tick: Callable[[], None]):
        self.robot, self.base, self.grid, self.cfg, self.on_tick = robot, base, grid, cfg, on_tick

    def _tick(self) -> None:
        self.base.step(DT)
        self.on_tick()

    def settle(self, ticks: int = 2) -> None:
        """Stand still so that the next frame is not blurred."""
        for _ in range(ticks):
            self.base.stop()
            self._tick()

    def turn_to(self, yaw: float) -> None:
        for _ in range(200):
            e = wrap_angle(yaw - self.robot.pose.yaw)
            if abs(e) < 0.01:
                break
            self.base.move(0.0, 0.0, float(np.clip(e / DT, -self.cfg.turn_rate, self.cfg.turn_rate)))
            self._tick()

    def straight_to(self, x: float, y: float, yaw: float | None = None) -> bool:
        """Drive to a point without planning. Returns False if the robot got stuck on the way."""
        stuck, last = 0, (self.robot.pose.x, self.robot.pose.y, self.robot.pose.yaw)
        reached = False
        for _ in range(600):
            p = self.robot.pose
            d = math.hypot(x - p.x, y - p.y)
            if d < 0.03:
                reached = True
                break
            e = wrap_angle(math.atan2(y - p.y, x - p.x) - p.yaw)
            wz = float(np.clip(2.0 * e, -self.cfg.turn_rate, self.cfg.turn_rate))
            vx = 0.0 if abs(e) > 0.35 else min(self.cfg.speed, 1.5 * d, d / DT) * math.cos(e)
            self.base.move(vx, 0.0, wz)
            self._tick()
            q = self.robot.pose
            moved = math.hypot(q.x - last[0], q.y - last[1]) + abs(wrap_angle(q.yaw - last[2]))
            stuck = stuck + 1 if moved < 0.0007 else 0
            last = (q.x, q.y, q.yaw)
            if stuck > 30:                               # nothing has changed for 3 s: something is in the way
                break
        self.base.stop()
        if yaw is not None:
            self.turn_to(yaw)
        return reached

    def go_to(self, x: float, y: float, yaw: float | None = None) -> bool:
        path = self.grid.plan((self.robot.pose.x, self.robot.pose.y), (x, y))
        if not path:
            return False
        for wx, wy in [*path[1:-1], (x, y)]:
            if not self.straight_to(wx, wy):
                return False
        if yaw is not None:
            self.turn_to(yaw)
        return True

    def free(self, x: float, y: float) -> bool:
        i, j = self.grid.cell(x, y)
        nx, ny = self.grid.shape
        return 0 <= i < nx and 0 <= j < ny and not self.grid.blocked[i, j]

    def sees(self, x: float, y: float, tx: float, ty: float, stop_short_m: float = 0.9) -> bool:
        """No wall between (x, y) and the target? Checked on the grid up to `stop_short_m` before
        the target, because the target itself (a ladder) is an obstacle on the grid."""
        d = math.hypot(tx - x, ty - y)
        if d <= stop_short_m:
            return True
        f = (d - stop_short_m) / d
        return self.grid.line_free((x, y), (x + f * (tx - x), y + f * (ty - y)))


def survey_points(grid: nav.Grid, start: tuple[float, float], spacing: float) -> list[tuple[float, float]]:
    """Points spread over the free floor, visited nearest first."""
    nx, ny = grid.shape
    step = max(1, int(round(spacing / nav.CELL)))
    pts = []
    for i in range(step // 2, nx, step):
        for j in range(step // 2, ny, step):
            best = None
            for di in range(-4, 5):                     # nearest free cell within 0.4 m
                for dj in range(-4, 5):
                    a, b = i + di, j + dj
                    if 0 <= a < nx and 0 <= b < ny and not grid.blocked[a, b]:
                        d = di * di + dj * dj
                        if best is None or d < best[0]:
                            best = (d, a, b)
            if best:
                pts.append(grid.xy(best[1], best[2]))
    order, here = [], start
    while pts:
        nxt = min(pts, key=lambda p: math.dist(p, here))
        pts.remove(nxt)
        order.append(nxt)
        here = nxt
    return order

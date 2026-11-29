"""A path on the occupancy grid, as a few waypoints.

    planner = Planner(built.grid)                     # the grid of ssp.mapping.Map, or any ssp.gridmap.GridMap
    plan = planner.plan((x0, y0), (x1, y1))           # map frame, metres
    plan.ok, plan.waypoints, plan.goal, plan.goal_moved_m, plan.length_m, plan.why

1. Blocked cells: occupied cells grown by the robot's half width plus a margin, and every cell
   the mapping drive never saw. The point that is planned for is the LiDAR, because that is the
   point the localiser reports; the margin has to cover the rest (see `PlannerConfig`).
2. A goal in a blocked cell is moved to the nearest cell that is not, if one lies within 0.5 m.
   The plan says by how much (`goal_moved_m`); nothing is moved silently. A start in a blocked
   cell is treated the same way (the robot stands where it stands): the path begins at the real
   start and goes straight to the nearest free cell.
3. 8-connected A* over the free cells (ssp/gridmap.plan).
4. Waypoints that a straight free line can skip are dropped (ssp/gridmap.shorten): a path
   through an open room is two points. Round a corner it is a handful, some of them only one or
   two cells apart, because the grown corner is round and the path follows it. The follower
   passes such points without stopping.

No plan (`ok` is False and `why` says which): start or goal outside the map; goal blocked with
no free cell within 0.5 m; no connection (a door that was closed while mapping, or a passage
narrower than twice the inflation).

Fails when: the map is wrong (see ssp/gridmap.py); something stands in the way that was not
there while mapping: the plan goes through it, and only the follower's stop zone
(ssp/follow.py) keeps the robot off it. There is no replanning around such an obstacle here.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import gridmap


@dataclass
class PlannerConfig:
    # Unitree's data sheet gives the B2 as 1098 x 450 x 645 mm standing; half of the width. CONFIRM on the robot
    robot_half_width_m: float = 0.23
    # What the half width does not cover: the pose is the LiDAR's and not the body centre's (their
    # offset is unknown), the localiser was off by up to 0.17 m in simulation, the follower
    # arrives within 0.15 m, and a wall on the grid is drawn up to half a cell (0.05 m) too thin. CONFIRM
    margin_m: float = 0.20
    goal_snap_m: float = 0.5             # a blocked goal or start may be moved this far (the owner's number)
    unknown_blocks: bool = True          # the robot does not plan through places the mapping drive never saw
    # Room to turn: a path keeps this far from obstacles where it can (the B2's corners sweep 0.59 m
    # round its centre when it turns at a corner of the path). Nearer is allowed, at a cost: each
    # metre walked at distance d < prefer_clearance_m counts 1 + clearance_weight * (prefer - d) / prefer. CONFIRM
    prefer_clearance_m: float = 0.75
    clearance_weight: float = 4.0

    @property
    def inflate_m(self) -> float:
        return self.robot_half_width_m + self.margin_m


@dataclass
class Plan:
    waypoints: list[tuple[float, float]] = field(default_factory=list)   # first: the start, last: the goal that is driven to
    goal: tuple[float, float] | None = None          # the goal that is driven to (the one asked for, or the moved one)
    goal_moved_m: float = 0.0                        # how far the goal was moved; 0.0 if it was free
    start_moved_m: float = 0.0                       # how far the first leg goes to get out of blocked cells
    length_m: float = 0.0
    why: str = ""                                    # why there is no plan

    @property
    def ok(self) -> bool:
        return not self.why and len(self.waypoints) >= 1


def clearance_penalty(grid: gridmap.GridMap, prefer_m: float, weight: float) -> np.ndarray | None:
    """Per cell: weight * (prefer_m - d) / prefer_m where d (distance to the nearest occupied cell)
    is below prefer_m, else 0."""
    if prefer_m <= 0.0 or weight <= 0.0:
        return None
    occ = grid.cells == gridmap.OCCUPIED
    if not occ.any():
        return np.zeros(occ.shape, float)
    try:
        import cv2
        d = cv2.distanceTransform((~occ).astype(np.uint8), cv2.DIST_L2, 5) * grid.cell_m
    except ImportError:                                   # no OpenCV on the robot: the same by shifting, up to prefer_m
        r = int(math.ceil(prefer_m / grid.cell_m))
        d = np.full(occ.shape, prefer_m)
        for di in range(-r, r + 1):
            for dj in range(-r, r + 1):
                dist = math.hypot(di, dj) * grid.cell_m
                if dist >= prefer_m:
                    continue
                shifted = np.zeros_like(occ)
                a0, a1 = max(0, di), occ.shape[0] + min(0, di)
                b0, b1 = max(0, dj), occ.shape[1] + min(0, dj)
                shifted[a0:a1, b0:b1] = occ[a0 - di:a1 - di, b0 - dj:b1 - dj]
                d = np.where(shifted, np.minimum(d, dist), d)
    return weight * np.clip(prefer_m - d, 0.0, None) / prefer_m


class Planner:
    def __init__(self, grid: gridmap.GridMap, config: PlannerConfig | None = None):
        self.grid, self.config = grid, config or PlannerConfig()
        self.blocked = grid.blocked(self.config.inflate_m, self.config.unknown_blocks)
        self.penalty = clearance_penalty(grid, self.config.prefer_clearance_m, self.config.clearance_weight)

    def inside(self, x: float, y: float) -> bool:
        i, j = self.grid.index(x, y)
        return 0 <= i < self.blocked.shape[0] and 0 <= j < self.blocked.shape[1]

    def free(self, x: float, y: float) -> bool:
        """May the robot stand here? Inside the map and not in a blocked cell."""
        return self.inside(x, y) and not self.blocked[self.grid.index(x, y)]

    def line_free(self, a: tuple[float, float], b: tuple[float, float]) -> bool:
        return gridmap.line_free(self.grid, self.blocked, a, b)

    def nearest_free(self, x: float, y: float, within_m: float | None = None) -> tuple[float, float] | None:
        """Centre of the nearest cell that is not blocked, at most `within_m` (default: the
        config's goal_snap_m) from (x, y); (x, y) itself if it is free; None if there is none."""
        if self.free(x, y):
            return (x, y)
        within_m = self.config.goal_snap_m if within_m is None else within_m
        i0, j0 = self.grid.index(x, y)
        r = int(math.ceil(within_m / self.grid.cell_m)) + 1
        nx, ny = self.blocked.shape
        best, best_d = None, within_m
        for i in range(max(0, i0 - r), min(nx, i0 + r + 1)):
            for j in range(max(0, j0 - r), min(ny, j0 + r + 1)):
                if not self.blocked[i, j]:
                    cx, cy = self.grid.centre(i, j)
                    d = math.hypot(cx - x, cy - y)
                    if d <= best_d:
                        best, best_d = (cx, cy), d
        return best

    def plan(self, start: tuple[float, float], goal: tuple[float, float]) -> Plan:
        start, goal = (float(start[0]), float(start[1])), (float(goal[0]), float(goal[1]))
        if not self.inside(*start):
            return Plan(why="the start is outside the map")
        if not self.inside(*goal):
            return Plan(why="the goal is outside the map")
        snap = self.config.goal_snap_m
        g = self.nearest_free(*goal)
        if g is None:
            return Plan(why=f"the goal is blocked and no free cell lies within {snap:.1f} m of it")
        s = self.nearest_free(*start)
        if s is None:
            return Plan(why=f"the start is blocked and no free cell lies within {snap:.1f} m of it")
        cells = gridmap.plan(self.grid, self.blocked, s, g, self.penalty)
        if cells is None:
            return Plan(goal=g, goal_moved_m=math.dist(g, goal), why="no free connection between start and goal on the map")
        # A* returns cell centres: put the exact end points back, then drop what a straight line can skip.
        path = [s] + cells[1:-1] + [g] if len(cells) > 1 else [s, g]
        path = gridmap.shorten(self.grid, self.blocked, path, self.penalty) if len(path) > 2 else path
        if s != start:
            path = [start] + path
        if len(path) >= 2 and math.dist(path[0], path[1]) < 1e-9:
            path = path[1:]
        if len(path) == 1:
            path = [start, g]
        return Plan(path, g, math.dist(g, goal), math.dist(s, start), float(sum(math.dist(a, b) for a, b in zip(path, path[1:]))))

    def clearance_m(self, x: float, y: float, limit_m: float = 2.0) -> float:
        """Distance from (x, y) to the nearest OCCUPIED cell centre on the grid (not grown), capped
        at `limit_m`. For reports and tests."""
        occ = np.argwhere(self.grid.cells == gridmap.OCCUPIED)
        if not len(occ):
            return limit_m
        centres = np.column_stack([self.grid.origin[0] + (occ[:, 0] + 0.5) * self.grid.cell_m,
                                   self.grid.origin[1] + (occ[:, 1] + 0.5) * self.grid.cell_m])
        return float(min(limit_m, np.hypot(centres[:, 0] - x, centres[:, 1] - y).min()))

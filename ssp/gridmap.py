"""2D occupancy grid from LiDAR scans and their poses, and A* on it.

Build: every scan is turned into the map frame with its pose. Points between 0.12 m and 1.6 m
above the floor are obstacles (lower is floor, higher is ceiling and things the robot walks
under). A cell is occupied once enough points from enough different scans fell into it; the
cells between the LiDAR and each obstacle point are free. Everything else is unknown.

Plan: the occupied cells are grown by the robot's radius, then 8-connected A* runs on what is
left. Unknown cells count as blocked: the robot does not plan through places it has not seen.

Fails when: the poses drift (walls are drawn twice and close passages that are open), the body
tilts more than allowed for (far floor is taken for obstacles), glass or
thin table legs are missed by the LiDAR, people standing still during mapping become walls,
and anything lower than 0.12 m (a cable ramp, a threshold, the feet of a ladder) is not on the
map at all.
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

import numpy as np

CELL_M = 0.10
# Metres above the floor. The lower limit was 0.15 m, and a EUR pallet is 0.144 m high: its top
# was no obstacle, 106 of the 177 grid cells under a simulated ladder on a pallet were free and
# the patrol would have walked onto it. With 0.12 m and the floor fitted in every scan, the two
# real recordings we have (1134 scans) hold no scan in which the strip ahead of the robot fills
# that 0.15 m leaves empty; with 0.10 m there are six (the robot's lifted feet). CONFIRM
OBSTACLE_Z = (0.12, 1.6)
MIN_HITS = 4                    # points in a cell before it counts as occupied. CONFIRM
MIN_SCANS = 2                   # ... from at least this many scans (one scan of a person walking by is not a wall)
# ... and not seen through much more often than hit. With poses that are a little wrong a wall is
# drawn several times side by side; the copies are hit by a few scans and looked through by many.
MIN_HIT_SHARE = 0.25            # scans that hit the cell / scans whose rays passed through it. CONFIRM
MAX_RANGE_M = 6.0               # points further away are not used. CONFIRM
# The body pitches and rolls by a degree or two while walking, so far floor points appear to
# rise: at 6 m, 1.7 deg is 18 cm. The lower height limit therefore grows with range. CONFIRM
TILT_ALLOWANCE = 0.03           # metres of height per metre of range
UNKNOWN, FREE, OCCUPIED = 0, 1, 2


@dataclass
class GridMap:
    origin: tuple[float, float]         # map coordinates of the corner of cell (0, 0)
    cells: np.ndarray                   # (nx, ny) uint8: UNKNOWN / FREE / OCCUPIED
    cell_m: float = CELL_M

    def index(self, x: float, y: float) -> tuple[int, int]:
        return int(math.floor((x - self.origin[0]) / self.cell_m)), int(math.floor((y - self.origin[1]) / self.cell_m))

    def centre(self, i: int, j: int) -> tuple[float, float]:
        return self.origin[0] + (i + 0.5) * self.cell_m, self.origin[1] + (j + 0.5) * self.cell_m

    def blocked(self, inflate_m: float, unknown_blocks: bool = True) -> np.ndarray:
        """Cells the robot's centre must not enter: every cell whose centre is within `inflate_m`
        of the centre of an occupied cell."""
        occ = self.cells == OCCUPIED
        r = int(math.ceil(inflate_m / self.cell_m))
        reach = (inflate_m / self.cell_m) ** 2 + 1e-9
        out = occ.copy()
        for di in range(-r, r + 1):
            for dj in range(-r, r + 1):
                if di * di + dj * dj <= reach and (di or dj):
                    shifted = np.zeros_like(occ)
                    a0, a1 = max(0, di), occ.shape[0] + min(0, di)
                    b0, b1 = max(0, dj), occ.shape[1] + min(0, dj)
                    shifted[a0:a1, b0:b1] = occ[a0 - di:a1 - di, b0 - dj:b1 - dj]
                    out |= shifted
        if unknown_blocks:
            out |= self.cells == UNKNOWN
        return out

    def image(self) -> np.ndarray:
        """Grey picture, x to the right, y up: unknown grey, free white, occupied black."""
        img = np.full(self.cells.shape, 128, np.uint8)
        img[self.cells == FREE] = 255
        img[self.cells == OCCUPIED] = 0
        return np.ascontiguousarray(img.T[::-1])


def obstacle_points(points: np.ndarray, heights: np.ndarray, tilt_allowance: float = 0.0) -> np.ndarray:
    """Which points of one scan are obstacles for the robot: in the height band and near enough.
    points: (N, 3) in the LiDAR frame. heights: (N,) above the floor. Returns a boolean mask."""
    rng = np.hypot(points[:, 0], points[:, 1])
    return (heights > OBSTACLE_Z[0] + tilt_allowance * rng) & (heights < OBSTACLE_Z[1]) & (rng < MAX_RANGE_M)


def from_obstacles(obstacles: list[np.ndarray], origins: list[tuple[float, float]], cell_m: float = CELL_M,
                   margin_m: float = 1.0, ray_step: int = 4) -> GridMap:
    """obstacles: per scan, (M, 2) obstacle points in the map frame. origins: per scan, where the
    LiDAR stood. A cell is occupied if enough points from enough scans fell into it and it was
    not seen through far more often; cells between the LiDAR and an obstacle point are free."""
    allp = np.vstack(list(obstacles) + [np.array(origins, float).reshape(-1, 2)])     # the origins too: scans may hold no obstacle
    lo, hi = allp.min(0) - margin_m, allp.max(0) + margin_m
    shape = tuple(np.ceil((hi - lo) / cell_m).astype(int))
    hits = np.zeros(shape, np.int32)
    scans_hit = np.zeros(shape, np.int32)
    passes = np.zeros(shape, np.int32)              # scans whose rays went through the cell
    for p, o in zip(obstacles, origins):
        if not len(p):
            continue                                # a scan without a single obstacle point
        ij = np.floor((p - lo) / cell_m).astype(int)
        np.add.at(hits, (ij[:, 0], ij[:, 1]), 1)
        uniq = np.unique(ij, axis=0)
        scans_hit[uniq[:, 0], uniq[:, 1]] += 1
        # Free space: sample the straight line from the LiDAR to every `ray_step`-th point.
        ends = p[::ray_step]
        vec = ends - np.array(o)
        n = np.maximum(1, (np.linalg.norm(vec, axis=1) / (cell_m * 0.7)).astype(int))
        through = np.zeros(shape, bool)
        for k in range(1, int(n.max())):
            alive = k < n - 1                      # stop one sample short of the obstacle itself
            if not alive.any():
                break
            q = np.array(o) + vec[alive] * (k / n[alive])[:, None]
            qi = np.floor((q - lo) / cell_m).astype(int)
            through[qi[:, 0], qi[:, 1]] = True
        passes += through
    cells = np.full(shape, UNKNOWN, np.uint8)
    cells[passes > 0] = FREE
    cells[(hits >= MIN_HITS) & (scans_hit >= MIN_SCANS) & (scans_hit >= MIN_HIT_SHARE * passes)] = OCCUPIED
    return GridMap((float(lo[0]), float(lo[1])), cells, cell_m)


def build(scans: list[np.ndarray], poses: list[tuple[float, float, float]], lidar_height_m: float,
          cell_m: float = CELL_M, margin_m: float = 1.0, ray_step: int = 4) -> GridMap:
    """scans: (N, 3) points in the LiDAR frame (x forward, z up). poses: (x, y, yaw) of the
    LiDAR in the map frame, one per scan. lidar_height_m: LiDAR above the floor. The LiDAR is
    taken to be level; TILT_ALLOWANCE covers the body's sway. (ssp/mapping.py measures the
    floor in every scan instead and calls `from_obstacles` directly.)"""
    world, origins = [], []
    for pts, (x, y, yaw) in zip(scans, poses):
        p = pts[obstacle_points(pts, pts[:, 2] + lidar_height_m, TILT_ALLOWANCE)]
        c, s = math.cos(yaw), math.sin(yaw)
        world.append(np.column_stack([x + c * p[:, 0] - s * p[:, 1], y + s * p[:, 0] + c * p[:, 1]]))
        origins.append((x, y))
    return from_obstacles(world, origins, cell_m, margin_m, ray_step)


def plan(grid: GridMap, blocked: np.ndarray, start: tuple[float, float], goal: tuple[float, float],
         penalty: np.ndarray | None = None) -> list[tuple[float, float]] | None:
    """8-connected A* from start to goal over the cells that are not blocked. The start cell may
    be blocked (the robot stands where it stands); the goal may not. Returns waypoints or None.
    penalty: extra cost per cell length of entering a cell (e.g. for being near an obstacle);
    it only adds, so the heuristic stays admissible."""
    s, g = grid.index(*start), grid.index(*goal)
    nx, ny = blocked.shape
    inside = lambda c: 0 <= c[0] < nx and 0 <= c[1] < ny
    if not inside(g) or not inside(s) or blocked[g]:
        return None
    h = lambda c: math.hypot(c[0] - g[0], c[1] - g[1])
    best, parent, heap = {s: 0.0}, {}, [(h(s), s)]
    while heap:
        _, cur = heapq.heappop(heap)
        if cur == g:
            path = [cur]
            while path[-1] in parent:
                path.append(parent[path[-1]])
            return [grid.centre(*c) for c in reversed(path)]
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                n = (cur[0] + di, cur[1] + dj)
                if (di or dj) and inside(n) and not blocked[n]:
                    step = math.hypot(di, dj)
                    cost = best[cur] + step * (1.0 + (penalty[n] if penalty is not None else 0.0))
                    if cost < best.get(n, 1e18):
                        best[n], parent[n] = cost, cur
                        heapq.heappush(heap, (cost + h(n), n))
    return None


def line_free(grid: GridMap, blocked: np.ndarray, a: tuple[float, float], b: tuple[float, float]) -> bool:
    n = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) / (grid.cell_m / 2)))
    for k in range(n + 1):
        i, j = grid.index(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)
        if not (0 <= i < blocked.shape[0] and 0 <= j < blocked.shape[1]) or blocked[i, j]:
            return False
    return True


def line_penalty(grid: GridMap, penalty: np.ndarray, a: tuple[float, float], b: tuple[float, float]) -> float:
    """The highest penalty on the straight line from a to b."""
    n = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) / (grid.cell_m / 2)))
    worst = 0.0
    for k in range(n + 1):
        i, j = grid.index(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)
        if 0 <= i < penalty.shape[0] and 0 <= j < penalty.shape[1]:
            worst = max(worst, float(penalty[i, j]))
    return worst


def shorten(grid: GridMap, blocked: np.ndarray, path: list[tuple[float, float]],
            penalty: np.ndarray | None = None) -> list[tuple[float, float]]:
    """Drop waypoints that a straight free line can skip. With a penalty, only where the straight
    line comes no nearer to an obstacle than the path it replaces (its penalty is not higher)."""
    out, i = [path[0]], 0
    while i < len(path) - 1:
        j = len(path) - 1
        def ok(i, j):
            if not line_free(grid, blocked, path[i], path[j]):
                return False
            if penalty is None:
                return True
            along = max(line_penalty(grid, penalty, path[k], path[k + 1]) for k in range(i, j))
            return line_penalty(grid, penalty, path[i], path[j]) <= along + 1e-9
        while j > i + 1 and not ok(i, j):
            j -= 1
        out.append(path[j])
        i = j
    return out

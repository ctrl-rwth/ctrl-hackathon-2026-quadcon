"""A short scan route instead of walking the whole mapping drive again.

The mapping drive (a person with a joystick, or tools/sim_teach.py in simulation) goes slowly
over every part of the site and turns round at many places; walking all of it again takes
minutes per room. Ladders stand at walls and obstacles, and those are the OCCUPIED cells of the
map built from that drive. So the patrol only has to stand at a few places from which the camera
sees every occupied cell once, and turn only as far as needed there:

1. Candidates: points of the mapping drive's path every CANDIDATE_EVERY_M that the planner
   allows the robot to stand on (the operator has been there: they are known to be free) and
   that are at least SPIN_CLEARANCE_M from everything, so that turning there touches nothing.
2. What a candidate sees: rays every 1 deg on the map, up to VIEW_M, stopping at the first
   occupied cell. That cell is "seen" from there.
3. Stops: greedily the candidate that sees most of what is not seen yet, until WANT_COVERED of
   what any candidate can see is seen, or the next one would add less than MIN_NEW_CELLS.
4. At each stop, headings 30 deg apart are chosen greedily until every newly seen cell lies
   within the camera's half field of view of one of them; they are visited in one sweep.
5. Between stops the planner's paths: the same safety rules as everywhere else.

Uses only the map and the path the map was built from; nothing of the simulator. Fails when: a
ladder stands where the map has no occupied cell (lower than gridmap.OBSTACLE_Z, or a person
stood there while mapping); a ladder is seen only edge-on from every stop; the map is wrong.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import gridmap
from .planner import Planner

CANDIDATE_EVERY_M = 0.5
VIEW_M = 5.0                 # a sighting further away joins no track (tracker.MAX_RANGE_FOR_TRACK_M). CONFIRM
WANT_COVERED = 0.80          # of all occupied cells that any candidate sees: 0.95 took 4 stops in a 9 x 9 m room. CONFIRM
MIN_NEW_CELLS = 40           # a stop must add at least 4 m of wall. CONFIRM
HALF_FOV_DEG = 40.0          # the D457's colour camera is 90 deg wide; 5 deg margin on each side. CONFIRM
HEADING_STEP_DEG = 30.0
# The headings of a stop are turned through in one sweep with goals at most this far apart: every
# goal costs a slow-down (the follower closes in on a heading exponentially), and the camera takes
# a frame every look_after_deg while turning anyway. Below 180 so that the turn goes the right way.
SWEEP_GOAL_DEG = 150.0
RAYS = 360
# While scanning, frames are taken more often than on the taught route (mission.MissionConfig:
# 1 s and 20 deg): turning at 0.5 rad/s, a ladder stays 3 s in the 90 deg wide image, and the
# tracker needs 3 sightings. It costs computing, not robot time. CONFIRM on the Jetson's frame rate.
SCAN_LOOK_EVERY_S = 0.33
SCAN_LOOK_AFTER_DEG = 10.0
# A stop is where the robot turns on the spot. Its corners then sweep a circle of half its diagonal:
# the B2 is 1.098 x 0.450 m (Unitree's data sheet), so 0.593 m. Plus 0.10 m that nothing may come
# nearer. Measured from the centre of the nearest occupied cell of the map. CONFIRM
SPIN_CLEARANCE_M = math.hypot(1.098 / 2, 0.450 / 2) + 0.10


@dataclass
class Stop:
    x: float
    y: float
    headings: list[float] = field(default_factory=list)      # radians, map frame, in the order they are turned to
    new_cells: int = 0


def wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


def visible(grid: gridmap.GridMap, xy: tuple[float, float], view_m: float = VIEW_M, rays: int = RAYS) -> np.ndarray:
    """Flat indices of the occupied cells that are the first thing hit by a ray from xy."""
    occ = grid.cells == gridmap.OCCUPIED
    nx, ny = occ.shape
    angles = np.linspace(0.0, 2 * math.pi, rays, endpoint=False)
    steps = np.arange(1, int(view_m / (grid.cell_m / 2)) + 1) * (grid.cell_m / 2)
    px = xy[0] + np.outer(np.cos(angles), steps)
    py = xy[1] + np.outer(np.sin(angles), steps)
    i = np.floor((px - grid.origin[0]) / grid.cell_m).astype(int)
    j = np.floor((py - grid.origin[1]) / grid.cell_m).astype(int)
    inside = (i >= 0) & (i < nx) & (j >= 0) & (j < ny)
    hit = np.zeros_like(inside)
    hit[inside] = occ[i[inside], j[inside]]
    first = np.where(hit.any(axis=1), hit.argmax(axis=1), -1)
    rows = np.nonzero(first >= 0)[0]
    return np.unique(i[rows, first[rows]] * ny + j[rows, first[rows]])


def headings_for(grid: gridmap.GridMap, xy: tuple[float, float], cells: np.ndarray, arrive_yaw: float,
                 half_fov_deg: float = HALF_FOV_DEG) -> list[float]:
    """Headings (one sweep, starting nearest to the arrival heading) that put every cell within
    the camera's half field of view of one of them."""
    if not len(cells):
        return []
    ny = grid.cells.shape[1]
    cx, cy = zip(*(grid.centre(int(c // ny), int(c % ny)) for c in cells))
    bearings = np.arctan2(np.array(cy) - xy[1], np.array(cx) - xy[0])
    half = math.radians(half_fov_deg)
    options = [math.radians(d) for d in np.arange(0.0, 360.0, HEADING_STEP_DEG)]
    left = np.ones(len(bearings), bool)
    chosen = []
    while left.any():
        best = max(options, key=lambda h: int((np.abs(np.arctan2(np.sin(bearings[left] - h), np.cos(bearings[left] - h))) <= half).sum()))
        covers = np.abs(np.arctan2(np.sin(bearings - best), np.cos(bearings - best))) <= half
        if not (covers & left).any():
            break
        chosen.append(best)
        left &= ~covers
    if not chosen:
        return []
    # One sweep, counter-clockwise or clockwise, whichever turns less. The largest gap between two
    # chosen headings is the part of the circle that is not turned through.
    best = None
    for sign in (1.0, -1.0):
        offs = sorted((sign * (h - arrive_yaw)) % (2 * math.pi) for h in chosen)
        gaps = [((offs[(k + 1) % len(offs)] - offs[k]) % (2 * math.pi)) or 2 * math.pi for k in range(len(offs))]
        k = int(np.argmax(gaps))
        start = offs[(k + 1) % len(offs)]
        span = (offs[k] - start) % (2 * math.pi) if len(offs) > 1 else 0.0
        cost = min(start, 2 * math.pi - start) + span          # first to the start of the sweep, then through it
        if best is None or cost < best[0]:
            best = (cost, sign, start, span)
    _, sign, start, span = best
    first = arrive_yaw + sign * start
    n = max(1, math.ceil(span / math.radians(SWEEP_GOAL_DEG)))
    goals = [first] + ([first + sign * span * (k + 1) / n for k in range(n)] if span > 1e-6 else [])
    return [wrap(h) for h in goals]


def clearance(grid: gridmap.GridMap, points: list[tuple[float, float]]) -> np.ndarray:
    """Distance from each point to the centre of the nearest occupied cell (inf if there is none)."""
    occ = np.array([grid.centre(i, j) for i, j in np.argwhere(grid.cells == gridmap.OCCUPIED)]).reshape(-1, 2)
    if not len(occ) or not points:
        return np.full(len(points), np.inf)
    p = np.asarray(points, float)
    return np.array([np.min(np.hypot(occ[:, 0] - x, occ[:, 1] - y)) for x, y in p])


def plan_stops(grid: gridmap.GridMap, planner: Planner, path_xy: np.ndarray, start: tuple[float, float],
               view_m: float = VIEW_M, want: float = WANT_COVERED, min_new: int = MIN_NEW_CELLS,
               spin_clearance_m: float = SPIN_CLEARANCE_M) -> list[Stop]:
    """The stops, in the order they are visited (nearest next, from the start), with their headings."""
    pts, last = [], None
    for x, y in np.asarray(path_xy, float).reshape(-1, 2):
        if (last is None or math.dist((x, y), last) >= CANDIDATE_EVERY_M) and planner.free(x, y):
            pts.append((float(x), float(y)))
            last = (x, y)
    if pts:
        room = clearance(grid, pts)
        pts = [p for p, c in zip(pts, room) if c >= spin_clearance_m]
    if not pts:
        return []
    seen = [visible(grid, p, view_m) for p in pts]
    coverable = np.unique(np.concatenate(seen)) if seen else np.array([], int)
    covered: set[int] = set()
    chosen: list[tuple[int, np.ndarray]] = []
    while len(covered) < want * len(coverable):
        gains = [len(set(s.tolist()) - covered) for s in seen]
        k = int(np.argmax(gains))
        if gains[k] < min_new:
            break
        new = np.array(sorted(set(seen[k].tolist()) - covered), int)
        chosen.append((k, new))
        covered |= set(new.tolist())
    # Order: nearest first from the start, then 2-opt (reverse a stretch while that shortens the
    # walk); headings from the direction the robot arrives in.
    order, here, seq = list(chosen), start, []
    while order:
        c = min(order, key=lambda c: math.dist(pts[c[0]], here))
        order.remove(c)
        seq.append(c)
        here = pts[c[0]]
    seq = two_opt(seq, lambda c: pts[c[0]], start)
    here, stops = start, []
    for k, new in seq:
        x, y = pts[k]
        arrive = math.atan2(y - here[1], x - here[0]) if math.dist((x, y), here) > 1e-6 else 0.0
        stops.append(Stop(x, y, headings_for(grid, (x, y), new, arrive), len(new)))
        here = (x, y)
    return stops


def two_opt(seq: list, where, start: tuple[float, float]) -> list:
    """An open path from `start` through every item of `seq`, shortened by reversing stretches
    (straight-line distances) until no reversal helps."""
    pts = [start] + [where(c) for c in seq]
    idx = list(range(1, len(pts)))
    length = lambda order: sum(math.dist(pts[a], pts[b]) for a, b in zip([0] + order, order))
    best, improved = length(idx), True
    while improved:
        improved = False
        for i in range(len(idx) - 1):
            for j in range(i + 1, len(idx)):
                cand = idx[:i] + idx[i:j + 1][::-1] + idx[j + 1:]
                c = length(cand)
                if c < best - 1e-9:
                    idx, best, improved = cand, c, True
    return [seq[k - 1] for k in idx]


def route(planner: Planner, start: tuple[float, float, float], stops: list[Stop]) -> list[tuple[float, float, float]]:
    """Waypoints (x, y, yaw) for Mission.follow_route: the planner's legs between the stops,
    nose first, and at each stop its headings. Starts at `start`, ends at the last stop (the way
    back is Mission.run's, after the inspections)."""
    out = [tuple(start)]
    here = start[:2]
    for s in stops:
        plan = planner.plan(here, (s.x, s.y))
        if not plan.ok:
            continue
        pts = plan.waypoints
        for a, b in zip(pts, pts[1:]):
            if math.dist(a, b) > 1e-6:
                out.append((float(b[0]), float(b[1]), math.atan2(b[1] - a[1], b[0] - a[0])))
        end = pts[-1]
        for h in s.headings:
            out.append((float(end[0]), float(end[1]), wrap(h)))
        here = end
    return out

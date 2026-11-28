"""People walking through the site: moving obstacles that are in no map and no floor plan.

They are not part of `layout.Site`, so nothing derived from the site (occupancy grid, floor plan,
ground truth) knows them. `SimRobot(people=2)` builds them into the MuJoCo model as mocap bodies
in geom group 0: the LiDAR rays hit them and the cameras see them.

A person
    is 1.75 m tall and, for collisions, a circle of 0.28 m radius on the floor (shoulders and arms).
    In the model: two legs, a torso, two arms, a head and a helmet (capsules and spheres), wearing
    a high-visibility vest, grey trousers and a helmet. Colours below; none is navy.
walks
    back and forth on a fixed route between two points on opposite sides of the site, planned on
    the free floor (A* on the site's occupancy grid inflated by 0.28 + 0.15 m, corners cut), so it
    goes round walls, ladders and stacks and crosses the aisles the robot uses. At each end it
    stands still for a few seconds. Speed, dwell time, where on the route it is at t = 0 and which
    way it walks are drawn from the seed: the same seed gives the same people.
yields
    before every step it checks the robot: if the step would bring its circle closer than 0.30 m
    to the robot's circle (centres closer than ROBOT_RADIUS + 0.28 + 0.30 m) AND closer than it is
    now, it does not take the step and waits on the spot. It walks on as soon as that step is free,
    and it always may step away from the robot. So a person never walks into a robot, standing or
    moving. A robot that drives into a person is refused like at a wall and counted as a collision
    (SimRobot.drive).

What this does not model: gait (the body glides, the legs do not swing); people seeing each other
(two people pass through each other); a person stepping aside or going round the robot (it waits
until the robot has moved); acceleration (a person stops and starts instantly); a person moving
during one LiDAR revolution (a scan sees the people where they are at its end); arms and legs as
separate obstacles (the collision shape is one circle).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np

from . import layout as L
from . import nav

PERSON_RADIUS = 0.28          # m. Shoulder width of an adult 0.45-0.50 m, plus the arms hanging beside it. CONFIRM
PERSON_HEIGHT = 1.75          # m, helmet included. A German adult is 1.66-1.80 m tall, plus boots and helmet. CONFIRM
WALK_SPEED_MPS = (1.0, 1.3)   # range. Free walking is about 1.4 m/s; on a site, looking where they step, slower. CONFIRM
DWELL_S = (2.0, 5.0)          # range of the stand-still at each end of the route (fetching, talking). CONFIRM
YIELD_GAP_M = 0.30            # how close a person lets its circle come to the robot's before it waits. CONFIRM
ROUTE_CLEARANCE_M = 0.15      # routes keep this much between the person's circle and walls or stacks: nobody brushes a wall. CONFIRM
START_CLEAR_M = 1.5           # no person starts or turns round closer than this to the robot's start: not parked on it. CONFIRM

# (vest, helmet) per person: fluorescent orange vest with a white helmet, fluorescent yellow
# vest with a red helmet. Trousers grey, skin a light brown. No navy anywhere.
OUTFITS = (((1.0, 0.45, 0.05, 1.0), (0.95, 0.95, 0.93, 1.0)),
           ((0.85, 0.95, 0.10, 1.0), (0.80, 0.12, 0.10, 1.0)))
TROUSERS = (0.33, 0.33, 0.35, 1.0)
SKIN = (0.80, 0.62, 0.50, 1.0)


@dataclass(frozen=True)
class Walker:
    """A person and its route. Map frame, metres. A route of one point (or speed 0) stands still."""
    name: str
    route: tuple[tuple[float, float], ...]  # polyline, walked to the end and back
    speed: float = 1.15                      # m/s, middle of WALK_SPEED_MPS
    dwell_s: float = 3.0                     # stand-still at each end of the route
    start_m: float = 0.0                     # where on the route it is at t = 0 (metres from route[0])
    start_forward: bool = True               # walking towards route[-1] at t = 0
    vest_rgba: tuple = OUTFITS[0][0]
    helmet_rgba: tuple = OUTFITS[0][1]

    @property
    def length(self) -> float:
        return sum(math.dist(a, b) for a, b in zip(self.route, self.route[1:]))

    def point_at(self, s: float) -> tuple[float, float, float]:
        """(x, y, heading of the route there) at arc length s from route[0]."""
        segments = list(zip(self.route, self.route[1:]))
        if not segments:
            return self.route[0][0], self.route[0][1], 0.0
        s = min(max(s, 0.0), self.length)
        for k, (a, b) in enumerate(segments):
            seg = math.dist(a, b)
            if s <= seg or k == len(segments) - 1:
                f = min(s / seg, 1.0) if seg > 0 else 0.0
                return a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]), math.atan2(b[1] - a[1], b[0] - a[0])
            s -= seg


class Crowd:
    """Where the people are and what they do, step by step. No MuJoCo, no random numbers: the
    walkers' routes and speeds are fixed when they are made (`walkers()`)."""

    def __init__(self, people: Sequence[Walker]):
        self.walkers = tuple(people)
        self._s = [w.start_m for w in self.walkers]
        self._dir = [1.0 if w.start_forward else -1.0 for w in self.walkers]
        self._dwell = [0.0] * len(self.walkers)
        self.waiting = [False] * len(self.walkers)          # held up by the robot in the last step
        self.poses = [self._pose(k) for k in range(len(self.walkers))]

    def __len__(self) -> int:
        return len(self.walkers)

    def _pose(self, k: int) -> tuple[float, float, float]:
        x, y, heading = self.walkers[k].point_at(self._s[k])
        return x, y, heading if self._dir[k] > 0 else heading + math.pi

    def step(self, dt: float, robot_xy: tuple[float, float], robot_radius: float) -> None:
        """Advance everybody by dt, given where the robot is after its own move of this step."""
        keep = robot_radius + PERSON_RADIUS + YIELD_GAP_M
        for k, w in enumerate(self.walkers):
            self.waiting[k] = False
            if w.speed <= 0 or w.length <= 0:
                continue
            if self._dwell[k] > 0:
                self._dwell[k] = max(0.0, self._dwell[k] - dt)
                continue
            s_new = self._s[k] + self._dir[k] * w.speed * dt
            turn = s_new <= 0.0 or s_new >= w.length
            s_new = min(max(s_new, 0.0), w.length)          # what is left of the step at the end is not walked
            x0, y0, _ = self.poses[k]
            x1, y1, _ = w.point_at(s_new)
            d_new = math.hypot(x1 - robot_xy[0], y1 - robot_xy[1])
            if d_new < keep and d_new < math.hypot(x0 - robot_xy[0], y0 - robot_xy[1]):
                self.waiting[k] = True                      # the robot is in the way: wait
                continue
            self._s[k] = s_new
            if turn:
                self._dir[k] = -self._dir[k]
                self._dwell[k] = w.dwell_s
            self.poses[k] = self._pose(k)

    def blocking(self, x: float, y: float, from_xy: tuple[float, float], robot_radius: float) -> str | None:
        """Name of the person a robot circle moving from `from_xy` to (x, y) would run into, or None.
        Running into = overlapping that person afterwards and being closer to it than before;
        moving away from a person the robot already overlaps is allowed."""
        touch = robot_radius + PERSON_RADIUS
        for w, (px, py, _) in zip(self.walkers, self.poses):
            d = math.hypot(x - px, y - py)
            if d < touch and d < math.hypot(from_xy[0] - px, from_xy[1] - py):
                return w.name
        return None


def walkers(site: L.Site, count: int, seed: int = 0, keep_away: tuple[float, float] | None = None) -> tuple[Walker, ...]:
    """`count` people with routes through the free floor of `site`, the same for the same seed.

    Person k walks across the site: even k from the western quarter of the site to the eastern
    quarter, odd k from the southern quarter to the northern quarter. Start and end are drawn
    among the free cells there; the route is the planned path between them. No route ends, and nobody
    starts, within START_CLEAR_M of `keep_away` (the robot's start, by default); a route may pass it."""
    if count <= 0:
        return ()
    rng = np.random.default_rng([seed, 1])
    grid = nav.Grid(site, PERSON_RADIUS + ROUTE_CLEARANCE_M)
    free = np.argwhere(~grid.blocked)
    if not len(free):
        raise ValueError("no free floor for people on this site")
    xy = np.array([grid.xy(i, j) for i, j in free])
    x0, y0, x1, y1 = site.bounds
    keep_away = keep_away or site.start_pose[:2]
    xy = xy[np.hypot(xy[:, 0] - keep_away[0], xy[:, 1] - keep_away[1]) >= START_CLEAR_M]   # no route ends at the robot's start
    out = []
    for k in range(count):
        axis = k % 2
        lo, hi = (x0, x1) if axis == 0 else (y0, y1)
        span = hi - lo
        starts = xy[xy[:, axis] < lo + 0.25 * span]
        ends = xy[xy[:, axis] > hi - 0.25 * span]
        route = None
        for _ in range(200):
            if not len(starts) or not len(ends):
                break
            a = tuple(starts[rng.integers(len(starts))])
            b = tuple(ends[rng.integers(len(ends))])
            path = grid.plan(a, b)
            if path and len(path) >= 2:
                route = tuple((round(float(p[0]), 3), round(float(p[1]), 3)) for p in path)
                break
        if route is None:
            raise ValueError(f"no route across the site for person {k}")
        vest, helmet = OUTFITS[k % len(OUTFITS)]
        w = Walker(f"person_{k}", route, speed=float(rng.uniform(*WALK_SPEED_MPS)),
                   dwell_s=float(rng.uniform(*DWELL_S)), vest_rgba=vest, helmet_rgba=helmet)
        for _ in range(100):                                 # a start that is not on top of the robot
            start_m, forward = float(rng.uniform(0.0, w.length)), bool(rng.integers(2))
            px, py, _ = w.point_at(start_m)
            if math.hypot(px - keep_away[0], py - keep_away[1]) >= START_CLEAR_M:
                break
        out.append(Walker(w.name, w.route, w.speed, w.dwell_s, start_m, forward, vest, helmet))
    return tuple(out)


def model_parts(w: Walker) -> list[dict]:
    """Geoms of one person in its own frame (x = walking direction, z up, origin on the floor):
    dicts with 'name', 'kind' ('capsule' or 'sphere'), 'fromto' (capsule) or 'pos' (sphere),
    'size' (radius) and 'rgba'. sim/scene.py turns them into MuJoCo geoms."""
    h = PERSON_HEIGHT / 1.75                                 # everything below is for a 1.75 m person
    hip, shoulder = 0.88 * h, 1.42 * h
    return [
        {"name": "leg_l", "kind": "capsule", "fromto": (0, 0.10, 0.08, 0, 0.10, hip), "size": 0.075, "rgba": TROUSERS},
        {"name": "leg_r", "kind": "capsule", "fromto": (0, -0.10, 0.08, 0, -0.10, hip), "size": 0.075, "rgba": TROUSERS},
        {"name": "torso", "kind": "capsule", "fromto": (0, 0, hip + 0.05, 0, 0, shoulder - 0.08), "size": 0.17,
         "rgba": w.vest_rgba},
        {"name": "arm_l", "kind": "capsule", "fromto": (0, 0.23, shoulder - 0.04, 0.03, 0.235, hip - 0.05), "size": 0.045,
         "rgba": w.vest_rgba},
        {"name": "arm_r", "kind": "capsule", "fromto": (0, -0.23, shoulder - 0.04, 0.03, -0.235, hip - 0.05), "size": 0.045,
         "rgba": w.vest_rgba},
        {"name": "head", "kind": "sphere", "pos": (0, 0, 1.58 * h), "size": 0.105, "rgba": SKIN},
        {"name": "helmet", "kind": "sphere", "pos": (-0.005, 0, 1.64 * h), "size": 0.115, "rgba": w.helmet_rgba},
    ]

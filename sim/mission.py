"""Drives the simulated robot through a patrol: survey the site, then visit every ladder found.

    survey      stop at points spread over the free floor, look around at each
    inspect     for every ladder the survey found: go to 1.7 m in front of it (geometry and
                whole-ladder pictures), find the label, go close enough to read it

The survey does not know where the ladders are. It uses the building's floor plan for path
planning and collision avoidance, which is the stand-in for a map built during a teleoperated
tour. The robot's pose is the simulator's true pose.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import numpy as np

from ssp.patrol import Patrol, camera_point_to_ground
from ssp.tracker import Track

from . import nav
from .adapters import SimBase, SimSource
from .robot import SimRobot, wrap_angle

DT = 0.1


@dataclass
class MissionConfig:
    survey_spacing_m: float = 2.5
    spin_steps: int = 6                 # looks per survey point; the camera sees 90 deg, so 6 overlap by 30 deg
    observe_every_ticks: int = 10       # while driving: one frame per second
    geometry_distances_m: tuple = (1.7, 1.45, 2.0)   # camera to ladder for the whole-ladder view
    read_distance_m: float = 0.40       # camera to label for reading. CONFIRM with the real camera
    fov_margin_deg: float = 27.0        # the label must be within this angle of the optical axis vertically
    plan_inflate_m: float = 0.5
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


def _depth_at(depth: np.ndarray, u: float, v: float, k) -> np.ndarray | None:
    """3D point (camera frame) of pixel (u, v): median of the valid depths in a 9 x 9 window."""
    h, w = depth.shape
    x, y = int(round(u)), int(round(v))
    win = depth[max(0, y - 4):y + 5, max(0, x - 4):x + 5]
    valid = win[win > 0]
    if valid.size < 5:
        return None
    z = float(np.median(valid))
    return np.array([(u - k[2]) * z / k[0], (v - k[3]) * z / k[1], z])


OBSERVATION_BATCH = 6          # survey frames per call of the site observer


def run(robot: SimRobot, patrol: Patrol, reader, inspector, cfg: MissionConfig | None = None, log=print,
        observer=None, today=None) -> dict:
    """observer: stand-in for the model that judges the fire-safety items (sim.fixtures.MockSiteObserver)
    or None to skip them. today: date for the extinguisher sticker rule."""
    from ssp import observations as O
    from ssp.record import Sticker
    cfg = cfg or MissionConfig()
    batch: list = []
    site_batches: list = []

    def flush() -> None:
        if observer is None or not batch:
            batch.clear()
            return
        names = [o.name for o in batch]
        result = O.parse_answer(observer.answer_text(batch), names)
        used = {a.frame for a in result.answers if a.frame} | {u.frame for u in result.urgent}
        # The extinguisher's sticker: the reader's answer (here from ground truth) through the ladder date rule.
        for overdue, name, k in observer.extinguisher_stickers(batch):
            month = today.month if today else 11
            year = (today.year if today else 2026) + (-1 if overdue else 1)
            answer = O.extinguisher_inspection(Sticker(found=True, readable=True, next_month=month, next_year=year, confidence=0.9),
                                               today, names[k])
            result.answers = [a for a in result.answers if a.item_id != answer.item_id or a.status == O.SEEN_PROBLEM] + \
                             ([answer] if not any(a.item_id == answer.item_id and a.status == O.SEEN_PROBLEM for a in result.answers) else [])
            used.add(names[k])
        for o in batch:
            if o.name in used:
                patrol.save_photo(o)
        for a in result.answers:
            a.frame = f"{a.frame}.jpg" if a.frame else None
        for u in result.urgent:
            u.frame = f"{u.frame}.jpg"
        site_batches.append(result)
        batch.clear()

    source, base = SimSource(robot), SimBase(robot)
    grid = nav.Grid(robot.site, cfg.plan_inflate_m)
    path: list[tuple[float, float]] = []
    state = {"tick": 0, "observe": True, "frames": 0}

    def look() -> object:
        obs = source.grab()
        state["frames"] += 1
        patrol.observe(obs)
        if observer is not None:
            batch.append(obs)
            if len(batch) >= OBSERVATION_BATCH:
                flush()
        return obs

    def on_tick() -> None:
        state["tick"] += 1
        path.append((robot.pose.x, robot.pose.y))
        if state["observe"] and state["tick"] % cfg.observe_every_ticks == 0:
            look()

    navi = Navigator(robot, base, grid, cfg, on_tick)

    # ---------------- survey
    points = survey_points(grid, (robot.pose.x, robot.pose.y), cfg.survey_spacing_m)
    reached = 0
    for x, y in points:
        if not navi.go_to(x, y):
            continue
        reached += 1
        yaw0 = robot.pose.yaw
        for k in range(cfg.spin_steps):
            state["observe"] = False
            navi.turn_to(yaw0 + k * 2 * math.pi / cfg.spin_steps)
            navi.settle()
            state["observe"] = True
            look()
    flush()
    log(f"survey: {reached}/{len(points)} points reached, {state['frames']} frames, {len(patrol.tracks())} ladders so far")
    survey_ticks = state["tick"]

    # ---------------- inspection
    done: set[int] = set()
    stats = {"labels_located": 0, "labels_read": 0, "no_viewpoint": 0}
    for _ in range(2):                                     # second round: ladders first seen during the inspection
        todo = [t for t in patrol.tracks() if t.track_id not in done]
        if not todo:
            break
        for track in sorted(todo, key=lambda t: math.dist(t.position, (robot.pose.x, robot.pose.y))):
            done.add(track.track_id)
            _inspect(track, robot, patrol, navi, source, reader, inspector, cfg, state, stats)
    navi.go_to(*robot.site.start_pose[:2])
    base.stop()
    flush()
    length = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
    return {"survey_points": len(points), "survey_points_reached": reached, "frames": state["frames"],
            "sim_seconds": state["tick"] * DT, "survey_seconds": survey_ticks * DT, "metres_driven": length,
            "path": path, "site_batches": site_batches, **stats}


def _inspect(track: Track, robot: SimRobot, patrol: Patrol, navi: Navigator, source: SimSource, reader, inspector,
             cfg: MissionConfig, state: dict, stats: dict) -> None:
    off = robot.camera_offset
    px, py = track.position
    views, label_done = [], False
    state["observe"] = False                               # frames are taken deliberately from here on
    # Look from where the ladder has been seen before, best direction first: those lines of sight exist.
    facing = track.facing()
    directions = track.view_directions()
    if facing is not None:                                 # straight in front of the ladder's flat side first
        directions = [facing] + [a for a in directions if abs(wrap_angle(a - facing)) > math.radians(25)]
    for a0 in directions:
        # A column or a wall may stand exactly where we would like to be: also try a little to either side.
        options = [(a0 + math.radians(da), d) for da in (0, 15, -15, 30, -30) for d in cfg.geometry_distances_m]
        choice = next(((a, d) for a, d in options
                       if navi.free(px + (d + off) * math.cos(a), py + (d + off) * math.sin(a))), None)
        if choice is None:
            continue
        a, d = choice
        if not navi.go_to(px + (d + off) * math.cos(a), py + (d + off) * math.sin(a), yaw=a + math.pi):
            continue
        navi.settle()
        obs = source.grab()
        state["frames"] += 1
        sightings = patrol.observe(obs)
        mine = [s for s in sightings if s.position is not None and math.dist(s.position, (px, py)) < 1.2]
        if mine:
            best = max(mine, key=lambda s: s.conf)
            views.append((obs, best.box, f"{obs.name}.jpg"))
        else:                                              # detector silent in this frame: the ladder is in the middle of it
            h, w = obs.colour.shape[:2]
            views.append((obs, (0.2 * w, 0.0, 0.8 * w, float(h)), patrol.save_photo(obs)))
        if label_done or patrol.last_floor is None or obs.depth is None:
            continue
        # Is a label in view, on this ladder? Take the one nearest to the ladder's box.
        boxes = [v[1] for v in views[-1:]] or [(0, 0, obs.colour.shape[1], obs.colour.shape[0])]
        x0, y0, x1, y1 = boxes[0]
        labels = [l for l in reader.locate(obs) if x0 - 40 <= l[0] <= x1 + 40 and y0 - 40 <= l[1] <= y1 + 40]
        if not labels:
            continue
        stats["labels_located"] += 1
        u, v, _ = max(labels, key=lambda l: l[2])
        p = _depth_at(obs.depth, u, v, obs.colour_k)
        if p is None:
            patrol.note(track, "label seen but no depth on it: no close-up")
            continue
        floor = patrol.last_floor
        ahead, left, height = camera_point_to_ground(p, floor)
        label_xy = obs.to_map(ahead, left)
        cam_xy = obs.to_map(0.0, 0.0)
        away = math.atan2(cam_xy[1] - label_xy[1], cam_xy[0] - label_xy[0])
        facing = track.facing()
        if facing is not None and abs(wrap_angle(facing - away)) < math.radians(60):
            away = facing                                  # read it from straight in front, not from where we happen to stand
        need = abs(height - floor.camera_height_m) / math.tan(math.radians(cfg.fov_margin_deg))
        d_read = max(cfg.read_distance_m, need)
        if need > cfg.read_distance_m:
            patrol.note(track, f"label at {height:.2f} m: the level camera only sees it from {need:.2f} m or further")
        back = (robot.pose.x, robot.pose.y)
        gx = label_xy[0] + (d_read + off) * math.cos(away)
        gy = label_xy[1] + (d_read + off) * math.sin(away)
        # Planned path to the nearest free point on the line out from the goal (a column may stand
        # beside the direct line), then straight in. The last stretch stops by itself if the
        # ladder's feet or a pallet are in the way.
        for k in range(0, 31):
            cand = (gx + 0.05 * k * math.cos(away), gy + 0.05 * k * math.sin(away))
            if navi.free(*cand):
                navi.go_to(*cand, yaw=away + math.pi)
                break
        navi.straight_to(gx, gy, yaw=away + math.pi)
        short = math.hypot(robot.pose.x - gx, robot.pose.y - gy)
        if short > 0.12:
            patrol.note(track, f"could not get closer than {d_read + short:.2f} m to the label (wanted {d_read:.2f} m)")
        for k in range(2):
            if k == 1:                                     # second look from 4 cm to the side
                navi.base.move(0.0, 0.2, 0.0)
                navi._tick()
                navi._tick()
            navi.settle()
            close = source.grab()
            state["frames"] += 1
            reading = reader.read(close)
            if reading is not None:
                photo = patrol.save_photo(close, "_label")
                patrol.add_label(track, reading, photo)
                label_done = label_done or bool(reading.sticker.found)
                stats["labels_read"] += int(bool(reading.sticker.readable))
        if not navi.go_to(*back):
            navi.straight_to(*back)
    # Two independent looks at the ladder's condition: the views are dealt out to two hands, so
    # that no photo is used twice (ssp.patrol.MIN_OK_LOOKS). With one view there is one look,
    # and then no checklist item can pass.
    for part in (views[0::2], views[1::2]):
        if part:
            items, appearance = inspector.inspect(part)
            patrol.add_items(track, items, appearance)
    if not views:
        stats["no_viewpoint"] += 1
        patrol.note(track, "no free viewpoint within 2 m: not inspected from close")
    state["observe"] = True

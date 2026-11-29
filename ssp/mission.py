"""The patrol: a taught route, a close look at every ladder found on it, and the loop that
turns LiDAR scans, IMU samples and camera images into velocity commands.

    route = teach_waypoints(centre_path(built.path, geometry))        # from the mapping drive
    mission = Mission(io, localizer, imu, planner, follower, patrol, reader, inspector)
    stats = mission.run(route)

What the mission knows of the robot is `RobotIO`: scans, IMU samples and images in, velocity
commands out, and a clock. It never gets a pose from anywhere but the localiser, and no floor
plan: the map it plans on was built from a recorded drive (ssp/mapping.py). The simulator's
adapter (sim/adapters.py) and a ROS wrapper implement the same seven methods.

Every 0.1 s (`tick`): take the scan that just finished and the IMU samples since the last
one, localise (ssp/localize.py), let the follower turn pose, goal and scan into a command
(ssp/follow.py), send it. Everything else is built from that:

    teach     waypoints from the driven trajectory: a new one every 0.5 m or 20 deg
    patrol    the waypoints in order; a camera frame on the way whenever the view has changed
    inspect   for every ladder found: a whole-ladder view from in front of its labelled side,
              then to the label reading distance; stand still 1 s before every picture; hand
              the pictures to the label reader and the item inspector. The inspection calls
              and their order are those of the old simulated mission; only how the robot gets
              to each viewpoint is new.

The point that is steered is the body centre, not the LiDAR: the robot turns about its centre,
so only there do turning and walking not disturb each other. The centre is `lidar_forward_m`
behind the LiDAR (`Geometry`, a tape-measure value like the half width). The LiDAR's own
direction is taken as the body's: its field of view is symmetric about straight ahead in the
organisers' bag (nothing beyond +-135 deg).

Every stop is logged with its reason (`events`): a pose flagged INVALID or too old, no scan,
an obstacle in the stop zone, a leg given up, a goal the planner had to move, and every
deliberate stand before a picture. A leg blocked by an obstacle for 5 s is given up and the
patrol goes on with the next waypoint; so is a leg on which a motion is commanded for 3 s
without the pose changing (something the LiDAR does not see holds the robot). Without a valid pose for 10 s the patrol ends where the
robot stands: it does not walk on a pose it does not believe.

Fails when: the robot is not put on the taught start (more than 0.5 m or 20 deg off: the
first fix is refused and nothing moves); the site has changed so much since the mapping drive
that scans no longer match the map; a ladder's label is on a side the robot cannot stand in
front of.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Protocol

import numpy as np

from . import follow
from .follow import Command, Follower, Goal, wrap
from .interfaces import CameraMount, Observation
from .patrol import Patrol, camera_point_to_ground
from .planner import Planner
from .tracker import Track

DT = 0.1                         # one LiDAR revolution
OBSERVATION_BATCH = 6            # route frames per call of the site observer (as before)


class RobotIO(Protocol):
    """All the mission knows of a robot."""

    def advance(self, dt: float) -> None:
        """Let `dt` seconds pass. The simulator steps; a real robot waits for its next scan."""
    def now(self) -> float:
        """The sensors' clock, seconds."""
    def scan(self) -> tuple[np.ndarray, np.ndarray] | None:
        """The LiDAR revolution that has just finished: points (N, 3) in the LiDAR frame and the
        time of each point on the same clock. None if there is no new one."""
    def imu(self) -> list[tuple]:
        """IMU samples since the last call: (stamp, qx, qy, qz, qw, wx, wy, wz, ax, ay, az)."""
    def image(self) -> Observation:
        """A camera frame as the pipeline wants it, WITHOUT a pose."""
    def move(self, vx: float, vy: float, wz: float) -> None: ...
    def stop(self) -> None: ...


@dataclass
class Geometry:
    """Where things sit on the robot, as far as the mission needs it."""
    lidar_forward_m: float = 0.34            # LiDAR ahead of the body centre. CONFIRM with a tape measure on the robot
    camera_ahead_of_lidar_m: float = 0.08    # tape measure on photos (CLAUDE.md). CONFIRM
    camera_left_of_lidar_m: float = -0.012   # colour sensor 12 mm right of the housing's centre (photo). CONFIRM

    @property
    def camera_forward_m(self) -> float:
        """Colour camera ahead of the body centre."""
        return self.lidar_forward_m + self.camera_ahead_of_lidar_m


@dataclass
class MissionConfig:
    waypoint_every_m: float = 0.5            # (the owner's number)
    waypoint_every_deg: float = 20.0         # (the owner's number)
    # Turning on the spot: one waypoint per this much turn. The camera (90 deg wide) still takes a
    # frame every look_after_deg while turning; the waypoints only make the robot turn the whole way.
    waypoint_spot_deg: float = 90.0          # CONFIRM
    # After a waypoint was given up, the next ones this near to it are not walked to, only their heading
    # is taken: they are the rest of the same blocked spot (typically a turn taught with the nose at a wall). CONFIRM
    skip_after_blocked_m: float = 0.5
    # Reading a label: the B2's nose (half its length, 1.098 m on Unitree's data sheet) stays this far
    # off the ladder's feet (the track's position). CONFIRM
    body_length_m: float = 1.098
    feet_clearance_m: float = 0.10
    stand_still_s: float = 1.0               # before every deliberate picture (the owner's number)
    look_every_s: float = 1.0                # on the route: at most one frame per second (as before) ...
    look_after_m: float = 0.3                # ... and only when the robot has moved this far or turned this much since
    look_after_deg: float = 20.0             # the last one: the same view twice tells nothing new. CONFIRM
    geometry_distances_m: tuple = (1.7, 1.45, 2.0)   # camera to ladder for the whole-ladder view (as before)
    read_distance_m: float = 0.40            # camera to label for reading. CONFIRM with the real camera (as before)
    # A label is read only from within 0.54 m (1.2 px per mm at this camera's focal length). The
    # follower's normal 0.15 m would leave the camera anywhere from 0.25 to 0.55 m. 0.08 m is the
    # smallest tolerance at which the commanded speed (Kp * 0.08 = 0.08 m/s) is still above a
    # dead band of 0.05 m/s. CONFIRM
    read_tolerance_m: float = 0.08
    fov_margin_deg: float = 27.0             # the label must be within this angle of the optical axis vertically (as before)
    obstacle_patience_s: float = 5.0         # a person walking through needs about 2 s to clear the strip. CONFIRM
    pose_patience_s: float = 10.0            # 100 tries of the localiser. CONFIRM
    leg_time_s: float = 30.0                 # a leg may take this long plus four times what it takes at full speed. CONFIRM
    # A motion is commanded but the pose does not change: something holds the robot that the
    # LiDAR does not see (lower than 0.12 m, or beside the strip). It must not keep pushing.
    no_progress_s: float = 3.0               # CONFIRM
    progress_m: float = 0.03                 # less than this ...
    progress_deg: float = 3.0                # ... and less than this in no_progress_s is no progress. CONFIRM: above the pose's jitter (0.01 m)


def centre_path(lidar_path: np.ndarray, geometry: Geometry) -> np.ndarray:
    """(N, 3) x, y, yaw of the body centre for a path of the LiDAR."""
    p = np.asarray(lidar_path, float).reshape(-1, 3).copy()
    p[:, 0] -= geometry.lidar_forward_m * np.cos(p[:, 2])
    p[:, 1] -= geometry.lidar_forward_m * np.sin(p[:, 2])
    return p


def teach_waypoints(path: np.ndarray, every_m: float = 0.5, every_deg: float = 20.0,
                    spot_deg: float | None = None, spot_m: float = 0.15) -> list[tuple[float, float, float]]:
    """Waypoints (x, y, yaw) from a driven trajectory: the first pose, then every pose that is
    `every_m` away from the last waypoint or turned by `every_deg` against it, and the last pose.
    Distance and turn are measured against the last waypoint, not summed along the path: the
    jitter of a robot that stands still would otherwise add up to waypoints.
    spot_deg: while the robot turns within `spot_m` of the last waypoint (on the spot), a new one
    only every `spot_deg` instead (None: every_deg). A full turn taught on the spot is then 4
    waypoints, not 18, and still a full turn."""
    path = np.asarray(path, float).reshape(-1, 3)
    if not len(path):
        return []
    out = [tuple(float(v) for v in path[0])]
    turn = math.radians(every_deg)
    spot_turn = math.radians(spot_deg if spot_deg is not None else every_deg)
    for x, y, yaw in path[1:]:
        lx, ly, lyaw = out[-1]
        moved = math.hypot(x - lx, y - ly)
        if moved >= every_m or abs(wrap(yaw - lyaw)) >= (spot_turn if moved < spot_m else turn):
            out.append((float(x), float(y), float(yaw)))
    last = tuple(float(v) for v in path[-1])
    if out[-1] != last:
        out.append(last)
    return out


def waypoint_goals(pose: tuple[float, float, float], waypoint: tuple[float, float, float], config: follow.FollowerConfig) -> list[Goal]:
    """The goals that take the robot from `pose` to a taught waypoint (x, y, yaw). Normally one.
    A waypoint that was taught while stepping sideways or backwards (further away than the
    follower's adjust_m, and not within its ahead_deg of the taught heading) is walked to nose
    first and turned to the taught heading afterwards: two goals. A short step to the side is
    taken after the turn, not during it; a short step backwards is not taken at all, only the
    waypoint's heading is."""
    x, y, yaw = waypoint
    far = math.hypot(x - pose[0], y - pose[1])
    travel = math.atan2(y - pose[1], x - pose[0])
    if far > config.adjust_m and abs(wrap(travel - yaw)) > math.radians(config.ahead_deg):
        return [Goal(x, y, travel), Goal(x, y, yaw)]
    if config.arrive_m < far <= config.adjust_m:
        # A short step. Where the waypoint lies once the robot has the taught heading decides:
        beside = abs(math.degrees(wrap(travel - yaw)))
        if beside > config.fov_half_deg - config.fov_edge_deg:
            # behind, where the LiDAR does not look: not worth two half turns. The robot takes the
            # waypoint's heading where it stands, up to adjust_m from the taught spot.
            return [Goal(pose[0], pose[1], yaw)]
        if beside > config.ahead_deg and abs(math.degrees(wrap(yaw - pose[2]))) > config.arrive_deg:
            # to the side: turn first, then step. Stepping while turning would swing the waypoint
            # behind the robot half way.
            return [Goal(pose[0], pose[1], yaw), Goal(x, y, yaw)]
    return [Goal(x, y, yaw)]


def _depth_at(depth: np.ndarray, u: float, v: float, k) -> np.ndarray | None:
    """3D point (camera frame) of pixel (u, v): median of the valid depths in a 9 x 9 window."""
    x, y = int(round(u)), int(round(v))
    win = depth[max(0, y - 4):y + 5, max(0, x - 4):x + 5]
    valid = win[win > 0]
    if valid.size < 5:
        return None
    z = float(np.median(valid))
    return np.array([(u - k[2]) * z / k[0], (v - k[3]) * z / k[1], z])


class Mission:
    def __init__(self, io: RobotIO, localizer, imu, planner: Planner, follower: Follower, patrol: Patrol, reader, inspector,
                 geometry: Geometry | None = None, config: MissionConfig | None = None, observer=None, today=None,
                 log: Callable[[str], None] = print, on_tick: Callable[["Mission", Command], None] | None = None,
                 on_frame: Callable[["Mission", Observation, list], None] | None = None):
        """localizer: ssp.localize.Localizer (anything with update(xyz, t) -> Fix). imu: the
        ssp.imu.ImuTrack the localiser reads; the mission fills it. reader, inspector, observer:
        as in ssp/patrol.py. on_tick: called after every tick; on_frame: after every picture,
        with the detector's sightings in it (a viewer, a recorder: they must only read)."""
        self.io, self.localizer, self.imu, self.planner, self.follower = io, localizer, imu, planner, follower
        self.patrol, self.reader, self.inspector, self.observer, self.today = patrol, reader, inspector, observer, today
        self.geometry, self.config, self.log, self.on_tick = geometry or Geometry(), config or MissionConfig(), log, on_tick
        self.on_frame = on_frame
        self.path: list[tuple[float, float]] = []        # the plan being walked, for a viewer
        self.now = io.now()
        self.fix = None                                  # the localiser's last answer
        self.pose: tuple[float, float, float] | None = None          # body centre, map frame: the last VALID pose
        self.lidar_pose: tuple[float, float, float] | None = None
        self.scan: np.ndarray | None = None
        self.scan_stamp: float | None = None
        self.goal: Goal | None = None
        self.command = Command(stop=follow.NO_GOAL)
        self.lost = ""                                   # why the patrol ended early, if it did
        self.events: list[dict] = []                     # every stop and its reason
        self.counts: dict[str, int] = {}
        self.track_log: list[tuple] = []                 # per tick: time, LiDAR x, y, yaw in the map, valid
        self.frames = 0
        self.observing = False
        self._open: dict | None = None                   # the stop that is going on
        self._last_look: tuple[float, float, float, float] | None = None
        self._batch: list = []
        self.site_batches: list = []
        self._last_pose: tuple[float, float, float] | None = None
        self._forward_credit = 0.0                       # metres walked forward that a back-off may retrace

    # ------------------------------------------------------------------ one tick
    def tick(self, goal: Goal | None) -> Command:
        """0.1 s: sensors in, one command out."""
        io = self.io
        io.advance(DT)
        self.now = io.now()
        for row in io.imu():
            self.imu.add(row[0], row[1:5], row[5:8], row[8:11])
        got = io.scan()
        if got is not None:
            xyz, t = got[0], got[1]
            self.fix = self.localizer.update(xyz, t)
            self.scan, self.scan_stamp = xyz, self.fix.stamp      # the raw scan: unbending also crops the nearest 0.6 m
            if self.fix.valid:
                x, y, yaw = self.fix.x, self.fix.y, self.fix.yaw
                f = self.geometry.lidar_forward_m
                self.lidar_pose = (x, y, yaw)
                self.pose = (x - f * math.cos(yaw), y - f * math.sin(yaw), yaw)
            self.track_log.append((self.fix.stamp, self.fix.x, self.fix.y, self.fix.yaw, int(self.fix.valid)))
        fix = self.fix
        self.goal = goal
        cmd = self.follower.step(self.now, self.pose if fix is not None else None, fix.stamp if fix is not None else None,
                                 bool(fix is not None and fix.valid), goal, self.scan, self.scan_stamp, fix.why if fix is not None else "")
        if self.pose is not None and self._last_pose is not None and goal is not None and not goal.backing:
            px, py, pyaw = self._last_pose                 # forward travel credit for backing off (see back_off)
            step = (self.pose[0] - px) * math.cos(pyaw) + (self.pose[1] - py) * math.sin(pyaw)
            self._forward_credit = min(self._forward_credit + max(step, 0.0), self.follower.config.back_max_m * 2)
        self._last_pose = self.pose
        io.move(cmd.vx, cmd.vy, cmd.wz)
        self.command = cmd
        self._account(cmd)
        if self.on_tick is not None:
            self.on_tick(self, cmd)
        return cmd

    def _event(self, kind: str, detail: str, **more) -> dict:
        x, y, yaw = self.pose if self.pose is not None else (float("nan"),) * 3
        e = {"t": round(self.now, 2), "kind": kind, "detail": detail, "x": round(x, 3), "y": round(y, 3), "yaw": round(yaw, 4), **more}
        self.events.append(e)
        self.counts[kind] = self.counts.get(kind, 0) + 1
        return e

    def _account(self, cmd: Command) -> None:
        """Open an event when the follower starts to stop the robot for a reason that is not
        the mission's own, close it when the robot may move again."""
        kind = cmd.stop if cmd.stop in (follow.INVALID, follow.STALE, follow.WATCHDOG, follow.OBSTACLE, follow.HELD) else ""
        if self._open is not None and self._open["kind"] != kind:
            self._open["seconds"] = round(self.now - self._open["t"], 2)
            self._open = None
        if kind and self._open is None:
            self._open = self._event(kind, cmd.detail)
            self.log(f"t={self.now:7.1f} s  STOP ({kind}): {cmd.detail}")

    # ------------------------------------------------------------------ moving
    def stand(self, seconds: float, reason: str = "") -> None:
        """Stand still. With a reason it is a deliberate stop and is logged."""
        if reason:
            self._event("stand", reason, seconds=seconds)
        for _ in range(max(1, int(round(seconds / DT)))):
            self.tick(None)

    def drive(self, goal: Goal, what: str = "") -> str:
        """Follow one goal until it is reached. Returns "" if it was, otherwise why it was given up."""
        if self.lost:
            return self.lost
        c = self.config
        if self.pose is None:
            self.stand(DT)
        far = math.hypot(goal.x - self.pose[0], goal.y - self.pose[1]) if self.pose is not None else 0.0
        t_end = self.now + c.leg_time_s + 4.0 * (far / self.follower.max_vx + math.pi / self.follower.max_wz)
        blocked = unsure = 0.0
        backs = 0
        mark = (self.now, self.pose)                       # when and where progress was last seen
        while True:
            cmd = self.tick(goal)
            if cmd.arrived:
                return ""
            if cmd.stop or cmd.zero or mark[1] is None or self.pose is None:
                mark = (self.now, self.pose)               # nothing is commanded: standing is not being stuck
            elif (math.hypot(self.pose[0] - mark[1][0], self.pose[1] - mark[1][1]) >= c.progress_m
                  or abs(math.degrees(wrap(self.pose[2] - mark[1][2]))) >= c.progress_deg):
                mark = (self.now, self.pose)
            elif self.now - mark[0] > c.no_progress_s:
                self.io.stop()
                self._event("no progress", f"{what}: commanded ({cmd.vx:+.2f}, {cmd.vy:+.2f}) m/s, {cmd.wz:+.2f} rad/s for "
                                           f"{c.no_progress_s:.0f} s without moving: something holds the robot")
                return f"no progress for {c.no_progress_s:.0f} s although a motion was commanded: something holds the robot"
            if cmd.stop == follow.OBSTACLE:
                blocked += DT
                if blocked > c.obstacle_patience_s:
                    return f"in the way for {c.obstacle_patience_s:.0f} s: {cmd.detail}"
            elif cmd.stop in (follow.INVALID, follow.STALE, follow.WATCHDOG):
                unsure += DT
                if unsure > c.pose_patience_s:
                    self.lost = f"no usable pose for {c.pose_patience_s:.0f} s: {cmd.detail}"
                    self._event("lost", self.lost)
                    self.log(f"t={self.now:7.1f} s  PATROL ENDS: {self.lost}")
                    return self.lost
            elif cmd.stop == follow.HELD:
                if cmd.detail.startswith("turning would sweep") and backs < 2 and not goal.backing:
                    backs += 1                             # no room to turn: back off over the ground just walked, then again
                    why = self.back_off(what, cmd.detail)
                    if why:
                        return f"cannot turn here ({cmd.detail}) and cannot back off: {why}"
                    mark = (self.now, self.pose)
                    continue
                return f"cannot get there from here: {cmd.detail}"
            else:
                blocked = unsure = 0.0
            if self.observing:
                self._look_if_new()
            if self.now > t_end:
                return f"not reached in time ({cmd.distance_m:.2f} m and {cmd.yaw_error_deg:+.0f} deg left)"

    def back_off(self, what: str, why: str) -> str:
        """Straight back, keeping the heading, but only as far as the robot has just walked forward
        (at most the follower's back_max_m): over ground it has been on. Returns "" when done, otherwise why not."""
        if self.pose is None:
            return "no pose"
        x, y, yaw = self.pose
        d = min(self.follower.config.back_max_m, self._forward_credit)
        if d < 0.05:
            return "it has not walked forward since the last back-off: behind it is ground it has not just been on"
        self._forward_credit -= d
        self._event("back off", f"{what}: {why}; {d:.2f} m straight back")
        return self.drive(Goal(x - d * math.cos(yaw), y - d * math.sin(yaw), None, 0.05, backing=True), f"{what}: backing off")

    def go_to(self, x: float, y: float, yaw: float | None = None, what: str = "", tolerance_m: float | None = None) -> bool:
        """Plan on the map, walk the legs nose first, turn to `yaw` at the end."""
        if self.lost or self.pose is None:
            return False
        plan = self.planner.plan(self.pose[:2], (x, y))
        if not plan.ok:
            self._event("no plan", f"{what}: {plan.why}")
            return False
        if plan.goal_moved_m > 0.0:
            self._event("goal moved", f"{what}: the goal was in a blocked cell and was moved {plan.goal_moved_m:.2f} m to the nearest free one")
        points = self.path = plan.waypoints
        for k in range(1, len(points)):
            a, b = points[k - 1], points[k]
            last = k == len(points) - 1
            if math.dist(a, b) < self.follower.config.arrive_m and not last:
                continue                                  # the round end of a grown wall: passed without stopping
            heading = math.atan2(b[1] - a[1], b[0] - a[0]) if math.dist(a, b) > 1e-6 else None
            why = self.drive(Goal(b[0], b[1], heading, tolerance_m if last else None), what)
            if why:
                self._event("leg given up", f"{what}: {why}")
                return False
        if yaw is not None:
            why = self.drive(Goal(points[-1][0], points[-1][1], yaw, tolerance_m), what)
            if why:
                self._event("leg given up", f"{what}: turning to the final heading: {why}")
                return False
        return True

    # ------------------------------------------------------------------ looking
    def frame(self) -> Observation:
        """A camera frame with the pose the localiser gives it; no pose if that pose is not believed."""
        obs = self.io.image()
        g = self.geometry
        believed = self.fix is not None and self.fix.valid and self.lidar_pose is not None
        obs.pose = self.lidar_pose if believed else None
        obs.mount = CameraMount(g.camera_ahead_of_lidar_m, g.camera_left_of_lidar_m)
        turned = self.imu.yaw_change(self.now - DT, self.now) if self.imu is not None else None
        obs.yaw_rate = turned / DT if turned is not None else self.command.wz
        self.frames += 1
        return obs

    def look(self) -> Observation:
        """A frame on the route: ladders are detected in it, and it goes to the site observer."""
        obs = self.frame()
        sightings = self.patrol.observe(obs)
        if self.on_frame is not None:
            self.on_frame(self, obs, sightings)
        if self.observer is not None:
            self._batch.append(obs)
            if len(self._batch) >= OBSERVATION_BATCH:
                self.flush()
        if self.pose is not None:
            self._last_look = (self.now, *self.pose)
        return obs

    def _look_if_new(self) -> None:
        c = self.config
        if self.pose is None or self.fix is None or not self.fix.valid:
            return
        if self._last_look is not None:
            t, x, y, yaw = self._last_look
            moved = math.hypot(self.pose[0] - x, self.pose[1] - y) >= c.look_after_m
            turned = abs(wrap(self.pose[2] - yaw)) >= math.radians(c.look_after_deg)
            if self.now - t < c.look_every_s or not (moved or turned):
                return
        self.look()

    def flush(self) -> None:
        """Hand the collected route frames to the site observer (fire-safety items). Unchanged
        from the old simulated mission."""
        from . import observations as O
        from .record import Sticker
        batch, observer, today = self._batch, self.observer, self.today
        if observer is None or not batch:
            batch.clear()
            return
        names = [o.name for o in batch]
        result = O.parse_answer(observer.answer_text(batch), names)
        used = {a.frame for a in result.answers if a.frame} | {u.frame for u in result.urgent}
        # The extinguisher's sticker: the reader's answer through the ladder date rule.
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
                self.patrol.save_photo(o)
        for a in result.answers:
            a.frame = f"{a.frame}.jpg" if a.frame else None
        for u in result.urgent:
            u.frame = f"{u.frame}.jpg"
        self.site_batches.append(result)
        batch.clear()

    # ------------------------------------------------------------------ the patrol
    def follow_route(self, waypoints: list[tuple[float, float, float]]) -> int:
        """The taught waypoints in order. Consecutive ones are joined by a straight line the
        robot has walked before, so no plan is needed, except after a waypoint that could not
        be reached. Returns how many were reached."""
        reached, replan = 0, False
        given_up: tuple[float, float] | None = None
        self.observing = True
        for k, (x, y, yaw) in enumerate(waypoints):
            if self.lost:
                break
            what = f"waypoint {k + 1} of {len(waypoints)}"
            if given_up is not None and math.dist((x, y), given_up) < self.config.skip_after_blocked_m:
                # The same blocked spot: not walked to again (5 s each), but its heading is taken where the
                # robot stands. Turning on the spot keeps the views, and it is often what frees the way on.
                self._event("skipped", f"{what}: within {self.config.skip_after_blocked_m:.1f} m of a waypoint that was given up; "
                                       "only its heading is taken")
                if self.pose is not None:
                    self.drive(Goal(self.pose[0], self.pose[1], yaw), what)
                continue
            given_up = None
            if replan or self.pose is None:
                ok = self.go_to(x, y, yaw, what)
            else:
                why = ""
                for goal in waypoint_goals(self.pose, (x, y, yaw), self.follower.config):
                    why = why or self.drive(goal, what)
                ok = not why
                if why and not self.lost:
                    self._event("leg given up", f"{what}: {why}")
            reached += int(ok)
            replan = not ok
            if not ok:
                given_up = (x, y)
        self.observing = False
        return reached

    def run(self, route: list[tuple[float, float, float]]) -> dict:
        """The whole patrol. route: taught waypoints of the body centre (`teach_waypoints`)."""
        self.stand(0.5)                                    # the first fixes, standing
        if self.fix is None or not self.fix.valid:
            self.stand(self.config.pose_patience_s)
        if self.fix is None or not self.fix.valid:
            self.lost = f"no valid pose at the start: {self.fix.why if self.fix is not None else 'no scan'}"
            self._event("lost", self.lost)
            self.log(f"PATROL DOES NOT START: {self.lost}")
        reached = self.follow_route(route)
        self.flush()
        route_seconds = self.now
        self.log(f"route: {reached}/{len(route)} waypoints reached, {self.frames} frames, {len(self.patrol.tracks())} ladders so far")
        done: set[int] = set()
        stats = {"labels_located": 0, "labels_read": 0, "no_viewpoint": 0}
        for _ in range(2):                                 # second round: ladders first seen during the inspection
            todo = [t for t in self.patrol.tracks() if t.track_id not in done]
            if not todo or self.lost:
                break
            for track in sorted(todo, key=lambda t: math.dist(t.position, self.pose[:2])):
                if self.lost:
                    break
                done.add(track.track_id)
                self.inspect(track, stats)
        if route and not self.lost:
            self.go_to(route[0][0], route[0][1], route[0][2], "back to the start")
        self.io.stop()
        self.flush()
        if self._open is not None:
            self._open["seconds"] = round(self.now - self._open["t"], 2)
        centre = centre_path(np.array([r[1:4] for r in self.track_log]).reshape(-1, 3), self.geometry)
        length = float(np.linalg.norm(np.diff(centre[:, :2], axis=0), axis=1).sum()) if len(centre) > 1 else 0.0
        stops = {k: self.counts.get(k, 0) for k in (follow.INVALID, follow.STALE, follow.WATCHDOG, follow.OBSTACLE, follow.HELD,
                                                     "no progress", "leg given up", "skipped", "back off", "no plan", "goal moved", "lost")}
        return {"waypoints": len(route), "waypoints_reached": reached, "frames": self.frames, "seconds": self.now,
                "route_seconds": route_seconds, "metres_driven": length, "lost": self.lost, "stops": stops,
                "fixes": len(self.track_log), "fixes_invalid": int(sum(1 for r in self.track_log if not r[4])),
                "ladders_inspected": len(done), "site_batches": self.site_batches, **stats}

    # ------------------------------------------------------------------ one ladder
    def inspect(self, track: Track, stats: dict) -> None:
        """The inspection of one ladder as in the old simulated mission, with the viewpoints
        reached by plan and follower. What is called on the pictures, and in which order, is
        unchanged."""
        c, patrol = self.config, self.patrol
        off = self.geometry.camera_forward_m
        px, py = track.position
        name = f"ladder track {track.track_id}"
        views, label_done = [], False
        self.observing = False                             # frames are taken deliberately from here on
        # Look from where the ladder has been seen before, best direction first: those lines of sight exist.
        facing = track.facing()
        directions = track.view_directions()
        if facing is not None:                             # straight in front of the ladder's flat side first
            directions = [facing] + [a for a in directions if abs(wrap(a - facing)) > math.radians(25)]
        for a0 in directions:
            if self.lost:
                break
            # A column or a wall may stand exactly where we would like to be: also try a little to either side.
            options = [(a0 + math.radians(da), d) for da in (0, 15, -15, 30, -30) for d in c.geometry_distances_m]
            choice = next(((a, d) for a, d in options
                           if self.planner.free(px + (d + off) * math.cos(a), py + (d + off) * math.sin(a))), None)
            if choice is None:
                continue
            a, d = choice
            if not self.go_to(px + (d + off) * math.cos(a), py + (d + off) * math.sin(a), a + math.pi, f"{name}: whole-ladder view"):
                continue
            self.stand(c.stand_still_s, f"{name}: whole-ladder picture from {d:.2f} m")
            obs = self.frame()
            sightings = patrol.observe(obs)
            if self.on_frame is not None:
                self.on_frame(self, obs, sightings)
            mine = [s for s in sightings if s.position is not None and math.dist(s.position, (px, py)) < 1.2]
            if mine:
                best = max(mine, key=lambda s: s.conf)
                views.append((obs, best.box, f"{obs.name}.jpg"))
            else:                                          # detector silent in this frame: the ladder is in the middle of it
                h, w = obs.colour.shape[:2]
                views.append((obs, (0.2 * w, 0.0, 0.8 * w, float(h)), patrol.save_photo(obs)))
            if label_done or patrol.last_floor is None or obs.depth is None or obs.pose is None:
                continue
            # Is a label in view, on this ladder? Take the one nearest to the ladder's box.
            x0, y0, x1, y1 = views[-1][1]
            labels = [l for l in self.reader.locate(obs) if x0 - 40 <= l[0] <= x1 + 40 and y0 - 40 <= l[1] <= y1 + 40]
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
            if facing is not None and abs(wrap(facing - away)) < math.radians(60):
                away = facing                              # read it from straight in front, not from where we happen to stand
            need = abs(height - floor.camera_height_m) / math.tan(math.radians(c.fov_margin_deg))
            d_read = max(c.read_distance_m, need)
            if need > c.read_distance_m:
                patrol.note(track, f"label at {height:.2f} m: the level camera only sees it from {need:.2f} m or further")
            # The feet stand in front of a label that is high on a sloping rail (0.29 m for a label at
            # 0.8 m on a stepladder at 70 deg), where the LiDAR does not look any more. The nose must
            # stay feet_clearance_m off them: the camera that much plus the nose's lead further back.
            fx, fy = track.position
            feet_ahead = (fx - label_xy[0]) * math.cos(away) + (fy - label_xy[1]) * math.sin(away)
            safe = feet_ahead + (c.body_length_m / 2 - self.geometry.camera_forward_m) + c.feet_clearance_m
            if safe > d_read:
                patrol.note(track, f"label read from {safe:.2f} m, not {d_read:.2f} m: the feet stand {feet_ahead:.2f} m in front of it")
                d_read = safe
            back = self.pose[:2]
            gx = label_xy[0] + (d_read + off) * math.cos(away)
            gy = label_xy[1] + (d_read + off) * math.sin(away)
            # Planned path to the nearest free point on the line out from the goal (a column may stand
            # beside the direct line), then straight in. On the last stretch the stop zone ends where
            # the robot is going to stand, so the ladder behind the goal does not stop it, but
            # anything before it does.
            for k in range(0, 31):
                cand = (gx + 0.05 * k * math.cos(away), gy + 0.05 * k * math.sin(away))
                if self.planner.free(*cand):
                    self.go_to(*cand, away + math.pi, f"{name}: towards the label")
                    break
            why = self.drive(Goal(gx, gy, away + math.pi, c.read_tolerance_m), f"{name}: to the label reading distance")
            if why and not self.lost:
                self._event("leg given up", f"{name}: to the label reading distance: {why}")
            short = math.hypot(self.pose[0] - gx, self.pose[1] - gy)
            if short > 0.12:
                patrol.note(track, f"could not get closer than {d_read + short:.2f} m to the label (wanted {d_read:.2f} m)")
            for k in range(2):
                # Two looks, 1 s apart. (The old mission stepped 4 cm sideways in between with an
                # open-loop command; a step that small is below what the follower resolves.)
                self.stand(c.stand_still_s, f"{name}: label picture {k + 1} from {d_read + short:.2f} m")
                close = self.frame()
                if self.on_frame is not None:
                    self.on_frame(self, close, [])
                reading = self.reader.read(close)
                if reading is not None:
                    photo = patrol.save_photo(close, "_label")
                    patrol.add_label(track, reading, photo)
                    label_done = label_done or bool(reading.sticker.found)
                    stats["labels_read"] += int(bool(reading.sticker.readable))
            if not self.go_to(*back, what=f"{name}: back from the label"):
                self.drive(Goal(back[0], back[1], None), f"{name}: back from the label")
        # As many independent looks at the ladder's condition as an item needs to pass
        # (ssp.patrol.MIN_OK_LOOKS, 1 now): the views are dealt out to that many hands, so that no
        # photo is used twice. With fewer views than looks no checklist item can pass.
        from .patrol import MIN_OK_LOOKS
        for part in (views[k::MIN_OK_LOOKS] for k in range(MIN_OK_LOOKS)):
            if part:
                items, appearance = self.inspector.inspect(part)
                patrol.add_items(track, items, appearance)
        if not views:
            stats["no_viewpoint"] += 1
            patrol.note(track, "no free viewpoint within 2 m: not inspected from close")
        self.observing = True

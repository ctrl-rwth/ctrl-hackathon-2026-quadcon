"""Velocity commands that take the robot to a goal pose, and every reason to send none.

    follower = Follower(lidar_height_m=built.lidar_height_m)        # limits: half of ssp.interfaces.SpeedLimits
    cmd = follower.step(now, pose, pose_stamp, valid, goal, scan_xyz, scan_stamp)
    base.move(cmd.vx, cmd.vy, cmd.wz)                               # cmd.stop says why it is zero, if it is

The law (the base is holonomic: vx forward, vy to the left, wz about the vertical, body frame):

    v_body = sat( Kp   * R(yaw)^T (p_goal - p) )
    wz     = sat( Kyaw * wrap(yaw_goal - yaw) )

`sat` shortens the velocity vector without turning it, so the robot still heads for the goal
when it is limited; the limits are HALF of the base's speed limits (0.30, 0.15 m/s and
0.5 rad/s with today's values). Inside 0.15 m the translation is zero, inside 5 deg the turn is
zero, inside both the goal is reached. (A goal may carry a smaller distance of its own; the
mission uses that for the label reading pose only, see ssp/mission.py.)

The command is all zero, and `Command.stop` names the reason, when

    no goal        nothing to do
    invalid        the localiser flagged its pose INVALID
    stale pose     the pose is older than 0.3 s
    watchdog       no LiDAR scan for 0.3 s: the stop zone cannot be checked. (Second line of
                   defence: the base's own ssp.interfaces.Watchdog zeroes any command that is
                   not renewed within 0.5 s, whatever this module does.)
    obstacle       LiDAR points in the stop zone in the direction of travel
    arrived        within 0.15 m and 5 deg of the goal
    held           the goal can only be reached by walking where the LiDAR does not look (see
                   below) and the goal's heading does not turn the robot towards it: it stands

Stability, and why Kp = 1.0. With a pose that is tau seconds old the position error obeys
e'(t) = -Kp e(t - tau). Put e = exp(s t): s = -Kp exp(-s tau). On the edge of stability
s = j w, so j w = -Kp (cos(w tau) - j sin(w tau)): the real part gives w tau = pi / 2, the
imaginary part w = Kp. The loop is stable exactly while

    Kp < pi / (2 tau)

and it does not even overshoot while Kp tau <= 1 / e (both roots real). tau, from step 2
(NAV_REPORT.md): a pose describes the END of a scan and is used until the next one is ready,
0.10 s later, and the slowest fix took 0.065 s, so the pose in use is at most 0.17 s old. On top
comes whatever the robot needs to act on a command; step 7 tests 0.2 s. With tau = 0.37 s the
limit is Kp < 4.2 1/s. Chosen: Kp = Kyaw = 1.0 1/s, a gain margin of 4.2 (12 dB), and
Kp tau = 0.37 = 1 / e: the largest gain without overshoot at that delay. The speed limits only
lower the effective gain. CONFIRM tau on the robot: it is the one number here that the
simulation cannot give.

The stop zone. A strip from the LiDAR in the direction of the commanded translation: 0.30 m to
either side, and as long as the robot is going to go (distance to the goal plus the body ahead
of the LiDAR), but at most 0.70 m and at least 0.26 m (the body ahead of the LiDAR plus 0.05 m:
whatever the goal, nothing is let nearer to the nose than that). Three or more points in it,
between 0.12 and 1.6 m above the floor, stop the robot. The floor is the plane fitted to the
same scan (ssp.mapping.floor_plane), so that the body's pitching does not move the limit; if
no floor is found, or one that is not where the LiDAR's height says, the height is the
LiDAR's own with an allowance for tilt.

Which points are the robot itself. In the organisers' bag its own shoulders are in more than
80 % of all scans: 0.12 to 0.28 m to either side of the LiDAR, from 0.17 m behind to 0.07 m
ahead of it, and nothing else of the robot is seen (tools/bag_dry_run.py replays that bag).
So points in a box from 0.25 m behind to 0.12 m ahead of the LiDAR and 0.33 m to either side
are ignored, at any height: the legs below those shoulders are further than that from the
LiDAR in a straight line, and with a sphere instead of a box they stopped the robot in half
of the bag's scans while it was walking freely. Ahead of the box the LiDAR sees from its own
shortest range on; nothing of the robot is there.

The LiDAR sees nothing beyond +-135 deg, so a strip pointing further back than 90 deg has part
of its near end where nothing is seen, and the translation is withheld. Further than 0.30 m
from the goal the robot also only translates when the goal is within 35 deg of straight ahead:
it turns first (the mission gives each leg its direction as goal heading), so that it walks nose
first with the camera and the dense part of the LiDAR ahead. `Command.held` says when
translation was withheld.

Why 0.12 m. Not higher: a pallet is 0.144 m high, and with 0.15 m neither the map nor this
strip saw one. Not lower: on the two real recordings (the organisers' bag, 364 scans, and a
teleoperated tour, 770 scans used) the strip from 0.35 to 0.70 m ahead holds three or more
points above 0.15 m in 2 and 6 scans, above 0.12 m in the same 2 and 6, above 0.10 m in 8
and 6, above 0.08 m in 13 and 6: the first limit that adds stops is 0.10 m (the robot's own
lifted feet, and the steep rings at short range), 0.12 m adds none. Measured with the floor
fitted in every scan.

Fails when: the pose is wrong but flagged valid (it trusts it); something lower than 0.12 m (a
cable ramp, a ladder's foot) or thinner than three LiDAR points is in the way; an obstacle comes from behind or from the side
(only the direction of travel is watched); turning on the spot sweeps the body's ends through
0.55 m while the map is only grown by 0.43 m (ssp/planner.py).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import gridmap
from .interfaces import SpeedLimits
from .mapping import floor_plane

FLOOR_TOLERANCE_M = 0.10         # a plane further than this from the LiDAR's usual height is not the floor (a table, a pallet top). CONFIRM

ARRIVED, NO_GOAL, INVALID, STALE, WATCHDOG, OBSTACLE, HELD = "arrived", "no goal", "invalid", "stale pose", "watchdog", "obstacle", "held"


def wrap(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


@dataclass
class FollowerConfig:
    kp: float = 1.0                  # 1/s. Limit pi / (2 tau) = 4.2 at tau = 0.37 s; see the module docstring
    kyaw: float = 1.0                # 1/s. Same loop, same delay, same margin
    speed_fraction: float = 0.5      # of the base's speed limits (the owner's number)
    arrive_m: float = 0.15           # (the owner's number)
    arrive_deg: float = 5.0          # (the owner's number)
    max_pose_age_s: float = 0.3      # (the owner's number)
    max_scan_age_s: float = 0.3      # three scans missed at 10 Hz. CONFIRM
    ahead_deg: float = 35.0          # translate towards a far goal only if it is this near to straight ahead. CONFIRM: the camera sees +-45 deg
    adjust_m: float = 0.30           # nearer than this the robot may also step sideways. CONFIRM: about one body width
    fov_half_deg: float = 135.0      # the LiDAR's field of view (the organisers' bag: nothing beyond +-135 deg)
    fov_edge_deg: float = 45.0       # a strip must point this far inside the field of view: sideways yes, backwards no. CONFIRM
    stop_distance_m: float = 0.70    # body ahead of the LiDAR 0.21 + 0.37 s at 0.3 m/s = 0.11 + braking 0.05 + 0.33 spare. CONFIRM
    stop_min_m: float = 0.26         # the strip is never shorter: nose_m + 0.05. CONFIRM
    stop_half_width_m: float = 0.30  # half the body width 0.23 + 0.07; must stay below the planner's 0.43. CONFIRM
    nose_m: float = 0.21             # body ahead of the LiDAR: half the B2's length 0.55 minus the LiDAR's 0.34 ahead of the centre. CONFIRM
    self_front_m: float = 0.12       # the robot's own returns: a box in the LiDAR frame from this far ahead ...
    self_rear_m: float = 0.25        # ... to this far behind the LiDAR ...
    self_half_width_m: float = 0.33  # ... and this far to either side. Measured on the organisers' bag plus 0.05 m, see above. CONFIRM on a second recording
    stop_min_points: int = 3         # one stray return is not an obstacle; a shin at 0.7 m gives ten or more. CONFIRM
    # Turning on the spot: the body's corners sweep round its centre. A turn is withheld if the
    # B2's outline, grown by turn_margin_m, would pass over an obstacle point on the way to the
    # heading asked for (checked every 3 deg). Unitree's data sheet: 1098 x 450 mm. CONFIRM
    body_length_m: float = 1.098
    body_width_m: float = 0.450
    centre_behind_lidar_m: float = 0.34   # the body centre is this far behind the LiDAR (mission.Geometry.lidar_forward_m). CONFIRM
    turn_margin_m: float = 0.05           # CONFIRM
    # Backing off (Goal.backing): straight back over the ground just walked, which the LiDAR does not
    # see any more; so slowly and only this far. CONFIRM with the supervisor before it runs on the robot
    back_speed_mps: float = 0.10
    back_max_m: float = 0.35

    # The stop zone grows with the commanded speed (since 29 Nov, when the caps on the B2 went from 0.2 to 1.0 m/s).
    # stop_distance_m is right for stop_reference_m_s; a faster robot travels further before it reacts and while
    # it brakes, and the zone is longer by exactly that:
    #     needed(v) = stop_distance_m + travel(v) - travel(stop_reference_m_s),   travel(v) = v * react_s + v^2 / (2 * brake_m_s2)
    # At 0.3 m/s and below nothing changes. Above it, an obstacle in the longer part of the zone slows the robot
    # down to the speed it can still stop from, instead of stopping it.
    stop_reference_m_s: float = 0.3  # the speed stop_distance_m was made for (its comment above)
    react_s: float = 0.37            # from a scan to the robot acting on it: the tau of the module docstring. CONFIRM
    brake_m_s2: float = 0.9          # braking: 0.05 m from 0.3 m/s, the old assumption. The B2's own number: config/nav.b2.yaml. CONFIRM
    creep_m_s: float = 0.05          # slower than this the robot is stopped instead of slowed. CONFIRM (dead band of the base)


@dataclass
class Goal:
    x: float
    y: float
    yaw: float | None = None         # None: any heading will do
    tolerance_m: float | None = None # None: the config's arrive_m. Smaller only where the task needs it (reading a label)
    backing: bool = False            # straight back, blind, slowly, at most back_max_m (Mission.back_off): no turn, no stop strip


@dataclass
class Command:
    vx: float = 0.0
    vy: float = 0.0
    wz: float = 0.0
    stop: str = ""                   # "" while moving, otherwise one of the reasons in the module docstring
    detail: str = ""                 # the reason in words, for the log
    held: str = ""                   # translation withheld although the robot may still turn: why
    slowed: str = ""                 # translation reduced because something is ahead beyond the stop zone: why
    distance_m: float = float("nan")
    yaw_error_deg: float = float("nan")
    zone_points: int = 0             # LiDAR points found in the stop zone

    @property
    def arrived(self) -> bool:
        return self.stop == ARRIVED

    @property
    def zero(self) -> bool:
        return self.vx == 0.0 and self.vy == 0.0 and self.wz == 0.0


def saturate(vx: float, vy: float, max_vx: float, max_vy: float) -> tuple[float, float]:
    """The vector shortened until both components are within their limits; its direction is kept."""
    scale = min(1.0, max_vx / abs(vx) if abs(vx) > 1e-12 else 1.0, max_vy / abs(vy) if abs(vy) > 1e-12 else 1.0)
    return vx * scale, vy * scale


def _travel(speed: float, c: FollowerConfig) -> float:
    """Way travelled from a scan to standstill: before the robot reacts, plus braking at a constant deceleration."""
    return speed * c.react_s + speed * speed / (2.0 * c.brake_m_s2)


def stopping_distance(speed: float, c: FollowerConfig) -> float:
    """How far ahead of the LiDAR the way must be free at this speed: stop_distance_m at the
    reference speed, longer by the extra way a faster robot travels until it stands."""
    return c.stop_distance_m + _travel(speed, c) - _travel(c.stop_reference_m_s, c)


def speed_for_distance(free_m: float, c: FollowerConfig) -> float:
    """The largest speed whose stopping_distance is `free_m` (the inverse of the above); 0 if none."""
    room = free_m - c.stop_distance_m + _travel(c.stop_reference_m_s, c)
    if room <= 0.0:
        return 0.0
    a, t = c.brake_m_s2, c.react_s
    return -a * t + math.sqrt(a * a * t * t + 2.0 * a * room)


def stop_zone(direction: tuple[float, float], length_m: float, half_width_m: float) -> np.ndarray:
    """The four corners of the strip, LiDAR frame (x forward, y left), for drawing."""
    ux, uy = direction
    side = np.array([-uy, ux]) * half_width_m
    along = np.array([ux, uy]) * length_m
    return np.array([side, side + along, -side + along, -side])


def points_in_stop_zone(points: np.ndarray, direction: tuple[float, float], length_m: float, config: FollowerConfig,
                        lidar_height_m: float) -> tuple[int, float]:
    """(how many obstacle points of the scan lie in the strip, distance of the nearest along it).
    points: (N, 3) in the LiDAR frame, raw or unbent. An obstacle point is one that the map
    would count as an obstacle too (ssp.gridmap.obstacle_points: 0.12 to 1.6 m above the floor)
    and that is not the robot itself. Heights are taken from the floor this scan shows, if it
    shows one within FLOOR_TOLERANCE_M of where the LiDAR's height puts it."""
    points = np.asarray(points, float).reshape(-1, 3)
    points = points[np.isfinite(points).all(axis=1)]
    if not len(points) or length_m <= 0.0:
        return 0, float("inf")
    floor = floor_plane(points)
    if floor is not None and abs(floor[1] - lidar_height_m) <= FLOOR_TOLERANCE_M:
        keep = gridmap.obstacle_points(points, points @ floor[0] + floor[1])
    else:
        keep = gridmap.obstacle_points(points, points[:, 2] + lidar_height_m, gridmap.TILT_ALLOWANCE)
    keep &= ~((points[:, 0] >= -config.self_rear_m) & (points[:, 0] <= config.self_front_m) & (np.abs(points[:, 1]) <= config.self_half_width_m))
    ux, uy = direction
    along = points[:, 0] * ux + points[:, 1] * uy
    across = np.abs(-points[:, 0] * uy + points[:, 1] * ux)
    inside = keep & (along > 0.0) & (along <= length_m) & (across <= config.stop_half_width_m)
    return int(inside.sum()), float(along[inside].min()) if inside.any() else float("inf")


def obstacle_mask(points: np.ndarray, config: FollowerConfig, lidar_height_m: float) -> np.ndarray:
    """The points of a scan (LiDAR frame) that are obstacles and not the robot itself (as for the stop zone)."""
    floor = floor_plane(points)
    if floor is not None and abs(floor[1] - lidar_height_m) <= FLOOR_TOLERANCE_M:
        keep = gridmap.obstacle_points(points, points @ floor[0] + floor[1])
    else:
        keep = gridmap.obstacle_points(points, points[:, 2] + lidar_height_m, gridmap.TILT_ALLOWANCE)
    return keep & ~((points[:, 0] >= -config.self_rear_m) & (points[:, 0] <= config.self_front_m)
                    & (np.abs(points[:, 1]) <= config.self_half_width_m))


def turn_sweep_hits(points: np.ndarray, turn_rad: float, config: FollowerConfig, lidar_height_m: float) -> tuple[int, float]:
    """(obstacle points the turning body would pass over, the first angle in degrees at which one is hit).
    turn_rad: the signed turn still to make. The outline is the body's rectangle grown by turn_margin_m,
    centred on the body centre; it is checked at every 3 deg of the turn."""
    points = np.asarray(points, float).reshape(-1, 3)
    points = points[np.isfinite(points).all(axis=1)]
    if not len(points) or abs(turn_rad) < 1e-6:
        return 0, float("nan")
    keep = obstacle_mask(points, config, lidar_height_m)
    hl, hw = config.body_length_m / 2 + config.turn_margin_m, config.body_width_m / 2 + config.turn_margin_m
    px, py = points[keep, 0] + config.centre_behind_lidar_m, points[keep, 1]   # body-centre frame
    near = np.hypot(px, py) <= math.hypot(hl, hw)
    px, py = px[near], py[near]
    if not len(px):
        return 0, float("nan")
    steps = max(1, int(math.ceil(abs(math.degrees(turn_rad)) / 3.0)))
    for k in range(1, steps + 1):
        a = turn_rad * k / steps                       # the body turned by a: a point is inside if, turned back by a, it is in the rectangle
        c, s = math.cos(a), math.sin(a)
        lx, ly = c * px + s * py, -s * px + c * py
        inside = (np.abs(lx) <= hl) & (np.abs(ly) <= hw)
        if inside.any():
            return int(inside.sum()), math.degrees(a)
    return 0, float("nan")


class Follower:
    def __init__(self, config: FollowerConfig | None = None, limits: SpeedLimits | None = None, lidar_height_m: float = 0.72):
        """limits: the base's speed limits (the follower uses `speed_fraction` of them).
        lidar_height_m: LiDAR above the floor, for the heights in the stop zone (ssp.mapping.Map.lidar_height_m)."""
        self.config, self.lidar_height_m = config or FollowerConfig(), lidar_height_m
        full = limits or SpeedLimits()
        f = self.config.speed_fraction
        self.max_vx, self.max_vy, self.max_wz = f * full.vx, f * full.vy, f * full.wz
        self.zone: np.ndarray | None = None          # corners of the strip checked last, LiDAR frame (for a viewer)

    def law(self, pose: tuple[float, float, float], goal: Goal) -> tuple[float, float, float, float, float]:
        """The control law alone: (vx, vy, wz, distance to the goal, heading error in rad), with the
        limits and the tolerances but without any of the reasons to stop."""
        c = self.config
        x, y, yaw = pose
        ex, ey = goal.x - x, goal.y - y
        distance = math.hypot(ex, ey)
        e_yaw = wrap(goal.yaw - yaw) if goal.yaw is not None else 0.0
        vx = vy = wz = 0.0
        if distance > (c.arrive_m if goal.tolerance_m is None else goal.tolerance_m):
            cos, sin = math.cos(yaw), math.sin(yaw)
            vx, vy = saturate(c.kp * (cos * ex + sin * ey), c.kp * (-sin * ex + cos * ey), self.max_vx, self.max_vy)
        if abs(e_yaw) > math.radians(c.arrive_deg):
            wz = max(-self.max_wz, min(self.max_wz, c.kyaw * e_yaw))
        return vx, vy, wz, distance, e_yaw

    def step(self, now: float, pose: tuple[float, float, float] | None, pose_stamp: float | None, valid: bool,
             goal: Goal | None, scan: np.ndarray | None, scan_stamp: float | None, why_invalid: str = "") -> Command:
        """now: the time on the sensors' clock. pose: (x, y, yaw) of the point that is steered (the
        body centre) in the map frame, with the time it belongs to and the localiser's verdict.
        scan: (N, 3) points of the latest LiDAR revolution in the LiDAR frame, and its time."""
        c = self.config
        self.zone = None
        if goal is None:
            return Command(stop=NO_GOAL, detail="no goal")
        if not valid or pose is None or pose_stamp is None:
            return Command(stop=INVALID, detail=f"localisation INVALID: {why_invalid or 'no pose'}")
        age = now - pose_stamp
        if not age <= c.max_pose_age_s:
            return Command(stop=STALE, detail=f"the pose is {age:.2f} s old (limit {c.max_pose_age_s:.1f} s)")
        scan_age = now - scan_stamp if scan is not None and scan_stamp is not None else float("inf")
        if not scan_age <= c.max_scan_age_s:
            return Command(stop=WATCHDOG, detail="watchdog: no LiDAR scan" + (f" for {scan_age:.2f} s" if math.isfinite(scan_age) else " yet"))
        if goal.backing:                     # straight back, blind: slowly, no turn (Mission.back_off limits how far)
            vx, vy, _, distance, _ = self.law(pose, Goal(goal.x, goal.y, None, goal.tolerance_m))
            out = Command(distance_m=distance, yaw_error_deg=0.0)
            if vx == 0.0 and vy == 0.0:
                out.stop, out.detail = ARRIVED, f"backed off: {distance:.2f} m from the point"
                return out
            out.vx, out.vy = saturate(vx, vy, c.back_speed_mps, c.back_speed_mps)
            return out
        vx, vy, wz, distance, e_yaw = self.law(pose, goal)
        out = Command(distance_m=distance, yaw_error_deg=math.degrees(e_yaw))
        if wz != 0.0:                        # turning: would the body's corners pass over something?
            n, at = turn_sweep_hits(scan, e_yaw, c, self.lidar_height_m)
            if n >= c.stop_min_points:
                out.stop = HELD
                out.detail = out.held = f"turning would sweep the body over {n} LiDAR points, {at:+.0f} deg into the turn"
                return out
        if vx == 0.0 and vy == 0.0 and wz == 0.0:
            out.stop, out.detail = ARRIVED, f"goal reached: {distance:.2f} m and {math.degrees(e_yaw):+.1f} deg off"
            return out
        if vx != 0.0 or vy != 0.0:
            speed = math.hypot(vx, vy)
            direction = (vx / speed, vy / speed)
            bearing = math.degrees(math.atan2(vy, vx))                 # of the direction of travel, body frame
            if abs(bearing) > c.fov_half_deg - c.fov_edge_deg + 1e-6:
                vx = vy = 0.0
                out.held = f"the direction of travel ({bearing:+.0f} deg) is outside what the LiDAR sees"
            elif distance > c.adjust_m and abs(bearing) > c.ahead_deg:
                vx = vy = 0.0
                out.held = f"turning first: the goal is {bearing:+.0f} deg off straight ahead"
            else:
                base = max(c.stop_min_m, min(c.stop_distance_m, distance + c.nose_m))        # the zone as it always was
                length = max(base, min(stopping_distance(speed, c), distance + c.nose_m))    # longer when the speed needs it
                self.zone = stop_zone(direction, length, c.stop_half_width_m)
                n, nearest = points_in_stop_zone(scan, direction, length, c, self.lidar_height_m)
                out.zone_points = n
                if n >= c.stop_min_points:
                    in_base = n if length <= base else points_in_stop_zone(scan, direction, base, c, self.lidar_height_m)[0]
                    allowed = speed_for_distance(nearest, c)
                    if in_base >= c.stop_min_points or allowed < c.creep_m_s:
                        out.stop = OBSTACLE
                        out.detail = f"obstacle: {n} LiDAR points in the stop zone, the nearest {nearest:.2f} m away in the direction of travel"
                        return out
                    if allowed < speed:                  # something ahead, beyond the old zone: only as fast as it can stop from
                        vx, vy = vx * allowed / speed, vy * allowed / speed
                        out.slowed = f"slowed from {speed:.2f} to {allowed:.2f} m/s: {n} LiDAR points {nearest:.2f} m ahead"
        out.vx, out.vy, out.wz = vx, vy, wz
        if out.zero:                         # translation withheld and no turn left to do: it would stand for ever
            out.stop, out.detail = HELD, out.held
        return out

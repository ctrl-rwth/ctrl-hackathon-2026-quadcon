"""The waypoint follower on a point robot. No simulator, no LiDAR driver."""
import math
from collections import deque

import numpy as np
import pytest

from ssp import follow as F
from ssp.interfaces import SpeedLimits

LIDAR_Z = 0.72
DT = 0.05


def cloud(x, y, height_above_floor=0.5, n=12, spread=0.03, seed=0):
    """A small clump of LiDAR points around (x, y) in the LiDAR frame."""
    rng = np.random.default_rng(seed)
    return np.column_stack([x + rng.uniform(-spread, spread, n), y + rng.uniform(-spread, spread, n),
                            np.full(n, height_above_floor - LIDAR_Z)])


NOTHING = np.zeros((0, 3))


def drive(follower, start, goal, seconds=60.0, pose_age_s=0.0, command_delay_s=0.0, scan=NOTHING):
    """A holonomic point robot that does what it is told. The follower sees the pose as it was
    `pose_age_s` ago and its command acts `command_delay_s` later. Returns the path and the commands."""
    x, y, yaw = start
    poses, pending = deque([(0.0, x, y, yaw)]), deque()
    path, commands = [(x, y, yaw)], []
    t = 0.0
    for _ in range(int(seconds / DT)):
        while len(poses) > 1 and poses[1][0] <= t - pose_age_s + 1e-9:
            poses.popleft()
        stamp, px, py, pyaw = poses[0]
        cmd = follower.step(t, (px, py, pyaw), stamp, True, goal, scan, t)
        commands.append(cmd)
        pending.append((t + command_delay_s, cmd.vx, cmd.vy, cmd.wz))
        vx = vy = wz = 0.0
        while pending and pending[0][0] <= t + 1e-9:
            _, vx, vy, wz = pending.popleft()
            acting = (vx, vy, wz)
        if "acting" in locals():
            vx, vy, wz = acting
        c, s = math.cos(yaw), math.sin(yaw)
        x, y, yaw = x + (c * vx - s * vy) * DT, y + (s * vx + c * vy) * DT, yaw + wz * DT
        t += DT
        poses.append((t, x, y, yaw))
        path.append((x, y, yaw))
    return np.array(path), commands


def test_a_goal_ahead_is_reached_within_the_tolerances_and_then_nothing_is_commanded():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    goal = F.Goal(2.0, 0.5, math.radians(30))
    path, commands = drive(follower, (0.0, 0.0, 0.0), goal)
    x, y, yaw = path[-1]
    assert math.hypot(x - goal.x, y - goal.y) <= 0.15 and abs(math.degrees(F.wrap(yaw - goal.yaw))) <= 5.0
    assert commands[-1].arrived and commands[-1].zero and "goal reached" in commands[-1].detail
    assert not commands[0].zero and commands[0].stop == ""


def test_the_speed_is_half_the_limit_and_the_direction_is_kept():
    limits = SpeedLimits(vx=0.6, vy=0.3, wz=1.0)
    follower = F.Follower(limits=limits, lidar_height_m=LIDAR_Z)
    assert (follower.max_vx, follower.max_vy, follower.max_wz) == (0.3, 0.15, 0.5)
    vx, vy, wz, distance, _ = follower.law((0.0, 0.0, 0.0), F.Goal(10.0, 2.0, math.radians(90)))
    assert vx == pytest.approx(0.3) and vy == pytest.approx(0.06) and vy / vx == pytest.approx(0.2)       # still heading for the goal
    assert wz == pytest.approx(0.5) and distance == pytest.approx(math.hypot(10, 2))
    vx, vy, *_ = follower.law((0.0, 0.0, 0.0), F.Goal(1.0, 5.0))
    assert vy == pytest.approx(0.15) and vy / vx == pytest.approx(5.0)                                    # the sideways limit binds
    path, commands = drive(follower, (0.0, 0.0, 0.0), F.Goal(4.0, 1.0, 0.0), seconds=40.0)
    assert max(abs(c.vx) for c in commands) <= 0.3 + 1e-9 and max(abs(c.vy) for c in commands) <= 0.15 + 1e-9
    assert max(abs(c.wz) for c in commands) <= 0.5 + 1e-9
    assert F.saturate(0.0, 0.0, 0.3, 0.15) == (0.0, 0.0)


def test_inside_the_tolerance_the_command_is_zeroed_axis_by_axis():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    vx, vy, wz, *_ = follower.law((0.0, 0.0, 0.0), F.Goal(0.10, 0.05, math.radians(20)))    # 0.11 m off, 20 deg off
    assert (vx, vy) == (0.0, 0.0) and wz > 0.0
    vx, vy, wz, *_ = follower.law((0.0, 0.0, 0.0), F.Goal(0.25, 0.0, math.radians(3)))      # 0.25 m off, 3 deg off
    assert vx > 0.0 and wz == 0.0
    assert follower.law((0.0, 0.0, 1.0), F.Goal(0.1, 0.0))[:3] == (0.0, 0.0, 0.0)           # a goal without a heading


def test_a_goal_may_ask_for_a_smaller_distance_than_the_usual_one():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    assert follower.law((0.0, 0.0, 0.0), F.Goal(0.10, 0.0, 0.0))[0] == 0.0                   # inside the usual 0.15 m
    assert follower.law((0.0, 0.0, 0.0), F.Goal(0.10, 0.0, 0.0, 0.08))[0] == pytest.approx(0.10)
    path, commands = drive(follower, (0.0, 0.0, 0.0), F.Goal(1.0, 0.0, 0.0, 0.08), seconds=30.0)
    assert commands[-1].arrived and abs(path[-1, 0] - 1.0) <= 0.08


def test_a_goal_to_the_side_is_turned_to_first_and_then_walked_to_nose_first():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    goal = F.Goal(0.0, 3.0, math.radians(90))
    first = follower.step(0.0, (0.0, 0.0, 0.0), 0.0, True, goal, NOTHING, 0.0)
    assert first.vx == 0.0 and first.vy == 0.0 and first.wz > 0.0 and "turning first" in first.held and first.stop == ""
    path, commands = drive(follower, (0.0, 0.0, 0.0), goal)
    assert commands[-1].arrived
    moving = [c for c in commands if abs(c.vx) + abs(c.vy) > 0 and c.distance_m > 0.3]
    assert moving and all(abs(math.degrees(math.atan2(c.vy, c.vx))) <= 35.0 + 1e-6 for c in moving)


def test_a_goal_behind_is_never_backed_into():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    cmd = follower.step(0.0, (0.0, 0.0, 0.0), 0.0, True, F.Goal(-2.0, 0.0, 0.0), NOTHING, 0.0)
    assert cmd.zero and cmd.stop == F.HELD and "outside what the LiDAR sees" in cmd.detail
    close = follower.step(0.0, (0.0, 0.0, 0.0), 0.0, True, F.Goal(-0.25, 0.0, 0.0), NOTHING, 0.0)     # even 0.25 m
    assert close.zero and close.stop == F.HELD


def test_near_the_goal_it_steps_sideways():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    cmd = follower.step(0.0, (0.0, 0.0, 0.0), 0.0, True, F.Goal(0.0, 0.25, 0.0), NOTHING, 0.0)
    assert cmd.vy > 0.0 and abs(cmd.vx) < 1e-9 and cmd.stop == "" and cmd.held == ""


def test_every_reason_to_stop_gives_a_zero_command_and_says_why():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    pose, goal = (0.0, 0.0, 0.0), F.Goal(2.0, 0.0, 0.0)
    assert follower.step(10.0, pose, 10.0, True, goal, NOTHING, 10.0).vx > 0.0                           # the base case moves
    cases = {
        F.NO_GOAL: follower.step(10.0, pose, 10.0, True, None, NOTHING, 10.0),
        F.INVALID: follower.step(10.0, pose, 10.0, False, goal, NOTHING, 10.0, "only 40 % of the scan matches the map"),
        F.STALE: follower.step(10.0, pose, 10.0 - 0.31, True, goal, NOTHING, 10.0),
        F.WATCHDOG: follower.step(10.0, pose, 10.0, True, goal, NOTHING, 10.0 - 0.31),
        F.OBSTACLE: follower.step(10.0, pose, 10.0, True, goal, cloud(0.5, 0.0), 10.0),
        F.ARRIVED: follower.step(10.0, pose, 10.0, True, F.Goal(0.1, 0.0, 0.0), NOTHING, 10.0),
    }
    for reason, cmd in cases.items():
        assert cmd.zero and cmd.stop == reason and cmd.detail, reason
    assert "40 %" in cases[F.INVALID].detail and "0.31 s old" in cases[F.STALE].detail
    assert follower.step(10.0, pose, 10.0 - 0.29, True, goal, NOTHING, 10.0).stop == ""                  # just inside the limit is still used
    assert follower.step(10.0, None, None, True, goal, NOTHING, 10.0).stop == F.INVALID                  # no pose at all
    assert follower.step(10.0, pose, 10.0, True, goal, None, None).stop == F.WATCHDOG                    # no scan at all
    assert follower.step(10.0, pose, float("nan"), True, goal, NOTHING, 10.0).stop == F.STALE


def test_the_stop_zone_is_a_strip_in_the_direction_of_travel():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    pose, goal = (0.0, 0.0, 0.0), F.Goal(3.0, 0.0, 0.0)
    step = lambda scan: follower.step(1.0, pose, 1.0, True, goal, scan, 1.0)
    hit = step(cloud(0.55, 0.1))
    assert hit.stop == F.OBSTACLE and hit.zone_points == 12 and "0.5" in hit.detail
    assert follower.zone is not None and follower.zone.shape == (4, 2)
    assert np.allclose(follower.zone, [[0.0, 0.30], [0.70, 0.30], [0.70, -0.30], [0.0, -0.30]])
    assert step(cloud(0.55, 0.45)).stop == ""                              # beside the strip
    assert step(cloud(0.95, 0.0)).stop == ""                               # beyond its end
    assert step(cloud(-0.5, 0.0)).stop == ""                               # behind
    assert step(cloud(0.5, 0.0, height_above_floor=0.02)).stop == ""       # the floor
    assert step(cloud(0.5, 0.0, height_above_floor=1.8)).stop == ""        # overhead
    assert step(cloud(0.04, 0.2, height_above_floor=0.56)).stop == ""      # its own shoulder, beside the LiDAR
    assert step(cloud(0.07, 0.26, height_above_floor=0.30)).stop == ""     # its leg, below the shoulder: 0.5 m from the LiDAR in a straight line
    assert step(cloud(-0.2, 0.25, height_above_floor=0.56)).stop == ""     # and behind the LiDAR
    assert step(cloud(0.20, 0.0, height_above_floor=0.30)).stop == F.OBSTACLE    # something real just ahead of the nose
    assert step(cloud(0.5, 0.0, n=2)).stop == ""                           # two stray points
    with_nan = np.vstack([cloud(0.5, 0.0), [[np.nan, 0.0, 0.0]]])
    assert step(with_nan).stop == F.OBSTACLE


def test_the_stop_zone_ends_where_the_robot_is_going_to_stand():
    """A goal in front of a wall can be reached: the wall is behind the goal, not in the way."""
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    wall = np.column_stack([np.full(200, 0.60), np.linspace(-1.0, 1.0, 200), np.full(200, -0.2)])
    near_goal = follower.step(1.0, (0.0, 0.0, 0.0), 1.0, True, F.Goal(0.30, 0.0, 0.0), wall, 1.0)
    assert near_goal.stop == "" and near_goal.vx > 0.0                     # strip is 0.30 + 0.21 = 0.51 m long: the wall is beyond it
    far_goal = follower.step(1.0, (0.0, 0.0, 0.0), 1.0, True, F.Goal(2.0, 0.0, 0.0), wall, 1.0)
    assert far_goal.stop == F.OBSTACLE                                     # the same wall on the way to a goal behind it


def test_whatever_the_goal_nothing_is_let_nearer_to_the_nose_than_five_centimetres():
    """The strip is never shorter than the body ahead of the LiDAR plus 0.05 m."""
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    wall = np.column_stack([np.full(200, 0.255), np.linspace(-1.0, 1.0, 200), np.full(200, -0.2)])
    cmd = follower.step(1.0, (0.0, 0.0, 0.0), 1.0, True, F.Goal(0.04, 0.0, 0.0, 0.02), wall, 1.0)     # the strip would be 0.25 m
    assert cmd.stop == F.OBSTACLE and follower.zone[1, 0] == pytest.approx(0.26)


def test_a_sideways_step_checks_the_strip_to_that_side():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    goal = F.Goal(0.0, 0.25, 0.0)
    assert follower.step(1.0, (0.0, 0.0, 0.0), 1.0, True, goal, cloud(0.0, 0.40), 1.0).stop == F.OBSTACLE
    assert follower.step(1.0, (0.0, 0.0, 0.0), 1.0, True, goal, cloud(0.6, 0.0), 1.0).stop == ""


def lag_loop(kp, tau, seconds=40.0, dt=0.001):
    """e'(t) = -kp e(t - tau), e = 1 before t = 0. Returns the samples of e."""
    n = int(round(tau / dt))
    e = [1.0] * (n + 1)
    for _ in range(int(seconds / dt)):
        e.append(e[-1] - kp * e[-1 - n] * dt)
    return np.array(e[n:])


def test_the_gain_limit_in_the_docstring_is_where_the_delayed_loop_turns_unstable():
    tau = 0.37
    limit = math.pi / (2 * tau)
    assert limit == pytest.approx(4.2, abs=0.05)
    below, above = lag_loop(0.9 * limit, tau), lag_loop(1.1 * limit, tau)
    assert np.abs(below[-2000:]).max() < 0.05 and np.abs(above[-2000:]).max() > 5.0       # dies out / grows
    chosen = lag_loop(F.FollowerConfig().kp, tau)
    assert chosen.min() > -0.01 and abs(chosen[-1]) < 1e-3                                # no overshoot at Kp tau = 1 / e
    assert F.FollowerConfig().kp * tau == pytest.approx(1 / math.e, abs=0.01)


def test_with_the_measured_delays_the_robot_arrives_without_overshoot():
    """Pose 0.17 s old (step 2) and commands acting 0.2 s late (step 7's case)."""
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    goal = F.Goal(3.0, 0.0, 0.0)
    path, commands = drive(follower, (0.0, 0.0, 0.0), goal, seconds=40.0, pose_age_s=0.17, command_delay_s=0.2)
    assert path[:, 0].max() <= goal.x + 0.01 and abs(path[-1, 0] - goal.x) <= 0.15 and commands[-1].arrived
    turned, _ = drive(follower, (0.0, 0.0, 0.0), F.Goal(0.0, 0.0, math.radians(120)), seconds=40.0, pose_age_s=0.17, command_delay_s=0.2)
    assert math.degrees(turned[:, 2].max()) <= 120.0 + 0.5 and abs(math.degrees(turned[-1, 2]) - 120.0) <= 5.0


def test_a_pallet_ahead_stops_the_robot_and_the_floor_does_not():
    """A pallet is 0.144 m high. With the old lower limit of 0.15 m its top was not an obstacle."""
    rng = np.random.default_rng(5)
    cfg = F.FollowerConfig()
    gx, gy = np.meshgrid(np.arange(-3.0, 3.0, 0.03), np.arange(-3.0, 3.0, 0.03))
    floor = np.column_stack([gx.ravel(), gy.ravel(), np.full(gx.size, -0.72)]) + rng.normal(0, 0.008, (gx.size, 3))
    px, py = np.meshgrid(np.arange(0.45, 1.25, 0.02), np.arange(-0.6, 0.6, 0.02))
    pallet = np.column_stack([px.ravel(), py.ravel(), np.full(px.size, -0.72 + 0.144)]) + rng.normal(0, 0.008, (px.size, 3))
    ahead = (1.0, 0.0)
    assert F.points_in_stop_zone(floor, ahead, 0.70, cfg, 0.72)[0] < cfg.stop_min_points
    count, nearest = F.points_in_stop_zone(np.vstack([floor, pallet]), ahead, 0.70, cfg, 0.72)
    assert count >= 50 and nearest == pytest.approx(0.45, abs=0.03)
    # The robot pitched 2 deg nose down: the floor ahead seems to rise 2.4 cm at 0.7 m, and still does not stop it.
    tilt = np.array([[math.cos(0.035), 0, math.sin(0.035)], [0, 1, 0], [-math.sin(0.035), 0, math.cos(0.035)]])
    assert F.points_in_stop_zone(floor @ tilt.T, ahead, 0.70, cfg, 0.72)[0] < cfg.stop_min_points
    assert F.points_in_stop_zone(np.vstack([floor, pallet]) @ tilt.T, ahead, 0.70, cfg, 0.72)[0] >= 50
    # No floor in the scan (only the pallet's points): heights from the LiDAR's own height, as before.
    assert F.points_in_stop_zone(pallet, ahead, 0.70, cfg, 0.72)[0] >= 50


def test_a_turn_that_would_sweep_the_body_over_something_is_withheld():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    c = follower.config
    # A post 0.15 m beside the body's front corner (LiDAR frame: the corner is 0.21 m ahead, 0.225 m to the left).
    post = cloud(0.15, 0.225 + 0.15)
    cmd = follower.step(0.0, (0.0, 0.0, 0.0), 0.0, True, F.Goal(0.0, 0.0, math.radians(90)), post, 0.0)
    assert cmd.stop == F.HELD and cmd.detail.startswith("turning would sweep") and cmd.zero
    # The same post 1 m ahead is out of the corners' reach: the turn is made.
    far = cloud(1.0, 0.0)
    cmd = follower.step(0.0, (0.0, 0.0, 0.0), 0.0, True, F.Goal(0.0, 0.0, math.radians(90)), far, 0.0)
    assert cmd.wz > 0 and not cmd.stop
    n, _ = F.turn_sweep_hits(far, math.radians(90), c, LIDAR_Z)
    assert n == 0 and math.hypot(c.body_length_m / 2, c.body_width_m / 2) < 0.6


def test_backing_off_goes_straight_back_slowly_and_ignores_the_blind_side():
    follower = F.Follower(lidar_height_m=LIDAR_Z)
    behind = cloud(-0.6, 0.0)                                  # something behind: the LiDAR may not see it at all
    cmd = follower.step(0.0, (0.0, 0.0, 0.0), 0.0, True, F.Goal(-0.35, 0.0, None, 0.05, backing=True), behind, 0.0)
    assert cmd.vx < 0 and abs(cmd.vx) <= follower.config.back_speed_mps + 1e-9 and cmd.wz == 0.0 and not cmd.stop
    cmd = follower.step(0.0, (-0.34, 0.0, 0.0), 0.0, True, F.Goal(-0.35, 0.0, None, 0.05, backing=True), behind, 0.0)
    assert cmd.arrived


def test_the_stop_zone_grows_with_speed_and_an_obstacle_beyond_the_old_zone_slows_the_robot():
    """Caps of 1.0 m/s (the B2 since 29 Nov) with the B2's measured braking of 0.4 m/s^2."""
    c = F.FollowerConfig(speed_fraction=1.0, brake_m_s2=0.4)
    assert abs(F.stopping_distance(0.3, c) - c.stop_distance_m) < 1e-9                    # unchanged at the old top speed
    assert abs(F.stopping_distance(1.0, c) - 2.10) < 0.01 and abs(F.stopping_distance(0.5, c) - 0.97) < 0.01
    assert abs(F.speed_for_distance(F.stopping_distance(0.8, c), c) - 0.8) < 1e-9         # the inverse
    follower = F.Follower(c, F.SpeedLimits(1.0, 1.0, 1.0), lidar_height_m=LIDAR_Z)
    pose, goal = (0.0, 0.0, 0.0), F.Goal(6.0, 0.0, 0.0)
    step = lambda scan: follower.step(1.0, pose, 1.0, True, goal, scan, 1.0)
    free = step(cloud(4.0, 0.0))                                   # nothing within 2.1 m: full speed
    assert free.stop == "" and abs(free.vx - 1.0) < 1e-9 and free.slowed == ""
    assert abs(follower.zone[1][0] - 2.10) < 0.01                  # the zone is as long as 1.0 m/s needs
    slow = step(cloud(1.5, 0.0))                                   # something 1.5 m ahead: beyond the old 0.70 m, inside the new zone
    assert slow.stop == "" and 0.3 < slow.vx < 1.0 and "slowed" in slow.slowed
    assert F.stopping_distance(slow.vx, c) <= 1.5 + 1e-6           # ... only as fast as it can stop from
    assert step(cloud(0.55, 0.0)).stop == F.OBSTACLE               # inside the old zone: stop, as before

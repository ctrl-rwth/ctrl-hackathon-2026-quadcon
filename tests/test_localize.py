"""Scan-to-map localisation against a fixed map, on a synthetic room."""
import math

import numpy as np
import pytest

pytest.importorskip("kiss_icp")

from ssp import localize as Z  # noqa: E402

RNG = np.random.default_rng(7)
LIDAR_Z = 0.72


def patch(origin, a, b, step=0.05):
    """Points on the parallelogram origin + s a + t b, one every `step` metres."""
    na, nb = max(2, int(np.linalg.norm(a) / step)), max(2, int(np.linalg.norm(b) / step))
    s, t = np.meshgrid(np.linspace(0, 1, na), np.linspace(0, 1, nb))
    return np.asarray(origin, float) + np.outer(s.ravel(), a) + np.outer(t.ravel(), b)


def room(extra=()):
    """An 8 x 6 m room, 2.5 m high, with two boxes that make it look different from every side."""
    parts = [patch([0, 0, 0], [8, 0, 0], [0, 6, 0]),                                       # floor
             patch([0, 0, 0], [8, 0, 0], [0, 0, 2.5]), patch([0, 6, 0], [8, 0, 0], [0, 0, 2.5]),
             patch([0, 0, 0], [0, 6, 0], [0, 0, 2.5]), patch([8, 0, 0], [0, 6, 0], [0, 0, 2.5]),
             patch([2.0, 4.0, 0], [1.0, 0, 0], [0, 0, 1.2]), patch([2.0, 4.0, 0], [0, 1.0, 0], [0, 0, 1.2]),
             patch([3.0, 4.0, 0], [0, 1.0, 0], [0, 0, 1.2]), patch([2.0, 5.0, 0], [1.0, 0, 0], [0, 0, 1.2]),
             patch([6.0, 1.0, 0], [0.6, 0, 0], [0, 0, 0.9]), patch([6.0, 1.0, 0], [0, 0.8, 0], [0, 0, 0.9]),
             *extra]
    return np.vstack(parts)


def scan_from(world, x, y, yaw, noise=0.01, keep=0.25):
    """What a LiDAR at (x, y, LIDAR_Z) facing `yaw` returns from `world`: a random share of the
    points, in the LiDAR frame, with noise. (Everything is visible: good enough for registration.)"""
    pts = world[RNG.random(len(world)) < keep]
    pose = Z.pose_from_2d(x, y, yaw, LIDAR_Z)
    local = (pts - pose[:3, 3]) @ pose[:3, :3]
    return local + RNG.normal(0, noise, local.shape), pose


@pytest.fixture(scope="module")
def localizer():
    return Z.MapLocalizer(Z.build_map([room()]))


def test_pose_helpers():
    T = Z.pose_from_2d(1.0, 2.0, 0.5, 0.7)
    assert Z.pose_to_2d(T) == pytest.approx((1.0, 2.0, 0.5))
    metres, degrees = Z.pose_difference(T, Z.pose_from_2d(1.3, 2.4, 0.5 + math.radians(10), 0.7))
    assert metres == pytest.approx(0.5) and degrees == pytest.approx(10.0)
    assert np.allclose(Z.rotation_from_vector([0.0, 0.0, 0.3]), Z.pose_from_2d(0, 0, 0.3)[:3, :3])
    assert np.array_equal(Z.rotation_from_vector(np.zeros(3)), np.eye(3))
    R = Z.rotation_from_vector([0.1, -0.2, 0.3])
    assert np.allclose(R @ R.T, np.eye(3)) and np.linalg.det(R) == pytest.approx(1.0)


def test_a_scan_is_placed_from_a_guess_that_is_off(localizer):
    scan, truth = scan_from(room(), 4.0, 2.5, 0.6)
    fix = localizer.locate(scan, Z.pose_from_2d(4.15, 2.4, 0.6 + math.radians(6), LIDAR_Z))
    metres, degrees = Z.pose_difference(truth, fix.pose)
    assert metres < 0.02 and degrees < 0.5
    assert fix.inlier_share > 0.9 and fix.mean_residual_m < 0.04
    assert fix.jump_m == pytest.approx(math.hypot(0.15, 0.1), abs=0.03) and fix.jump_deg == pytest.approx(6.0, abs=0.7)
    assert Z.Limits().why_bad(fix) == ""


def test_the_map_is_not_changed_by_locating(localizer):
    before = localizer.points.copy()
    stranger = patch([20, 20, 0], [3, 0, 0], [0, 0, 2])                       # something the map does not contain
    for k in range(5):
        scan, _ = scan_from(np.vstack([room(), stranger]), 3.0 + 0.3 * k, 3.0, 0.2 * k)
        localizer.locate(scan, Z.pose_from_2d(3.0 + 0.3 * k, 3.0, 0.2 * k, LIDAR_Z))
    assert np.array_equal(before, localizer.points)
    assert np.array_equal(before, np.asarray(localizer._map.point_cloud()).astype(np.float32))


def test_a_scan_of_another_place_has_low_quality_and_is_refused(localizer):
    elsewhere = np.vstack([patch([0, 0, 0], [5, 0, 0], [0, 3, 0]), patch([0, 0, 0], [5, 0, 0], [0, 0, 2.5]),
                           patch([0, 3, 0], [5, 0, 0], [0, 0, 2.5]), patch([1.5, 0, 0], [0, 3, 0], [0, 0, 2.5])])
    scan, _ = scan_from(elsewhere, 3.5, 1.5, 0.0)
    fix = localizer.locate(scan, Z.pose_from_2d(4.0, 3.0, 0.0, LIDAR_Z))
    assert fix.inlier_share < 0.6
    assert "matches the map" in Z.Limits().why_bad(fix)


def test_limits_name_what_is_wrong():
    good = dict(pose=np.eye(4), inlier_share=0.9, mean_residual_m=0.02, n_points=900, jump_m=0.03, jump_deg=1.0)
    lim = Z.Limits()
    assert lim.why_bad(Z.Fix(**good)) == ""
    assert "scan points" in lim.why_bad(Z.Fix(**{**good, "n_points": 50}))
    assert "matches the map" in lim.why_bad(Z.Fix(**{**good, "inlier_share": 0.4}))
    assert "off on average" in lim.why_bad(Z.Fix(**{**good, "mean_residual_m": 0.08}))
    assert "off on average" in lim.why_bad(Z.Fix(**{**good, "mean_residual_m": float("nan")}))
    assert "can move" in lim.why_bad(Z.Fix(**{**good, "jump_m": 0.3}))
    assert "can move" in lim.why_bad(Z.Fix(**{**good, "jump_deg": 15.0}))
    assert lim.why_bad(Z.Fix(**{**good, "jump_m": 0.3, "jump_deg": 15.0}), first=True) == ""      # a start pose may be that wrong
    assert "can move" in lim.why_bad(Z.Fix(**{**good, "jump_m": 0.8}), first=True)


def test_the_tracker_follows_a_moving_robot_and_corrects_a_wrong_start(localizer):
    world = room()
    tracker = Z.PoseTracker(localizer, Z.pose_from_2d(2.2 + 0.15, 2.0 - 0.13, math.radians(10), LIDAR_Z), deskew=False)
    worst = 0.0
    for k in range(25):                                                     # 6 cm and 2 deg per scan
        x, y, yaw = 2.2 + 0.06 * k, 2.0 + 0.02 * k, math.radians(2.0 * k)
        scan, truth = scan_from(world, x, y, yaw)
        fix = tracker.update(scan, np.zeros(len(scan)))
        assert fix.ok, fix.why
        if k >= 2:
            worst = max(worst, Z.pose_difference(truth, tracker.pose)[0])
    assert worst < 0.03 and tracker.refused == 0


def test_a_refused_fix_leaves_the_pose_where_it_was(localizer):
    world = room()
    start = Z.pose_from_2d(4.0, 3.0, 0.0, LIDAR_Z)
    tracker = Z.PoseTracker(localizer, start, deskew=False)
    scan, _ = scan_from(world, 4.0, 3.0, 0.0)
    assert tracker.update(scan, np.zeros(len(scan))).ok
    before = tracker.pose.copy()
    junk = RNG.uniform(-6, 6, (4000, 3))                                    # nothing the map knows
    fix = tracker.update(junk, np.zeros(len(junk)))
    assert not fix.ok and fix.why
    assert np.array_equal(tracker.pose, before) and np.array_equal(tracker.delta, np.eye(4)) and tracker.refused == 1
    scan, truth = scan_from(world, 4.03, 3.0, 0.0)                          # the next real scan is taken again
    assert tracker.update(scan, np.zeros(len(scan))).ok
    assert Z.pose_difference(truth, tracker.pose)[0] < 0.03


def test_too_few_points_and_an_empty_map():
    with pytest.raises(ValueError):
        Z.MapLocalizer(np.zeros((0, 3)))
    loc = Z.MapLocalizer(Z.build_map([room()]))
    fix = loc.locate(np.zeros((0, 3)), np.eye(4))
    assert fix.n_points == 0 and "scan points" in Z.Limits().why_bad(fix)


def skewed_scan(world, start, end, keep=0.25, noise=0.01):
    """A revolution taken while the LiDAR moves from pose `start` to pose `end` at a steady
    rate: every point is in the LiDAR frame of the moment it was measured. Returns xyz, t."""
    pts = world[RNG.random(len(world)) < keep]
    s = RNG.random(len(pts))
    (x0, y0, a0), (x1, y1, a1) = start, end
    x, y, a = x0 + s * (x1 - x0), y0 + s * (y1 - y0), a0 + s * (a1 - a0)
    dx, dy = pts[:, 0] - x, pts[:, 1] - y
    local = np.column_stack([np.cos(a) * dx + np.sin(a) * dy, -np.sin(a) * dx + np.cos(a) * dy, pts[:, 2] - LIDAR_Z])
    return local + RNG.normal(0, noise, local.shape), 0.1 * s


def turn_between(a, b):
    """What a perfect gyroscope reports for the interval from pose a to pose b."""
    return Z.pose_from_2d(0.0, 0.0, b[2] - a[2])[:3, :3]


def drive(localizer, path, gyro: bool):
    """Track along the path. Returns the tracker and the heading error after every scan, degrees."""
    world = room()
    tracker = Z.PoseTracker(localizer, Z.pose_from_2d(*path[0], LIDAR_Z))
    errors = []
    for a, b in zip(path, path[1:]):
        xyz, t = skewed_scan(world, a, b)
        tracker.update(xyz, t, turn_between(a, b) if gyro else None)
        metres, degrees = Z.pose_difference(Z.pose_from_2d(*b, LIDAR_Z), tracker.pose)
        assert metres < 0.05
        errors.append(degrees)
    return tracker, errors


def turning_path():
    """Stand, turn left at 5 deg per scan while moving, then turn right: at both changes the
    motion of the previous scan is the wrong thing to deskew with."""
    step = math.radians(5.0)
    path = [(4.0, 3.0, 0.0)] * 3
    path += [(4.0 + 0.05 * k, 3.0, k * step) for k in range(1, 5)]
    path += [(4.2 + 0.05 * k, 3.0, (4 - k) * step) for k in range(1, 5)]
    return path


def test_with_the_turn_from_a_gyroscope_a_turn_that_starts_and_reverses_is_followed(localizer):
    tracker, errors = drive(localizer, turning_path(), gyro=True)
    assert max(errors) < 0.5 and tracker.refused == 0


def test_without_a_gyroscope_steady_motion_is_followed_but_a_change_of_motion_costs_accuracy(localizer):
    steady = [(3.0, 3.0, 0.0)] * 3 + [(3.0 + 0.05 * k, 3.0, math.radians(2.0 * k)) for k in range(1, 10)]
    tracker, errors = drive(localizer, steady, gyro=False)
    assert max(errors[-5:]) < 0.5 and tracker.refused == 0          # once the motion is steady
    _, with_gyro = drive(localizer, turning_path(), gyro=True)
    _, without = drive(localizer, turning_path(), gyro=False)
    assert max(without) > 2 * max(with_gyro)                         # where the turn starts and where it reverses


def test_a_start_pose_that_is_twenty_centimetres_and_ten_degrees_off_is_corrected(localizer):
    world = room()
    for dx, dy, dyaw in ((0.2, 0.0, 10), (0.0, -0.2, -10), (-0.14, 0.14, 10)):
        tracker = Z.PoseTracker(localizer, Z.pose_from_2d(4.0 + dx, 3.0 + dy, math.radians(dyaw), LIDAR_Z))
        xyz, t = skewed_scan(world, (4.0, 3.0, 0.0), (4.0, 3.0, 0.0))
        fix = tracker.update(xyz, t)
        assert fix.ok, fix.why
        metres, degrees = Z.pose_difference(Z.pose_from_2d(4.0, 3.0, 0.0, LIDAR_Z), tracker.pose)
        assert metres < 0.03 and degrees < 0.6
        assert np.array_equal(tracker.delta, np.eye(4))        # the correction of the start pose is not a motion

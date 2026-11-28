"""Turning from an IMU without knowing its mounting, and the motion guess built on it."""
import math

import numpy as np
import pytest

from ssp import motion as M
from ssp.imu import ImuTrack, quaternion_matrix

from .synthetic import imu_rows, quaternion

TILTED = M.rotation_from_vector([0.4, -0.7, 1.1])              # an IMU bolted on at an odd angle


def turning(rate=0.5, seconds=2.0):
    """A path that turns at a steady rate, one pose per 0.1 s."""
    return [(0.0, 0.0, rate * 0.1 * k) for k in range(int(seconds * 10) + 1)]


def test_quaternion_matrix_round_trip():
    R = M.rotation_from_vector([0.2, -0.1, 0.7])
    assert np.allclose(quaternion_matrix(np.array([quaternion(R)]))[0], R)


@pytest.mark.parametrize("mount", [np.eye(3), TILTED, M.rotation_from_vector([math.pi / 2, 0, 0])])
@pytest.mark.parametrize("with_orientation", [True, False])
def test_the_yaw_rate_does_not_depend_on_how_the_imu_is_mounted(mount, with_orientation):
    imu = ImuTrack(imu_rows(turning(0.5), mount=mount, with_orientation=with_orientation))
    assert imu.gravity_from == ("orientation" if with_orientation else "acceleration")
    assert np.allclose(imu.yaw_rate[:-1], 0.5, atol=1e-6)
    assert imu.yaw_change(100.3, 100.9) == pytest.approx(0.5 * 0.6, abs=1e-4)
    assert imu.yaw_change(100.9, 100.3) is None                                # not an interval


def test_no_answer_outside_the_samples():
    imu = ImuTrack(imu_rows(turning(0.5, seconds=1.0)))
    assert imu.yaw_change(99.0, 99.5) is None and imu.yaw_change(100.8, 101.4) is None
    assert imu.yaw_change(100.0, 100.5) is not None
    assert ImuTrack.load("/nonexistent/imu.csv") is None


def test_rotation_vectors_and_pose_helpers():
    v = np.array([0.1, -0.2, 0.3])
    R = M.rotation_from_vector(v)
    assert np.allclose(R @ R.T, np.eye(3)) and np.allclose(M.rotation_vector(R), v)
    assert np.array_equal(M.rotation_from_vector(np.zeros(3)), np.eye(3)) and np.array_equal(M.rotation_vector(np.eye(3)), np.zeros(3))
    T = M.pose_from_2d(1.0, 2.0, 0.5, 0.7)
    assert M.pose_to_2d(T) == pytest.approx((1.0, 2.0, 0.5))
    metres, degrees = M.pose_difference(T, M.pose_from_2d(1.3, 2.4, 0.5 + math.radians(10), 0.7))
    assert metres == pytest.approx(0.5) and degrees == pytest.approx(10.0)
    assert M.wrap(3 * math.pi) == pytest.approx(math.pi) and M.wrap(-0.1) == pytest.approx(-0.1)


def test_the_guess_takes_the_turn_from_the_imu_and_the_translation_from_the_last_interval():
    imu = ImuTrack(imu_rows(turning(-0.8)))                                     # turning right now
    last = M.pose_from_2d(0.05, 0.0, math.radians(4.0))                         # last interval: 5 cm ahead, turning LEFT
    up = np.array([0.0, 0.0, 1.0])
    prior = M.motion_prior(last, 0.1, 100.5, 100.5, 100.6, up, imu)
    assert prior.rotation_from == "imu"
    assert M.pose_to_2d(prior.between)[2] == pytest.approx(-0.08, abs=1e-4)     # the IMU, not the last interval
    assert prior.between[:3, 3] == pytest.approx([0.05, 0.0, 0.0])
    # a scan that was lost: twice the time between the poses, the sweep itself is still 0.1 s
    late = M.motion_prior(last, 0.1, 100.4, 100.5, 100.6, up, imu)
    assert M.pose_to_2d(late.between)[2] == pytest.approx(-0.16, abs=1e-4) and late.between[0, 3] == pytest.approx(0.10)
    assert M.pose_to_2d(late.sweep)[2] == pytest.approx(-0.08, abs=1e-4) and late.sweep[0, 3] == pytest.approx(0.05)
    # the turn is about the vertical, whatever the LiDAR's own z axis is
    tilted_up = M.rotation_from_vector([0.2, 0.0, 0.0]) @ up
    assert M.rotation_vector(M.motion_prior(last, 0.1, 100.5, 100.5, 100.6, tilted_up, imu).between[:3, :3]) == pytest.approx(-0.08 * tilted_up, abs=1e-4)


def test_without_an_imu_the_guess_is_the_last_motion_and_at_the_start_no_motion():
    last = M.pose_from_2d(0.05, 0.0, math.radians(4.0))
    up = np.array([0.0, 0.0, 1.0])
    prior = M.motion_prior(last, 0.1, 100.5, 100.5, 100.6, up, None)
    assert prior.rotation_from == "last motion" and np.allclose(prior.between, last)
    half = M.motion_prior(last, 0.2, 100.5, 100.5, 100.6, up, None)             # the last interval was twice as long
    assert M.pose_to_2d(half.between)[2] == pytest.approx(math.radians(2.0)) and half.between[0, 3] == pytest.approx(0.025)
    first = M.motion_prior(np.eye(4), None, None, 100.0, 100.1, up, None)
    assert np.allclose(first.between, np.eye(4)) and np.allclose(first.sweep, np.eye(4))
    outside = M.motion_prior(last, 0.1, 200.0, 200.0, 200.1, up, ImuTrack(imu_rows(turning(0.5))))   # the IMU has no samples there
    assert outside.rotation_from == "last motion"


def test_broken_imu_samples_are_ignored():
    imu = ImuTrack(imu_rows(turning(0.5, seconds=1.0)))
    n, total = len(imu), imu.yaw_change(100.0, 101.0)
    imu.add(101.01, [0, 0, 0, 1], [float("nan"), 0, 0], [0, 0, 9.81])
    imu.add(100.5, [0, 0, 0, 1], [0, 0, 0.5], [0, 0, 9.81])                      # older than the last one
    assert len(imu) == n and imu.yaw_change(100.0, 101.0) == pytest.approx(total)
    imu.add(101.01, [0, 0, 0, 1], [0, 0, 0.5], [0, 0, 9.81])
    assert len(imu) == n + 1


def test_old_samples_are_forgotten_when_asked():
    imu = ImuTrack(keep_s=5.0)
    for k in range(4000):                                                       # 40 s at 100 Hz
        imu.add(100.0 + 0.01 * k, [0, 0, 0, 1], [0, 0, 0.2], [0, 0, 9.81])
    assert len(imu) < 2500 and imu.stamps[0] > 120.0
    assert imu.yaw_change(139.0, 139.5) == pytest.approx(0.1, abs=1e-6) and imu.yaw_change(101.0, 101.5) is None


def test_a_scan_without_point_times_is_cropped_but_not_unbent():
    pytest.importorskip("kiss_icp")
    from kiss_icp.preprocess import Preprocessor
    pre = Preprocessor(20.0, 0.6, True, 0)
    pts = np.array([[1.0, 0.0, 0.0], [0.1, 0.0, 0.0], [5.0, 2.0, 0.5], [50.0, 0.0, 0.0]])       # one too near, one too far
    turning_motion = M.pose_from_2d(0.05, 0.0, 0.1)
    same_time = M.unbend(pre, pts, np.full(4, 123.4), turning_motion)                      # would divide 0 by 0 inside KISS-ICP
    assert same_time.shape == (2, 3) and np.allclose(np.sort(same_time[:, 0]), [1.0, 5.0])
    timed = M.unbend(pre, pts, np.array([0.0, 0.03, 0.06, 0.1]), turning_motion)
    assert timed.shape == (2, 3) and not np.allclose(np.sort(timed[:, 0]), [1.0, 5.0])     # the early point was moved
    assert M.unbend(pre, np.zeros((0, 3)), np.zeros(0), turning_motion).shape == (0, 3)

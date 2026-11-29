"""Unit tests for the point cloud -> side distances step. Run: python3 -m pytest test/"""
import math

import numpy as np
import pytest

from motion_guard.cloud_utils import quaternion_to_matrix, side_distances, transform_points

HL, HW = 0.60, 0.25            # body half length / half width
Z_MIN, Z_MAX = -0.45, 0.40


def distances(points):
    return side_distances(np.array(points, dtype=float), HL, HW, Z_MIN, Z_MAX,
                          margin=0.15, ignore_closest=0)


def test_empty_cloud_means_free():
    d = side_distances(np.empty((0, 3)), HL, HW, Z_MIN, Z_MAX)
    assert d.closest() == math.inf


def test_point_in_front():
    d = distances([[1.6, 0.0, 0.0]])
    assert d.front == pytest.approx(1.0)
    assert d.back == d.left == d.right == math.inf


def test_each_side():
    d = distances([[-1.0, 0.0, 0.0], [0.0, 0.75, 0.0], [0.0, -0.35, 0.0]])
    assert d.back == pytest.approx(0.4)
    assert d.left == pytest.approx(0.5)
    assert d.right == pytest.approx(0.1)


def test_floor_and_ceiling_are_ignored():
    d = distances([[1.0, 0.0, -0.62], [1.0, 0.0, 1.5]])  # floor under the robot, beam above
    assert d.front == math.inf


def test_robot_body_points_are_ignored():
    d = distances([[0.3, 0.1, 0.0], [-0.5, -0.2, -0.3]])  # payload, legs
    assert d.closest() == math.inf


def test_point_beside_the_path_does_not_block_forward():
    d = distances([[1.0, 1.5, 0.0]])  # far to the left, outside both corridors
    assert d.front == math.inf


def test_single_noise_point_is_skipped():
    points = np.array([[0.7, 0.0, 0.0]] + [[2.0, 0.0, 0.0]] * 5)  # one dust point, then a wall
    d = side_distances(points, HL, HW, Z_MIN, Z_MAX, ignore_closest=1)
    assert d.front == pytest.approx(1.4)


def test_nan_points_are_ignored():
    d = distances([[math.nan, math.nan, math.nan], [1.6, 0.0, 0.0]])
    assert d.front == pytest.approx(1.0)


def test_turn_room_uses_the_swept_circle():
    sweep = math.hypot(HL, HW)                       # 0.65 m
    beside = distances([[0.0, 0.50, 0.0]])           # wall 0.25 m beside the flank: corners hit it
    assert beside.turn == pytest.approx(0.50 - sweep)
    diagonal = distances([[0.70, 0.62, 0.0]])        # near a corner but outside the swept circle
    assert diagonal.turn == pytest.approx(math.hypot(0.70, 0.62) - sweep)
    assert diagonal.turn > 0.2


def test_transform_lidar_to_body():
    # Lidar 0.3 m ahead of the body centre, turned 180 deg (looking backwards).
    rotation = quaternion_to_matrix(0.0, 0.0, 1.0, 0.0)
    body = transform_points(np.array([[1.0, 0.0, 0.0]]), rotation, (0.3, 0.0, 0.1))
    assert body[0] == pytest.approx([-0.7, 0.0, 0.1])

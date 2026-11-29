"""Point cloud -> free distance in front, behind, left and right of the robot. numpy only, no ROS.

Robot body frame (ROS convention): x forward, y left, z up, origin at the body centre.

          left (+y)
        +-----------+
  back  |   robot   |  front (+x)
        +-----------+
          right (-y)

Each side is a corridor as wide (or long) as the body plus a margin. The distance of a side is
measured from the body edge to the closest obstacle point in that corridor.
"""
import math

import numpy as np

from motion_guard.guard_core import Distances


def quaternion_to_matrix(x: float, y: float, z: float, w: float) -> np.ndarray:
    """3x3 rotation matrix from a ROS quaternion (x, y, z, w)."""
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def transform_points(points: np.ndarray, rotation: np.ndarray, translation) -> np.ndarray:
    """Move Nx3 points from the sensor frame into the body frame."""
    return points @ rotation.T + np.asarray(translation, dtype=float)


def robust_min(values: np.ndarray, ignore_closest: int) -> float:
    """Smallest value after skipping a few closest points (single noisy points, dust).

    Returns inf if there are not enough points, i.e. the side is free.
    """
    if values.size <= ignore_closest:
        return math.inf
    return float(np.partition(values, ignore_closest)[ignore_closest])


def side_distances(points: np.ndarray,
                   half_length: float,
                   half_width: float,
                   z_min: float,
                   z_max: float,
                   margin: float = 0.15,
                   ignore_closest: int = 2) -> Distances:
    """Free distance on each side of the robot.

    points:      Nx3 array in the body frame.
    half_length: half of the body length (m), body centre to front edge.
    half_width:  half of the body width (m), body centre to side edge.
    z_min/z_max: height band (body frame) that counts as obstacle. Below z_min is the floor
                 (or small things the legs can step over), above z_max passes over the robot.
    margin:      extra width of each corridor, so things just beside the path still count.
    """
    if points.size == 0:
        return Distances()
    x, y, z = points[:, 0], points[:, 1], points[:, 2]

    # Keep only points at obstacle height. NaN values compare False and are dropped too.
    keep = (z >= z_min) & (z <= z_max)
    x, y = x[keep], y[keep]

    corridor_y = np.abs(y) <= half_width + margin    # strip in front of / behind the body
    corridor_x = np.abs(x) <= half_length + margin   # strip left / right of the body

    # Points inside the body footprint are the robot itself (legs, payload): ignored, because
    # every side only looks at points beyond its own body edge.
    front = x[corridor_y & (x > half_length)] - half_length
    back = -x[corridor_y & (x < -half_length)] - half_length
    left = y[corridor_x & (y > half_width)] - half_width
    right = -y[corridor_x & (y < -half_width)] - half_width

    # Turning on the spot: the corners sweep a circle of radius sqrt(L^2 + W^2). Any obstacle
    # point outside the body but inside that circle would be hit at some angle.
    outside_body = (np.abs(x) > half_length) | (np.abs(y) > half_width)
    sweep = math.hypot(half_length, half_width)
    turn = np.hypot(x[outside_body], y[outside_body]) - sweep

    return Distances(front=robust_min(front, ignore_closest),
                     back=robust_min(back, ignore_closest),
                     left=robust_min(left, ignore_closest),
                     right=robust_min(right, ignore_closest),
                     turn=robust_min(turn, ignore_closest))

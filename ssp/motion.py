"""Small rigid-motion helpers, and the guess of how the LiDAR moved since the last scan.

Poses are 4 x 4 matrices: a LiDAR pose in the map frame, or a motion (the LiDAR's frame at the
end of an interval expressed in its frame at the start). On the floor plan a pose is (x, y, yaw).

The guess ("motion prior") is used twice for every scan: to unbend it (one revolution takes
0.1 s and the robot moves meanwhile) and as the starting point of the registration.

    translation   as in the last interval, scaled to the length of this one (constant velocity)
    rotation      about the vertical by the angle the IMU reports for exactly this interval
                  (ssp/imu.py); without an IMU, as in the last interval

Why the IMU: when a turn starts, stops or reverses, "as in the last interval" is wrong by up
to twice the turn per scan. Measured in simulation on 700 scans with turns of up to 5 deg per
scan: heading error 1.1 deg rms without the IMU, 0.18 deg with it; and without it the
closed-loop replay lost its position after 56 s (NIGHT_REPORT.md 2.6).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


def pose_from_2d(x: float, y: float, yaw: float, z: float = 0.0) -> np.ndarray:
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s, 0.0, x], [s, c, 0.0, y], [0.0, 0.0, 1.0, z], [0.0, 0.0, 0.0, 1.0]])


def pose_to_2d(pose: np.ndarray) -> tuple[float, float, float]:
    """(x, y, yaw) of a 4 x 4 pose: where it is on the floor plan and where it faces."""
    return float(pose[0, 3]), float(pose[1, 3]), float(math.atan2(pose[1, 0], pose[0, 0]))


def wrap(angle: float) -> float:
    """Angle in (-pi, pi]."""
    return math.atan2(math.sin(angle), math.cos(angle))


def rotation_from_vector(v: np.ndarray) -> np.ndarray:
    """Rotation matrix for a rotation vector (axis times angle, radians)."""
    angle = float(np.linalg.norm(v))
    if angle < 1e-12:
        return np.eye(3)
    x, y, z = np.asarray(v, float) / angle
    K = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    return np.eye(3) + math.sin(angle) * K + (1.0 - math.cos(angle)) * K @ K


def rotation_vector(R: np.ndarray) -> np.ndarray:
    """The inverse: axis times angle of a rotation matrix (angles below 180 deg)."""
    angle = math.acos(float(np.clip((np.trace(R) - 1.0) / 2.0, -1.0, 1.0)))
    if angle < 1e-9:
        return np.zeros(3)
    axis = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]]) / (2.0 * math.sin(angle))
    return axis * angle


def proper_pose(T: np.ndarray) -> np.ndarray:
    """The nearest true pose: the rotation part made exactly orthonormal. A pose read from a
    file with seven decimals is not, and the C++ under KISS-ICP aborts the whole process when
    it is handed one (seen on the organisers' bag: core dump). Raises on NaN or infinity."""
    T = np.array(T, float)
    if T.shape != (4, 4) or not np.isfinite(T).all():
        raise ValueError("a pose must be a finite 4 x 4 matrix")
    U, _, Vt = np.linalg.svd(T[:3, :3])
    T[:3, :3] = U @ np.diag([1.0, 1.0, np.sign(np.linalg.det(U @ Vt))]) @ Vt
    T[3] = (0.0, 0.0, 0.0, 1.0)
    return T


def pose_difference(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """(metres, degrees) between two 4 x 4 poses."""
    d = np.linalg.inv(a) @ b
    return float(np.linalg.norm(d[:3, 3])), math.degrees(float(np.linalg.norm(rotation_vector(d[:3, :3]))))


def unbend(preprocessor, xyz: np.ndarray, t: np.ndarray, sweep: np.ndarray) -> np.ndarray:
    """A scan cropped to the usable range and unbent ("deskewed") to the moment of its last
    point, given the motion during its revolution. preprocessor: kiss_icp's Preprocessor.

    If the points carry no usable times (all the same, as from a driver without per-point
    time), nothing can be unbent and the scan is only cropped. Handing such times to KISS-ICP
    divides zero by zero and its C++ then aborts the whole process."""
    if len(xyz) == 0:
        return np.zeros((0, 3))
    if float(t.max() - t.min()) < 1e-6:
        t, sweep = np.linspace(0.0, 1.0, len(t)), np.eye(4)
    return np.asarray(preprocessor.preprocess(np.asarray(xyz, np.float64), np.asarray(t, np.float64), proper_pose(sweep)))


@dataclass
class Prior:
    between: np.ndarray          # guessed motion from the last pose's time to the end of this scan
    sweep: np.ndarray            # guessed motion during this scan's revolution (for unbending it)
    rotation_from: str           # "imu" or "last motion"


def motion_prior(last_motion: np.ndarray, last_dt: float | None, t_last: float | None, t_start: float, t_end: float,
                 up: np.ndarray, imu=None) -> Prior:
    """last_motion: motion over the last interval, which took last_dt seconds (None: unknown,
    the robot is taken to stand). t_last: time the last pose belongs to. t_start, t_end: first
    and last point of this scan. up: the vertical in the LiDAR's frame, unit vector.
    imu: ssp.imu.ImuTrack or None."""
    t_last = t_start if t_last is None else t_last
    spans = {"between": t_end - t_last, "sweep": t_end - t_start}
    out = {}
    source = "last motion"
    for name, span in spans.items():
        scale = span / last_dt if last_dt and last_dt > 0 else 0.0
        yaw = imu.yaw_change(t_end - span, t_end) if imu is not None and span > 0 else None
        T = np.eye(4)
        if yaw is not None:
            T[:3, :3] = rotation_from_vector(np.asarray(up, float) * yaw)
            source = "imu"
        else:
            T[:3, :3] = rotation_from_vector(rotation_vector(last_motion[:3, :3]) * scale)
        T[:3, 3] = last_motion[:3, 3] * scale
        out[name] = T
    return Prior(out["between"], out["sweep"], source)

"""How much the robot turned, from an IMU whose mounting is not known.

The IMU measures the angular velocity w in its own frame. The component of w along the
vertical is the turning rate on the floor plan:

    yaw_rate = w . g_unit            both vectors in the IMU frame

g_unit is "up" in the IMU frame. No transform between the IMU and anything else is needed:
however the IMU is mounted, the vertical is the vertical. Where g_unit comes from:

    orientation   the IMU's own filtered orientation q (world from IMU): g_unit = R(q)^T [0, 0, 1].
                  Used when the message carries one (the Xsens does).
    acceleration  otherwise the mean of the accelerometer over the window (it measures +g
                  upwards when the sensor is not accelerating). Wrong while the robot
                  accelerates; single samples of a walking robot are useless (measured on the
                  organisers' bag: standard deviation 1 to 2.3 m/s^2 per axis).

Fails when: the IMU is not rigidly fixed to the LiDAR's body; its clock is not the LiDAR's
clock (a constant offset shifts every turn); the gyroscope has a bias (0.2 deg/s costs
0.02 deg per scan and does not add up, because every scan is registered again).
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

COLUMNS = ("stamp", "qx", "qy", "qz", "qw", "wx", "wy", "wz", "ax", "ay", "az")
MAX_GAP_S = 0.05             # no IMU sample this close to both ends of an interval: no answer. CONFIRM


def quaternion_matrix(q: np.ndarray) -> np.ndarray:
    """(N, 4) quaternions x y z w -> (N, 3, 3) rotation matrices."""
    q = np.asarray(q, float)
    q = q / np.linalg.norm(q, axis=1, keepdims=True)
    x, y, z, w = q.T
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], axis=1),
                     np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], axis=1),
                     np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], axis=1)], axis=1)


class ImuTrack:
    """IMU samples of a run, and the turning about the vertical between any two times."""

    def __init__(self, rows: np.ndarray):
        """rows: (N, 11) stamp, orientation x y z w, angular velocity x y z (rad/s),
        acceleration x y z (m/s^2), sorted by time. An all-zero orientation means "none"."""
        rows = np.asarray(rows, float).reshape(-1, len(COLUMNS))
        self.stamps = rows[:, 0]
        w, q, acc = rows[:, 5:8], rows[:, 1:5], rows[:, 8:11]
        has_q = np.linalg.norm(q, axis=1) > 0.5
        up = np.zeros((len(rows), 3))
        if has_q.any():
            up[has_q] = quaternion_matrix(q[has_q])[:, 2, :]        # third row of R = R^T [0, 0, 1]
        if (~has_q).any():
            mean = acc[~has_q].mean(axis=0)
            up[~has_q] = mean / max(np.linalg.norm(mean), 1e-9)
        self.up = up
        self.gravity_from = "orientation" if has_q.all() else ("acceleration" if not has_q.any() else "mixed")
        self.yaw_rate = np.einsum("ij,ij->i", w, up)
        # Integral of the rate from the first sample to each sample (trapezoids).
        self._turned = np.concatenate([[0.0], np.cumsum(0.5 * (self.yaw_rate[1:] + self.yaw_rate[:-1]) * np.diff(self.stamps))])

    @classmethod
    def load(cls, path: str | Path) -> "ImuTrack | None":
        """imu.csv of an extracted run (tools/extract_frames.py, the simulator's recorder). None if there is none."""
        path = Path(path)
        if not path.is_file():
            return None
        with open(path, encoding="utf-8") as f:
            rows = [[float(r[c]) for c in COLUMNS] for r in csv.DictReader(f)]
        return cls(np.array(rows)) if len(rows) >= 2 else None

    def covers(self, t0: float, t1: float) -> bool:
        if len(self.stamps) < 2 or t1 <= t0:
            return False
        return self.stamps[0] - MAX_GAP_S <= t0 and t1 <= self.stamps[-1] + MAX_GAP_S

    def yaw_change(self, t0: float, t1: float) -> float | None:
        """Angle turned about the vertical between two times, radians, counter-clockwise seen
        from above. None if the samples do not cover the interval."""
        if not self.covers(t0, t1):
            return None
        a, b = np.interp([t0, t1], self.stamps, self._turned)
        return float(b - a)

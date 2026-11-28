"""How much the robot turned, from an IMU whose mounting is not known.

The IMU measures the angular velocity w in its own frame. The component of w along the
vertical is the turning rate on the floor plan:

    yaw_rate = w . g_unit            both vectors in the IMU frame

g_unit is "up" in the IMU frame. No transform between the IMU and anything else is needed:
however the IMU is mounted, the vertical is the vertical. Where g_unit comes from:

    orientation   the IMU's own filtered orientation q (world from IMU): g_unit = R(q)^T [0, 0, 1].
                  Used when the message carries one (the Xsens does).
    acceleration  otherwise the accelerometer, low-passed over about 2 s (it measures +g
                  upwards when the sensor is not accelerating). Single samples of a walking
                  robot are useless (measured on the organisers' bag: standard deviation 1 to
                  2.3 m/s^2 per axis).

Fails when: the IMU is not rigidly fixed to the LiDAR's body; its clock is not the LiDAR's
clock (a constant offset shifts every turn); the gyroscope has a bias (0.2 deg/s costs
0.02 deg per scan and does not add up, because every scan is registered again).
"""
from __future__ import annotations

import bisect
import csv
from pathlib import Path

import numpy as np

COLUMNS = ("stamp", "qx", "qy", "qz", "qw", "wx", "wy", "wz", "ax", "ay", "az")
MAX_GAP_S = 0.05             # no IMU sample this close to both ends of an interval: no answer. CONFIRM
GRAVITY_SMOOTHING_S = 2.0    # low-pass of the accelerometer when there is no orientation. CONFIRM


def quaternion_matrix(q: np.ndarray) -> np.ndarray:
    """(N, 4) quaternions x y z w -> (N, 3, 3) rotation matrices."""
    q = np.asarray(q, float)
    q = q / np.linalg.norm(q, axis=1, keepdims=True)
    x, y, z, w = q.T
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], axis=1),
                     np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], axis=1),
                     np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], axis=1)], axis=1)


class ImuTrack:
    """IMU samples, and the turning about the vertical between any two times. Samples can be
    given at once (a recording) or one by one as they arrive (`add`)."""

    def __init__(self, rows: np.ndarray | None = None, keep_s: float | None = None):
        """rows: (N, 11) stamp, orientation x y z w, angular velocity x y z (rad/s),
        acceleration x y z (m/s^2), in time order. An all-zero orientation means "none".
        keep_s: forget samples older than this (for a robot that runs for hours)."""
        self._t: list[float] = []
        self._rate: list[float] = []
        self._turned: list[float] = []          # integral of the rate from the first sample kept
        self._gravity: np.ndarray | None = None  # low-passed acceleration, for IMUs without an orientation
        self.keep_s = keep_s
        self.gravity_from = "none"
        for row in (np.asarray(rows, float).reshape(-1, len(COLUMNS)) if rows is not None else ()):
            self.add(row[0], row[1:5], row[5:8], row[8:11])

    def add(self, stamp: float, orientation, angular_velocity, acceleration) -> None:
        """One sample. Samples that are not later than the last one, or that are not numbers, are ignored."""
        if self._t and stamp <= self._t[-1]:
            return
        q, w, acc = (np.asarray(v, float) for v in (orientation, angular_velocity, acceleration))
        if not (np.isfinite(stamp) and np.isfinite(q).all() and np.isfinite(w).all() and np.isfinite(acc).all()):
            return                                                   # a broken sample must not poison the integral
        if np.linalg.norm(q) > 0.5:
            up = quaternion_matrix(q[None, :])[0, 2, :]              # third row of R = R^T [0, 0, 1]
            source = "orientation"
        else:
            if self._gravity is None:
                self._gravity = acc.copy()
            else:
                k = min(1.0, (stamp - self._t[-1]) / GRAVITY_SMOOTHING_S)
                self._gravity += k * (acc - self._gravity)
            up = self._gravity / max(float(np.linalg.norm(self._gravity)), 1e-9)
            source = "acceleration"
        self.gravity_from = source if self.gravity_from in ("none", source) else "mixed"
        rate = float(w @ up)
        self._turned.append(self._turned[-1] + 0.5 * (rate + self._rate[-1]) * (stamp - self._t[-1]) if self._t else 0.0)
        self._t.append(float(stamp))
        self._rate.append(rate)
        if self.keep_s and len(self._t) > 2000 and self._t[-1] - self._t[0] > 2 * self.keep_s:
            cut = bisect.bisect_left(self._t, self._t[-1] - self.keep_s)
            self._t, self._rate, self._turned = self._t[cut:], self._rate[cut:], self._turned[cut:]

    @classmethod
    def load(cls, path: str | Path) -> "ImuTrack | None":
        """imu.csv of an extracted run (tools/extract_frames.py, the simulator's recorder). None if there is none."""
        path = Path(path)
        if not path.is_file():
            return None
        with open(path, encoding="utf-8") as f:
            rows = [[float(r[c]) for c in COLUMNS] for r in csv.DictReader(f)]
        return cls(np.array(rows)) if len(rows) >= 2 else None

    def __len__(self) -> int:
        return len(self._t)

    @property
    def stamps(self) -> np.ndarray:
        return np.array(self._t)

    @property
    def yaw_rate(self) -> np.ndarray:
        """Turning rate about the vertical at each sample, rad/s, counter-clockwise positive."""
        return np.array(self._rate)

    def covers(self, t0: float, t1: float) -> bool:
        if len(self._t) < 2 or t1 <= t0:
            return False
        return self._t[0] - MAX_GAP_S <= t0 and t1 <= self._t[-1] + MAX_GAP_S

    def _turned_at(self, t: float) -> float:
        i = bisect.bisect_right(self._t, t)
        if i <= 0:
            return self._turned[0]
        if i >= len(self._t):
            return self._turned[-1]
        f = (t - self._t[i - 1]) / (self._t[i] - self._t[i - 1])
        return self._turned[i - 1] + f * (self._turned[i] - self._turned[i - 1])

    def yaw_change(self, t0: float, t1: float) -> float | None:
        """Angle turned about the vertical between two times, radians, counter-clockwise seen
        from above. None if the samples do not cover the interval."""
        if not self.covers(t0, t1):
            return None
        return self._turned_at(t1) - self._turned_at(t0)

"""The floor plane in a depth image: gives "up" and the camera's height without any extrinsic.

Why: the leaning angle is an angle to the horizontal, so we need the direction of gravity in the
camera frame. The robot has an IMU, but the bag has no transform between the IMU and the camera.
The floor is in almost every image and it is horizontal, so its normal is "up".

Method: RANSAC plane through the lower part of the depth image (where the floor is when the
camera is level), then a least-squares refit on the inliers. The plane is kept as
height(p) = normal . p + offset, so `height` of any point is its height above the floor.

Fails when the lower part of the image is not floor: the robot stands right in front of a wall,
a pallet or a person. Then the fitted plane is either not horizontal-looking or at the wrong
height; `plausible` checks both against what we know about the robot, and `FloorTracker` falls
back to the last good fit.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

# The camera's height while walking: 0.771 m median, 0.746-0.782 m (5-95 %) in the organisers' bag.
EXPECTED_CAMERA_HEIGHT_M = 0.77
HEIGHT_TOLERANCE_M = 0.10        # CONFIRM
MAX_TILT_DEG = 8.0               # camera pitch/roll beyond this is not a walking robot. CONFIRM


@dataclass
class Floor:
    normal: np.ndarray           # unit vector pointing up, in the camera's optical frame
    offset: float                # height(p) = normal . p + offset
    inlier_share: float = 1.0
    assumed: bool = False        # True: not measured, taken from the level-camera assumption

    def height(self, points: np.ndarray) -> np.ndarray:
        return points @ self.normal + self.offset

    @property
    def camera_height_m(self) -> float:
        return float(self.offset)

    @property
    def pitch_deg(self) -> float:
        """+ = the camera looks down."""
        return float(np.degrees(np.arctan2(self.normal[2], -self.normal[1])))

    @property
    def roll_deg(self) -> float:
        return float(np.degrees(np.arctan2(self.normal[0], -self.normal[1])))

    def plausible(self, expected_height_m: float = EXPECTED_CAMERA_HEIGHT_M) -> bool:
        tilt = math.degrees(math.acos(min(1.0, abs(float(-self.normal[1])))))
        return abs(self.camera_height_m - expected_height_m) <= HEIGHT_TOLERANCE_M and tilt <= MAX_TILT_DEG


def level_floor(camera_height_m: float = EXPECTED_CAMERA_HEIGHT_M) -> Floor:
    """The floor as it would be for a perfectly level camera at the expected height.
    Used only when nothing better is available; results based on it get a larger uncertainty."""
    return Floor(np.array([0.0, -1.0, 0.0]), camera_height_m, 0.0, assumed=True)


def fit_floor(depth_m: np.ndarray, k: tuple[float, float, float, float], rng: np.random.Generator | None = None,
              threshold_m: float = 0.02, top: float = 0.62, max_range_m: float = 4.0, step: int = 2,
              iterations: int = 200) -> Floor | None:
    """Floor plane from the part of a depth image below `top` (fraction of the image height).

    depth_m: metres, 0 = invalid, in the pixel grid that `k` = (fx, fy, cx, cy) describes.
    Returns None if there are too few valid points. Check `.plausible()` before trusting it."""
    rng = rng or np.random.default_rng(0)
    fx, fy, cx, cy = k
    h, w = depth_m.shape
    v, u = np.mgrid[int(h * top):h:step, 0:w:step]
    z = depth_m[v, u]
    ok = (z > 0.3) & (z < max_range_m)
    if ok.sum() < 300:
        return None
    P = np.stack([(u[ok] - cx) * z[ok] / fx, (v[ok] - cy) * z[ok] / fy, z[ok]], axis=1)
    best = None
    for _ in range(iterations):
        s = P[rng.choice(len(P), 3, replace=False)]
        n = np.cross(s[1] - s[0], s[2] - s[0])
        norm = np.linalg.norm(n)
        if norm < 1e-9:
            continue
        inliers = np.abs((P - s[0]) @ (n / norm)) < threshold_m
        if best is None or inliers.sum() > best.sum():
            best = inliers
    if best is None or best.sum() < 100:
        return None
    Q = P[best]
    c0 = Q.mean(axis=0)
    n = np.linalg.svd(Q - c0, full_matrices=False)[2][2]
    if n[1] > 0:                      # up is -y in the optical frame
        n = -n
    return Floor(n, float(-c0 @ n), float(best.mean()))


class FloorTracker:
    """Keeps the last plausible floor. A walking robot's floor estimate changes by a degree or
    two from frame to frame; a fit that suddenly says 0.6 m or 12 deg is a wall or a pallet."""

    def __init__(self, expected_height_m: float = EXPECTED_CAMERA_HEIGHT_M):
        self.expected = expected_height_m
        self.last: Floor | None = None

    def update(self, depth_m: np.ndarray, k: tuple[float, float, float, float]) -> Floor:
        fit = fit_floor(depth_m, k)
        if fit is not None and fit.inlier_share >= 0.5 and fit.plausible(self.expected):
            self.last = fit
            return fit
        if self.last is not None:
            return Floor(self.last.normal, self.last.offset, self.last.inlier_share, assumed=True)
        return level_floor(self.expected)

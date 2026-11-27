"""Metric checks from 3D points. numpy only.

Frames: all functions work in whatever frame the points are given in. The
gravity vector must be in the same frame. Angles between vectors do not depend
on the frame, so camera-frame points with camera-IMU gravity are fine.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def backproject(depth_m: np.ndarray, mask: np.ndarray, fx: float, fy: float, cx: float, cy: float,
                z_min: float = 0.3, z_max: float = 8.0) -> np.ndarray:
    """Pixels inside mask with valid depth -> Nx3 points in the camera optical frame.

    X = (u - cx) Z / fx,  Y = (v - cy) Z / fy  (similar triangles).
    depth_m must be aligned to the image the mask was computed on.
    """
    v, u = np.nonzero(mask)
    z = depth_m[v, u].astype(float)
    keep = np.isfinite(z) & (z > z_min) & (z < z_max)
    u, v, z = u[keep], v[keep], z[keep]
    return np.column_stack(((u - cx) * z / fx, (v - cy) * z / fy, z))


def fit_plane_ransac(points: np.ndarray, threshold: float = 0.02, iterations: int = 300,
                     rng: np.random.Generator | None = None) -> tuple[np.ndarray, float, np.ndarray]:
    """Plane n·p + d = 0 with |n| = 1. Returns (n, d, inlier_mask)."""
    rng = rng or np.random.default_rng(0)
    n_pts = len(points)
    if n_pts < 3:
        raise ValueError("need at least 3 points")
    best = np.zeros(n_pts, dtype=bool)
    for _ in range(iterations):
        p = points[rng.choice(n_pts, 3, replace=False)]
        n = np.cross(p[1] - p[0], p[2] - p[0])
        norm = np.linalg.norm(n)
        if norm < 1e-9:
            continue
        n = n / norm
        inl = np.abs((points - p[0]) @ n) < threshold
        if inl.sum() > best.sum():
            best = inl
    # Least-squares refit on the inliers: normal = direction of smallest spread.
    q = points[best]
    c = q.mean(axis=0)
    _, _, vt = np.linalg.svd(q - c, full_matrices=False)
    n = vt[-1]
    return n, float(-n @ c), best


@dataclass
class AxisFit:
    direction: np.ndarray     # unit vector along the long axis
    centroid: np.ndarray
    length_m: float           # extent of the points along the axis
    ratio: float              # largest / second eigenvalue; high = clearly elongated
    sigma_perp_m: float       # rms distance of points from the axis
    n_points: int


def fit_axis(points: np.ndarray) -> AxisFit:
    """Long axis of an elongated point set by PCA.

    The covariance's largest eigenvector is the direction of largest spread.
    For a ladder (long, narrow) that is the rail direction, as long as the
    visible part is clearly longer than it is wide: check `ratio`.
    """
    if len(points) < 10:
        raise ValueError("need at least 10 points")
    c = points.mean(axis=0)
    cov = np.cov((points - c).T)
    w, v = np.linalg.eigh(cov)             # ascending
    d = v[:, 2]
    s = (points - c) @ d
    perp = (points - c) - np.outer(s, d)
    return AxisFit(direction=d, centroid=c, length_m=float(s.max() - s.min()),
                   ratio=float(w[2] / max(w[1], 1e-12)),
                   sigma_perp_m=float(np.sqrt((perp ** 2).sum(axis=1).mean())), n_points=len(points))


def angle_to_horizontal_deg(direction: np.ndarray, gravity_up: np.ndarray) -> float:
    """alpha = arcsin(|d · g|) for unit d and unit vertical g."""
    d = direction / np.linalg.norm(direction)
    g = gravity_up / np.linalg.norm(gravity_up)
    return float(np.degrees(np.arcsin(np.clip(abs(d @ g), 0.0, 1.0))))


def angle_sigma_deg(fit: AxisFit, systematic_deg: float = 1.5) -> float:
    """Uncertainty of the angle.

    Random part: slope error of a line fitted to N points over length L,
    sigma_theta ≈ (sigma / L) * sqrt(12 / N). Systematic part (gravity
    alignment, extrinsics) is not visible in the data and is added as a floor.
    """
    random_rad = fit.sigma_perp_m / max(fit.length_m, 1e-6) * np.sqrt(12.0 / fit.n_points)
    return float(np.hypot(np.degrees(random_rad), systematic_deg))


@dataclass
class LadderGeometry:
    angle_deg: float
    sigma_deg: float
    fit: AxisFit
    valid: bool
    why_invalid: str = ""


def measure_ladder(points: np.ndarray, gravity_up: np.ndarray, min_ratio: float = 4.0,
                   min_length_m: float = 0.8, plane_threshold: float = 0.03) -> LadderGeometry:
    """Ladder points -> leaning angle. Rejects fits that cannot be trusted."""
    _, _, inl = fit_plane_ransac(points, threshold=plane_threshold)   # drops wall/background points
    fit = fit_axis(points[inl])
    angle = angle_to_horizontal_deg(fit.direction, gravity_up)
    sigma = angle_sigma_deg(fit)
    if fit.ratio < min_ratio:
        return LadderGeometry(angle, sigma, fit, False, f"not elongated enough (eigenvalue ratio {fit.ratio:.1f})")
    if fit.length_m < min_length_m:
        return LadderGeometry(angle, sigma, fit, False, f"visible length only {fit.length_m:.2f} m")
    return LadderGeometry(angle, sigma, fit, True)


def height_above_plane(points: np.ndarray, n: np.ndarray, d: float, up: np.ndarray, percentile: float = 2.0) -> float:
    """Height of the lowest ladder points above the floor plane n·p + d = 0.

    Uses a low percentile instead of the minimum so single outliers do not decide.
    """
    if n @ up < 0:
        n, d = -n, -d
    return float(np.percentile(points @ n + d, percentile))

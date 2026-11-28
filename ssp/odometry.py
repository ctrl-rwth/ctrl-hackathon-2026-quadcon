"""LiDAR odometry with KISS-ICP (MIT licence), plus the small helpers around it.

KISS-ICP is point-to-point ICP against a local voxel map with a constant-velocity motion
prediction and an adaptive correspondence threshold. It needs no IMU and no extrinsics, which is
why it is our first choice: the bag has no transform between the LiDAR, the IMU and the camera.

Deskewing: one revolution takes 0.1 s. While the robot turns, points from the start and the end
of a scan are taken from different poses. With a time per point the scan is corrected with the
velocity estimated from the previous two poses. That assumes constant velocity over the scan;
it fails on jerky motion (a foot strike, a sudden turn), where an IMU would be needed.

Fails when: the scene has too little structure (a long empty corridor), most points belong to
moving people, or the motion between two scans is larger than the correspondence threshold.

`kiss_icp` is imported inside the functions: the rest of `ssp` does not depend on it.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np


@dataclass
class Trajectory:
    stamps: np.ndarray          # (N,) seconds
    poses: np.ndarray           # (N, 4, 4) lidar frame in the odometry frame (= first lidar frame)

    @property
    def xyz(self) -> np.ndarray:
        return self.poses[:, :3, 3]

    @property
    def yaw(self) -> np.ndarray:
        return np.arctan2(self.poses[:, 1, 0], self.poses[:, 0, 0])

    def path_length(self) -> float:
        return float(np.linalg.norm(np.diff(self.xyz, axis=0), axis=1).sum()) if len(self.poses) > 1 else 0.0

    def total_rotation(self) -> float:
        """Sum of absolute yaw changes, radians."""
        return float(np.abs(np.diff(np.unwrap(self.yaw))).sum()) if len(self.poses) > 1 else 0.0

    def save(self, path: str | Path) -> None:
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["stamp", "x", "y", "z", "yaw"] + [f"T{r}{c}" for r in range(3) for c in range(4)])
            for t, T, yaw in zip(self.stamps, self.poses, self.yaw):
                w.writerow([f"{t:.6f}", *(f"{v:.5f}" for v in T[:3, 3]), f"{yaw:.5f}", *(f"{v:.7f}" for v in T[:3, :4].ravel())])


def load_cloud(path: Path, min_ring: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """(xyz float64 (N, 3), time per point in seconds from the start of the scan) from a cloud file
    written by tools/extract_frames.py or by the simulator. Rings below `min_ring` are left out."""
    a = np.load(path)
    xyz = np.stack([a["x"], a["y"], a["z"]], axis=1).astype(np.float64)
    t = a["t"].astype(np.float64) if "t" in a.dtype.names else np.zeros(len(a))
    ok = np.isfinite(xyz).all(axis=1)
    if min_ring > 0 and "ring" in a.dtype.names:
        ok &= a["ring"] >= min_ring
    return xyz[ok], t[ok]


def run_kiss_icp(cloud_files: list[Path], stamps: list[float], max_range: float = 20.0, min_range: float = 0.6,
                 deskew: bool = True, keep_points: bool = False, min_ring: int = 0, voxel_size: float | None = None,
                 sink: Callable[[np.ndarray], None] | None = None):
    """Run KISS-ICP over the clouds in order. Returns the trajectory and, if asked, the deskewed
    scans in the odometry frame (for a map picture). `sink` is called with every deskewed scan
    in the odometry frame, for building a map without keeping all scans in memory.

    KISS-ICP deskews every scan to the END of its revolution, so pose k belongs to the time of
    the last point of scan k (stamp + 0.1 s), not to the header stamp.

    `min_ring`: on the Helios 5515 the lowest rings point 25-53 deg down and draw circles on the
    floor a few decimetres apart that travel with the robot. Point-to-point ICP likes to match
    such circles onto themselves, which shows up as steps of one voxel in the estimate. Leaving
    the steepest rings out keeps enough floor (for height, roll and pitch) and removes most of it."""
    from kiss_icp.config import KISSConfig
    from kiss_icp.kiss_icp import KissICP

    config = KISSConfig()
    config.data.max_range, config.data.min_range, config.data.deskew = max_range, min_range, deskew
    config.mapping.voxel_size = voxel_size or max_range / 100.0     # default: KISS-ICP's own rule
    odometry = KissICP(config)
    poses, world = [], []
    for path in cloud_files:
        xyz, t = load_cloud(path, min_ring)
        frame, _ = odometry.register_frame(xyz, t if deskew else np.zeros(len(xyz)))
        poses.append(odometry.last_pose.copy())
        if keep_points or sink is not None:
            in_odom = np.asarray(frame) @ poses[-1][:3, :3].T + poses[-1][:3, 3]
            if sink is not None:
                sink(in_odom)
            if keep_points:
                world.append(in_odom.astype(np.float32))
    return Trajectory(np.asarray(stamps, float), np.asarray(poses)), world


def fit_2d(estimate_xy: np.ndarray, truth_xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Rotation R (2 x 2) and shift t that move an estimated path onto the true one with the
    least squared error (Umeyama / Kabsch, no scale): aligned = estimate @ R.T + t."""
    mu_e, mu_t = estimate_xy.mean(0), truth_xy.mean(0)
    H = (estimate_xy - mu_e).T @ (truth_xy - mu_t)
    U, _, Vt = np.linalg.svd(H)
    D = np.diag([1.0, np.sign(np.linalg.det(Vt.T @ U.T))])
    R = Vt.T @ D @ U.T
    return R, mu_t - R @ mu_e


def align_2d(estimate_xy: np.ndarray, truth_xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Rigid 2D alignment (rotation + translation, no scale) of an estimated path onto the true
    one, least squares over all poses. Returns the aligned estimate and the per-pose error.
    The absolute trajectory error (ATE) is the RMS of that error."""
    R, t = fit_2d(estimate_xy, truth_xy)
    aligned = estimate_xy @ R.T + t
    return aligned, np.linalg.norm(aligned - truth_xy, axis=1)


def top_view(world_points: list[np.ndarray], trajectory: Trajectory, z_band: tuple[float, float] = (-0.4, 1.6),
             cell: float = 0.05, margin: float = 1.0) -> np.ndarray:
    """Top-down picture (BGR): how many points fell into each 5 cm cell, darker = more, with the
    path drawn on it. Only points in `z_band` (relative to the first LiDAR pose) are counted, so
    the floor and the ceiling do not hide the walls."""
    import cv2
    pts = np.concatenate([p[::3] for p in world_points]) if world_points else np.zeros((0, 3), np.float32)
    pts = pts[(pts[:, 2] > z_band[0]) & (pts[:, 2] < z_band[1])]
    both = np.concatenate([pts[:, :2], trajectory.xyz[:, :2]])
    lo, hi = np.percentile(both, 0.5, axis=0) - margin, np.percentile(both, 99.5, axis=0) + margin
    size = np.ceil((hi - lo) / cell).astype(int)
    ij = np.floor((pts[:, :2] - lo) / cell).astype(int)
    ok = (ij >= 0).all(1) & (ij < size).all(1)
    hist = np.zeros(size, np.float32)
    np.add.at(hist, (ij[ok, 0], ij[ok, 1]), 1.0)
    grey = 255 - np.clip(np.log1p(hist) / np.log1p(max(1.0, np.percentile(hist[hist > 0], 97))) * 255, 0, 255).astype(np.uint8)
    img = cv2.cvtColor(np.ascontiguousarray(grey.T[::-1]), cv2.COLOR_GRAY2BGR)     # x right, y up
    px = lambda p: (int((p[0] - lo[0]) / cell), int(size[1] - 1 - (p[1] - lo[1]) / cell))
    for a, b in zip(trajectory.xyz[:-1], trajectory.xyz[1:]):
        cv2.line(img, px(a), px(b), (40, 160, 40), 2, cv2.LINE_AA)
    cv2.circle(img, px(trajectory.xyz[0]), 6, (40, 160, 40), -1)
    cv2.circle(img, px(trajectory.xyz[-1]), 6, (30, 30, 200), -1)
    metre = int(1.0 / cell)
    cv2.line(img, (20, img.shape[0] - 20), (20 + metre, img.shape[0] - 20), (0, 0, 0), 2)
    cv2.putText(img, "1 m", (20, img.shape[0] - 28), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1)
    return img

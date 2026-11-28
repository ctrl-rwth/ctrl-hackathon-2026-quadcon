"""Where the robot is in a map that was taught earlier: a LiDAR scan registered against a fixed point map.

    localizer = MapLocalizer(map_points)           # the taught map; never changed afterwards
    fix = localizer.locate(scan, guess)            # deskewed scan (LiDAR frame), 4 x 4 pose guess
    fix.pose, fix.inlier_share, fix.mean_residual_m

    tracker = PoseTracker(localizer, start_pose)   # scan after scan while the robot moves
    fix = tracker.update(xyz, t, turn)             # raw scan, time per point, rotation from the gyroscope
    if not fix.ok: stop the robot                  # the tracker keeps its last good pose

Method: KISS-ICP's point-to-point ICP, with the taught map in the place of KISS-ICP's own
growing local map. Used from kiss_icp 1.3.0 (MIT):

    kiss_icp.mapping.VoxelHashMap                           holds the map: filled once with add_points(), update() is never called
    kiss_icp.registration.Registration.align_points_to_map  the ICP itself
    kiss_icp.voxelization.voxel_down_sample                 thins the scan as KISS-ICP does (0.5, then 1.5 voxels)
    kiss_icp.preprocess.Preprocessor.preprocess             range crop, and deskew to the end of the scan with a given motion

Not used: kiss_icp.threshold.AdaptiveThreshold. It widens the pairing distance after every
wrong prediction; with a fixed map that let the registration settle 0.5 m and 17 deg away
from the truth while the robot turned on the spot (first replay in simulation). The pairing
distances here are fixed. KISS-ICP's habit of deskewing with the motion of the previous
scan is kept only as the fallback without a gyroscope; see `PoseTracker`.

The registration returns a pose and nothing else, so the quality is computed here: for every
scan point used, the distance to the nearest map point after alignment (exact search, OpenCV's
FLANN with one k-d tree).

    inlier share    share of those scan points with a map point within INLIER_M
    mean residual   mean distance of the inliers to their nearest map point
    jump            distance and angle between the result and the guess (in the tracker: the last pose)

A fix is refused (`Limits`) when too few points match, when they match badly, or when the
result is further from the last pose than the robot can have moved. The tracker then keeps its
last good pose and assumes the robot stands: stopping is the caller's job.

Fails when: the place looks the same a step further on (a long corridor: every point finds a
partner, the quality is high and the pose slides along it); the map is wrong where the robot
is; most of what the scan sees was not there when the map was taught. The quality catches the
last two, not the first.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

import numpy as np

VOXEL_M = 0.2                # map voxel, the value KISS-ICP derives for a 20 m range (range / 100)
POINTS_PER_VOXEL = 20        # KISS-ICP's default
INLIER_M = 0.10              # a scan point with a map point this near counts as explained by the map. CONFIRM
# How far apart a scan point and a map point may be paired. It has to cover the error of the
# guess at the far end of the scan.
PAIRING_M = 0.5                  # with the turn from a gyroscope the guess is a few centimetres off. CONFIRM
PAIRING_WITHOUT_GYRO_M = 1.0     # 5 deg (one interval at 0.9 rad/s) is 0.9 m at 10 m. CONFIRM
START_PAIRING_M = 2.0            # first fix and after a refused one: a start that is 10 deg off. CONFIRM


@dataclass
class Fix:
    """Result of one registration."""
    pose: np.ndarray                 # (4, 4) LiDAR in the map frame
    inlier_share: float
    mean_residual_m: float           # of the inliers; nan if there are none
    n_points: int                    # scan points used
    jump_m: float                    # result against the guess
    jump_deg: float
    ok: bool = True
    why: str = ""                    # why it was refused


@dataclass
class Limits:
    """When a fix is not believed. Every value is a guess checked only in simulation. CONFIRM"""
    min_inlier_share: float = 0.85   # good fixes in simulation: 0.99 and more; the wrong ones seen: 0.44 to 0.84
    max_mean_residual_m: float = 0.05    # good fixes: 0.03 to 0.04 (the map's own grain)
    max_jump_m: float = 0.20         # between two scans: the speed limits allow 0.06 m and 5.7 deg in 0.1 s
    max_jump_deg: float = 12.0
    start_jump_m: float = 0.50       # first fix: how wrong the given start pose may be
    start_jump_deg: float = 20.0
    min_points: int = 200

    def why_bad(self, fix: Fix, first: bool = False) -> str:
        if fix.n_points < self.min_points:
            return f"only {fix.n_points} scan points"
        if fix.inlier_share < self.min_inlier_share:
            return f"only {fix.inlier_share * 100:.0f} % of the scan matches the map"
        if not fix.mean_residual_m <= self.max_mean_residual_m:
            return f"matching points are {fix.mean_residual_m * 100:.1f} cm off on average"
        jump_m, jump_deg = (self.start_jump_m, self.start_jump_deg) if first else (self.max_jump_m, self.max_jump_deg)
        if fix.jump_m > jump_m or fix.jump_deg > jump_deg:
            return f"result is {fix.jump_m:.2f} m and {fix.jump_deg:.0f} deg from the last pose: more than the robot can move"
        return ""


def pose_from_2d(x: float, y: float, yaw: float, z: float = 0.0) -> np.ndarray:
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s, 0.0, x], [s, c, 0.0, y], [0.0, 0.0, 1.0, z], [0.0, 0.0, 0.0, 1.0]])


def pose_to_2d(pose: np.ndarray) -> tuple[float, float, float]:
    """(x, y, yaw) of a 4 x 4 pose: where the LiDAR is on the floor plan and where it faces."""
    return float(pose[0, 3]), float(pose[1, 3]), float(math.atan2(pose[1, 0], pose[0, 0]))


def rotation_from_vector(v: np.ndarray) -> np.ndarray:
    """Rotation matrix for a rotation vector (axis times angle, radians): what integrating a
    gyroscope's rates over a short interval gives (sum of rate * dt)."""
    angle = float(np.linalg.norm(v))
    if angle < 1e-12:
        return np.eye(3)
    x, y, z = np.asarray(v, float) / angle
    K = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    return np.eye(3) + math.sin(angle) * K + (1.0 - math.cos(angle)) * K @ K


def pose_difference(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """(metres, degrees) between two 4 x 4 poses."""
    d = np.linalg.inv(a) @ b
    angle = math.degrees(math.acos(float(np.clip((np.trace(d[:3, :3]) - 1.0) / 2.0, -1.0, 1.0))))
    return float(np.linalg.norm(d[:3, 3])), angle


class MapBuilder:
    """Collects scans that are already in one frame into a thinned point map (teaching)."""

    def __init__(self, voxel_m: float = VOXEL_M, points_per_voxel: int = POINTS_PER_VOXEL):
        from kiss_icp.mapping import VoxelHashMap
        self._map = VoxelHashMap(voxel_m, 1e9, points_per_voxel)

    def add(self, points: np.ndarray) -> None:
        self._map.add_points(np.asarray(points, np.float64))

    def points(self) -> np.ndarray:
        return np.asarray(self._map.point_cloud()).astype(np.float32)


class MapLocalizer:
    """Registers scans against one fixed map."""

    def __init__(self, map_points: np.ndarray, voxel_m: float = VOXEL_M, points_per_voxel: int = POINTS_PER_VOXEL,
                 inlier_m: float = INLIER_M):
        import cv2
        from kiss_icp.mapping import VoxelHashMap
        from kiss_icp.registration import Registration
        self.voxel_m, self.inlier_m = voxel_m, inlier_m
        self._map = VoxelHashMap(voxel_m, 1e9, points_per_voxel)
        self._map.add_points(np.asarray(map_points, np.float64))
        self._icp = Registration(max_num_iterations=500, convergence_criterion=1e-4, max_num_threads=0)
        # The points the ICP pairs with, and a search tree over the same points for the quality.
        self.points = np.ascontiguousarray(np.asarray(self._map.point_cloud()), np.float32)
        if len(self.points) < 10:
            raise ValueError("the map is empty")
        self._tree = cv2.flann_Index(self.points, dict(algorithm=4, leaf_max_size=10))      # 4 = one k-d tree: exact

    def nearest(self, points: np.ndarray) -> np.ndarray:
        """Distance from each point (map frame) to the nearest map point."""
        _, d2 = self._tree.knnSearch(np.ascontiguousarray(points, np.float32), 1, params=dict(checks=-1))
        return np.sqrt(np.maximum(d2[:, 0], 0.0))

    def locate(self, scan: np.ndarray, guess: np.ndarray, max_correspondence_m: float = PAIRING_M,
               kernel_m: float | None = None, quality: bool = True) -> Fix:
        """scan: (N, 3) deskewed points in the LiDAR frame. guess: (4, 4) LiDAR pose in the map
        frame, the previous pose or the previous pose advanced by the last motion.
        max_correspondence_m: a scan point is paired with a map point at most this far away;
        it has to cover the error of the guess. kernel_m: scale of the robust weight (pairs
        much further apart than this count little); default a third of the pairing distance,
        as in KISS-ICP. quality=False skips the nearest-point search (inlier share 0, residual
        nan): for an intermediate result. The map is not changed."""
        from kiss_icp.voxelization import voxel_down_sample
        guess = np.asarray(guess, float)
        scan = np.asarray(scan, np.float64)
        source = voxel_down_sample(voxel_down_sample(scan, 0.5 * self.voxel_m), 1.5 * self.voxel_m) if len(scan) else scan
        if len(source) < 3:
            return Fix(guess.copy(), 0.0, float("nan"), len(source), 0.0, 0.0)
        pose = np.asarray(self._icp.align_points_to_map(points=source, voxel_map=self._map, initial_guess=guess,
                                                        max_correspondance_distance=max_correspondence_m,
                                                        kernel=kernel_m if kernel_m is not None else max_correspondence_m / 3.0))
        jump_m, jump_deg = pose_difference(guess, pose)
        if not quality:
            return Fix(pose, 0.0, float("nan"), len(source), jump_m, jump_deg)
        d = self.nearest(source @ pose[:3, :3].T + pose[:3, 3])
        inliers = d < self.inlier_m
        return Fix(pose, float(inliers.mean()), float(d[inliers].mean()) if inliers.any() else float("nan"), len(source),
                   jump_m, jump_deg)


class PoseTracker:
    """The pose in the map, scan after scan, against a map that stays fixed.

    One revolution takes 0.1 s and the robot moves during it, so the scan is bent and has to
    be unbent ("deskewed") with the motion of exactly that interval before it is registered.

        turn given    its rotation comes from a gyroscope (`turn`), its translation from the
                      last interval. Measured in simulation on 700 scans of a drive with
                      turns of up to 5 deg per scan: heading error 0.18 deg rms, 0.7 at most.
        turn missing  rotation and translation of the last interval, which is what KISS-ICP
                      does. Wrong whenever a turn starts, stops or reverses: 1.1 deg rms,
                      5.4 at most on the same scans, and in closed loop the replay got lost.

    Estimating the motion from the scan itself (register, deskew with the result, register
    again) was tried and dropped: repeated, it ran away.

    A fix that fails `Limits` is not used: the pose stays where it was. Fails when the motion
    is not steady within one revolution (a foot strike): the scan stays bent."""

    def __init__(self, localizer: MapLocalizer, start_pose: np.ndarray, limits: Limits | None = None,
                 min_range_m: float = 0.6, max_range_m: float = 20.0, deskew: bool = True):
        from kiss_icp.preprocess import Preprocessor
        self.localizer, self.limits = localizer, limits or Limits()
        self.pose = np.array(start_pose, float)
        self.delta = np.eye(4)                           # motion during the last scan interval
        self._preprocessor = Preprocessor(max_range_m, min_range_m, deskew, 0)
        self.accepted = self.refused = 0

    def update(self, xyz: np.ndarray, t: np.ndarray, turn: np.ndarray | None = None, wide: bool = False) -> Fix:
        """xyz: (N, 3) raw scan, LiDAR frame. t: (N,) time of each point (any offset; only the
        order and spacing matter; the points must span the whole interval since the last scan).
        turn: (3, 3) rotation of the LiDAR during that interval, from a gyroscope: the frame at
        the end expressed in the frame at the start. wide: treat the scan like the first one,
        for a robot that stands after a refused fix.
        Returns the fix; `ok` False means the pose was NOT updated.

        The first fix (and every `wide` one) assumes that the robot stands still."""
        xyz, t = np.asarray(xyz, np.float64), np.asarray(t, np.float64)
        first = wide or self.accepted == 0
        if first:
            # Nothing to unbend, and the distance to the given pose is its error, not a motion.
            frame = self._preprocessor.preprocess(xyz, t, np.eye(4))
            rough = self.localizer.locate(frame, self.pose, START_PAIRING_M, quality=False)
            fix = self.localizer.locate(frame, rough.pose, PAIRING_M)
            motion = np.eye(4)
        else:
            guess = self.delta.copy()
            if turn is not None:
                guess[:3, :3] = turn
            fix = self.localizer.locate(self._preprocessor.preprocess(xyz, t, guess), self.pose @ guess,
                                        PAIRING_M if turn is not None else PAIRING_WITHOUT_GYRO_M)
            motion = np.linalg.inv(self.pose) @ fix.pose
        fix.jump_m, fix.jump_deg = pose_difference(self.pose, fix.pose)     # against the last pose: what the robot can have done
        fix.why = self.limits.why_bad(fix, first)
        fix.ok = not fix.why
        if fix.ok:
            self.accepted += 1
            self.delta = motion
            self.pose = fix.pose
        else:
            self.refused += 1
            self.delta = np.eye(4)                       # the robot is being stopped: predict "stands still"
        return fix


def build_map(scans: Iterable[np.ndarray], voxel_m: float = VOXEL_M, points_per_voxel: int = POINTS_PER_VOXEL) -> np.ndarray:
    """Scans that are already in one frame -> thinned map points, (N, 3) float32."""
    builder = MapBuilder(voxel_m, points_per_voxel)
    for scan in scans:
        builder.add(scan)
    return builder.points()

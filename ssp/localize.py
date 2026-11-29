"""Where the robot is in a map that was built earlier: every LiDAR scan registered against that map.

    built = Map.load("map")
    pose = start_pose(navconfig.load()["localisation"]["start_pose"], built)    # config/nav.yaml: map-start, or x y yaw
    localizer = Localizer.from_map(built, pose, imu=imu_track)
    fix = localizer.update(xyz, t)                                   # one scan: points and the time of each
    fix.valid, fix.x, fix.y, fix.yaw, fix.inlier_share, fix.mean_residual_m, fix.runtime_ms

The map is fixed: it is filled once and never changed while localising.

Per scan:

    1. guess the motion since the last valid pose (ssp/motion.py): translation as in the last
       interval, turn from the IMU (without an IMU: as in the last interval)
    2. unbend the scan with that guess and its per-point times
    3. register it against the map, starting from the last pose advanced by the guess:
       KISS-ICP's point-to-point ICP (kiss_icp 1.3.0, MIT)
    4. measure how well it fits, and say INVALID if it does not

Used from kiss_icp: `mapping.VoxelHashMap` (holds the map; `add_points` once, `update` never),
`registration.Registration.align_points_to_map` (the ICP), `voxelization.voxel_down_sample`
(thins the scan as KISS-ICP does), `preprocess.Preprocessor.preprocess` (range crop and
unbending). Not used: `threshold.AdaptiveThreshold`. It widens the pairing distance after
every wrong guess; against a fixed map that let the registration settle 0.5 m and 17 deg
from the truth (NIGHT_REPORT.md 2.6). The pairing distances here are fixed.

The registration returns a pose and nothing else, so the quality is measured here: for every
scan point used, the distance to the nearest map point after alignment (exact search with
OpenCV's FLANN, one k-d tree).

    inlier share    share of those points with a map point within INLIER_M
    mean residual   mean distance of the inliers to their nearest map point
    jump            how far the result is from the guess

INVALID (`Limits`): too few points, too few inliers, inliers too far off, or a result further
from the guess than the robot can have moved. An INVALID fix carries the LAST VALID pose,
unchanged, and its age; nothing is extrapolated. After an INVALID fix the next scans are
"searching": wider pairing from five differently turned starts (`ScanMatcher.search`), no
assumed translation, the turn since the last valid pose still from the IMU. The very first
fix is a search from the given start pose. A search takes several times as long as a normal
fix; it happens while the robot stands.

What the quality cannot see (measured, NIGHT_REPORT.md 2.6): a pose that is 0.1 m or 1 deg
wrong fits as well as the right one. Fails when: the place looks the same a step further on
(a long corridor); the map is wrong where the robot is; most of what the scan sees was not
there when the map was made.
"""
from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass

import numpy as np

from .mapping import MAX_RANGE_M, MIN_RANGE_M, POINTS_PER_VOXEL, VOXEL_M
from .motion import motion_prior, pose_difference, pose_from_2d, pose_to_2d, proper_pose, unbend

INLIER_M = 0.10                  # a scan point with a map point this near counts as explained by the map. CONFIRM
# How far apart a scan point and a map point may be paired. It has to cover the error of the
# guess at the far end of the scan.
PAIRING_M = 0.5                  # with the turn from the IMU the guess is a few centimetres off. CONFIRM
PAIRING_WITHOUT_IMU_M = 1.0      # 5 deg (one interval at 0.9 rad/s) is 0.9 m at 10 m. CONFIRM
SEARCH_PAIRING_M = 2.0           # first fix and after an INVALID one: a pose that is 10 deg off. CONFIRM
# A search registers from the guess turned by each of these angles and keeps the result that
# fits best. One registration alone can settle in a neighbouring minimum 1.5 deg and 4 cm
# away, which looks perfect to the limits (2 of 16 tries from a start 0.2 m and 10 deg off, in
# simulation); its fit is twice as loose as the right one's (2.75 cm against 1.27 cm), so the
# comparison finds it. With these five starts every try up to 0.75 m and 20 deg ended right. CONFIRM
SEARCH_TURNS_DEG = (0.0, 7.0, -7.0, 14.0, -14.0)


def start_pose(spec, built) -> np.ndarray:
    """The LiDAR's pose when the first scan arrives, as config/nav.yaml (`localisation.start_pose`)
    or a command line gives it: "map-start" (the robot is put on the spot where the mapping drive
    began), "map-end" (where it ended), or x, y in metres and yaw in degrees in the map frame.
    built: ssp.mapping.Map. Returns a 4 x 4 pose; anything else raises and says what is allowed."""
    words = [spec] if isinstance(spec, str) else list(spec) if isinstance(spec, (list, tuple)) else None
    if words == ["map-start"]:
        return proper_pose(built.start_pose)
    if words == ["map-end"]:
        if not len(built.poses):
            raise ValueError("start pose 'map-end': the map has no trajectory")
        return proper_pose(built.poses[-1])
    try:
        x, y, yaw_deg = (float(v) for v in words)
    except (TypeError, ValueError):
        raise ValueError(f"start pose {spec!r}: give map-start, map-end, or x y yaw_deg") from None
    return Localizer.pose_on_floor(x, y, math.radians(yaw_deg), built.lidar_height_m)


@dataclass
class Match:
    """One registration and how well it fits."""
    pose: np.ndarray
    inlier_share: float
    mean_residual_m: float           # of the inliers; nan if there are none
    n_points: int
    fit_m: float = float("inf")      # mean distance to the map with every distance capped at INLIER_M: smaller = better


@dataclass
class Fix:
    """What the localiser says after one scan."""
    stamp: float                     # time of the scan's last point
    pose: np.ndarray                 # (4, 4) LiDAR in the map frame. If not valid: the last valid pose, unchanged
    valid: bool
    why: str                         # why it is INVALID
    inlier_share: float
    mean_residual_m: float
    n_points: int
    jump_m: float                    # result against the guess
    jump_deg: float
    runtime_ms: float
    rotation_from: str               # where the guessed turn came from: "imu" or "last motion"
    searching: bool                  # first fix, or the fix before was INVALID
    age_s: float = 0.0               # how old `pose` is at `stamp`; 0 for a valid fix, inf if there never was one

    @property
    def x(self) -> float:
        return float(self.pose[0, 3])

    @property
    def y(self) -> float:
        return float(self.pose[1, 3])

    @property
    def yaw(self) -> float:
        return pose_to_2d(self.pose)[2]


@dataclass
class Limits:
    """When a fix is not believed. Values chosen from what was measured in simulation and on
    the organisers' bag (NAV_REPORT.md, step 2). CONFIRM on the real course.

    The inlier share of a RIGHT pose depends on the place: 0.98 to 1.00 in the simulated site,
    0.76 to 0.92 in the organisers' hall (people walking, surfaces the map never saw). So the
    test is relative: a fix is refused when its inlier share is more than `max_inlier_drop`
    below what was usual over the last `inlier_window` valid fixes, or below the floor
    `min_inlier_share` in any case. Measured with poses made wrong on purpose: 0.3 m or 5 deg
    costs 0.25 or more of inlier share in the simulated site and 0.36 or more in the hall."""
    min_inlier_share: float = 0.60       # the floor: below this no fix is believed, whatever is usual here
    max_inlier_drop: float = 0.15        # below the usual share by more than this: not believed
    inlier_window: int = 50              # "usual" = median of this many valid fixes (5 s); used once 10 are there
    max_mean_residual_m: float = 0.05    # good fixes: 0.03 to 0.04, the map's own grain
    max_jump_m: float = 0.20             # against the guess; the speed limits allow 0.06 m per scan in all
    max_jump_deg: float = 5.0            # with the turn from the IMU the guess is right to a fraction of a degree
    max_jump_deg_without_imu: float = 12.0   # without it the guess can be a full turn step off
    search_jump_m: float = 0.50          # while searching: how wrong the given or the last pose may be
    search_jump_deg: float = 20.0
    # The two distances above are for a fix one scan after the last believed one. When scans were missed
    # (a computer slower than the LiDAR, a stalled player) the robot has had more time to move: for every
    # second beyond one scan period the allowed distance grows by the fastest the robot is ever sent.
    # Measured on a replay of tour3 into ros/localize_node.py (29 Nov): after one gap of 1.0 s the fix was
    # 0.22 m from the guess (limit 0.20), was refused, and from then on every fix was refused although it
    # fitted the map (inlier share 1.00, 0.03 m): the robot walked away from the last believed pose and the
    # fixed 0.50 m of the search could not follow. 54 of 152 scans valid, the pose lost for good.
    max_speed_m_s: float = 1.0           # the bridge's hard cap (ros/unitree_adapter.py). CONFIRM
    scan_period_s: float = 0.1           # the LiDAR's 10 Hz
    # After thinning (one point per 0.3 m cube) a robot facing a wall in a small room keeps few
    # points: 115 to 2000 in simulation, and the fixes with 115 were as good as the others.
    min_points: int = 50

    def why_bad(self, match: Match, jump_m: float, jump_deg: float, searching: bool, with_imu: bool,
                usual_inlier_share: float | None = None, gap_s: float | None = None) -> str:
        """gap_s: time since the last believed fix (None: there is none yet, or it is not known)."""
        if match.n_points < self.min_points:
            return f"only {match.n_points} scan points"
        need = self.min_inlier_share if usual_inlier_share is None else max(self.min_inlier_share, usual_inlier_share - self.max_inlier_drop)
        if match.inlier_share < need:
            return f"only {match.inlier_share * 100:.0f} % of the scan matches the map ({need * 100:.0f} % needed here)"
        if not match.mean_residual_m <= self.max_mean_residual_m:
            return f"matching points are {match.mean_residual_m * 100:.1f} cm off on average"
        if searching:
            far_m, far_deg = self.search_jump_m, self.search_jump_deg
        else:
            far_m, far_deg = self.max_jump_m, self.max_jump_deg if with_imu else self.max_jump_deg_without_imu
        if gap_s is not None and math.isfinite(gap_s):
            far_m += self.max_speed_m_s * max(0.0, gap_s - self.scan_period_s)
        if jump_m > far_m or jump_deg > far_deg:
            return f"result is {jump_m:.2f} m and {jump_deg:.0f} deg from the guess: more than the robot can have moved"
        return ""


class ScanMatcher:
    """Registers scans against one fixed map and measures the fit."""

    def __init__(self, map_points: np.ndarray, voxel_m: float = VOXEL_M, points_per_voxel: int = POINTS_PER_VOXEL,
                 inlier_m: float = INLIER_M, threads: int = 0):
        """threads: for the registration; 0 = all cores, as KISS-ICP does. (One, when many
        matchers run side by side in separate processes: tools/start_pose_sweep.py.) KISS-ICP
        fixes the number for the whole process when the first registration is created; a
        later, different value is ignored. With more than one thread the same scan gives
        poses that differ in the 14th digit from run to run."""
        import cv2
        from kiss_icp.mapping import VoxelHashMap
        from kiss_icp.registration import Registration
        self.voxel_m, self.inlier_m = voxel_m, inlier_m
        self._map = VoxelHashMap(voxel_m, 1e9, points_per_voxel)
        self._map.add_points(np.asarray(map_points, np.float64))
        self._icp = Registration(max_num_iterations=500, convergence_criterion=1e-4, max_num_threads=threads)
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
               kernel_m: float | None = None, quality: bool = True) -> Match:
        """scan: (N, 3) unbent points in the LiDAR frame. guess: (4, 4) LiDAR pose in the map.
        max_correspondence_m: a scan point is paired with a map point at most this far away; it
        has to cover the error of the guess. kernel_m: scale of the robust weight (pairs much
        further apart than this count little); default a third of the pairing distance, as in
        KISS-ICP. quality=False skips the nearest-point search (inlier share 0, residual nan),
        for an intermediate result. The map is not changed."""
        from kiss_icp.voxelization import voxel_down_sample
        guess = proper_pose(guess)
        scan = np.asarray(scan, np.float64)
        source = voxel_down_sample(voxel_down_sample(scan, 0.5 * self.voxel_m), 1.5 * self.voxel_m) if len(scan) else scan
        if len(source) < 3:
            return Match(guess.copy(), 0.0, float("nan"), len(source))
        pose = np.asarray(self._icp.align_points_to_map(points=source, voxel_map=self._map, initial_guess=guess,
                                                        max_correspondance_distance=max_correspondence_m,
                                                        kernel=kernel_m if kernel_m is not None else max_correspondence_m / 3.0))
        if not quality:
            return Match(pose, 0.0, float("nan"), len(source))
        d = self.nearest(source @ pose[:3, :3].T + pose[:3, 3])
        inliers = d < self.inlier_m
        return Match(pose, float(inliers.mean()), float(d[inliers].mean()) if inliers.any() else float("nan"), len(source),
                     float(np.minimum(d, self.inlier_m).mean()))

    def search(self, scan: np.ndarray, guess: np.ndarray) -> Match:
        """Registration from a pose that may be well off: from the guess turned by each of
        SEARCH_TURNS_DEG, coarse pairing first, then fine; the best fit wins."""
        best = None
        for turn in SEARCH_TURNS_DEG:
            rough = self.locate(scan, guess @ pose_from_2d(0.0, 0.0, math.radians(turn)), SEARCH_PAIRING_M, quality=False)
            match = self.locate(scan, rough.pose, PAIRING_M)
            if best is None or match.fit_m < best.fit_m:
                best = match
        return best


class Localizer:
    """The pose in the map, scan after scan."""

    def __init__(self, map_points: np.ndarray | ScanMatcher, start_pose: np.ndarray, imu=None, limits: Limits | None = None):
        """map_points: the map, or a ScanMatcher that already holds it (several localisers can
        share one: the map is never written to). start_pose: (4, 4) where the LiDAR is when the
        first scan arrives (the robot starts on a marked spot; the first fix corrects up to
        `Limits.search_jump_*`). imu: ssp.imu.ImuTrack that is filled as samples arrive, or None."""
        from kiss_icp.preprocess import Preprocessor
        self.matcher = map_points if isinstance(map_points, ScanMatcher) else ScanMatcher(map_points)
        self.imu, self.limits = imu, limits or Limits()
        self.pose = proper_pose(start_pose)          # the last VALID pose (the start pose until there is one)
        self.stamp: float | None = None              # the time it belongs to
        self._motion, self._dt = np.eye(4), None     # motion over the last interval between two valid fixes
        self._preprocessor = Preprocessor(MAX_RANGE_M, MIN_RANGE_M, True, 0)
        self._invalid_streak = 0
        self._recent_inliers: deque[float] = deque(maxlen=self.limits.inlier_window)
        self.valid_count = self.invalid_count = 0
        self.last_frame: np.ndarray | None = None    # the last scan, cropped and unbent, in the LiDAR frame of its last point (for a viewer)

    @property
    def usual_inlier_share(self) -> float | None:
        """Median inlier share of the recent valid fixes, once there are enough of them."""
        return float(np.median(self._recent_inliers)) if len(self._recent_inliers) >= 10 else None

    @classmethod
    def from_map(cls, built, start_pose: np.ndarray | None = None, imu=None, limits: Limits | None = None) -> "Localizer":
        """built: ssp.mapping.Map. start_pose: default, where the map's drive started."""
        return cls(built.points, built.start_pose if start_pose is None else start_pose, imu, limits)

    @staticmethod
    def pose_on_floor(x: float, y: float, yaw: float, lidar_height_m: float) -> np.ndarray:
        """A start pose from a spot on the floor plan: level LiDAR at its usual height."""
        return pose_from_2d(x, y, yaw, lidar_height_m)

    def update(self, xyz: np.ndarray, t: np.ndarray) -> Fix:
        """One scan. xyz: (N, 3) raw points, LiDAR frame. t: (N,) time of each point in seconds,
        on the IMU's clock; the points must span the revolution."""
        t0 = time.perf_counter()
        xyz, t = np.asarray(xyz, np.float64).reshape(-1, 3), np.asarray(t, np.float64).ravel()
        finite = np.isfinite(xyz).all(axis=1) & np.isfinite(t)          # LiDAR drivers mark "no return" with NaN
        xyz, t = xyz[finite], t[finite]
        searching = self.stamp is None or self._invalid_streak > 0
        if len(xyz) < 3:
            return self._invalid(float(t.max()) if len(t) else float("nan"), Match(self.pose, 0.0, float("nan"), len(xyz)),
                                 0.0, 0.0, f"only {len(xyz)} scan points", "none", searching, t0)
        t_start, t_end = float(t.min()), float(t.max())
        up = self.pose[:3, :3].T @ np.array([0.0, 0.0, 1.0])
        if searching:        # no believed speed: stand still, but turn as the IMU says
            prior = motion_prior(np.eye(4), None, self.stamp, t_start, t_end, up, self.imu)
        else:
            prior = motion_prior(self._motion, self._dt, self.stamp, t_start, t_end, up, self.imu)
        frame = self.last_frame = unbend(self._preprocessor, xyz, t, prior.sweep)
        guess = self.pose @ prior.between
        with_imu = prior.rotation_from == "imu"
        if searching:
            match = self.matcher.search(frame, guess)
        else:
            match = self.matcher.locate(frame, guess, PAIRING_M if with_imu else PAIRING_WITHOUT_IMU_M)
        jump_m, jump_deg = pose_difference(guess, match.pose)
        why = self.limits.why_bad(match, jump_m, jump_deg, searching, with_imu, self.usual_inlier_share,
                                  None if self.stamp is None else t_end - self.stamp)
        if why:
            return self._invalid(t_end, match, jump_m, jump_deg, why, prior.rotation_from, searching, t0)
        if searching or self.stamp is None or t_end <= self.stamp:
            self._motion, self._dt = np.eye(4), None                 # a correction is not a motion
        else:
            self._motion, self._dt = np.linalg.inv(self.pose) @ match.pose, t_end - self.stamp
        self.pose, self.stamp, self._invalid_streak = match.pose, t_end, 0
        self._recent_inliers.append(match.inlier_share)
        self.valid_count += 1
        return Fix(t_end, match.pose, True, "", match.inlier_share, match.mean_residual_m, match.n_points, jump_m, jump_deg,
                   (time.perf_counter() - t0) * 1e3, prior.rotation_from, searching)

    def _invalid(self, stamp: float, match: Match, jump_m: float, jump_deg: float, why: str, rotation_from: str,
                 searching: bool, t0: float) -> Fix:
        self._invalid_streak += 1
        self.invalid_count += 1
        age = float("inf") if self.stamp is None else stamp - self.stamp
        return Fix(stamp, self.pose.copy(), False, why, match.inlier_share, match.mean_residual_m, match.n_points, jump_m, jump_deg,
                   (time.perf_counter() - t0) * 1e3, rotation_from, searching, age)

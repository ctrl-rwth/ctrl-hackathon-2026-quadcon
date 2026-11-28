"""A map from one recorded drive: where the LiDAR went, a point map, an occupancy grid.

    run = Run.load("out/bag/<name>")               # folder of tools/extract_frames.py or of the simulator
    built = build(run)                             # Map
    built.save("out/bag/<name>/map")               # points.npy, grid.npz, meta.json, trajectory.csv, top_view.png
    Map.load("out/bag/<name>/map")

Steps, per scan:

    1. guess the motion since the last scan (ssp/motion.py: IMU for the turn, last interval
       for the translation) and unbend the scan with its per-point times
    2. register it against the map built so far: KISS-ICP's point-to-point ICP, voxel map and
       adaptive pairing distance (kiss_icp 1.3.0, MIT), exactly as in its own pipeline, only
       the guess is ours
    3. add it to the point map; find the floor in it (a plane through the low points) and keep,
       for the grid, the points between 0.12 and 1.6 m above THAT floor

The map frame: z up from the floor, origin on the floor under the LiDAR at the first scan, x
along the LiDAR's forward direction at that moment. So the drive starts at (0, 0, yaw 0), and
a robot put on the same spot starts there too (`Map.start_pose`). No extrinsic is used: "up"
is the normal of the floor the LiDAR sees.

Fails when: the place has too little structure (a long empty corridor); most points belong
to moving people; the first scan does not show the floor (then give `lidar_height_m`). There
is no loop closure: the error grows with the length of the drive, and a place visited twice
is drawn twice if it has grown too far (ssp/gridmap.py thins such double walls).
"""
from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

import numpy as np

from . import gridmap
from .imu import ImuTrack
from .motion import motion_prior, pose_to_2d, proper_pose, unbend

MAX_RANGE_M, MIN_RANGE_M = 20.0, 0.6      # as in ssp/odometry.py; nearer points are the robot itself
VOXEL_M = 0.2                             # KISS-ICP's own rule: range / 100
POINTS_PER_VOXEL = 20                     # KISS-ICP's default
FLOOR_MAX_RANGE_M = 4.0                   # the floor is looked for this near the LiDAR. CONFIRM
FLOOR_MAX_TILT_DEG = 15.0                 # a plane tilted more against the LiDAR's z axis is not the floor. CONFIRM
FLOOR_THICKNESS_M = 0.03                  # points this near the plane belong to it (range noise is 1 cm)
FLOOR_MIN_POINTS = 300
GRID_EVERY = 3                            # every third scan goes into the grid (enough at 10 Hz)


@dataclass
class Scan:
    name: str
    xyz: np.ndarray            # (N, 3) LiDAR frame
    t: np.ndarray              # (N,) absolute time of each point, seconds


@dataclass
class Run:
    """An extracted recording: scans in time order and, if there is one, the IMU."""
    folder: Path
    rows: list[dict]                       # clouds.csv
    imu: ImuTrack | None

    @classmethod
    def load(cls, folder: str | Path, start_s: float | None = None, end_s: float | None = None) -> "Run":
        """start_s, end_s: use only the scans this many seconds after the first one."""
        folder = Path(folder)
        with open(folder / "clouds.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        t0 = float(rows[0]["stamp"])
        rows = [r for r in rows if (start_s is None or float(r["stamp"]) - t0 >= start_s)
                and (end_s is None or float(r["stamp"]) - t0 < end_s)]
        return cls(folder, rows, ImuTrack.load(folder / "imu.csv"))

    def __len__(self) -> int:
        return len(self.rows)

    def scans(self) -> Iterator[Scan]:
        for r in self.rows:
            a = np.load(self.folder / "cloud" / f"{r['cloud']}.npy")
            xyz = np.stack([a["x"], a["y"], a["z"]], axis=1).astype(np.float64)
            ok = np.isfinite(xyz).all(axis=1)
            yield Scan(r["cloud"], xyz[ok], float(r["stamp"]) + a["t"][ok].astype(np.float64))


def floor_plane(points: np.ndarray, rng: np.random.Generator | None = None) -> tuple[np.ndarray, float] | None:
    """The floor in one scan (LiDAR frame, z roughly up): (unit normal pointing up, height of
    the LiDAR above it), or None. A plane through the points below the sensor and within
    FLOOR_MAX_RANGE_M that most of them agree with (RANSAC), then a least-squares fit."""
    rng = rng or np.random.default_rng(0)
    near = points[(points[:, 2] < -0.2) & (np.hypot(points[:, 0], points[:, 1]) < FLOOR_MAX_RANGE_M)]
    if len(near) < FLOOR_MIN_POINTS:
        return None
    sample = near[rng.choice(len(near), min(len(near), 2000), replace=False)]
    best, best_count = None, 0
    cos_limit = math.cos(math.radians(FLOOR_MAX_TILT_DEG))
    for _ in range(40):
        a, b, c = sample[rng.choice(len(sample), 3, replace=False)]
        n = np.cross(b - a, c - a)
        norm = np.linalg.norm(n)
        if norm < 1e-9:
            continue
        n = n / norm if n[2] > 0 else -n / norm
        if n[2] < cos_limit:
            continue
        count = int((np.abs((sample - a) @ n) < FLOOR_THICKNESS_M).sum())
        if count > best_count:
            best, best_count = (n, a), count
    if best is None or best_count < 0.3 * len(sample):
        return None
    n, a = best
    inliers = near[np.abs((near - a) @ n) < FLOOR_THICKNESS_M]
    centre = inliers.mean(axis=0)
    normal = np.linalg.svd(inliers - centre, full_matrices=False)[2][2]
    normal = normal if normal[2] > 0 else -normal
    return normal, float(-centre @ normal)


def level_frame(up: np.ndarray, height: float) -> np.ndarray:
    """4 x 4 pose of a LiDAR that sees the floor with normal `up` at distance `height`, in a
    frame whose z axis is that normal, whose origin lies on the floor below the LiDAR and whose
    x axis is the LiDAR's forward direction laid flat."""
    z = np.asarray(up, float) / np.linalg.norm(up)
    x = np.array([1.0, 0.0, 0.0]) - z[0] * z
    x /= np.linalg.norm(x)
    T = np.eye(4)
    T[:3, :3] = np.stack([x, np.cross(z, x), z])       # rows: the map's axes in the LiDAR frame
    T[2, 3] = height
    return T


class LidarOdometry:
    """KISS-ICP's registration loop with our motion guess. Poses are the LiDAR's, in the frame
    of `start_pose`, at the time of the LAST point of each scan."""

    def __init__(self, start_pose: np.ndarray | None = None, imu: ImuTrack | None = None, threads: int = 0):
        from kiss_icp.config import KISSConfig
        from kiss_icp.mapping import VoxelHashMap
        from kiss_icp.preprocess import Preprocessor
        from kiss_icp.registration import Registration
        from kiss_icp.threshold import AdaptiveThreshold
        config = KISSConfig()
        config.data.max_range, config.data.min_range = MAX_RANGE_M, MIN_RANGE_M
        self._threshold = AdaptiveThreshold(config)
        self._preprocessor = Preprocessor(MAX_RANGE_M, MIN_RANGE_M, True, 0)
        self._icp = Registration(max_num_iterations=500, convergence_criterion=1e-4, max_num_threads=threads)     # 0: all cores
        self._local = VoxelHashMap(VOXEL_M, MAX_RANGE_M, POINTS_PER_VOXEL)
        self.pose = np.eye(4) if start_pose is None else proper_pose(start_pose)
        self.imu = imu
        self._motion, self._dt, self._t = np.eye(4), None, None
        self.rotation_from: dict[str, int] = {}

    def add(self, xyz: np.ndarray, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """One scan. Returns (pose at its last point, the unbent scan in the LiDAR frame of that moment)."""
        from kiss_icp.voxelization import voxel_down_sample
        t_start, t_end = float(t.min()), float(t.max())
        up = self.pose[:3, :3].T @ np.array([0.0, 0.0, 1.0])
        prior = motion_prior(self._motion, self._dt, self._t, t_start, t_end, up, self.imu)
        self.rotation_from[prior.rotation_from] = self.rotation_from.get(prior.rotation_from, 0) + 1
        frame = unbend(self._preprocessor, xyz, t, prior.sweep)
        thinned = voxel_down_sample(frame, 0.5 * VOXEL_M)
        source = voxel_down_sample(thinned, 1.5 * VOXEL_M)
        sigma = self._threshold.get_threshold()
        guess = self.pose @ prior.between
        pose = np.asarray(self._icp.align_points_to_map(points=source, voxel_map=self._local, initial_guess=guess,
                                                        max_correspondance_distance=3 * sigma, kernel=sigma))
        self._threshold.update_model_deviation(np.linalg.inv(guess) @ pose)
        self._local.update(thinned, pose)
        if self._t is not None and t_end > self._t:
            self._motion, self._dt = np.linalg.inv(self.pose) @ pose, t_end - self._t
        self.pose, self._t = pose, t_end
        return pose, frame


@dataclass
class Map:
    points: np.ndarray                       # (N, 3) float32, map frame
    grid: gridmap.GridMap
    start_pose: np.ndarray                   # (4, 4) LiDAR at the first scan
    lidar_height_m: float
    stamps: np.ndarray = field(default_factory=lambda: np.zeros(0))          # time of each pose
    poses: np.ndarray = field(default_factory=lambda: np.zeros((0, 4, 4)))   # LiDAR, map frame
    meta: dict = field(default_factory=dict)

    @property
    def path(self) -> np.ndarray:
        """(N, 3) x, y, yaw of the LiDAR along the drive."""
        return np.array([pose_to_2d(T) for T in self.poses]).reshape(-1, 3)

    def save(self, folder: str | Path) -> Path:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        np.save(folder / "points.npy", self.points.astype(np.float32))
        np.savez_compressed(folder / "grid.npz", cells=self.grid.cells, origin=np.array(self.grid.origin), cell_m=self.grid.cell_m)
        with open(folder / "trajectory.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["stamp", "x", "y", "z", "yaw"] + [f"T{r}{c}" for r in range(3) for c in range(4)])
            for t, T in zip(self.stamps, self.poses):
                w.writerow([f"{t:.6f}", *(f"{v:.5f}" for v in T[:3, 3]), f"{pose_to_2d(T)[2]:.5f}", *(f"{v:.7f}" for v in T[:3, :4].ravel())])
        x, y, yaw = pose_to_2d(self.start_pose)
        meta = {**self.meta, "frame": "z up from the floor; origin on the floor under the LiDAR at the first scan; x = its forward direction",
                "lidar_height_m": self.lidar_height_m, "start_pose_xy_yaw": [x, y, yaw], "start_pose": self.start_pose.tolist(),
                "points": int(len(self.points)), "voxel_m": VOXEL_M, "grid_cell_m": self.grid.cell_m,
                "grid_obstacle_heights_m": list(gridmap.OBSTACLE_Z)}
        (folder / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        import cv2
        cv2.imwrite(str(folder / "top_view.png"), self.top_view())
        return folder

    @classmethod
    def load(cls, folder: str | Path) -> "Map":
        folder = Path(folder)
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        g = np.load(folder / "grid.npz")
        stamps, poses = [], []
        with open(folder / "trajectory.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                stamps.append(float(r["stamp"]))
                T = np.vstack([np.array([float(r[f"T{a}{b}"]) for a in range(3) for b in range(4)]).reshape(3, 4), [0, 0, 0, 1]])
                poses.append(proper_pose(T))                 # seven decimals in the file: not a rotation any more
        return cls(np.load(folder / "points.npy"), gridmap.GridMap(tuple(float(v) for v in g["origin"]), g["cells"], float(g["cell_m"])),
                   np.array(meta["start_pose"]), float(meta["lidar_height_m"]), np.array(stamps), np.array(poses).reshape(-1, 4, 4), meta)

    def top_view(self, scale: int = 4) -> np.ndarray:
        """The grid (free white, occupied black, unknown grey) with the drive drawn on it; BGR."""
        import cv2
        g = self.grid
        img = cv2.cvtColor(cv2.resize(g.image(), None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)
        px = lambda x, y: (int((x - g.origin[0]) / g.cell_m * scale), int(img.shape[0] - (y - g.origin[1]) / g.cell_m * scale))
        path = self.path
        for a, b in zip(path[:-1], path[1:]):
            cv2.line(img, px(a[0], a[1]), px(b[0], b[1]), (40, 160, 40), 1, cv2.LINE_AA)
        if len(path):
            cv2.circle(img, px(path[0, 0], path[0, 1]), 5, (40, 160, 40), -1)          # start
            cv2.circle(img, px(path[-1, 0], path[-1, 1]), 5, (30, 30, 200), 2)          # end
        metre = int(scale / g.cell_m)
        cv2.line(img, (12, img.shape[0] - 12), (12 + metre, img.shape[0] - 12), (0, 0, 0), 2)
        cv2.putText(img, "1 m", (12, img.shape[0] - 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1)
        return img


def build(run: Run, lidar_height_m: float | None = None, progress: Callable[[int, int], None] | None = None, threads: int = 0) -> Map:
    """The map of one drive. lidar_height_m: only needed if the first scan does not show the floor.
    threads: for the registration; 0 = all cores (fewer when several maps are built side by side).
    KISS-ICP fixes this number for the whole process when the first registration is created:
    whoever comes first, this or ssp.localize.ScanMatcher, decides, and a later value is ignored."""
    from kiss_icp.mapping import VoxelHashMap
    rng = np.random.default_rng(0)
    odometry, cloud = None, VoxelHashMap(VOXEL_M, 1e9, POINTS_PER_VOXEL)
    stamps, poses, obstacles, origins, heights = [], [], [], [], []
    floor_missing = 0
    for k, scan in enumerate(run.scans()):
        if odometry is None:
            floor = floor_plane(scan.xyz, rng)
            if floor is None and lidar_height_m is None:
                raise ValueError("the first scan does not show the floor: give lidar_height_m")
            up, height = floor if floor is not None else (np.array([0.0, 0.0, 1.0]), lidar_height_m)
            start_pose = level_frame(up, height)
            odometry = LidarOdometry(start_pose, run.imu, threads)
        pose, frame = odometry.add(scan.xyz, scan.t)
        stamps.append(float(scan.t.max()))
        poses.append(pose)
        cloud.add_points(frame @ pose[:3, :3].T + pose[:3, 3])
        if k % GRID_EVERY == 0:
            # Heights above the floor THIS scan sees: the odometry's own height drifts (0.2 m on
            # the organisers' bag), the floor under the robot does not.
            floor = floor_plane(frame, rng)
            if floor is None:
                floor_missing += 1
                above = (frame @ pose[:3, :3].T + pose[:3, 3])[:, 2]
            else:
                above = frame @ floor[0] + floor[1]
                heights.append(floor[1])
            keep = gridmap.obstacle_points(frame, above)
            obstacles.append((frame[keep] @ pose[:3, :3].T + pose[:3, 3])[:, :2].astype(np.float32))
            origins.append((float(pose[0, 3]), float(pose[1, 3])))
        if progress:
            progress(k + 1, len(run))
    if odometry is None:
        raise ValueError("the run has no scans")
    poses = np.array(poses)
    xy = poses[:, :2, 3]
    meta = {"source": run.folder.name, "scans": len(poses), "duration_s": stamps[-1] - stamps[0],
            "path_m": float(np.linalg.norm(np.diff(xy, axis=0), axis=1).sum()),
            "end_to_start_m": float(np.linalg.norm(xy[-1] - xy[0])),
            "rotation_from": odometry.rotation_from, "imu_gravity_from": run.imu.gravity_from if run.imu else None,
            "lidar_height_seen_m": {"median": float(np.median(heights)), "min": float(np.min(heights)), "max": float(np.max(heights))} if heights else None,
            "grid_scans": len(obstacles), "grid_scans_without_floor": floor_missing,
            "method": "KISS-ICP 1.3.0 registration, voxel map and adaptive threshold; motion guess from ssp/motion.py"}
    return Map(np.asarray(cloud.point_cloud()).astype(np.float32), gridmap.from_obstacles(obstacles, origins),
               start_pose, float(start_pose[2, 3]), np.array(stamps), poses, meta)

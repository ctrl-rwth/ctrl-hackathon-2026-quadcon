"""The two seams of the pipeline: where sensor data comes from, and what moves the robot.

Everything in `ssp/patrol.py` talks to these two interfaces only, so the same pipeline runs on
the simulator, on a recorded bag and, once `config/robot.yaml` is filled in, on the robot.

    SensorSource   time-stamped colour, depth (in the colour image's pixel grid), intrinsics,
                   point cloud, and the pose if the source knows it
    RobotBase      move(vx, vy, wz), stop(), pose(); commands expire after 0.5 s and are clipped
                   to hard speed limits

Nothing here imports ROS or a simulator.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Optional, Protocol

import numpy as np


class NotConfigured(RuntimeError):
    """Raised by the adapters for the real robot until config/robot.yaml exists and is complete."""


@dataclass
class CameraMount:
    """Where the colour camera sits relative to the point whose pose the source reports
    (the body centre in the simulator, the LiDAR for poses from LiDAR odometry). Only the
    horizontal part is needed: height and tilt come from the floor plane in every frame."""
    forward_m: float = 0.0
    left_m: float = 0.0


@dataclass
class Observation:
    name: str                               # used for evidence file names
    stamp: float
    colour: np.ndarray                      # RGB, H x W x 3, uint8
    depth: Optional[np.ndarray]             # metres, same pixel grid as `colour`, 0 = no depth
    colour_k: tuple[float, float, float, float]
    pose: Optional[tuple[float, float, float]] = None      # x, y, yaw of the reference point in the map frame
    mount: CameraMount = field(default_factory=CameraMount)
    yaw_rate: float = 0.0                   # rad/s, if known: blurred frames are not used for reading
    cloud: Optional[np.ndarray] = None
    truth: Optional[dict] = None            # simulator only. The pipeline never reads it; the stand-in readers do.

    def to_map(self, forward_m: float, left_m: float) -> Optional[tuple[float, float]]:
        """A point `forward_m` ahead and `left_m` to the left of the camera -> map coordinates."""
        if self.pose is None:
            return None
        x, y, yaw = self.pose
        bx, by = self.mount.forward_m + forward_m, self.mount.left_m + left_m
        return x + math.cos(yaw) * bx - math.sin(yaw) * by, y + math.sin(yaw) * bx + math.cos(yaw) * by


class SensorSource(Protocol):
    def frames(self) -> Iterator[Observation]:
        """All observations of a recording, in time order (passive sources)."""
    def grab(self) -> Observation:
        """The current view (live sources)."""


class RobotBase(Protocol):
    def move(self, vx: float, vy: float, wz: float) -> None: ...
    def stop(self) -> None: ...
    def pose(self) -> Optional[tuple[float, float, float]]: ...


@dataclass
class SpeedLimits:
    vx: float = 0.6        # m/s forward/backward. CONFIRM with the supervisor
    vy: float = 0.3        # m/s sideways. CONFIRM
    wz: float = 1.0        # rad/s. CONFIRM

    def clip(self, vx: float, vy: float, wz: float) -> tuple[float, float, float]:
        c = lambda v, lim: max(-lim, min(lim, v))
        return c(vx, self.vx), c(vy, self.vy), c(wz, self.wz)


class Watchdog:
    """Remembers the last velocity command and forgets it after `timeout_s`.

    A base adapter calls `command()` in its control loop; if the pipeline hangs, crashes or
    loses its connection, the command runs out and the robot stops by itself. NaN or infinite
    values are treated as a stop."""

    def __init__(self, limits: SpeedLimits | None = None, timeout_s: float = 0.5, clock=time.monotonic):
        self.limits, self.timeout_s, self._clock = limits or SpeedLimits(), timeout_s, clock
        self._cmd = (0.0, 0.0, 0.0)
        self._at = -math.inf

    def set(self, vx: float, vy: float, wz: float) -> tuple[float, float, float]:
        if not all(math.isfinite(v) for v in (vx, vy, wz)):
            vx = vy = wz = 0.0
        self._cmd, self._at = self.limits.clip(vx, vy, wz), self._clock()
        return self._cmd

    def stop(self) -> None:
        self._cmd, self._at = (0.0, 0.0, 0.0), self._clock()

    def command(self) -> tuple[float, float, float]:
        """The command to execute now: the last one if it is fresh, otherwise zero."""
        return self._cmd if self._clock() - self._at <= self.timeout_s else (0.0, 0.0, 0.0)


class FolderSource:
    """A folder written by tools/extract_frames.py or by the simulator's recorder.

    Poses: `<folder>/odometry/trajectory.csv` (tools/run_odometry.py) if it exists, matched to
    each frame by time. Those are poses of the LiDAR, so `mount` must be the camera's place
    relative to the LiDAR. Without that file frames have no pose and ladders cannot be merged
    across frames by position."""

    def __init__(self, folder: str | Path, mount: CameraMount | None = None, every: int = 1):
        from .dataset import Dataset
        self.data = Dataset(folder)
        self.mount = mount or CameraMount()
        self.every = max(1, every)
        self._traj = self._load_trajectory(Path(folder) / "odometry" / "trajectory.csv")

    @staticmethod
    def _load_trajectory(path: Path):
        if not path.is_file():
            return None
        import csv
        with open(path, encoding="utf-8") as f:
            rows = [(float(r["stamp"]), float(r["x"]), float(r["y"]), float(r["yaw"])) for r in csv.DictReader(f)]
        return np.array(rows) if rows else None

    def _pose_at(self, stamp: float) -> Optional[tuple[float, float, float]]:
        if self._traj is None:
            return None
        # KISS-ICP poses belong to the end of each 0.1 s scan.
        i = int(np.argmin(np.abs(self._traj[:, 0] + 0.1 - stamp)))
        if abs(self._traj[i, 0] + 0.1 - stamp) > 0.25:
            return None
        return float(self._traj[i, 1]), float(self._traj[i, 2]), float(self._traj[i, 3])

    def frames(self) -> Iterator[Observation]:
        for ref in self.data.frames[::self.every]:
            yield Observation(ref.colour, ref.stamp, self.data.colour(ref), self.data.depth_in_colour(ref),
                              self.data.colour_k, self._pose_at(ref.stamp), self.mount)

    def grab(self) -> Observation:
        raise NotConfigured("a recording cannot be asked for a new view; iterate frames() instead")


def load_robot_config(path: str | Path = "config/robot.yaml") -> dict:
    """Read the robot's connection details. The file is not in git; config/robot.example.yaml
    lists every key. Missing file or empty values -> NotConfigured, naming what is missing."""
    path = Path(path)
    if not path.is_file():
        raise NotConfigured(f"{path} does not exist. Copy config/robot.example.yaml to it and fill in the values "
                            f"you get from the challenge lead.")
    import yaml
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    missing: list[str] = []

    def walk(node, prefix: str) -> None:
        for key, value in (node or {}).items():
            name = f"{prefix}{key}"
            if isinstance(value, dict):
                walk(value, name + ".")
            elif value in (None, "", []):
                missing.append(name)

    walk(cfg, "")
    if missing:
        raise NotConfigured(f"{path} is incomplete; empty: {', '.join(missing)}")
    return cfg


class LiveSource:
    """The real robot's sensors. Not written yet: the topic names, the ROS distro and the
    extrinsics are unknown (see config/robot.example.yaml). The constructor reads the config so
    that the error says exactly what is still missing."""

    def __init__(self, config_path: str | Path = "config/robot.yaml"):
        self.config = load_robot_config(config_path)
        raise NotConfigured("config/robot.yaml is complete, but the live sensor adapter is not implemented yet: "
                            "subscribe to the topics in the config and build an Observation per colour frame "
                            "(see FolderSource for what an Observation needs).")

    def frames(self) -> Iterator[Observation]:
        raise NotConfigured("LiveSource is not implemented")

    def grab(self) -> Observation:
        raise NotConfigured("LiveSource is not implemented")


class UnitreeB2:
    """The real robot's base. Not written yet, on purpose: the first delivery is perception only
    and we do not connect to the robot ourselves. What it has to do is fixed here so that the
    simulator's adapter and this one stay interchangeable:

        move()  hands (vx, vy, wz) to the Watchdog; a 50 Hz loop sends Watchdog.command() to the
                robot (ROS topic or SDK call named in the config) and so stops by itself
        stop()  zero velocity now
        pose()  from the odometry topic in the config, or None"""

    def __init__(self, config_path: str | Path = "config/robot.yaml", limits: SpeedLimits | None = None):
        self.config = load_robot_config(config_path)
        self.watchdog = Watchdog(limits)
        raise NotConfigured("config/robot.yaml is complete, but the Unitree B2 base adapter is not implemented yet.")

    def move(self, vx: float, vy: float, wz: float) -> None:
        raise NotConfigured("UnitreeB2 is not implemented")

    def stop(self) -> None:
        raise NotConfigured("UnitreeB2 is not implemented")

    def pose(self):
        raise NotConfigured("UnitreeB2 is not implemented")

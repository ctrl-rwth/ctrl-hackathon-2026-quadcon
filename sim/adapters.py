"""The simulator behind the pipeline's two interfaces (ssp/interfaces.py)."""
from __future__ import annotations

from typing import Iterator, Optional

import numpy as np

from ssp.interfaces import CameraMount, Observation, SpeedLimits, Watchdog
from ssp.registration import register_depth

from .robot import SimRobot


class SimSource:
    """Live view from the simulated robot. The pose it reports is the simulator's true pose:
    the pipeline run in simulation does not test localisation (tools/run_odometry.py does)."""

    def __init__(self, robot: SimRobot):
        self.robot = robot
        self.mount = CameraMount(forward_m=robot.camera_offset, left_m=robot.sensors.colour_lateral_m)
        self._count = 0

    def grab(self) -> Observation:
        r, s = self.robot, self.robot.sensors
        frame = r.capture()
        depth = frame.depth if s.depth_aligned_to_colour else register_depth(
            frame.depth, s.depth.k, s.colour.k, (s.colour.width, s.colour.height), np.array(s.T_colour_depth), s.colour.distortion)
        self._count += 1
        truth = {"segmentation": r.segmentation(), "colour_T_world": frame.colour_T_world, "site": r.site, "model": r.model,
                 "data_geom_xpos": r.data.geom_xpos.copy(), "data_geom_xmat": r.data.geom_xmat.copy(),
                 "ladder_of_geom": r._ladder_of_geom}
        return Observation(f"{self._count:06d}", frame.t, frame.rgb, depth, s.colour.k,
                           (frame.pose.x, frame.pose.y, frame.pose.yaw), self.mount, frame.yaw_rate, truth=truth)

    def frames(self) -> Iterator[Observation]:
        raise RuntimeError("SimSource is live: call grab() while something moves the robot")


class SimBase:
    """Velocity commands for the simulated robot, with the same watchdog and speed limits the
    real adapter must have. Time is the simulator's time, advanced by `step`."""

    def __init__(self, robot: SimRobot, limits: SpeedLimits | None = None):
        self.robot = robot
        self.watchdog = Watchdog(limits, clock=lambda: robot.time)

    def move(self, vx: float, vy: float, wz: float) -> None:
        self.watchdog.set(vx, vy, wz)

    def stop(self) -> None:
        self.watchdog.stop()

    def pose(self) -> Optional[tuple[float, float, float]]:
        p = self.robot.pose
        return p.x, p.y, p.yaw

    def step(self, dt: float = 0.1) -> bool:
        """Advance the simulator by dt with whatever command is still valid. Returns False if
        the robot was commanded to move but something is in the way."""
        vx, vy, wz = self.watchdog.command()
        if vx == vy == wz == 0.0:
            self.robot.move_to(self.robot.pose.x, self.robot.pose.y, self.robot.pose.yaw, dt, check=False)
            return True
        return self.robot.drive(vx, wz, dt, lateral=vy)

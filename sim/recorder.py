"""Writes what the simulated robot senses in the same layout as tools/extract_frames.py writes
for a real bag, so everything downstream reads simulation and reality the same way.

    colour/000012.png   depth/000012.png (uint16 mm, the depth sensor's own grid, NOT aligned)
    cloud/000034.npy    frames.csv  clouds.csv  imu.csv  meta.json

plus what only a simulator knows (never read by the pipeline, only by the evaluation):

    ground_truth.json           one row per ladder (layout.Site.ground_truth)
    poses.csv                   true LiDAR pose at the start of every scan
    truth/frames.csv            true body pose and colour-camera pose of every colour frame,
                                and how many pixels of each ladder are in it
    truth/labels/000012.png     which ladder each colour pixel belongs to (0 = none, k = k-th ladder)
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import cv2
import numpy as np

from .robot import Pose2D, SimRobot

CLOUD_DTYPE = [("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("intensity", "<f4"), ("ring", "<u2"), ("t", "<f4")]


class Recorder:
    def __init__(self, robot: SimRobot, out_dir: Path, labels: bool = True):
        self.robot, self.out, self.labels = robot, Path(out_dir), labels
        for sub in ("colour", "depth", "cloud", "truth/labels" if labels else "truth"):
            (self.out / sub).mkdir(parents=True, exist_ok=True)
        self._frames: list[dict] = []
        self._truth: list[dict] = []
        self._clouds: list[dict] = []
        self._poses: list[dict] = []
        self._imu: list[tuple] = []
        self._prev_pose = Pose2D(**vars(robot.pose))
        self._prev_time = robot.time
        robot.imu_since_last_call()                 # the recording starts now: drop what came before
        s = robot.sensors
        meta = {
            "simulated": True, "sensor_preset": s.name,
            "robot_model": "unitree b2 (unitree_mujoco)" if robot.info["is_b2_model"] else "box stand-in",
            "motion": "kinematic base with body sway, no walking dynamics",
            "site": robot.site.name, "site_date": robot.site.date.isoformat(),
            "bag": None, "bag_start": 0.0,
            "colour": s.colour.info("colour_optical"), "depth": s.depth.info("depth_optical"),
            "depth_scale_m": s.depth_scale_m, "depth_aligned_to_colour": s.depth_aligned_to_colour,
            "T_colour_depth": [list(r) for r in s.T_colour_depth],
            "T_colour_depth_meaning": "p_colour = T @ p_depth, both in optical frames (x right, y down, z forward)",
            "frames": {"colour": "colour_optical", "depth": "depth_optical", "lidar": "lidar", "imu": "body"},
            "cloud_fields": "x y z intensity ring t (t: seconds from the first point of the scan)",
            "rates_hz": {"lidar": s.lidar_hz, "imu": s.imu_hz, "camera_real": s.camera_hz},
            # Truth, for the evaluation only: the real robot's value is not known.
            "truth_camera_in_lidar_xyz_m": [s.camera_ahead_of_lidar_m, s.colour_lateral_m, s.camera_height_m - s.lidar_height_m],
        }
        self._meta = meta
        from .truth import truth_rows
        (self.out / "ground_truth.json").write_text(
            json.dumps(truth_rows(robot.site), indent=2, ensure_ascii=False), encoding="utf-8")

    def tick(self, note: str = "", camera: bool = True, lidar: bool = True) -> None:
        """Call once after every move of the robot. Records the IMU for the interval, optionally
        the LiDAR revolution that ran during it (skewed by the motion) and a camera frame at its end."""
        robot = self.robot
        self._imu.extend(robot.imu_since_last_call())
        if lidar:
            scan = robot.lidar_scan(self._prev_pose, robot.pose)
            k = len(self._clouds)
            arr = np.zeros(len(scan["xyz"]), dtype=CLOUD_DTYPE)
            arr["x"], arr["y"], arr["z"] = scan["xyz"].T
            arr["intensity"], arr["ring"], arr["t"] = scan["intensity"], scan["ring"], scan["t"]
            np.save(self.out / "cloud" / f"{k:06d}.npy", arr)
            self._clouds.append({"cloud": f"{k:06d}", "stamp": f"{self._prev_time:.6f}", "header_stamp": f"{self._prev_time:.6f}",
                                 "points": len(arr), "duration": f"{float(arr['t'].max()) if len(arr) else 0:.4f}",
                                 "has_point_time": 1})
            R = scan["R_world_lidar"]
            self._poses.append({"cloud": f"{k:06d}", "stamp": f"{self._prev_time:.6f}",
                                "x": f"{scan['origin_world'][0]:.5f}", "y": f"{scan['origin_world'][1]:.5f}",
                                "z": f"{scan['origin_world'][2]:.5f}", "yaw": f"{math.atan2(R[1, 0], R[0, 0]):.5f}"})
        if camera:
            frame = robot.capture()
            k = len(self._frames)
            name = f"{k:06d}"
            cv2.imwrite(str(self.out / "colour" / f"{name}.png"), cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2BGR))
            cv2.imwrite(str(self.out / "depth" / f"{name}.png"),
                        np.round(frame.depth / robot.sensors.depth_scale_m).astype(np.uint16))
            row = {"colour": name, "stamp": f"{frame.t:.6f}", "t_rel": f"{frame.t:.3f}", "depth": name, "depth_dt": "+0.0000",
                   "cloud": "", "cloud_dt": "", "note": note}
            if self._clouds:
                last = self._clouds[-1]
                row.update(cloud=last["cloud"], cloud_dt=f"{float(last['stamp']) - frame.t:+.4f}")
            self._frames.append(row)
            truth = {"colour": name, "x": f"{frame.pose.x:.5f}", "y": f"{frame.pose.y:.5f}", "yaw": f"{frame.pose.yaw:.5f}",
                     "colour_T_world": " ".join(f"{v:.6f}" for v in frame.colour_T_world[:3, :4].ravel()), "ladder_pixels": ""}
            if self.labels:
                lab = robot.ladder_labels()
                cv2.imwrite(str(self.out / "truth" / "labels" / f"{name}.png"), lab.astype(np.uint8))
                ids, counts = np.unique(lab[lab > 0], return_counts=True)
                truth["ladder_pixels"] = " ".join(f"{robot.site.ladders[i - 1].ladder_id}:{c}" for i, c in zip(ids, counts))
            self._truth.append(truth)
        self._prev_pose, self._prev_time = Pose2D(**vars(robot.pose)), robot.time

    @staticmethod
    def _write(path: Path, rows: list[dict]) -> None:
        if rows:
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)

    def close(self) -> None:
        self._write(self.out / "frames.csv", self._frames)
        self._write(self.out / "clouds.csv", self._clouds)
        self._write(self.out / "poses.csv", self._poses)
        self._write(self.out / "truth" / "frames.csv", self._truth)
        with open(self.out / "imu.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["stamp", "qx", "qy", "qz", "qw", "wx", "wy", "wz", "ax", "ay", "az"])
            w.writerows([[f"{r[0]:.6f}", *(f"{v:.6f}" for v in r[1:])] for r in self._imu])
        self._meta["counts"] = {"colour": len(self._frames), "depth": len(self._frames), "cloud": len(self._clouds),
                                "imu": len(self._imu)}
        (self.out / "meta.json").write_text(json.dumps(self._meta, indent=2), encoding="utf-8")

"""Writes what the simulated robot senses to a folder, in the layout we expect from bag extraction.

    <out>/meta.json            intrinsics, camera-in-lidar extrinsics, units, what is simulated
    <out>/ground_truth.json    one row per ladder (layout.Site.ground_truth)
    <out>/frames.csv           one row per camera frame: time, true pose, files, ArUco ids seen
    <out>/rgb/000012.jpg       colour, 1280 x 800
    <out>/depth/000012.png     uint16, millimetres, 0 = invalid, aligned to colour (RealSense Z16 convention)
    <out>/cloud/000012.npz     xyz (float32, lidar frame), ring, time; plus the true lidar pose
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import cv2
import numpy as np

from . import layout, scene, textures
from .robot import Frame, SimRobot


class Recorder:
    def __init__(self, robot: SimRobot, out_dir: Path, lidar_variant: str):
        self.robot, self.out = robot, Path(out_dir)
        for sub in ("rgb", "depth", "cloud"):
            (self.out / sub).mkdir(parents=True, exist_ok=True)
        self._detector = cv2.aruco.ArucoDetector(textures.aruco_dictionary(), cv2.aruco.DetectorParameters())
        self._rows: list[dict] = []
        self.sightings: dict[int, list[int]] = {}        # aruco id -> frame indices
        fx, fy, cx, cy = robot.intrinsics()
        dz = scene.CAMERA_HEIGHT - scene.LIDAR_HEIGHT
        meta = {
            "simulated": True,
            "robot_model": "unitree b2 (unitree_mujoco)" if robot.info["is_b2_model"] else "box stand-in",
            "motion": "kinematic base, no walking dynamics",
            "site": robot.site.name, "site_date": robot.site.date.isoformat(),
            "camera": {"width": scene.CAMERA_RES[0], "height": scene.CAMERA_RES[1], "fx": fx, "fy": fy,
                       "cx": cx, "cy": cy, "distortion": "none", "depth_unit_m": 0.001,
                       "depth_aligned_to_colour": True, "frame": "optical: x right, y down, z forward"},
            "lidar": {"variant": lidar_variant, "rings": 32, "frame": "x forward, y left, z up"},
            "camera_in_lidar_xyz_m": [scene.CAMERA_AHEAD_OF_LIDAR, 0.0, dz],
            "aruco": {"dictionary": layout.ARUCO_DICT, "tag_size_m": layout.TAG_SIZE * layout.TAG_MARKER_FRACTION},
        }
        (self.out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        (self.out / "ground_truth.json").write_text(
            json.dumps(robot.site.ground_truth(), indent=2, ensure_ascii=False), encoding="utf-8")

    def detect_tags(self, rgb: np.ndarray) -> list[int]:
        _, ids, _ = self._detector.detectMarkers(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
        return [] if ids is None or len(ids) == 0 else sorted(int(i) for i in ids.ravel())

    def save(self, frame: Frame, scan: dict | None = None, note: str = "") -> list[int]:
        """Store one camera frame (and optionally a LiDAR scan). Returns the ArUco ids seen in it."""
        k = len(self._rows)
        name = f"{k:06d}"
        cv2.imwrite(str(self.out / "rgb" / f"{name}.jpg"), cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 95])
        cv2.imwrite(str(self.out / "depth" / f"{name}.png"), np.round(frame.depth * 1000).astype(np.uint16))
        if scan is not None:
            np.savez_compressed(self.out / "cloud" / f"{name}.npz", **scan)
        ids = self.detect_tags(frame.rgb)
        for i in ids:
            self.sightings.setdefault(i, []).append(k)
        self._rows.append({"frame": name, "t": f"{frame.t:.2f}", "x": f"{frame.pose.x:.4f}",
                           "y": f"{frame.pose.y:.4f}", "yaw": f"{frame.pose.yaw:.4f}",
                           "has_cloud": int(scan is not None), "aruco_ids": " ".join(map(str, ids)), "note": note})
        return ids

    def close(self) -> None:
        with open(self.out / "frames.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(self._rows[0]) if self._rows else ["frame"])
            w.writeheader()
            w.writerows(self._rows)

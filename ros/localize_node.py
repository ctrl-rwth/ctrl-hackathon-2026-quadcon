#!/usr/bin/env python3
"""ROS 2 node: where the robot is in a map that was built before. It listens and publishes;
it NEVER moves the robot (there is no command publisher in this file).

    python3 ros/localize_node.py --map <map folder of tools/build_map.py> [--config config/nav.yaml]

Subscribes (names from the `ros:` section of the settings file)
    scan_topic   sensor_msgs/PointCloud2 with x, y, z and a time per point
    imu_topic    sensor_msgs/Imu
Publishes
    /ssp/pose           geometry_msgs/PoseStamped in frame `map`: the LiDAR, ONLY for fixes the localiser believes
    /ssp/localisation   std_msgs/String, one JSON line per scan: valid or INVALID and why, inlier
                        share, mean residual, runtime, where the guessed turn came from
    TF                  map -> base_link, only for fixes it believes (the rest of the tree: ros/frames_node.py)
and writes every line of /ssp/localisation to --log (default: ssp_localize_<time>.jsonl here).

A consumer that reads only /ssp/pose can never get a pose that was not believed: while the
localiser says INVALID nothing is published there and the last pose grows old.

What it does per scan is ros/core.LocalizeCore, i.e. ssp/localize.py; this file only turns
messages into arrays and back. Only the newest scan is worked on (queue of one): a scan that
arrives while the last one is still being registered is dropped, not queued.

Replaying a bag: `ros2 bag play <bag> --clock` and start this node with
`--ros-args -p use_sim_time:=true`. The stamps used are the messages' own in either case.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import rclpy  # noqa: E402
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped, TransformStamped  # noqa: E402
from nav_msgs.msg import OccupancyGrid  # noqa: E402
from rclpy.executors import ExternalShutdownException  # noqa: E402
from rclpy.node import Node  # noqa: E402
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data  # noqa: E402
from sensor_msgs.msg import Imu, PointCloud2, PointField  # noqa: E402
from std_msgs.msg import String  # noqa: E402
from tf2_ros import TransformBroadcaster  # noqa: E402

from ros import core  # noqa: E402
from ssp import navconfig  # noqa: E402
from ssp.bagio import cloud_array  # noqa: E402


def seconds(stamp) -> float:
    return stamp.sec + stamp.nanosec * 1e-9


def to_stamp(t: float):
    from builtin_interfaces.msg import Time
    sec = int(np.floor(t))
    return Time(sec=sec, nanosec=int(round((t - sec) * 1e9)) % 1_000_000_000)


def quaternion(R: np.ndarray) -> tuple[float, float, float, float]:
    """Rotation matrix -> x, y, z, w."""
    t = R[0, 0] + R[1, 1] + R[2, 2]
    if t > 0:
        s = 2.0 * np.sqrt(t + 1.0)
        return (R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s, 0.25 * s
    i = int(np.argmax([R[0, 0], R[1, 1], R[2, 2]]))
    j, k = (i + 1) % 3, (i + 2) % 3
    s = 2.0 * np.sqrt(1.0 + R[i, i] - R[j, j] - R[k, k])
    q = [0.0, 0.0, 0.0, (R[k, j] - R[j, k]) / s]
    q[i], q[j], q[k] = 0.25 * s, (R[j, i] + R[i, j]) / s, (R[k, i] + R[i, k]) / s
    return tuple(q)


class LocalizeNode(Node):
    def __init__(self, map_dir: str, settings: dict, log_path: Path):
        super().__init__("ssp_localize")
        self.cfg = navconfig.section(settings, "ros", core.RosConfig)
        self.core = core.LocalizeCore(map_dir, settings)
        self.log_file = open(log_path, "a", encoding="utf-8")
        self.pose_pub = self.create_publisher(PoseStamped, self.cfg.pose_topic, 10)
        self.state_pub = self.create_publisher(String, self.cfg.state_topic, 10)
        self.tf = TransformBroadcaster(self)
        # For RViz: the map once (transient local: whoever comes later still gets it), the scan in
        # the map frame at 2 Hz at most, and "2D Pose Estimate" as a new start guess.
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)
        self.map_pub = self.create_publisher(OccupancyGrid, self.cfg.map_topic, latched)
        self.scan_map_pub = self.create_publisher(PointCloud2, self.cfg.scan_map_topic, 2)
        self.scan_map_at = -1.0
        self.create_subscription(PoseWithCovarianceStamped, self.cfg.initialpose_topic, self.on_initial_pose, 10)
        self.publish_map()
        self.create_subscription(Imu, self.cfg.imu_topic, self.on_imu, qos_profile_sensor_data)
        newest_only = QoSProfile(depth=1, reliability=qos_profile_sensor_data.reliability)
        self.create_subscription(PointCloud2, self.cfg.scan_topic, self.on_scan, newest_only)
        self.scans = self.valid = 0
        self.get_logger().info(f"map {map_dir}: {len(self.core.built.points)} points; start pose {self.core.start}; "
                               f"listening on {self.cfg.scan_topic} and {self.cfg.imu_topic}; log {log_path}")

    def publish_map(self) -> None:
        width, height, cell, origin, data = core.occupancy(self.core.built.grid)
        msg = OccupancyGrid()
        msg.header.stamp, msg.header.frame_id = self.get_clock().now().to_msg(), self.cfg.map_frame
        msg.info.resolution, msg.info.width, msg.info.height = cell, width, height
        msg.info.origin.position.x, msg.info.origin.position.y, msg.info.origin.orientation.w = origin[0], origin[1], 1.0
        msg.data = data
        self.map_pub.publish(msg)

    def on_initial_pose(self, msg) -> None:
        if msg.header.frame_id not in ("", self.cfg.map_frame):
            self.get_logger().warning(f"initial pose in frame '{msg.header.frame_id}' ignored: it must be given in '{self.cfg.map_frame}'")
            return
        p, q = msg.pose.pose.position, msg.pose.pose.orientation
        yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        start = self.core.set_initial_pose(p.x, p.y, yaw)
        self.get_logger().warning(f"start guess set by hand: body centre ({p.x:.2f}, {p.y:.2f}), {math.degrees(yaw):.0f} deg "
                                  f"-> LiDAR {start}. The next fix says whether it fits.")

    def publish_scan_in_map(self, xyz: np.ndarray, fix) -> None:
        points = core.scan_in_map(xyz, fix.pose)
        msg = PointCloud2()
        msg.header.stamp, msg.header.frame_id = to_stamp(fix.stamp), self.cfg.map_frame
        msg.height, msg.width = 1, len(points)
        msg.fields = [PointField(name=n, offset=4 * k, datatype=PointField.FLOAT32, count=1) for k, n in enumerate("xyz")]
        msg.is_bigendian, msg.point_step, msg.row_step, msg.is_dense = False, 12, 12 * len(points), True
        msg.data = points.tobytes()
        self.scan_map_pub.publish(msg)

    def on_imu(self, msg: Imu) -> None:
        q, w, a = msg.orientation, msg.angular_velocity, msg.linear_acceleration
        self.core.on_imu(seconds(msg.header.stamp), (q.x, q.y, q.z, q.w), (w.x, w.y, w.z), (a.x, a.y, a.z))

    def on_scan(self, msg: PointCloud2) -> None:
        xyz, t = core.scan_points(cloud_array(msg), seconds(msg.header.stamp))
        fix = self.core.on_scan(xyz, t)
        self.scans += 1
        line = json.dumps(self.core.state(fix))
        self.state_pub.publish(String(data=line))
        self.log_file.write(line + "\n")
        if fix.valid:
            self.valid += 1
            x, y, z, w = quaternion(fix.pose[:3, :3])
            stamp = to_stamp(fix.stamp)
            pose = PoseStamped()
            pose.header.stamp, pose.header.frame_id = stamp, self.cfg.map_frame
            pose.pose.position.x, pose.pose.position.y, pose.pose.position.z = (float(v) for v in fix.pose[:3, 3])
            pose.pose.orientation.x, pose.pose.orientation.y, pose.pose.orientation.z, pose.pose.orientation.w = (float(v) for v in (x, y, z, w))
            self.pose_pub.publish(pose)
            # One transform only: map -> base_link (the body centre on the floor). The LiDAR, the camera and the
            # IMU hang under base_link with fixed offsets (ros/frames_node.py). Until 29 Nov map -> lidar_link was
            # sent here as well, which made lidar_link a second child of map beside base_link and left the camera
            # and the IMU in trees of their own.
            bx, by, byaw = self.core.base_pose(fix)
            base = TransformStamped()
            base.header.stamp, base.header.frame_id, base.child_frame_id = stamp, self.cfg.map_frame, self.cfg.base_frame
            base.transform.translation.x, base.transform.translation.y = float(bx), float(by)
            base.transform.rotation.z, base.transform.rotation.w = math.sin(byaw / 2.0), math.cos(byaw / 2.0)
            self.tf.sendTransform([base])
            if fix.stamp - self.scan_map_at >= 0.5:                      # 2 Hz at most
                self.scan_map_at = fix.stamp
                self.publish_scan_in_map(xyz, fix)
        if self.scans % 50 == 0 or not fix.valid:
            self.log_file.flush()
            text = (f"scan {self.scans}: {'valid' if fix.valid else 'INVALID: ' + fix.why}; inliers {fix.inlier_share:.2f}, "
                    f"{fix.runtime_ms:.0f} ms, turn from {fix.rotation_from}; {self.valid} of {self.scans} valid so far")
            # Two call sites on purpose: rclpy raises "Logger severity cannot be changed between
            # calls" when one line logs with two severities, and that killed this node at its
            # first INVALID fix (found by replaying the organisers' bag into it).
            if fix.valid:
                self.get_logger().info(text)
            else:
                self.get_logger().warning(text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--map", required=True, help="folder written by tools/build_map.py")
    ap.add_argument("--config", help="settings file (default: config/nav.yaml)")
    ap.add_argument("--log", help="where the per-scan lines go (default: ssp_localize_<time>.jsonl)")
    a, ros_args = ap.parse_known_args()
    core.init_ros(rclpy, ros_args)
    node = LocalizeNode(a.map, navconfig.load(a.config), Path(a.log or f"ssp_localize_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"))
    try:
        core.spin(rclpy, node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        print(f"ssp_localize: {node.valid} of {node.scans} scans gave a valid pose", flush=True)     # the logger may be gone by now
        node.log_file.close()
        core.shutdown(rclpy, node)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

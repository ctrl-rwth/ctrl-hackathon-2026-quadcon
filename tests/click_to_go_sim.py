"""The simulator and the operator of the click-to-go test, as one ROS node (run by
tests/test_ros_core.py; needs ROS, not a robot).

    python -m tests.click_to_go_sim --out result.json      # simulator and operator: the test
    python -m tests.click_to_go_sim --sim-only             # simulator only: a person clicks in RViz
                                                           # (tools/click_to_go_sim.sh starts everything)

Simulator: the point robot of tests/test_mission.py in the synthetic room. It publishes its
LiDAR scans (/scan_cloud, with a time per point) and IMU samples (/imu/data) in real time and
moves by what arrives on /cmd_vel; a command older than 0.5 s is zero.
Operator: publishes what RViz's two tools publish, /initialpose and /goal_pose, and writes
down what the nodes answer. Three goals: one that can be reached, one in an obstacle, one
further away than the limit.
"""
from __future__ import annotations

import argparse
import json
import math
import time

import numpy as np
import rclpy
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped, Twist
from nav_msgs.msg import OccupancyGrid
from nav_msgs.msg import Path as PathMsg
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from sensor_msgs.msg import Imu, PointCloud2, PointField
from std_msgs.msg import String
from tf2_msgs.msg import TFMessage

from .synthetic import room
from .test_mission import FORWARD, T0, PointRobot, taught_drive

GOAL_OK = (1.0, 0.0)             # body centre, map frame: on the taught path, 1.34 m ahead of the start
GOAL_IN_OBSTACLE = (0.5, 2.02)   # the near wall of the box (world 2..3 x 4..5; the map starts at world (2, 2))
GOAL_TOO_FAR = (5.8, 3.8)        # the far corner of the room: more than 6 m from where goal 1 leaves the robot


def stamp_of(t: float):
    from builtin_interfaces.msg import Time
    return Time(sec=int(t), nanosec=int(round((t - int(t)) * 1e9)) % 1_000_000_000)


class Sim(Node):
    def __init__(self):
        super().__init__("ssp_click_sim")
        self.robot = PointRobot(room(), taught_drive()[0])
        self.offset = time.time() - T0                       # the robot's clock -> wall clock
        self.wall = time.time()
        self.cmd, self.cmd_at = (0.0, 0.0, 0.0), -1.0
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)
        self.scan_pub = self.create_publisher(PointCloud2, "/scan_cloud", qos_profile_sensor_data)
        self.imu_pub = self.create_publisher(Imu, "/imu/data", qos_profile_sensor_data)
        self.init_pub = self.create_publisher(PoseWithCovarianceStamped, "/initialpose", 10)
        self.goal_pub = self.create_publisher(PoseStamped, "/goal_pose", 10)
        self.create_subscription(Twist, "/cmd_vel", self.on_cmd, 10)
        self.create_subscription(String, "/ssp/goal", lambda m: self.answers.append(json.loads(m.data)), 10)
        self.create_subscription(String, "/ssp/localisation", self.on_fix, 10)
        self.create_subscription(String, "/ssp/follow", lambda m: self.follow.append(json.loads(m.data)), 10)
        self.create_subscription(OccupancyGrid, "/map", self.on_map, latched)
        self.create_subscription(PathMsg, "/ssp/plan", lambda m: self.plans.append(len(m.poses)), latched)
        self.create_subscription(TFMessage, "/tf", self.on_tf, 100)
        self.create_subscription(PointCloud2, "/ssp/scan_map", lambda m: self.scan_map.append((m.header.stamp.sec + m.header.stamp.nanosec * 1e-9, m.header.frame_id, m.width)), 20)
        self.answers, self.fixes, self.follow, self.plans, self.scan_map = [], [], [], [], []
        self.map_info, self.base_tf, self.speeds = None, [], []
        self.create_timer(0.1, self.step)

    # ------------------------------------------------------------------ simulator
    def on_cmd(self, msg) -> None:
        self.cmd, self.cmd_at = (msg.linear.x, msg.linear.y, msg.angular.z), time.time()

    def step(self) -> None:
        now = time.time()
        dt, self.wall = min(now - self.wall, 0.3), now
        cmd = self.cmd if now - self.cmd_at <= 0.5 else (0.0, 0.0, 0.0)
        self.speeds.append((now, math.hypot(cmd[0], cmd[1]), abs(cmd[2])))
        self.robot.move(*cmd)
        self.robot.advance(dt)
        for row in self.robot.imu():
            m = Imu()
            m.header.stamp, m.header.frame_id = stamp_of(row[0] + self.offset), "imu_link"
            m.orientation.x, m.orientation.y, m.orientation.z, m.orientation.w = (float(v) for v in row[1:5])
            m.angular_velocity.x, m.angular_velocity.y, m.angular_velocity.z = (float(v) for v in row[5:8])
            m.linear_acceleration.x, m.linear_acceleration.y, m.linear_acceleration.z = (float(v) for v in row[8:11])
            self.imu_pub.publish(m)
        xyz, t = self.robot.scan()
        cloud = np.zeros(len(xyz), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("timestamp", "<f8")])
        cloud["x"], cloud["y"], cloud["z"], cloud["timestamp"] = xyz[:, 0], xyz[:, 1], xyz[:, 2], t + self.offset
        m = PointCloud2()
        m.header.stamp, m.header.frame_id = stamp_of(float(t.min()) + self.offset), "lidar_link"
        m.height, m.width, m.point_step, m.row_step, m.is_dense, m.is_bigendian = 1, len(xyz), 20, 20 * len(xyz), True, False
        m.fields = [PointField(name="x", offset=0, datatype=PointField.FLOAT32, count=1), PointField(name="y", offset=4, datatype=PointField.FLOAT32, count=1),
                    PointField(name="z", offset=8, datatype=PointField.FLOAT32, count=1), PointField(name="timestamp", offset=12, datatype=PointField.FLOAT64, count=1)]
        m.data = cloud.tobytes()
        self.scan_pub.publish(m)

    def truth(self) -> tuple[float, float, float]:
        """The body centre where it really is, in the map frame."""
        x0, y0, yaw0 = taught_drive()[0]
        return self.robot.x - x0, self.robot.y - y0, self.robot.yaw - yaw0

    # ------------------------------------------------------------------ what comes back
    def on_fix(self, msg) -> None:
        self.fixes.append((time.time(), bool(json.loads(msg.data).get("valid"))))

    def on_map(self, msg) -> None:
        data = np.array(msg.data, dtype=np.int16)
        self.map_info = {"frame": msg.header.frame_id, "width": msg.info.width, "height": msg.info.height, "resolution": round(msg.info.resolution, 3),
                         "free": int((data == 0).sum()), "occupied": int((data == 100).sum()), "unknown": int((data == -1).sum())}

    def on_tf(self, msg) -> None:
        for t in msg.transforms:
            if t.child_frame_id == "base_link" and t.header.frame_id == "map":
                yaw = 2.0 * math.atan2(t.transform.rotation.z, t.transform.rotation.w)
                self.base_tf.append((t.transform.translation.x, t.transform.translation.y, yaw))

    # ------------------------------------------------------------------ operator
    def click_pose(self, x: float, y: float, yaw: float) -> None:
        m = PoseWithCovarianceStamped()
        m.header.stamp, m.header.frame_id = self.get_clock().now().to_msg(), "map"
        m.pose.pose.position.x, m.pose.pose.position.y = x, y
        m.pose.pose.orientation.z, m.pose.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        self.init_pub.publish(m)

    def click_goal(self, x: float, y: float, yaw: float = 0.0) -> None:
        m = PoseStamped()
        m.header.stamp, m.header.frame_id = self.get_clock().now().to_msg(), "map"
        m.pose.position.x, m.pose.position.y = x, y
        m.pose.orientation.z, m.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        self.goal_pub.publish(m)


def spin_until(node: Sim, condition, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end and rclpy.ok():
        rclpy.spin_once(node, timeout_sec=0.02)
        if condition():
            return True
    return bool(condition())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="where the operator's result goes")
    ap.add_argument("--sim-only", action="store_true", help="only the simulated robot, until Ctrl-C: somebody else clicks")
    a = ap.parse_args()
    if not a.sim_only and not a.out:
        ap.error("--out or --sim-only")
    rclpy.init()
    node = Sim()
    if a.sim_only:
        x, y, yaw = node.truth()
        print(f"simulated robot: body centre at ({x:.2f}, {y:.2f}) in the map, facing {math.degrees(yaw):.0f} deg; "
              "publishing /scan_cloud and /imu/data, moving by /cmd_vel. Ctrl-C to end.", flush=True)
        try:
            rclpy.spin(node)
        except KeyboardInterrupt:
            pass
        finally:
            x, y, yaw = node.truth()
            print(f"simulated robot ended at ({x:.2f}, {y:.2f}), facing {math.degrees(yaw):.0f} deg", flush=True)
        return 0
    out = {}
    valid_since = lambda t: [v for at, v in node.fixes if at >= t]
    try:
        # 1. The localiser was started with a wrong start pose: it must not find itself.
        spin_until(node, lambda: len(node.fixes) >= 3, 40.0)
        out["fixes_before_initialpose"] = {"n": len(node.fixes), "valid": sum(v for _, v in node.fixes)}
        # 2. "2D Pose Estimate": where the robot really stands.
        t_click = time.time()
        node.click_pose(-FORWARD, 0.0, 0.0)
        out["localised_after_initialpose"] = spin_until(node, lambda: sum(valid_since(t_click)[-5:]) >= 5, 60.0)
        out["no_motion_without_a_goal"] = max((v for _, v, w in node.speeds), default=0.0) == 0.0
        # 3. Goal 1: reachable.
        n = len(node.answers)
        node.click_goal(*GOAL_OK)
        spin_until(node, lambda: len(node.answers) > n, 10.0)
        out["goal_ok"] = node.answers[n] if len(node.answers) > n else None
        near = lambda: math.hypot(node.truth()[0] - GOAL_OK[0], node.truth()[1] - GOAL_OK[1]) < 0.25
        arrived = lambda: near() and bool(node.follow) and node.follow[-1].get("detail") == "the goal is reached"
        out["goal_ok_reached"] = spin_until(node, arrived, 60.0)
        out["truth_after_goal_ok"] = [round(v, 3) for v in node.truth()]
        out["top_speed_m_s"] = round(max((v for _, v, w in node.speeds), default=0.0), 3)
        out["top_turn_rad_s"] = round(max((w for _, v, w in node.speeds), default=0.0), 3)
        # 4. Goal 2: in an obstacle. Goal 3: too far. After each the robot must stand.
        for key, goal in (("goal_in_obstacle", GOAL_IN_OBSTACLE), ("goal_too_far", GOAL_TOO_FAR)):
            n, t0, before = len(node.answers), time.time(), node.truth()
            node.click_goal(*goal)
            spin_until(node, lambda: len(node.answers) > n, 10.0)
            spin_until(node, lambda: False, 2.0)
            out[key] = node.answers[n] if len(node.answers) > n else None
            out[key + "_moved_m"] = round(math.hypot(node.truth()[0] - before[0], node.truth()[1] - before[1]), 3)
            out[key + "_commanded"] = max((v + w for at, v, w in node.speeds if at >= t0 + 0.6), default=0.0)
        # 5. What RViz would show.
        out["map"] = node.map_info
        out["plans_poses"] = node.plans
        out["base_tf"] = {"n": len(node.base_tf), "last": [round(v, 3) for v in node.base_tf[-1]] if node.base_tf else None}
        stamps = sorted(t for t, _, _ in node.scan_map)        # the scans' own times: arrival times bunch up in this busy node
        out["scan_in_map"] = {"n": len(stamps), "frame": node.scan_map[-1][1] if node.scan_map else None,
                              "points": node.scan_map[-1][2] if node.scan_map else None,
                              "fastest_gap_s": round(min(np.diff(stamps)), 3) if len(stamps) > 1 else None}
    finally:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)
        node.destroy_node()
        rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

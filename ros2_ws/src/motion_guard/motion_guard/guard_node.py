"""ROS 2 node: sits between navigation and the robot and only lets safe commands through.

    /cmd_vel_nav  (navigation) --> [guard_node] --> /cmd_vel_safe --> [sport_bridge] --> robot
    /scan_cloud   (lidar)      -->      |
    /lowstate     (IMU, battery, motor temperatures)
    /safety/estop (Bool, latched until /safety/reset)
    /safety/person_detected (Bool, from the camera team)

All the decisions are in guard_core.py; this file only moves data in and out.
"""
import csv
from dataclasses import fields
import json
import math
import os
import time

from geometry_msgs.msg import Twist
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Imu, PointCloud2
from sensor_msgs_py.point_cloud2 import read_points_numpy
from std_msgs.msg import Bool, String
from std_srvs.srv import Trigger
import tf2_ros

from motion_guard.cloud_utils import quaternion_to_matrix, side_distances, transform_points
from motion_guard.guard_core import GuardConfig, Inputs, MotionGuard, tilt_from_quaternion, Velocity

PERSON_TIMEOUT = 1.0  # s: a "person seen" message older than this is forgotten


class GuardNode(Node):

    def __init__(self):
        super().__init__("motion_guard")

        # Every threshold of GuardConfig becomes a ROS parameter with the same name,
        # so it can be changed in config/guard.yaml without touching the code.
        config_values = {}
        for f in fields(GuardConfig):
            config_values[f.name] = self.declare_parameter(f.name, f.default).value
        self.guard = MotionGuard(GuardConfig(**config_values))

        # Robot body and lidar settings.
        self.half_length = self.declare_parameter("body_half_length", 0.60).value
        self.half_width = self.declare_parameter("body_half_width", 0.25).value
        self.z_min = self.declare_parameter("obstacle_z_min", -0.45).value
        self.z_max = self.declare_parameter("obstacle_z_max", 0.40).value
        self.margin = self.declare_parameter("corridor_margin", 0.15).value
        self.ignore_closest = self.declare_parameter("ignore_closest_points", 2).value
        self.base_frame = self.declare_parameter("base_frame", "base_link").value
        rate = self.declare_parameter("rate_hz", 20.0).value
        state_source = self.declare_parameter("state_source", "lowstate").value
        log_path = self.declare_parameter("event_log", "~/.ros/motion_guard_events.csv").value

        # Latest data, updated by the callbacks and read by the timer.
        self.inputs = Inputs(now=self.now())
        self.estop_pressed = False
        self.person_time = None
        self.lidar_note = "waiting for first cloud"
        self.lidar_rotation = None
        self.lidar_translation = None
        self.last_level = None

        # TF tells us where the lidar is mounted on the body.
        self.tf_buffer = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(self.tf_buffer, self)

        # Inputs.
        self.create_subscription(Twist, self.topic("cmd_in_topic", "/cmd_vel_nav"),
                                 self.on_cmd, 10)
        self.create_subscription(PointCloud2, self.topic("cloud_topic", "/scan_cloud"),
                                 self.on_cloud, qos_profile_sensor_data)
        self.create_subscription(Bool, "/safety/estop", self.on_estop, 10)
        self.create_subscription(Bool, "/safety/person_detected", self.on_person, 10)
        if state_source == "lowstate":
            # Only needed on the robot and in the simulator (Unitree message package).
            from unitree_go.msg import LowState
            self.create_subscription(LowState, self.topic("lowstate_topic", "/lowstate"),
                                     self.on_lowstate, qos_profile_sensor_data)
        elif state_source == "imu":
            # For replaying a rosbag of the sensor payload, which has no /lowstate.
            self.create_subscription(Imu, self.topic("imu_topic", "/imu/data"),
                                     self.on_imu, qos_profile_sensor_data)
        else:
            raise ValueError("state_source must be 'lowstate' or 'imu'")
        self.create_service(Trigger, "/safety/reset", self.on_reset)

        # Outputs.
        self.cmd_pub = self.create_publisher(Twist, self.topic("cmd_out_topic", "/cmd_vel_safe"), 10)
        self.status_pub = self.create_publisher(String, "/safety/status", 10)
        self.event_log = self.open_event_log(os.path.expanduser(log_path))

        self.create_timer(1.0 / rate, self.on_timer)
        self.get_logger().info(f"motion guard running at {rate:.0f} Hz, state from {state_source}")

    # ---------- helpers ----------

    def topic(self, name, default):
        return self.declare_parameter(name, default).value

    def now(self):
        """Node time in seconds (follows /clock when replaying a rosbag with use_sim_time)."""
        return self.get_clock().now().nanoseconds * 1e-9

    def open_event_log(self, path):
        """CSV with one row each time the safety level changes. Our evidence for the pitch."""
        if not path:
            return None
        os.makedirs(os.path.dirname(path), exist_ok=True)
        is_new = not os.path.exists(path)
        handle = open(path, "a", newline="")
        writer = csv.writer(handle)
        if is_new:
            writer.writerow(["wall_time", "level", "reasons", "front_m", "back_m", "left_m",
                             "right_m", "cmd_in", "cmd_out"])
        self.get_logger().info(f"safety events are logged to {path}")
        return handle, writer

    # ---------- callbacks ----------

    def on_cmd(self, msg: Twist):
        self.inputs.cmd = Velocity(msg.linear.x, msg.linear.y, msg.angular.z)
        self.inputs.cmd_time = self.now()

    def on_cloud(self, msg: PointCloud2):
        if not self.lidar_pose_known(msg.header.frame_id):
            return  # no fresh cloud -> the guard stops the robot with NO_LIDAR
        points = read_points_numpy(msg, field_names=("x", "y", "z"), skip_nans=True)
        if self.lidar_rotation is not None:
            points = transform_points(points, self.lidar_rotation, self.lidar_translation)
        self.inputs.distances = side_distances(points, self.half_length, self.half_width,
                                               self.z_min, self.z_max, self.margin,
                                               self.ignore_closest)
        self.inputs.cloud_time = self.now()
        self.lidar_note = f"{len(points)} points"

    def lidar_pose_known(self, cloud_frame):
        """Look up once where the lidar sits on the body (the mount does not move)."""
        if not self.base_frame or self.base_frame == cloud_frame:
            return True  # cloud is already in the body frame
        if self.lidar_rotation is not None:
            return True
        try:
            tf = self.tf_buffer.lookup_transform(self.base_frame, cloud_frame, rclpy.time.Time())
        except tf2_ros.TransformException as error:
            self.lidar_note = f"no TF {self.base_frame} <- {cloud_frame}: {error}"
            return False
        q, t = tf.transform.rotation, tf.transform.translation
        self.lidar_rotation = quaternion_to_matrix(q.x, q.y, q.z, q.w)
        self.lidar_translation = (t.x, t.y, t.z)
        self.get_logger().info(f"lidar frame '{cloud_frame}' found at "
                               f"x={t.x:.2f} y={t.y:.2f} z={t.z:.2f} in '{self.base_frame}'")
        return True

    def on_lowstate(self, msg):
        w, x, y, z = msg.imu_state.quaternion  # Unitree order: w, x, y, z
        self.inputs.tilt_deg = tilt_from_quaternion(w, x, y, z)
        soc = msg.bms_state.soc
        self.inputs.battery_pct = soc if soc > 0 else None  # 0 = not reported (simulator)
        self.inputs.max_motor_temp_c = max(m.temperature for m in msg.motor_state[:12])
        self.inputs.state_time = self.now()

    def on_imu(self, msg: Imu):
        q = msg.orientation  # ROS order: x, y, z, w
        self.inputs.tilt_deg = tilt_from_quaternion(q.w, q.x, q.y, q.z)
        self.inputs.state_time = self.now()

    def on_estop(self, msg: Bool):
        if msg.data and not self.estop_pressed:
            self.get_logger().error("E-STOP pressed: robot stopped until /safety/reset")
        self.estop_pressed = self.estop_pressed or msg.data  # latched: only reset clears it

    def on_person(self, msg: Bool):
        if msg.data:
            self.person_time = self.now()

    def on_reset(self, request, response):
        self.estop_pressed = False
        response.success = True
        response.message = "e-stop released"
        self.get_logger().warn("E-STOP released by /safety/reset")
        return response

    # ---------- main loop ----------

    def on_timer(self):
        now = self.now()
        self.inputs.now = now
        self.inputs.estop = self.estop_pressed
        self.inputs.person_detected = (self.person_time is not None
                                       and now - self.person_time <= PERSON_TIMEOUT)

        decision = self.guard.step(self.inputs)

        out = Twist()
        out.linear.x, out.linear.y, out.angular.z = decision.cmd.x, decision.cmd.y, decision.cmd.wz
        self.cmd_pub.publish(out)
        self.publish_status(decision)

        if decision.level != self.last_level:
            self.on_level_change(decision)
            self.last_level = decision.level

    def publish_status(self, decision):
        d = self.inputs.distances
        status = {
            "level": decision.level,
            "reasons": decision.reasons,
            "distances_m": None if d is None else {
                side: finite(getattr(d, side)) for side in ("front", "back", "left", "right")},
            "cmd_in": as_list(self.inputs.cmd),
            "cmd_out": as_list(decision.cmd),
            "tilt_deg": finite(self.inputs.tilt_deg),
            "battery_pct": self.inputs.battery_pct,
            "max_motor_temp_c": self.inputs.max_motor_temp_c,
            "person_detected": self.inputs.person_detected,
            "estop": self.estop_pressed,
            "lidar": self.lidar_note,
            "zones_m": {"stop": self.guard.config.stop_distance,
                        "slow": self.guard.config.slow_distance},
            "max_speed": [self.guard.config.max_vx, self.guard.config.max_vy,
                          self.guard.config.max_wz],
        }
        self.status_pub.publish(String(data=json.dumps(status)))

    def on_level_change(self, decision):
        text = f"{decision.level}: {', '.join(decision.reasons) or 'all clear'}"
        if decision.level == "STOP":
            self.get_logger().warn(text)
        else:
            self.get_logger().info(text)
        if self.event_log:
            handle, writer = self.event_log
            d = self.inputs.distances
            sides = ["", "", "", ""] if d is None else [
                finite(d.front), finite(d.back), finite(d.left), finite(d.right)]
            writer.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), decision.level,
                             "; ".join(decision.reasons), *sides,
                             as_list(self.inputs.cmd), as_list(decision.cmd)])
            handle.flush()


def finite(value):
    """Round for display; inf (nothing seen) becomes None so the JSON stays valid."""
    if value is None or math.isinf(value):
        return None
    return round(value, 2)


def as_list(v):
    return None if v is None else [round(v.x, 2), round(v.y, 2), round(v.wz, 2)]


def main():
    rclpy.init()
    node = GuardNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass  # sport_bridge stops the robot when our commands stop coming
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()

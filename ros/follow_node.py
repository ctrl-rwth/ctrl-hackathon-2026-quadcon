#!/usr/bin/env python3
"""ROS 2 node: velocity commands along the taught route of a map. DRY RUN unless armed.

    python3 ros/follow_node.py --map <map folder>           # dry run: publishes on /ssp/cmd_vel_dry only
    python3 ros/follow_node.py --map <map folder> --arm     # real output; refuses to start unless
                                                            # ros.command_topic is set in the settings file

Dry run is the default and needs nothing: the commands the stack WOULD send go to
/ssp/cmd_vel_dry (geometry_msgs/Twist), which nothing on the robot listens to, so that they
can be recorded and looked at while a person drives. Real output needs BOTH the --arm flag
AND the name of the robot's command topic in the settings file (`ros.command_topic`,
geometry_msgs/Twist). With --arm and no name the node prints why and exits with code 2
before anything is started. Armed, every command is also copied to /ssp/cmd_vel_dry.

Subscribes
    /ssp/pose           geometry_msgs/PoseStamped from ros/localize_node.py (valid fixes only)
    /ssp/localisation   std_msgs/String: only used to say WHY there is no pose
    scan_topic          sensor_msgs/PointCloud2: the stop zone
Publishes, at ros.command_rate_hz
    /ssp/cmd_vel_dry or ros.command_topic   geometry_msgs/Twist: linear.x forward, linear.y to the left (m/s), angular.z (rad/s), body frame
    /ssp/follow                             std_msgs/String, JSON: the command, the goal, and why the command is zero if it is
and writes every line of /ssp/follow to --log.

What it computes is ros/core.FollowCore, i.e. ssp/follow.py along the taught waypoints; the
reasons for a zero command are listed there. On top, as on every base adapter, the command
passes ssp.interfaces.Watchdog: clipped to the hard limits, and zero if it was not renewed
within 0.5 s. On Ctrl-C a zero command is published before the node goes.

How to stop the robot: Ctrl-C here (zero command, then nothing), and ALWAYS the robot's own
remote control, which must be in the supervisor's hand. This node is not a safety system.

The clock: the age of a pose is the node's clock minus the pose's stamp, so both must be on
the same clock. On the robot they are (the drivers stamp with system time). Replaying a bag:
`ros2 bag play <bag> --clock` and `--ros-args -p use_sim_time:=true` here; without that every
pose looks hours old and the command stays zero ("stale pose"), which is the safe side.

Does not talk to the robot itself: armed towards /cmd_vel, ros/unitree_bridge.py turns the
commands into the B2's Move and StopMove requests (config/nav.b2.yaml).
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

from ros import core  # noqa: E402
from ssp import navconfig  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--map", required=True, help="folder written by tools/build_map.py")
    ap.add_argument("--config", help="settings file (default: config/nav.yaml)")
    ap.add_argument("--arm", action="store_true", help="publish on the robot's command topic (needs ros.command_topic in the settings)")
    ap.add_argument("--ahead", type=float, help="first test: one goal this many metres straight ahead of where the robot stands, "
                                                "instead of the taught route (at most 3)")
    ap.add_argument("--click", action="store_true", help="goals come from /goal_pose (RViz's \"2D Goal Pose\") instead of the taught "
                                                         "route: no goal, no motion; a new goal replaces the old one")
    ap.add_argument("--log", help="where the per-command lines go (default: ssp_follow_<time>.jsonl)")
    a, ros_args = ap.parse_known_args()
    settings = navconfig.load(a.config)
    cfg = navconfig.section(settings, "ros", core.RosConfig)
    try:
        topic = core.command_topic(cfg, a.arm)             # before anything of ROS is touched
    except core.NotArmed as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    if a.click and a.ahead is not None:
        print("REFUSED: --click and --ahead are two different sources of goals. Nothing was started.", file=sys.stderr)
        return 2
    if a.ahead is not None and not 0.2 <= a.ahead <= 3.0:
        print("REFUSED: --ahead takes 0.2 to 3 metres. Nothing was started.", file=sys.stderr)
        return 2
    if a.arm and "unitree" in settings:                    # the commands go through ros/unitree_bridge.py: never plan faster than it lets through
        from ros.unitree_adapter import BridgeConfig
        over = core.check_follower_within_bridge(cfg, navconfig.section(settings, "unitree", BridgeConfig))
        if over:
            print(f"REFUSED: the follower's speed limits exceed the bridge's caps: {over}. Nothing was started.", file=sys.stderr)
            return 2

    import numpy as np
    import rclpy
    from geometry_msgs.msg import PoseStamped, Twist
    from rclpy.executors import ExternalShutdownException
    from rclpy.node import Node
    from nav_msgs.msg import Path as PathMsg
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
    from sensor_msgs.msg import PointCloud2
    from std_msgs.msg import String

    from ssp.bagio import cloud_array
    from ssp.interfaces import Watchdog

    seconds = lambda stamp: stamp.sec + stamp.nanosec * 1e-9

    class FollowNode(Node):
        def __init__(self):
            super().__init__("ssp_follow")
            self.core = core.FollowCore(a.map, settings, cfg.limits, ahead_m=a.ahead, click=a.click)
            self.armed = a.arm
            self.watchdog = Watchdog(cfg.limits, clock=self.now)
            self.log_file = open(a.log or f"ssp_follow_{time.strftime('%Y%m%d_%H%M%S')}.jsonl", "a", encoding="utf-8")
            self.dry_pub = self.create_publisher(Twist, core.DRY_TOPIC, 10)
            self.real_pub = self.create_publisher(Twist, topic, 10) if self.armed else None
            self.state_pub = self.create_publisher(String, cfg.follow_topic, 10)
            self.create_subscription(PoseStamped, cfg.pose_topic, self.on_pose, 10)
            self.create_subscription(String, cfg.state_topic, self.on_state, 10)
            self.create_subscription(PointCloud2, cfg.scan_topic, self.on_scan, QoSProfile(depth=1, reliability=qos_profile_sensor_data.reliability))
            if a.click:
                latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)
                self.plan_pub = self.create_publisher(PathMsg, cfg.plan_topic, latched)
                self.goal_pub = self.create_publisher(String, cfg.goal_state_topic, 10)
                self.create_subscription(PoseStamped, cfg.goal_topic, self.on_goal, 10)
            self.create_timer(1.0 / cfg.command_rate_hz, self.on_timer)
            self.ticks = 0
            mode = f"ARMED: commands go to {topic}" if self.armed else f"DRY RUN: commands go to {core.DRY_TOPIC} only"
            route = (f"goals from {cfg.goal_topic}, none yet: the robot stands" if a.click else
                     f"one goal {a.ahead:.1f} m straight ahead, planned at the first valid pose" if a.ahead is not None else
                     f"{len(self.core.route)} waypoints from {a.map}")
            self.get_logger().warning(f"{mode}. Route: {route}. "
                                      f"Speed limits: {self.core.follower.max_vx:.2f}, {self.core.follower.max_vy:.2f} m/s, {self.core.follower.max_wz:.2f} rad/s.")

        def now(self) -> float:
            return self.get_clock().now().nanoseconds * 1e-9

        def on_pose(self, msg) -> None:
            q = msg.pose.orientation
            yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
            self.core.on_pose(seconds(msg.header.stamp), msg.pose.position.x, msg.pose.position.y, yaw, True)

        def on_goal(self, msg) -> None:
            """A goal clicked in RViz: planned at once, accepted or refused, and the answer published."""
            if msg.header.frame_id not in ("", cfg.map_frame):
                ok, why = False, f"goal in frame '{msg.header.frame_id}' refused: it must be given in '{cfg.map_frame}'"
                self.core.route, self.core.goals, self.core.plan_points, self.core.plan_why = [], [], [], why      # the old goal is dropped too
            else:
                q = msg.pose.orientation
                yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
                ok, why = self.core.set_goal(msg.pose.position.x, msg.pose.position.y, yaw, self.now())
            path = PathMsg()                                # an empty path wipes the old plan from the screen
            path.header.stamp, path.header.frame_id = self.get_clock().now().to_msg(), cfg.map_frame
            for x, y in self.core.plan_points:
                pose = PoseStamped()
                pose.header = path.header
                pose.pose.position.x, pose.pose.position.y, pose.pose.orientation.w = float(x), float(y), 1.0
                path.poses.append(pose)
            self.plan_pub.publish(path)
            line = json.dumps({"t": round(self.now(), 3), "accepted": ok, "why": why,
                               "goal": [round(msg.pose.position.x, 3), round(msg.pose.position.y, 3)], "waypoints": len(self.core.route)})
            self.goal_pub.publish(String(data=line))
            self.log_file.write(line + "\n")
            self.log_file.flush()
            if ok:
                self.get_logger().info(why)
            else:
                self.get_logger().warning(why)

        def on_state(self, msg) -> None:
            try:
                state = json.loads(msg.data)
            except ValueError:
                return
            if not state.get("valid", True):               # the localiser says it does not know: stop now, do not wait for the pose to grow old
                self.core.valid, self.core.why = False, state.get("why", "")

        def on_scan(self, msg) -> None:
            xyz, t = core.scan_points(cloud_array(msg), seconds(msg.header.stamp))
            self.core.on_scan(float(t.max()) if len(t) else seconds(msg.header.stamp), xyz)

        def publish(self, vx: float, vy: float, wz: float) -> None:
            twist = Twist()
            twist.linear.x, twist.linear.y, twist.angular.z = float(vx), float(vy), float(wz)
            self.dry_pub.publish(twist)
            if self.real_pub is not None:
                self.real_pub.publish(twist)

        def on_timer(self) -> None:
            now = self.now()
            cmd = self.core.tick(now)
            self.watchdog.set(cmd.vx, cmd.vy, cmd.wz)
            sent = self.watchdog.command()
            self.publish(*sent)
            line = json.dumps(self.core.state(now, cmd, sent, self.armed))
            self.state_pub.publish(String(data=line))
            self.log_file.write(line + "\n")
            self.ticks += 1
            if self.ticks % int(max(1, 2 * cfg.command_rate_hz)) == 0:
                self.log_file.flush()
                self.get_logger().info(f"waypoint {min(self.core.index + 1, len(self.core.route))}/{len(self.core.route)}: "
                                       f"v = ({sent[0]:+.2f}, {sent[1]:+.2f}) m/s, w = {sent[2]:+.2f} rad/s"
                                       + (f"; ZERO because: {cmd.detail or cmd.stop}" if cmd.stop else "")
                                       + (f"; holding translation: {cmd.held}" if cmd.held and not cmd.stop else "")
                                       + (f"; {cmd.slowed}" if getattr(cmd, "slowed", "") and not cmd.stop else ""))

    core.init_ros(rclpy, ros_args)
    node = FollowNode()
    try:
        core.spin(rclpy, node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        try:                                               # the last word is: stand
            for _ in range(3):                             # more than once: the first may still be on its way when the node goes
                node.publish(0.0, 0.0, 0.0)
                time.sleep(0.05)
            last = "the last command sent was zero"
        except Exception as e:
            last = (f"COULD NOT send a last zero command ({type(e).__name__}: {e}): "
                    "the base has to stop by itself when commands stop coming")
        print(f"ssp_follow: {last}; {node.core.reached} of {len(node.core.route)} waypoints reached; "
              f"{len(node.core.events)} stops or skips logged", flush=True)
        node.log_file.close()
        core.shutdown(rclpy, node)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

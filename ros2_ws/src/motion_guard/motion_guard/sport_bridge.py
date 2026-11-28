"""ROS 2 node: the ONLY node allowed to send walking commands to the Unitree B2.

    /cmd_vel_safe (Twist, from guard_node) --> [sport_bridge] --> /api/sport/request (B2)

It speaks the B2 sport service like Unitree's SportClient does
(unitree_sdk2_python/unitree_sdk2py/b2/sport/sport_api.py):
    Move     api_id 1008, parameter {"x": vx, "y": vy, "z": vyaw}
    StopMove api_id 1003, parameter {}

Safety on the last hop:
  * dry_run (default True): only logs what it would send. Set False to really drive.
  * If /cmd_vel_safe goes silent (guard crashed, cable, Wi-Fi), the robot is stopped.
  * When idle it sends nothing, so the Unitree remote control keeps working.
"""
import json
import signal
import time

from geometry_msgs.msg import Twist
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.signals import SignalHandlerOptions
from unitree_api.msg import Request

API_ID_STOPMOVE = 1003
API_ID_MOVE = 1008
STOP_BURST = 10  # after a stop, repeat "speed 0" for this many cycles to be sure it arrives


class SportBridge(Node):

    def __init__(self):
        super().__init__("sport_bridge")
        self.dry_run = self.declare_parameter("dry_run", True).value
        self.timeout = self.declare_parameter("cmd_timeout", 0.3).value
        rate = self.declare_parameter("rate_hz", 20.0).value
        cmd_topic = self.declare_parameter("cmd_topic", "/cmd_vel_safe").value

        self.last_cmd = Twist()
        self.last_time = None
        self.stop_cycles_left = 0

        self.create_subscription(Twist, cmd_topic, self.on_cmd, 10)
        self.pub = self.create_publisher(Request, "/api/sport/request", 10)
        self.create_timer(1.0 / rate, self.on_timer)

        mode = "DRY RUN (nothing is sent)" if self.dry_run else "LIVE: the robot will move"
        self.get_logger().warn(f"sport bridge started, {mode}")

    def on_cmd(self, msg: Twist):
        self.last_cmd = msg
        self.last_time = time.monotonic()  # wall clock: a frozen guard must stop the robot

    def on_timer(self):
        fresh = self.last_time is not None and time.monotonic() - self.last_time <= self.timeout
        vx, vy, wz = 0.0, 0.0, 0.0
        if fresh:
            vx, vy, wz = self.last_cmd.linear.x, self.last_cmd.linear.y, self.last_cmd.angular.z

        if vx != 0.0 or vy != 0.0 or wz != 0.0:
            self.send(API_ID_MOVE, {"x": vx, "y": vy, "z": wz})
            self.stop_cycles_left = STOP_BURST
        elif self.stop_cycles_left > 0:
            if self.stop_cycles_left == STOP_BURST:
                reason = "zero command" if fresh else "no command from the guard"
                self.get_logger().info(f"stopping robot ({reason})")
                self.send(API_ID_STOPMOVE, {})
            self.send(API_ID_MOVE, {"x": 0.0, "y": 0.0, "z": 0.0})
            self.stop_cycles_left -= 1
        # else: robot already stopped, stay silent so the remote control works

    def send(self, api_id, parameter):
        if self.dry_run:
            self.get_logger().info(f"[dry run] api {api_id} {parameter}",
                                   throttle_duration_sec=1.0)
            return
        msg = Request()
        msg.header.identity.id = time.monotonic_ns()  # unique request id
        msg.header.identity.api_id = api_id
        msg.header.policy.noreply = api_id == API_ID_MOVE  # same as Unitree's SportClient
        msg.parameter = json.dumps(parameter)
        self.pub.publish(msg)


def stop_signal(signum, frame):
    raise KeyboardInterrupt  # leave rclpy.spin() and run the "finally" below


def main():
    # We handle Ctrl-C (SIGINT) and kill (SIGTERM, e.g. from ros2 launch) ourselves, so ROS is
    # still running when we send the last "stop" to the robot.
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    signal.signal(signal.SIGINT, stop_signal)
    signal.signal(signal.SIGTERM, stop_signal)
    node = SportBridge()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if rclpy.ok():
            node.get_logger().warn("shutting down: stopping the robot")
            node.send(API_ID_STOPMOVE, {})
            node.send(API_ID_MOVE, {"x": 0.0, "y": 0.0, "z": 0.0})
            time.sleep(0.2)  # give DDS time to deliver before we disappear
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()

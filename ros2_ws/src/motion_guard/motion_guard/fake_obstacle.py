"""Test tool: publishes a fake lidar cloud with a wall in front of the robot.

Lets you test the guard in the simulator (which has no lidar) or on a desk:

    ros2 run motion_guard fake_obstacle --ros-args -p wall_distance:=1.0
    ros2 param set /fake_obstacle wall_distance 0.3      # move the wall, live

With follow_robot:=true the wall gets closer when the robot "walks" (it reads /cmd_vel_safe),
as if the robot really walked towards it. The simulated B2 cannot walk, so this is how we see
the guard slow down and stop the robot in a closed loop.

wall_distance is measured from the body's front edge, like the guard does.
"""
import numpy as np
from geometry_msgs.msg import Twist
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py.point_cloud2 import create_cloud_xyz32
from std_msgs.msg import Header

PERIOD = 0.1  # s, 10 Hz like a real lidar


def wall_cloud(distance, half_length, stamp, frame_id):
    """A 2 m wide, 1 m high wall of points every 5 cm, `distance` m in front of the body edge."""
    ys, zs = np.meshgrid(np.arange(-1.0, 1.0, 0.05), np.arange(-0.5, 0.5, 0.05))
    xs = np.full(ys.size, half_length + distance)
    points = np.column_stack([xs, ys.ravel(), zs.ravel()])
    return create_cloud_xyz32(Header(stamp=stamp, frame_id=frame_id), points.tolist())


class FakeObstacle(Node):

    def __init__(self):
        super().__init__("fake_obstacle")
        self.declare_parameter("wall_distance", 1.0)     # m from the body front edge
        self.declare_parameter("follow_robot", False)    # True: wall moves with /cmd_vel_safe
        self.declare_parameter("body_half_length", 0.60)  # same as the guard's setting
        self.declare_parameter("frame_id", "base_link")

        self.distance = self.get_parameter("wall_distance").value
        self.last_param = self.distance
        self.robot_speed = 0.0

        self.create_subscription(Twist, "/cmd_vel_safe", self.on_cmd, 10)
        self.pub = self.create_publisher(PointCloud2, "/scan_cloud", 10)
        self.create_timer(PERIOD, self.on_timer)

    def on_cmd(self, msg: Twist):
        self.robot_speed = msg.linear.x

    def on_timer(self):
        # Someone changed wall_distance with "ros2 param set": jump there.
        param = self.get_parameter("wall_distance").value
        if param != self.last_param:
            self.distance = self.last_param = param
        # Robot walks forward at robot_speed: the wall comes closer by speed * time.
        if self.get_parameter("follow_robot").value:
            self.distance = max(0.0, self.distance - self.robot_speed * PERIOD)

        self.pub.publish(wall_cloud(self.distance,
                                    self.get_parameter("body_half_length").value,
                                    self.get_clock().now().to_msg(),
                                    self.get_parameter("frame_id").value))


def main():
    rclpy.init()
    try:
        rclpy.spin(FakeObstacle())
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()

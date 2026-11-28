"""Test tool: publishes a fake lidar cloud with a wall in front of the robot.

Lets you test the guard in the simulator (which has no lidar) or on a desk:

    ros2 run motion_guard fake_obstacle --ros-args -p wall_distance:=1.0
    ros2 param set /fake_obstacle wall_distance 0.3      # move the wall closer, live

wall_distance is measured from the body's front edge, like the guard does.
"""
import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py.point_cloud2 import create_cloud_xyz32
from std_msgs.msg import Header


class FakeObstacle(Node):

    def __init__(self):
        super().__init__("fake_obstacle")
        self.declare_parameter("wall_distance", 1.0)     # m from the body front edge
        self.declare_parameter("body_half_length", 0.60)  # same as the guard's setting
        self.declare_parameter("frame_id", "base_link")
        self.pub = self.create_publisher(PointCloud2, "/scan_cloud", 10)
        self.create_timer(0.1, self.on_timer)  # 10 Hz like a real lidar

    def on_timer(self):
        distance = self.get_parameter("wall_distance").value
        half_length = self.get_parameter("body_half_length").value
        # A 2 m wide, 1 m high wall made of points every 5 cm.
        ys, zs = np.meshgrid(np.arange(-1.0, 1.0, 0.05), np.arange(-0.5, 0.5, 0.05))
        xs = np.full(ys.size, half_length + distance)
        points = np.column_stack([xs, ys.ravel(), zs.ravel()])

        header = Header(stamp=self.get_clock().now().to_msg(),
                        frame_id=self.get_parameter("frame_id").value)
        self.pub.publish(create_cloud_xyz32(header, points.tolist()))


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

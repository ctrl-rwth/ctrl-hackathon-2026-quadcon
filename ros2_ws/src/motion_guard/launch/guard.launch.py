"""Starts the safety layer: guard_node + sport_bridge (+ an optional fake wall for tests).

    ros2 launch motion_guard guard.launch.py                     # dry run, nothing reaches the robot
    ros2 launch motion_guard guard.launch.py drive:=true         # really drive the B2
    ros2 launch motion_guard guard.launch.py fake_obstacle:=true # simulator test with a fake wall
    ros2 launch motion_guard guard.launch.py demo:=true          # wall demo (watch: guard_view)
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration, NotSubstitution, OrSubstitution
from launch_ros.actions import Node


def generate_launch_description():
    default_params = os.path.join(get_package_share_directory("motion_guard"),
                                  "config", "guard.yaml")
    params = LaunchConfiguration("params_file")
    drive = LaunchConfiguration("drive")
    demo = LaunchConfiguration("demo")
    # The demo feeds a FAKE lidar: never let it drive the real robot.
    dry_run = OrSubstitution(NotSubstitution(drive), demo)

    return LaunchDescription([
        DeclareLaunchArgument("params_file", default_value=default_params),
        DeclareLaunchArgument("drive", default_value="false",
                              description="true = send commands to the robot"),
        DeclareLaunchArgument("fake_obstacle", default_value="false",
                              description="true = publish a fake wall on /scan_cloud"),
        DeclareLaunchArgument("demo", default_value="false",
                              description="true = play the wall demo (forces dry run)"),
        # (arguments must be declared above the nodes that use them)

        Node(package="motion_guard", executable="guard_node", name="motion_guard",
             parameters=[params], output="screen"),
        Node(package="motion_guard", executable="sport_bridge", name="sport_bridge",
             parameters=[params, {"dry_run": dry_run}], output="screen"),
        Node(package="motion_guard", executable="fake_obstacle", name="fake_obstacle",
             condition=IfCondition(LaunchConfiguration("fake_obstacle")), output="screen"),
        Node(package="motion_guard", executable="demo_wall", name="demo_wall",
             condition=IfCondition(demo), output="screen"),
    ])

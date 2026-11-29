"""First closed-loop test on the B2: localiser -> planner + follower -> /cmd_vel -> bridge.

    ros2 launch ros/first_waypoint.launch.py map:=out/bag/map_drive/map                  # SHADOW: the bridge sends nothing
    ros2 launch ros/first_waypoint.launch.py map:=out/bag/map_drive/map enable:=true     # the robot walks

One goal `ahead` metres (default 2) straight ahead of where the robot stands when the first
valid pose arrives. The way is planned on the map's grid; the follower walks it and stops for
anything in its stop zone; the bridge clips to its caps and turns every stop into StopMove.

    localize_node   /scan_cloud, /imu/data -> /ssp/pose
    follow_node     --arm --ahead: /ssp/pose, /scan_cloud -> /cmd_vel   (armed towards the bridge, not the robot)
    unitree_bridge  /cmd_vel -> /api/sport/request, only with enable:=true

Ctrl-C ends all three; the bridge sends StopMove before it goes. The settings file must be
config/nav.b2.yaml or a copy: the follower's limits in it are checked against the bridge's caps.
"""
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess
from launch.conditions import IfCondition, UnlessCondition
from launch.substitutions import LaunchConfiguration

ROOT = Path(__file__).resolve().parent.parent


def generate_launch_description():
    config, map_dir, ahead, enable = (LaunchConfiguration(n) for n in ("config", "map", "ahead", "enable"))
    node = lambda script, *args, **kw: ExecuteProcess(cmd=["python3", str(ROOT / "ros" / script), *args], cwd=str(ROOT),
                                                      output="screen", sigterm_timeout="8", sigkill_timeout="8", **kw)
    return LaunchDescription([
        DeclareLaunchArgument("map", description="map folder written by tools/build_map.py"),
        DeclareLaunchArgument("config", default_value=str(ROOT / "config" / "nav.b2.yaml")),
        DeclareLaunchArgument("ahead", default_value="2.0", description="metres straight ahead"),
        DeclareLaunchArgument("enable", default_value="false", description="true: the bridge really sends requests to the robot"),
        node("frames_node.py", "--config", config),
        node("localize_node.py", "--map", map_dir, "--config", config),
        node("follow_node.py", "--map", map_dir, "--config", config, "--arm", "--ahead", ahead),
        node("unitree_bridge.py", "--config", config, "--enable", condition=IfCondition(enable)),
        node("unitree_bridge.py", "--config", config, condition=UnlessCondition(enable)),
    ])

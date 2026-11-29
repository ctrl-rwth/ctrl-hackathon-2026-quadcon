"""Click-to-go: RViz's two tools drive the stack. localiser -> planner + follower -> /cmd_vel -> bridge.

    ros2 launch ros/click_to_go.launch.py map:=out/bag/room_map/map                # SHADOW: the bridge sends nothing
    ros2 launch ros/click_to_go.launch.py map:=out/bag/room_map/map enable:=true   # the robot walks to what is clicked
    ros2 launch ros/click_to_go.launch.py map:=... rviz:=false                     # on the robot; RViz on a laptop:
                                                                                   #   rviz2 -d ros/click_to_go.rviz

In RViz (fixed frame map): "2D Pose Estimate" where the robot stands and faces, then "2D Goal
Pose" where it shall go. No goal, no motion. A goal that is in an obstacle, in a place never
seen, further than 6 m or without a way is refused; the follower's log and /ssp/goal say why,
and the robot stands. A new goal replaces the old one.

    localize_node   /scan_cloud, /imu/data, /initialpose -> /ssp/pose, TF map -> base_link, /map, /ssp/scan_map
    follow_node     --arm --click: /goal_pose, /ssp/pose, /scan_cloud -> /cmd_vel, /ssp/plan, /ssp/goal
    unitree_bridge  /cmd_vel -> /api/sport/request, only with enable:=true; its caps are the speed limits

Ctrl-C ends everything; the bridge sends StopMove before it goes.
"""
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess
from launch.conditions import IfCondition, UnlessCondition
from launch.substitutions import LaunchConfiguration

ROOT = Path(__file__).resolve().parent.parent


def generate_launch_description():
    config, map_dir, enable, rviz = (LaunchConfiguration(n) for n in ("config", "map", "enable", "rviz"))
    node = lambda script, *args, **kw: ExecuteProcess(cmd=["python3", str(ROOT / "ros" / script), *args], cwd=str(ROOT),
                                                      output="screen", sigterm_timeout="8", sigkill_timeout="8", **kw)
    return LaunchDescription([
        DeclareLaunchArgument("map", description="map folder written by tools/build_map.py"),
        DeclareLaunchArgument("config", default_value=str(ROOT / "config" / "nav.b2.yaml")),
        DeclareLaunchArgument("enable", default_value="false", description="true: the bridge really sends requests to the robot"),
        DeclareLaunchArgument("rviz", default_value="true", description="false: do not open RViz here"),
        node("localize_node.py", "--map", map_dir, "--config", config),
        node("follow_node.py", "--map", map_dir, "--config", config, "--arm", "--click"),
        node("unitree_bridge.py", "--config", config, "--enable", condition=IfCondition(enable)),
        node("unitree_bridge.py", "--config", config, condition=UnlessCondition(enable)),
        ExecuteProcess(cmd=["rviz2", "-d", str(ROOT / "ros" / "click_to_go.rviz")], output="log", condition=IfCondition(rviz)),
    ])

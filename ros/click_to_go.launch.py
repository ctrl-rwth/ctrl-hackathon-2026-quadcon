"""Click-to-go: RViz's two tools drive the stack. localiser -> planner + follower -> /cmd_vel -> bridge.

    ros2 launch ros/click_to_go.launch.py map:=out/bag/room_map/map                # SHADOW: the bridge sends nothing
    ros2 launch ros/click_to_go.launch.py map:=out/bag/room_map/map enable:=true   # the robot walks to what is clicked
    ros2 launch ros/click_to_go.launch.py map:=... rviz:=false                     # on the robot; RViz on a laptop:
                                                                                   #   rviz2 -d ros/ssp.rviz

In RViz (fixed frame map): "2D Pose Estimate" where the robot stands and faces, then "2D Goal
Pose" where it shall go. No goal, no motion. A goal that is in an obstacle, in a place never
seen, further than 6 m or without a way is refused; the follower's log and /ssp/goal say why,
and the robot stands. A new goal replaces the old one.

    frames_node     /tf_static: base_link -> lidar_link -> head_link, base_link -> imu_link; /ssp/footprint, /ssp/ladders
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
    config, map_dir, enable, rviz, tf, tf_static, records = (LaunchConfiguration(n) for n in (
        "config", "map", "enable", "rviz", "tf_topic", "tf_static_topic", "records"))
    own_tf = ["--ros-args", "-r", ["/tf:=", tf], "-r", ["/tf_static:=", tf_static]]      # no change with the default names
    node = lambda script, *args, **kw: ExecuteProcess(cmd=["python3", str(ROOT / "ros" / script), *args], cwd=str(ROOT),
                                                      output="screen", sigterm_timeout="8", sigkill_timeout="8", **kw)
    return LaunchDescription([
        DeclareLaunchArgument("map", description="map folder written by tools/build_map.py"),
        DeclareLaunchArgument("config", default_value=str(ROOT / "config" / "nav.b2.yaml")),
        DeclareLaunchArgument("enable", default_value="false", description="true: the bridge really sends requests to the robot"),
        DeclareLaunchArgument("rviz", default_value="true", description="false: do not open RViz here"),
        DeclareLaunchArgument("tf_topic", default_value="/tf", description="/ssp/tf keeps our tree apart from the Xsens driver's world -> imu_link (HANDOVER.md, One TF tree)"),
        DeclareLaunchArgument("tf_static_topic", default_value="/tf_static", description="/ssp/tf_static with tf_topic:=/ssp/tf"),
        DeclareLaunchArgument("records", default_value="", description="records.json of a walk-by: its ladders are drawn in RViz"),
        node("frames_node.py", "--config", config, "--tf-static-topic", tf_static, "--records", records),
        node("localize_node.py", "--map", map_dir, "--config", config, *own_tf),
        node("follow_node.py", "--map", map_dir, "--config", config, "--arm", "--click"),
        node("unitree_bridge.py", "--config", config, "--enable", condition=IfCondition(enable)),
        node("unitree_bridge.py", "--config", config, condition=UnlessCondition(enable)),
        ExecuteProcess(cmd=["rviz2", "-d", str(ROOT / "ros" / "ssp.rviz"), *own_tf], output="log", condition=IfCondition(rviz)),
    ])

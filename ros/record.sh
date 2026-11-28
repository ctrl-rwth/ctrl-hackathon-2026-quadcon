#!/usr/bin/env bash
# One recording of a run: the sensors, what our nodes say, and the robot's own state.
#     ros/record.sh [output folder]
# Sensor topic names are those of the organisers' bag (config/bag.yaml); the Unitree topics come
# from ros/unitree_topics.txt (not confirmed, see there). Stop with Ctrl-C. Send the folder back.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec ros2 bag record -o "${1:-ssp_run_$(date +%Y%m%d_%H%M%S)}" /scan_cloud /imu/data /camera_depth/head/color/image_raw /camera_depth/head/color/camera_info /camera_depth/head/depth/image_rect_raw /camera_depth/head/depth/camera_info /camera_depth/head/extrinsics/depth_to_color /tf /tf_static /ssp/pose /ssp/localisation /ssp/follow /ssp/cmd_vel_dry $(grep -v '^[[:space:]]*#' "$HERE/unitree_topics.txt" | grep -v '^[[:space:]]*$' | tr '\n' ' ')

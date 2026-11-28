#!/usr/bin/env bash
# One recording of a run: the sensors, what our nodes say, and the robot's own state.
#     ros/record.sh [output folder]
#     ros/record.sh --unitree-only [output folder]     # on purpose without sensors (robot shell, domain 0)
# Sensor topic names are those of the organisers' bag (config/bag.yaml); the Unitree topics come
# from ros/unitree_topics.txt (not confirmed, see there). Stop with Ctrl-C. Send the folder back.
#
# It refuses to start when /scan_cloud is not visible. Reason: on 28 Nov it was started in the
# domain-0 shell, where only the Unitree topics exist, and wrote a bag without LiDAR, camera or IMU;
# `ros2 bag record` does not complain about topics that never arrive. The sensors are on
# ROS_DOMAIN_ID 1 (source ros/env_sensors.sh), see HANDOVER.md, "Two ROS domains".
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SENSORS="/scan_cloud /imu/data /camera_depth/head/color/image_raw /camera_depth/head/color/camera_info /camera_depth/head/depth/image_rect_raw /camera_depth/head/depth/camera_info /camera_depth/head/extrinsics/depth_to_color /tf /tf_static"
OURS="/ssp/pose /ssp/localisation /ssp/follow /ssp/cmd_vel_dry"
UNITREE="$(grep -v '^[[:space:]]*#' "$HERE/unitree_topics.txt" | grep -v '^[[:space:]]*$' | tr '\n' ' ')"

unitree_only=0
if [ "${1:-}" = "--unitree-only" ]; then unitree_only=1; shift; fi

# What this shell can see. --no-daemon: a daemon started in another domain would answer for that domain.
visible="$(timeout 20 ros2 topic list --no-daemon 2>/dev/null || true)"
has() { printf '%s\n' "$visible" | grep -qx "$1"; }

if [ "$unitree_only" = 1 ]; then
    echo "record.sh: --unitree-only: recording the robot's own topics, NO sensors." >&2
    exec ros2 bag record -o "${1:-ssp_unitree_$(date +%Y%m%d_%H%M%S)}" $OURS $UNITREE
fi

if ! has /scan_cloud; then
    {
        echo "record.sh: /scan_cloud is not visible in this shell: not recording."
        echo "  ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-0 (unset)}  RMW_IMPLEMENTATION=${RMW_IMPLEMENTATION:-default}"
        echo "  The sensors run on domain 1 with the default RMW:   source ros/env_sensors.sh   and start again."
        echo "  Is the sensor bring-up running at all?   ros2 topic list --no-daemon | grep scan"
        echo "  To record the robot's own topics without sensors on purpose:   ros/record.sh --unitree-only"
    } >&2
    exit 1
fi
has /imu/data       || echo "record.sh: WARNING /imu/data is not visible: the bag will have no IMU." >&2
has /sportmodestate || echo "record.sh: note: /sportmodestate is not visible here (it is on domain 0): this bag will have no robot state. Second shell: source ros/env_robot.sh; ros/record.sh --unitree-only" >&2
exec ros2 bag record -o "${1:-ssp_run_$(date +%Y%m%d_%H%M%S)}" $SENSORS $OURS $UNITREE

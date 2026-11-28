#!/usr/bin/env bash
# Play a robot bag in RViz. Usage: tools/play_bag.sh <bag folder> [rate]
set -e
BAG="$1"; RATE="${2:-1.0}"
[ -f "$BAG/metadata.yaml" ] || { echo "not a bag folder: $BAG"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"

# Camera relative to LiDAR: a GUESS (8 cm ahead, 1.2 cm right, 6.5 cm up), for viewing only.
ros2 run tf2_ros static_transform_publisher \
  --x 0.08 --y -0.012 --z 0.065 \
  --frame-id lidar_link --child-frame-id head_link &
TF_PID=$!
rviz2 -d "$HERE/play_bag.rviz" --ros-args -p use_sim_time:=true &
RVIZ_PID=$!
trap 'kill $TF_PID $RVIZ_PID 2>/dev/null' EXIT

sleep 3
ros2 bag play "$BAG" --clock --rate "$RATE"
echo "Playback finished. Close RViz or press Ctrl+C."
wait $RVIZ_PID

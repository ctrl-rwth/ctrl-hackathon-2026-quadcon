#!/usr/bin/env bash
# Replay a recorded bag into our nodes and check that TF is ONE tree; optionally with RViz and a screenshot.
#
#     tools/tf_tree_check.sh <raw bag folder> <extracted folder with map/> [--rviz] [--records <records.json> ...]
#
# Needs ROS 2 sourced (rclpy, tf2_tools, rviz2 for --rviz). Runs on ROS_DOMAIN_ID 88, this computer only.
# What is started: ros/frames_node.py, ros/localize_node.py and ros/follow_node.py (click mode, DRY: it
# publishes to /ssp/cmd_vel_dry only), all with our tree on /ssp/tf and /ssp/tf_static, and `ros2 bag play`
# of the LiDAR, IMU, colour image and the bag's own /tf and /tf_static. The Xsens driver's world -> imu_link
# is therefore on the air as on the robot: the check shows that it does not get into our tree.
# Writes out/tf_check/: frames.pdf and frames.gv (tf2_tools view_frames), tree.txt (the verdict), topics.txt
# (which of the topics RViz displays carried a message), with --rviz also rviz.png. Exit 0 only if one tree.
set -uo pipefail
[ $# -ge 2 ] || { sed -n 2,13p "$0"; exit 2; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$HERE"
PY="${PYTHON:-$([ -x .venv/bin/python ] && echo "$HERE/.venv/bin/python" || echo python3)}"
bag="$1"; folder="$2"; shift 2
rviz=0; records=()
while [ $# -gt 0 ]; do
    case "$1" in
        --rviz) rviz=1 ;;
        --records) shift; while [ $# -gt 0 ] && [ "${1#--}" = "$1" ]; do records+=("$1"); shift; done; continue ;;
    esac
    shift
done
export ROS_DOMAIN_ID=88 ROS_LOCALHOST_ONLY=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"
O=out/tf_check; rm -rf "$O"; mkdir -p "$O"
TF=(--ros-args -r /tf:=/ssp/tf -r /tf_static:=/ssp/tf_static)
pids=()
stop() { for p in "${pids[@]}"; do kill -INT "$p" 2>/dev/null; done; sleep 2; for p in "${pids[@]}"; do kill -9 "$p" 2>/dev/null; done; }
trap stop EXIT
"$PY" ros/frames_node.py --config config/nav.b2.yaml --tf-static-topic /ssp/tf_static --records "${records[@]}" > "$O/frames.log" 2>&1 & pids+=($!)
"$PY" ros/localize_node.py --map "$folder/map" --config config/nav.b2.yaml --log "$O/localize.jsonl" "${TF[@]}" > "$O/localize.log" 2>&1 & pids+=($!)
"$PY" ros/follow_node.py --map "$folder/map" --config config/nav.b2.yaml --click --log "$O/follow.jsonl" > "$O/follow.log" 2>&1 & pids+=($!)
if [ "$rviz" = 1 ]; then QT_QPA_PLATFORM=xcb rviz2 -d ros/ssp.rviz "${TF[@]}" > "$O/rviz.log" 2>&1 & pids+=($!); fi
sleep 6
ros2 bag play "$bag" --topics /scan_cloud /imu/data /camera_depth/head/color/image_raw /tf /tf_static > "$O/play.log" 2>&1 & pids+=($!)
sleep 14
ros2 topic pub -1 /goal_pose geometry_msgs/msg/PoseStamped "{header: {frame_id: map}, pose: {position: {x: 1.0, y: 0.0}, orientation: {w: 1.0}}}" > /dev/null 2>&1
sleep 4
(cd "$O" && timeout 30 ros2 run tf2_tools view_frames "${TF[@]}" > view_frames.log 2>&1; mv frames_*.gv frames.gv 2>/dev/null; mv frames_*.pdf frames.pdf 2>/dev/null)
: > "$O/topics.txt"
for t in /map /ssp/pose /ssp/scan_map /ssp/footprint /ssp/ladders /ssp/plan /goal_pose /camera_depth/head/color/image_raw; do
    # A goal is one message and is not kept for late listeners: it is sent again while this listens.
    [ "$t" = /goal_pose ] && (sleep 2; ros2 topic pub -1 /goal_pose geometry_msgs/msg/PoseStamped "{header: {frame_id: map}, pose: {position: {x: 1.0, y: 0.0}, orientation: {w: 1.0}}}" > /dev/null 2>&1) &
    if timeout 6 ros2 topic echo --once --no-arr "$t" > /dev/null 2>&1; then echo "$t: a message arrived" >> "$O/topics.txt"; else echo "$t: NO message in 6 s" >> "$O/topics.txt"; fi
done
if [ "$rviz" = 1 ]; then
    id="$(xwininfo -root -tree 2>/dev/null | grep -i "rviz" | grep -v "has no name" | awk '{print $1}' | head -1)"
    if [ -n "$id" ] && xwd -silent -id "$id" -out "$O/rviz.xwd" 2>/dev/null && ffmpeg -y -loglevel error -i "$O/rviz.xwd" "$O/rviz.png" 2>/dev/null; then
        rm -f "$O/rviz.xwd"; echo "screenshot: $O/rviz.png"
    else
        echo "screenshot: could not be taken (window id '$id')"
    fi
fi
"$PY" - "$O" <<'PYEOF'
import re, sys
from pathlib import Path
sys.path.insert(0, ".")
from ros import frames
out = Path(sys.argv[1])
gv = (out / "frames.gv").read_text() if (out / "frames.gv").is_file() else ""
edges = re.findall(r'"([^"]+)"\s*->\s*"([^"]+)"', gv)
problems = frames.one_tree(edges, "map") if edges else ["tf2_tools view_frames reported no frames"]
log = (out / "view_frames.log").read_text() if (out / "view_frames.log").is_file() else ""
# Not about TF: ROS 2 Jazzy's notice that ROS_LOCALHOST_ONLY (which Humble needs) is the old name.
warn = [ln for ln in log.splitlines() if ("warn" in ln.lower() or "error" in ln.lower()) and "localhost_only" not in ln.lower()]
text = [f"{len(edges)} transforms: " + ", ".join(f"{p} -> {c}" for p, c in edges), "",
        "ONE TREE under map: yes" if not problems else "NOT one tree: " + "; ".join(problems),
        "view_frames warnings: " + ("none" if not warn else " | ".join(warn[:5]))]
(out / "tree.txt").write_text("\n".join(text) + "\n")
print("\n".join(text))
sys.exit(1 if problems else 0)
PYEOF
code=$?
cat "$O/topics.txt"
exit $code

#!/usr/bin/env bash
# Watch click-to-go on a laptop, without a robot: a simulated robot in a synthetic room, the
# localiser, the follower in click mode and RViz with ros/ssp.rviz.
#
#     tools/click_to_go_sim.sh              # the robot starts where the map starts: the scan lies on the walls
#     tools/click_to_go_sim.sh --lost       # the localiser starts with a wrong pose: "2D Pose Estimate" has to put it right
#     tools/click_to_go_sim.sh --no-rviz    # without RViz (then: rviz2 -d ros/ssp.rviz in another terminal,
#                                           #  with ROS_DOMAIN_ID=87 ROS_LOCALHOST_ONLY=1)
#
# The robot stands at (-0.34, 0) in the map, facing along +x (the red axis of the frame "map");
# the room is 8 x 6 m with two boxes. In RViz: "2D Goal Pose" somewhere on the light floor.
# Speed limits as on the robot (config/nav.b2.yaml): 0.3 m/s, 0.5 rad/s, braking 0.4 m/s^2 for the stop
# zone. SPEED=1.0 TURN=1.0 tools/click_to_go_sim.sh tries the hard cap. Ctrl-C ends everything.
#
# Needs ROS 2 sourced (rclpy, nav_msgs, tf2_ros, rviz2) and kiss-icp in the Python that is used:
# PYTHON=/path/to/python chooses it (default: .venv/bin/python of this repository, else python3).
# Runs on ROS_DOMAIN_ID 87, this computer only: nothing here can reach a robot. No bridge is
# started; the simulated robot takes /cmd_vel directly. Logs: out/click_sim/*.log
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$HERE"
PY="${PYTHON:-$([ -x .venv/bin/python ] && echo "$HERE/.venv/bin/python" || echo python3)}"
start="map-start"; rviz=1
for arg in "$@"; do
    case "$arg" in
        --lost) start="[1.6, 1.2, 70]" ;;
        --no-rviz) rviz=0 ;;
        *) sed -n 2,18p "$0"; exit 2 ;;
    esac
done
# Two of these at once put two simulated robots on one ROS domain: their scans mix and the localiser
# loses its pose for good (seen 29 Nov: every goal refused with "no valid pose to plan from").
other="$(pgrep -f "tests.click_to_go_sim --sim-only" | head -1)"
if [ -n "$other" ]; then
    echo "a simulated robot is already running (pid $other): end that tools/click_to_go_sim.sh first (Ctrl-C in its terminal)"
    exit 1
fi
export ROS_DOMAIN_ID=87 ROS_LOCALHOST_ONLY=1 OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}" PYTHONUNBUFFERED=1
O=out/click_sim
mkdir -p "$O"

if [ ! -f "$O/map/meta.json" ]; then
    echo "building the map of the synthetic room once -> $O/map"
    "$PY" - <<PYEOF || { echo "could not build the map (is kiss-icp installed for $PY?)"; exit 1; }
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, "$HERE")
from ssp import mapping
from tests.synthetic import room, write_run
from tests.test_mission import T0, taught_drive
out = Path("$O")
run = mapping.Run.load(write_run(out / "run", room(), taught_drive(), np.random.default_rng(1), t0=T0))
mapping.build(run, threads=2).save(out / "map")
PYEOF
fi
cat > "$O/nav.yaml" <<YAML
# written by tools/click_to_go_sim.sh
localisation:
  start_pose: $start
follower:
  speed_fraction: 1.0
  brake_m_s2: 0.4
ros:
  command_topic: /cmd_vel
  max_vx: ${SPEED:-0.3}
  max_vy: ${SPEED:-0.3}
  max_wz: ${TURN:-0.5}
unitree:
  max_vx: ${SPEED:-0.3}
  max_vy: ${SPEED:-0.3}
  max_wz: ${TURN:-0.5}
YAML

pids=()
stop() {
    trap - INT TERM
    echo; echo "stopping ..."
    for p in "${pids[@]}"; do kill -INT "$p" 2>/dev/null; done
    for _ in 1 2 3 4 5 6; do                       # up to 3 s for the nodes to write their last log lines
        alive=0; for p in "${pids[@]}"; do kill -0 "$p" 2>/dev/null && alive=1; done
        [ "$alive" = 0 ] && break; sleep 0.5
    done
    # RViz does not end on Ctrl-C (seen 29 Nov: the script waited for it for ever): it is ended the hard way.
    for p in "${pids[@]}"; do kill -TERM "$p" 2>/dev/null; done
    sleep 0.5
    for p in "${pids[@]}"; do kill -KILL "$p" 2>/dev/null; done
    echo "ended. Logs: $O/sim.log, localize.log, follow.log"
    exit 0
}
trap stop INT TERM
"$PY" -m tests.click_to_go_sim --sim-only > "$O/sim.log" 2>&1 & pids+=($!)
"$PY" ros/frames_node.py --config "$O/nav.yaml" > "$O/frames.log" 2>&1 & pids+=($!)
"$PY" ros/localize_node.py --map "$O/map" --config "$O/nav.yaml" --log "$O/localize.jsonl" > "$O/localize.log" 2>&1 & pids+=($!)
"$PY" ros/follow_node.py --map "$O/map" --config "$O/nav.yaml" --arm --click --log "$O/follow.jsonl" > "$O/follow.log" 2>&1 & pids+=($!)
if [ "$rviz" = 1 ]; then rviz2 -d ros/ssp.rviz > "$O/rviz.log" 2>&1 & pids+=($!); fi
echo "running: simulated robot, localiser, follower$([ "$rviz" = 1 ] && echo ", RViz"). start pose of the localiser: $start"
echo "what the follower says about every click (Ctrl-C ends everything):"
tail -n +1 -F "$O/follow.log" 2>/dev/null | grep --line-buffered -E "goal|refused|accepted|ARMED|REFUSED|Traceback" &
pids+=($!)
wait "${pids[0]}"
stop

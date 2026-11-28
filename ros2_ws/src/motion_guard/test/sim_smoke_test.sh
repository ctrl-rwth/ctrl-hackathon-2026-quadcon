#!/usr/bin/env bash
# End-to-end check of the safety layer against the MuJoCo simulator (or the real robot in dry run).
# A fake wall is moved closer and closer while "navigation" asks for 0.5 m/s forward.
#
#   source install/setup.bash && bash src/motion_guard/test/sim_smoke_test.sh
set -u

# Always clean up, even on Ctrl-C: leftover nodes pile up and, on the simulator's loopback DDS,
# new nodes then fail with "rcl node's rmw handle is invalid".
cleanup() {
  pkill -f "lib/motion_guard/" 2>/dev/null
  pkill -f "topic pub -r 20 /cmd_vel_nav" 2>/dev/null
}
trap cleanup EXIT

status() {
  echo "--- $1"
  timeout 5 ros2 topic echo --once /safety/status --field data 2>/dev/null | head -1
}

ros2 launch motion_guard guard.launch.py fake_obstacle:=true > /tmp/guard_launch.log 2>&1 &
LAUNCH_PID=$!
sleep 5
status "no navigation command yet (expect IDLE)"

ros2 topic pub -r 20 /cmd_vel_nav geometry_msgs/msg/Twist "{linear: {x: 0.5}}" > /dev/null 2>&1 &
PUB_PID=$!
sleep 3
status "wall at 1.0 m (expect SLOW, ~0.36 m/s)"

ros2 param set /fake_obstacle wall_distance 3.0 > /dev/null
sleep 2
status "wall at 3.0 m (expect OK, 0.5 m/s)"

ros2 param set /fake_obstacle wall_distance 0.3 > /dev/null
sleep 2
status "wall at 0.3 m (expect STOP, 0 m/s)"

ros2 topic pub -r 20 /cmd_vel_nav geometry_msgs/msg/Twist "{linear: {x: -0.3}}" > /dev/null 2>&1 &
BACK_PID=$!
kill $PUB_PID
sleep 2
status "backing away from the wall (expect OK, -0.3 m/s)"

ros2 param set /fake_obstacle wall_distance 3.0 > /dev/null
ros2 topic pub --once /safety/estop std_msgs/msg/Bool "{data: true}" > /dev/null
sleep 1
status "e-stop pressed (expect STOP ESTOP)"
ros2 service call /safety/reset std_srvs/srv/Trigger > /dev/null
sleep 1
status "e-stop reset (expect OK again)"

kill $BACK_PID
sleep 1.5
status "navigation stopped publishing (expect IDLE, 0 m/s)"

kill -TERM $LAUNCH_PID  # (background jobs ignore Ctrl-C/SIGINT in scripts)
wait $LAUNCH_PID 2>/dev/null
echo "--- node log"
grep -E "motion_guard|sport_bridge" /tmp/guard_launch.log | grep -v "dry run\]" | tail -20

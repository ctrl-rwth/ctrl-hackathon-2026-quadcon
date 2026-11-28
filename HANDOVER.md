# Hand-over: localisation and a dry-run follower on the B2

For the person who runs our code on the robot; we do not connect to it ourselves. Steps 1 to
4 cannot move the robot: they publish on topics nothing on the robot listens to. Step 5 can,
and is for the supervisor to decide.

## Before

- ROS 2 Humble sourced on the robot's computer, this repository checked out, and
  `pip install numpy pyyaml opencv-python-headless kiss-icp==1.3.0 rosbags`.
- The drivers running: LiDAR on `/scan_cloud` (PointCloud2 with a time per point), IMU on
  `/imu/data`. Other names: section `ros:` of `config/nav.yaml`.
- A spot marked on the floor where every run starts, the robot facing the same way each time.
- The robot's own remote control in the supervisor's hand, always.

## Steps

| | Command | What to expect |
|---|---|---|
| 1. Record a mapping drive: start on the marked spot, stand 3 s, walk the course once by joystick, end on the spot | `ros/record.sh map_drive` (Ctrl-C to end) | a folder `map_drive/` |
| 2. Build the map | `python3 tools/extract_frames.py map_drive out/bag/map_drive`<br>`python3 tools/build_map.py out/bag/map_drive` | `out/bag/map_drive/map/top_view.png`: walls black, the walked path green, its end within about 0.3 m of its start |
| 3. Localise, robot on the marked spot | `python3 ros/localize_node.py --map out/bag/map_drive/map` | one log line every 5 s: `valid`, inliers above 0.7, under 100 ms, `turn from imu`. `/ssp/pose` at 10 Hz. `INVALID` lines say why |
| 4. Follower, DRY: a person walks the robot along the same course by joystick | second terminal: `python3 ros/follow_node.py --map out/bag/map_drive/map`<br>third: `ros/record.sh dry_run` | the node says `DRY RUN`. `/ssp/cmd_vel_dry` carries what the stack would command: it should point the way the robot is being walked. Nothing listens to that topic |
| 5. Only if the supervisor decides: real output | write the robot's Twist topic into `config/nav.yaml` (`ros.command_topic`), then `python3 ros/follow_node.py --map out/bag/map_drive/map --arm` | the node says `ARMED` and the topic. Without the name in the file `--arm` prints `REFUSED` and exits. At most 0.30 m/s forward, 0.15 m/s sideways, 0.5 rad/s |

If the robot only takes the SDK's move call and no Twist topic: `ros/unitree_adapter.py` is
the one stub, with the list of what it needs. We have not written a single SDK call.

## What the follower does and when it sends zero

It walks the taught waypoints of the map in order, nose first. The command is zero when the
pose is INVALID or older than 0.3 s, when no scan came for 0.3 s, when three or more LiDAR
points lie in a strip 0.6 m wide and up to 0.7 m long in the direction of travel, and at the
goal. `/ssp/follow` and the node's log say which. It sees nothing lower than 0.12 m and
nothing behind the robot.

## How to stop

The robot's remote control. Ctrl-C in the follower's terminal sends one zero command and
ends it; if the node dies without that, the base must stop by itself when commands stop
coming, which is the robot's behaviour and not ours: CONFIRM before step 5.

## What to send back

The folders `map_drive/` and `dry_run/` (from `ros/record.sh`), `out/bag/map_drive/map/`, and
the two log files the nodes write (`ssp_localize_*.jsonl`, `ssp_follow_*.jsonl`).
`ros/unitree_topics.txt` lists the robot's own topics that `record.sh` adds; the names in it
are not confirmed, please correct them with `ros2 topic list`.

## What has been tried and what has not

Tried: SEE_NAV_REPORT. Not tried: anything on the robot, ROS 2 Humble itself, the Jetson.

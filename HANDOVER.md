# Hand-over: localisation, a dry-run follower, and driving the B2 through the bridge

For the person who runs our code on the robot's computer. Steps 1 to 4 of the first table
cannot move the robot: they publish on topics nothing on the robot listens to. The second
table can: from its step C on, requests go to `/api/sport/request`.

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
| 5. Real output | see the next table: the follower's commands go to `/cmd_vel` and only `ros/unitree_bridge.py --enable` passes them on | |

## Driving the B2 from this computer (ROS 2 Humble, `unitree_api` and `unitree_go` sourced)

`/cmd_vel` (Twist) -> `ros/unitree_bridge.py` -> `/api/sport/request`: Move (api_id 1008, JSON
`{"x": vx, "y": vy, "z": vyaw}`) and StopMove (api_id 1003), nothing else, never `/lowcmd`.
Caps 0.2 m/s and 0.3 rad/s (`config/nav.b2.yaml`, section `unitree:`). The robot stands and is
in the mode the supervisor chose before any of this; nothing here stands it up or changes its mode.
In this order, each step only if the one before looked right:

| | Command | Watch |
|---|---|---|
| A. Preflight (sends nothing) | `python3 ros/preflight.py` | ends with `PREFLIGHT OK`; the `/sportmodestate` rate, `mode` and `error_code 0`. `FAILED` lists what is missing: stop here |
| B. Shadow mode (sends nothing) | terminal 1: `python3 ros/unitree_bridge.py`<br>terminal 2: `ros2 topic pub -r 20 -t 40 /cmd_vel geometry_msgs/msg/Twist "{linear: {x: 0.1}}"` | the bridge says `SHADOW MODE`, then `would send: Move {"x": 0.1, ...}`, and `StopMove` 0.3 s after the publisher ends. `ros2 topic info /api/sport/request` shows no publisher of ours. Ctrl-C: `StopMove would have been sent 3 times`, no traceback |
| C. Nudge forward: FIRST MOTION. 2 m free ahead, remote control in hand | terminal 1: `python3 ros/unitree_bridge.py --enable`<br>terminal 2: `python3 ros/nudge.py --vx 0.2 --duration 1.0` | the robot walks about 0.2 m and stands. The printed delay, speed ratio (near 1 if the unit is m/s) and distance after the stop. Send back `ssp_nudge_*.csv` |
| D. Nudge turn | `python3 ros/nudge.py --wz 0.3 --duration 1.0` | it turns left (counter-clockwise from above) by about 17 degrees and stands. A turn to the right or a ratio far from 1 means sign or unit are not what we assumed: stop and tell us |
| E. One waypoint, 2 m straight ahead | stop the bridge of step C (Ctrl-C), robot on the map's start spot, then<br>shadow first: `ros2 launch ros/first_waypoint.launch.py map:=out/bag/map_drive/map`<br>then: `ros2 launch ros/first_waypoint.launch.py map:=out/bag/map_drive/map enable:=true` | shadow: the follower logs `plan`, then commands forward; the bridge `would send: Move`. Enabled: the robot walks 2 m at 0.2 m/s at most and stands; the follower logs `ZERO because: ...` whenever it stops. Ctrl-C ends all three, the bridge prints `StopMove sent 3 times` |

Not confirmed, and the reason for the order above: the units of the three numbers (taken as
m/s and rad/s), the request rate the robot expects (20 Hz is sent), what the robot does when
requests stop (the bridge sends StopMove; if the bridge is killed hard, nothing does), and
what a Move of zero does (a zero command is sent as StopMove instead). Steps C and D measure
the first of these.

## What the follower does and when it sends zero

It walks the taught waypoints of the map in order, nose first. The command is zero when the
pose is INVALID or older than 0.3 s, when no scan came for 0.3 s, when three or more LiDAR
points lie in a strip 0.6 m wide and up to 0.7 m long in the direction of travel, and at the
goal. `/ssp/follow` and the node's log say which. It sees nothing lower than 0.12 m and
nothing behind the robot.

## How to stop

The robot's remote control. Ctrl-C in the bridge's terminal (or in the launch's) sends StopMove
three times and ends it; Ctrl-C in the follower's sends zero commands, which the bridge turns
into StopMove; a follower that dies silently is answered with StopMove after 0.3 s. If the
bridge itself is killed hard, nothing is sent: whether the robot then stops by itself is the
robot's behaviour and not confirmed.

## What to send back

The folders `map_drive/` and `dry_run/` (from `ros/record.sh`), `out/bag/map_drive/map/`, and
the log files the nodes write (`ssp_localize_*.jsonl`, `ssp_follow_*.jsonl`, `ssp_bridge_*.jsonl`, `ssp_nudge_*.csv`).
`ros/unitree_topics.txt` lists the robot's own topics that `record.sh` adds; the names in it
are not confirmed, please correct them with `ros2 topic list`.

## What has been tried and what has not

Tried: SEE_NAV_REPORT; the bridge's decisions against a fake subscriber, and the bridge, the
follower and the localiser as processes under ROS 2 Jazzy on a laptop (shadow mode, Ctrl-C).
Not tried: anything on the robot, a real `unitree_api` message, `ros/nudge.py`, the launch as
a whole, ROS 2 Humble itself, the Jetson.

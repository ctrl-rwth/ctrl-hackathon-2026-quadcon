# Hand-over: localisation, a dry-run follower, and driving the B2 through the bridge

For the person who runs our code on the robot's computer. Steps 1 to 4 of the first table
cannot move the robot: they publish on topics nothing on the robot listens to. The second
table can: from its step C on, requests go to `/api/sport/request`.

## Two ROS domains on the robot PC (measured 28 Nov) — read this first

Measured on the robot PC (Jetson, ROS 2 Humble, user `icom`):

- The **Unitree topics** are on `ROS_DOMAIN_ID=0` and need `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp` with
  `CYCLONEDDS_URI` set to the network interface `eno1`. With that, `ros/preflight.py` reports
  `/sportmodestate` at 501 Hz.
- The **sensors** (LiDAR `/scan_cloud`, camera, IMU `/imu/data`) run on `ROS_DOMAIN_ID=1` with the default RMW.
- A node lives in one domain. `first_waypoint.launch.py` and `click_to_go.launch.py` need `/scan_cloud`
  and `/imu/data` (to localise) **and** the bridge to the robot (to walk): as things are, they cannot see
  both. **Steps D, E and F below do not work until one of the two ways further down is set up.**
- `ros/record.sh` started in the domain-0 shell recorded only Unitree topics. It now refuses to start when
  `/scan_cloud` is not visible.
- The robot PC has no `lz4`, so the `rosbags` library fails there. Extraction (`tools/extract_frames.py`),
  odometry and map building happen **on the laptop**; the robot PC only records.

### Which shell runs what

| Shell | Set up with | Sees | Run here |
|---|---|---|---|
| Robot shell (domain 0, CycloneDDS on `eno1`) | `source ros/env_robot.sh` | `/sportmodestate`, `/api/sport/request` | `python3 ros/preflight.py`, `ros/unitree_bridge.py`, `ros/nudge.py`, `ros/record.sh --unitree-only` |
| Sensor shell (domain 1, default RMW) | `source ros/env_sensors.sh` | `/scan_cloud`, `/imu/data`, camera topics | `ros/record.sh` (the bag for the map and the walk-by), `ros2 topic hz /scan_cloud` |
| One-domain shell, only after way 1 or way 2 | `source ros/env_robot.sh` | both | `ros2 launch ros/first_waypoint.launch.py`, `ros2 launch ros/click_to_go.launch.py`, `ros/record.sh` with everything in one bag |
| Laptop (no robot connection) | `.venv` | bags copied from the robot PC | `tools/walk_by_bag.sh`, `tools/build_map.py`, `tools/run_patrol.py` |

Check in every shell before starting anything: `ros2 topic list --no-daemon | grep -E "scan_cloud|sportmodestate"`.
(`--no-daemon`: the ROS daemon remembers the domain it was started in and answers for that one.)

### Way 1: start the sensor bring-up on domain 0 with CycloneDDS — CONFIRM with the challenge lead

All sensor drivers then publish where the Unitree topics are; nothing is relayed.

```bash
# 1. stop the sensor bring-up that runs on domain 1 (Ctrl-C in its shell)
# 2. in a new shell:
source /opt/ros/humble/setup.bash
source ros/env_robot.sh                      # ROS_DOMAIN_ID=0, rmw_cyclonedds_cpp, eno1
<the organisers' sensor bring-up command>    # CONFIRM: we do not know its name; the challenge lead starts it
# 3. check, in another shell after `source ros/env_robot.sh`:
ros2 topic list --no-daemon | grep -E "scan_cloud|imu/data|sportmodestate"     # all three must be listed
ros2 topic hz /scan_cloud                    # the LiDAR rate of the bag (config/bag.yaml)
```

CONFIRM, not tried: (a) that the bring-up may be restarted in another domain at all (other teams may rely on
domain 1); (b) that the drivers work with CycloneDDS; (c) that a point cloud passes through the `eno1`
setting at full rate. If the LiDAR rate drops, go back to domain 1 and use way 2.

### Way 2: relay `/scan_cloud` and `/imu/data` from domain 1 to domain 0 — CONFIRM with the challenge lead

The sensor bring-up stays as it is; one extra process copies the two topics the navigation needs.

```bash
ros2 pkg prefix domain_bridge                # is it installed? if not: sudo apt install ros-humble-domain-bridge  (CONFIRM: needs the lead's OK)
source /opt/ros/humble/setup.bash
source ros/env_robot.sh                      # the relay runs with CycloneDDS; it reads domain 1 and writes domain 0
ros2 run domain_bridge domain_bridge ros/sensor_bridge.yaml
# check, in another shell after `source ros/env_robot.sh`:
ros2 topic list --no-daemon | grep -E "scan_cloud|imu/data|sportmodestate"
ros2 topic hz /scan_cloud
```

CONFIRM, not tried: (a) `domain_bridge` is one process with one RMW, here CycloneDDS, while the sensors
publish with the default RMW (Fast DDS on Humble): the two usually talk to each other, but this was not
tested on this robot; (b) with `CYCLONEDDS_URI` bound to `eno1` the relay must still hear the local sensor
drivers; if `/scan_cloud` stays empty on domain 0, that is the first thing to suspect; (c) the camera is
not relayed (large images): the walk-by photos come from the bag recorded in the sensor shell; (d) the
relay adds a copy of every point cloud: watch `ros2 topic hz /scan_cloud` and the CPU load.

Our preference: way 2, because it changes nothing that other teams use. The challenge lead decides.

## One TF tree (29 Nov)

What the bags show: `/tf` carries only `world -> imu_link` (the Xsens driver: orientation, translation
zero); `/tf_static` has only the camera's inner frames under `head_link`; nothing connects `lidar_link`,
`head_link` and `imu_link`. Our nodes now publish one tree:

```
map -> base_link                 ros/localize_node.py, every valid fix
       base_link -> lidar_link   ros/frames_node.py, static: 0.34 m ahead of the body centre, 0.721 m above the floor
                    lidar_link -> head_link -> (the camera driver's frames)    static: +0.08, -0.012, +0.05 m, level
       base_link -> imu_link     static: identity. The IMU's mounting is NOT known. CONFIRM
```

`ros/click_to_go.launch.py` and `ros/first_waypoint.launch.py` start `ros/frames_node.py`; RViz: `ros/ssp.rviz`.

**The driver's `world -> imu_link` fights this tree**: with it on `/tf`, `imu_link` has two parents (`world` and
`base_link`), and RViz shows whichever came last. `world` is deliberately not attached to anything. Two
ways to keep them apart, the first one needs nothing from the organisers:

1. **Our tree on topics of its own** (not tried on the robot; tried on the laptop on 29 Nov by replaying the
   bag tour3, with the driver's `world -> imu_link` on `/tf` as on the robot: `tf2_tools view_frames` on the
   remapped topics shows one tree, `out/examples/tf/frames.png`, RViz `out/examples/tf/rviz_tour3_replay.png`;
   the check is `tools/tf_tree_check.sh <bag> <extracted folder> --rviz`):
   `ros2 launch ros/click_to_go.launch.py map:=<map> tf_topic:=/ssp/tf tf_static_topic:=/ssp/tf_static`
   The localiser, the frames node and RViz then use `/ssp/tf` and `/ssp/tf_static`; the frames node copies the
   camera's inner frames over from the driver's `/tf_static`. Tools started by hand need the same two
   remaps: `ros2 run tf2_tools view_frames --ros-args -r /tf:=/ssp/tf -r /tf_static:=/ssp/tf_static`.
2. Stop the driver from publishing it: start the Xsens node with `--ros-args -r /tf:=/tf_xsens`. CONFIRM with
   the challenge lead: it changes the organisers' bring-up. (The driver may also have a switch for its
   transform in its parameter file; we have not seen that file.)

When replaying a bag the driver's transform is in the recording: `ros2 bag play <bag> --remap /tf:=/tf_xsens`.

## For the next recording: what the label needs (measured 29 Nov on the bag `all_20261128_214907`)

- On that walk the inspection label was at most 283 px long in the image; at 0.95 m it was 179 px, and the
  paid reader called it "not readable". The reader got the month right on phone photos from about 370 px,
  the free month-grid reader (`ssp/label_grid.py`) from about 400 px.
- **Stand the camera about 0.45 m in front of the label, square to it, and stand still for 2 s.** (Later
  bags, 29 Nov: read at 345 to 376 px with the robot 0.56 to 0.68 m from the ladder's place on the map; the
  longest crops of two tours were smeared by motion and could not be read. Standing still matters most.) With the
  colour camera's focal length of 645.6 px (1280 x 720) and a label about 0.26 to 0.30 m long, 400 px
  means 0.42 to 0.48 m. CONFIRM on the robot: whether the image is sharp that close was not tested, and the
  depth image gives nothing nearer than about 0.52 m.
- Keep the whole ladder in view for a few seconds from 1.5 to 2.5 m before going close: when the robot is
  very near, the detector has no box and the label crop cannot be given to its ladder.
- A ladder that stands folded and almost upright may be dropped as a "vertical structure" (the rule against
  columns). If one is missing in the result, look for "not a ladder record" in the run's output.

## Before the slot

### 1. Python packages

What the three nodes of `ros/first_waypoint.launch.py` load (found by loading them and building
both cores on a real map), with the versions we have run with (laptop, Python 3.12.3):

| Package (pip name) | Our version | Needed by |
|---|---|---|
| numpy | 2.5.5 | every node and tool |
| PyYAML | 6.0.4 | every node and tool (the settings file) |
| kiss-icp | 1.3.0 (exactly: we call its internals) | localisation and map building. Brings pydantic 2.14.4, pydantic-settings 2.16.3, python-dotenv 1.2.4, typing_extensions 4.16.0 |
| opencv-python or opencv-python-headless (`cv2`) | 5.1.0.95 | localisation and map building |
| rosbags | 0.11.11 | only `tools/extract_frames.py` (map building), no node |
| from ROS: rclpy, geometry_msgs, sensor_msgs, std_msgs, nav_msgs, tf2_ros | Jazzy on our laptop (rclpy 7.1.12) | every node; nav_msgs and tf2_ros: the localiser and the follower (map, plan, TF). rviz2 for step F |
| from the robot's workspace: unitree_api, unitree_go | not on our laptop | bridge with `--enable`, preflight, nudge |

One command for the robot's computer, in the shell the nodes will run in (ROS and the Unitree
workspace sourced, in the repository's folder). Exit code 0 only if everything imports and
every file compiles under that Python:

```bash
python3 -c "
import importlib, sys
from importlib.metadata import version
bad = 0
for name, dist in [('numpy', 'numpy'), ('yaml', 'PyYAML'), ('cv2', None), ('kiss_icp.mapping', 'kiss-icp'), ('kiss_icp.registration', None), ('kiss_icp.voxelization', None), ('kiss_icp.preprocess', None), ('kiss_icp.config', None), ('kiss_icp.threshold', None), ('rosbags.highlevel', 'rosbags'), ('rclpy', None), ('geometry_msgs.msg', None), ('sensor_msgs.msg', None), ('std_msgs.msg', None), ('nav_msgs.msg', None), ('tf2_ros', None), ('unitree_api.msg', None), ('unitree_go.msg', None)]:
    try:
        m = importlib.import_module(name); print('ok      ', name, version(dist) if dist else getattr(m, '__version__', ''))
    except Exception as e:
        bad += 1; print('MISSING ', name, '->', type(e).__name__, e)
print('python', sys.version.split()[0], '| kiss-icp must be 1.3.0 |', 'ALL THERE' if not bad else str(bad) + ' MISSING')
sys.exit(bad)" && python3 -m compileall -q ros ssp tools/extract_frames.py tools/build_map.py && echo "SYNTAX OK"
```

Run on our laptop it prints `ok` for all but the two Unitree packages. Not known: whether
kiss-icp 1.3.0 installs on the robot's computer (ARM64, Python 3.10), and whether our code runs
with the numpy and OpenCV versions that are there; we have only run with the versions above.
A Python 3.10 parser accepts all 43 files (checked here with `ast`, which does not catch every
3.12-only f-string); `compileall` on the robot is the real check. Missing: `pip install pyyaml
opencv-python-headless kiss-icp==1.3.0 rosbags`.

### 2. The map for the first waypoint

`first_waypoint` needs `map:=` a folder written by `tools/build_map.py` (`points.npy`,
`grid.npz`, `meta.json`, `trajectory.csv`) of the room the robot stands in. The localiser
registers every scan against its points; the planner uses its grid, in which only what the
LiDAR saw is free (the cells between the LiDAR and each obstacle point). Unknown cells block:
the spot 2 m ahead must have been seen. The LiDAR does not look backwards, hence the turn.

```bash
# robot on the spot where the test will start, facing the way it will walk
ros/record.sh room_map          # stand 5 s, turn once around on the spot by remote control (about 20 s),
                                # end facing the start direction, stand 5 s, Ctrl-C
python3 tools/extract_frames.py room_map out/bag/room_map --every 3
python3 tools/build_map.py out/bag/room_map
```

Look at `out/bag/room_map/map/top_view.png` before going on: walls black, seen floor white,
and white from the robot to 2 m ahead of it. Then `map:=out/bag/room_map/map`. The robot must
still stand where the recording started, facing the same way within 20 degrees and 0.5 m
(`localisation.start_pose: map-start` in `config/nav.b2.yaml`). If it ended the turn facing
elsewhere and was not moved, write `map-end` there instead.

How long: on our laptop the extraction took 15 s for a 36 s bag with every third camera frame
(BAG_REPORT.md) and the map 7 s for 351 scans, 37 s of driving (`meta.json` of that map): about
20 s for a 30 s recording. On the robot's computer neither was measured. Not tried at all: a
map from a recording in which the robot only turns and does not walk; every map we built is of
a walked drive.

### 3. What each step needs

Steps A to D (preflight, shadow mode, the two nudges) need rclpy, the message packages and,
because `ros/core.py` imports numpy and the settings file is YAML, numpy and PyYAML. Nothing
else: checked by importing their modules with kiss-icp, OpenCV, pydantic and rosbags blocked.

| Step | Unitree messages | Other |
|---|---|---|
| A preflight | unitree_go (and it checks that unitree_api imports) | rclpy, numpy, PyYAML |
| B shadow mode | none | rclpy, geometry_msgs, numpy, PyYAML |
| C, D nudges with `--enable` | unitree_api (bridge), unitree_go (nudge) | rclpy, geometry_msgs, numpy, PyYAML |
| E one waypoint, F click-to-go | as C | all of the table in 1 except rosbags, and the map of 2; F also rviz2 |
| 1 to 4 of the first table | none | all of the table in 1 |

So if kiss-icp or OpenCV cannot be installed in time, A to D still run; only E and the map do not.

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
Operating speed **0.3 m/s and 0.5 rad/s** (`config/nav.b2.yaml`, sections `ros:` and `unitree:`; 0.2 and
0.3 until 28 Nov). The hard cap that no settings file can pass is 1.0 m/s and 1.0 rad/s
(`ros/unitree_adapter.py`); the bridge refuses to start above it. The robot stands and is
in the mode the supervisor chose before any of this; nothing here stands it up or changes its mode.

**Measured on the robot on 28 Nov** (step C, `python3 ros/nudge.py --vx 0.2 --duration 1.0`): the robot
started 0.098 s after the first command, walked at 0.708 of the commanded speed on average, peaked at
0.26 m/s, stood 0.62 s after the last command and moved 0.025 m after it. **It stops and stands on StopMove.**

**If the speed is raised above 0.3 m/s, and what was not measured.** Only 0.2 m/s has ever been commanded on the robot.
At 0.2 m/s it overshot to 0.26 m/s (130 %); what it does at 1.0 m/s is not known. The follower's stop zone
ahead now grows with the commanded speed (`ssp/follow.py`, `stopping_distance`): 0.70 m up to 0.3 m/s,
0.97 m at 0.5 m/s, 2.10 m at 1.0 m/s, with the braking taken from the one nudge above (0.40 m/s^2, the
cautious reading of it); with less free way ahead the robot goes slower, and inside 0.70 m it stops as
before. CONFIRM with the challenge lead before driving faster than 0.2 m/s, and go up in steps, each with
2 m free ahead per 0.2 m/s and the remote control in hand:
`python3 ros/nudge.py --vx 0.4 --duration 1.0`, then `0.6`, `0.8`, `1.0`. After each: read the printed
"after the last command" distance and put `speed^2 / (2 * that distance)` into `follower: brake_m_s2` of
`config/nav.b2.yaml` if it is smaller than 0.4. The nudge has no obstacle stop: it sends what it is told.
To drive slowly without editing the file, give the follower its own limits: `ros: max_vx: 0.2` and so on.
In this order, each step only if the one before looked right:

| | Command | Watch |
|---|---|---|
| A. Preflight (sends nothing) | `python3 ros/preflight.py` | ends with `PREFLIGHT OK`; the `/sportmodestate` rate, `mode` and `error_code 0`. `FAILED` lists what is missing: stop here |
| B. Shadow mode (sends nothing) | terminal 1: `python3 ros/unitree_bridge.py`<br>terminal 2: `ros2 topic pub -r 20 -t 40 /cmd_vel geometry_msgs/msg/Twist "{linear: {x: 0.1}}"` | the bridge says `SHADOW MODE`, then `would send: Move {"x": 0.1, ...}`, and `StopMove` 0.3 s after the publisher ends. `ros2 topic info /api/sport/request` shows no publisher of ours. Ctrl-C: `StopMove would have been sent 3 times`, no traceback |
| C. Nudge forward: FIRST MOTION. 2 m free ahead, remote control in hand | terminal 1: `python3 ros/unitree_bridge.py --enable`<br>terminal 2: `python3 ros/nudge.py --vx 0.2 --duration 1.0` | the robot walks about 0.2 m and stands (done on 28 Nov: 0.708 x 0.2 m/s x 1 s = 0.14 m plus 0.025 m). The printed delay, speed ratio (near 1 if the unit is m/s) and distance after the stop. Send back `ssp_nudge_*.csv` |
| D. Nudge turn | `python3 ros/nudge.py --wz 0.3 --duration 1.0` | it turns left (counter-clockwise from above) by about 17 degrees and stands. A turn to the right or a ratio far from 1 means sign or unit are not what we assumed: stop and tell us |
| E. One waypoint, 2 m straight ahead | stop the bridge of step C (Ctrl-C), robot on the map's start spot, then<br>shadow first: `ros2 launch ros/first_waypoint.launch.py map:=out/bag/map_drive/map`<br>then: `ros2 launch ros/first_waypoint.launch.py map:=out/bag/map_drive/map enable:=true` | shadow: the follower logs `plan`, then commands forward; the bridge `would send: Move`. Enabled: the robot walks 2 m at 0.2 m/s at most and stands; the follower logs `ZERO because: ...` whenever it stops. Ctrl-C ends all three, the bridge prints `StopMove sent 3 times` |
| F. Click-to-go with RViz | bridge of step C stopped, robot on a known spot of the map, then<br>shadow first: `ros2 launch ros/click_to_go.launch.py map:=out/bag/room_map/map`<br>then: `ros2 launch ros/click_to_go.launch.py map:=out/bag/room_map/map enable:=true`<br>RViz on another computer: add `rviz:=false`, and there `rviz2 -d ros/ssp.rviz` (same `ROS_DOMAIN_ID`) | RViz shows the map, the scan in red on the map's walls, and the frames `base_link` and `lidar_link` where the robot stands. If the scan does not lie on the walls: **2D Pose Estimate**, click where the robot stands and drag the way it faces; the localiser logs `start guess set by hand` and then `valid`. **2D Goal Pose**: a green line (the plan) appears and the robot walks it; the follower logs `goal (...) accepted`. A refused goal logs `refused:` with the reason (an obstacle, never seen while mapping, outside the map, more than 6 m away, no way there), the line disappears and the robot stands. A new click replaces the goal. Nothing clicked: nothing moves |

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

**On the robot (28 Nov, supervised slot, state tagged `demo-safe-0336`):** preflight, the bridge in shadow
mode, the bridge with `--enable` and one forward nudge of 0.2 m/s for 1 s (numbers under "Driving the B2"),
and by hand one camera frame -> ladder detector -> German form -> Telegram.

**On a laptop, ROS 2 Jazzy (29 Nov):**
- click-to-go against a simulated robot with RViz open and looked at (`tools/click_to_go_sim.sh`: one goal
  reached, a goal in an obstacle refused; `out/examples/click_to_go/rviz_sim.png`);
- the frames node, the localiser, the follower (dry) and RViz on a replay of the bag tour3
  (`tools/tf_tree_check.sh`): one TF tree, 143 of 151 scans with a valid pose, every topic RViz shows
  carried a message (`out/examples/tf/`);
- `ros2 launch ros/click_to_go.launch.py ... rviz:=false` as a whole, shadow mode: the four processes start
  and end cleanly; the bridge needs no Unitree package for shadow mode;
- `ros/snap.py` with the system's Python against a camera topic played from a bag: 12 frames in 2 s.
- The localiser no longer loses the pose for good when scans are missed (`PROGRESS.md`, item B): on two
  laptop cores it needs 83 to 114 ms per scan (median), the LiDAR sends one every 100 ms.

**Not tried:** click-to-go or a taught route on the robot (the two ROS domains, top of this file); a speed
above 0.2 m/s; the turn nudge was not measured; `ros/first_waypoint.launch.py` as a whole;
`tools/snap_and_report.sh` against the robot (its ssh step); our localiser and follower under ROS 2
Humble and on the robot's computer, where the time per scan is not known.

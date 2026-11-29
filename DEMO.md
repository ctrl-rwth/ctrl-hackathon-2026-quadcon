# Demo runbook

Four scenarios, each a list of commands. Every command is marked with the shell it runs in:

| Mark | Shell | Set up with |
|---|---|---|
| **[LAPTOP]** | the laptop, repository root, `PY=.venv/bin/python` | `set -a; . ./.env; set +a` for the paid checkers and Telegram |
| **[ROBOT]** | robot PC, Unitree topics: `ROS_DOMAIN_ID=0`, CycloneDDS on `eno1` | `source /opt/ros/humble/setup.bash; source ros/env_robot.sh` |
| **[SENSOR]** | robot PC, LiDAR, camera, IMU: `ROS_DOMAIN_ID=1`, default RMW | `source /opt/ros/humble/setup.bash; source ros/env_sensors.sh` |

A node lives in one domain. Scenarios 1 to 3 need no node that sees both; scenario 4 does (see there).
Check a shell before anything else: `ros2 topic list --no-daemon | grep -E "sportmodestate|scan_cloud"`
([ROBOT] must list `/sportmodestate`, [SENSOR] must list `/scan_cloud`).

What has run on the real robot (28 Nov, state `demo-safe-0336`): scenario 1 completely, and scenario 2
by hand (nudge, one camera frame, detector, German form, Telegram). `tools/snap_and_report.sh` replaces
the hand steps of scenario 2 and has NOT run against the robot yet; scenario 3 has run on recorded bags;
scenario 4 has only run in simulation (4.0, on 29 Nov) and, without motion, on a replay of a recorded bag
(`tools/tf_tree_check.sh`: localiser, follower in dry mode and RViz; `out/examples/tf/`).

Speed: the settings file allows 0.3 m/s and 0.5 rad/s (`config/nav.b2.yaml`); only 0.2 m/s has been
measured on the robot. The remote control stays in a hand for every motion. Stop: Ctrl-C in the bridge's
terminal (it sends StopMove), or the remote control.

## 1. Preflight, shadow, nudge

| Step | Shell | Command | Right when | If it fails |
|---|---|---|---|---|
| 1.1 Preflight (sends nothing) | [ROBOT] | `python3 ros/preflight.py` | ends with `PREFLIGHT OK`, `/sportmodestate` at about 500 Hz, `error_code 0` | `FAILED` lists what is missing. `/sportmodestate` not visible: wrong shell (`echo $ROS_DOMAIN_ID $RMW_IMPLEMENTATION` must say `0 rmw_cyclonedds_cpp`), or the interface is not `eno1` (`SSP_ROBOT_IFACE=<name> source ros/env_robot.sh`). Stop here until it is OK |
| 1.2 Shadow (sends nothing) | [ROBOT] terminal 1 | `python3 ros/unitree_bridge.py` | says `SHADOW MODE` | it must not say `ENABLED`: you added `--enable` |
| | [ROBOT] terminal 2 | `ros2 topic pub -r 20 -t 40 /cmd_vel geometry_msgs/msg/Twist "{linear: {x: 0.1}}"` | terminal 1 prints `would send: Move {"x": 0.1, ...}`, then `StopMove` three times when the publisher ends | nothing printed: the two terminals are not in the same domain |
| 1.3 Nudge forward. **First motion: 2 m free ahead, remote control in hand** | [ROBOT] terminal 1 | Ctrl-C, then `python3 ros/unitree_bridge.py --enable` | says `ENABLED` and the caps 0.30, 0.30 m/s, 0.50 rad/s | caps other than these: `config/nav.b2.yaml` was edited |
| | [ROBOT] terminal 2 | `python3 ros/nudge.py --vx 0.2 --duration 1.0` | the robot walks a short step and stands (0.708 x 0.2 m/s x 1 s is about 0.14 m plus 0.025 m after the last command: computed, the distance itself was not written down). Measured on 28 Nov: delay 0.098 s, speed ratio 0.708, peak 0.26 m/s, 0.62 s to stand, 0.025 m after the last command | no motion: the robot is not standing in the mode the supervisor chose, or the bridge is still in shadow mode. Motion the wrong way or much further: Ctrl-C the bridge and tell us the printed numbers |
| 1.4 Nudge turn | [ROBOT] terminal 2 | `python3 ros/nudge.py --wz 0.3 --duration 1.0` | turns left (counter-clockwise from above) and stands; 0.3 rad/s for 1 s is 17 degrees as commanded, the turn itself has not been measured on the robot | a turn to the right: sign or unit is not what we assumed, stop |

## 2. Nudge forward, one camera frame, form, Telegram

| Step | Shell | Command | Right when | If it fails |
|---|---|---|---|---|
| 2.1 Drive to about 1.5 to 2.5 m in front of a ladder, the whole ladder in the picture | [ROBOT] | bridge enabled as in 1.3, then `python3 ros/nudge.py --vx 0.2 --duration 2.0` (repeat), or the remote control | the robot stands still | |
| 2.2 Camera check | [SENSOR] | `ros2 topic hz /camera_depth/head/color/image_raw` | about 30 Hz | no messages: the sensor bring-up is not running, or this is not the sensor shell |
| 2.3 Frame -> form (free) | [LAPTOP] | `ROBOT=<user>@<robot address> tools/snap_and_report.sh` | prints `1.` to `4.` and ends with `done: out/snap/<time>/report/pdf/`; the verdict is printed. Without `--paid` the checklist rows stay open and the label is not read | `FAILED at step 1`: ssh does not reach the robot (`ssh <user>@<address> true`), or no frame arrived: step 2.2. `FAILED at step 3`: the frames folder is empty. `FAILED at step 4`: read `out/snap/<time>/report/protocol_java.log` |
| 2.4 The same with the two paid checkers and Telegram | [LAPTOP] | `set -a; . ./.env; set +a; ROBOT=<user>@<robot address> tools/snap_and_report.sh --paid --send` | 2 or 3 paid requests; the last lines say `Telegram: ok` and the PDF arrives in the chat | `REFUSED: TELEGRAM_BOT_TOKEN ...`: the variables are not in `.env`. `HTTP 401` in the output: the OpenAI key is not valid any more; the form still comes, with a note. No ladder box: the form says so and the whole picture is checked |
| 2.5 Without ssh: frames that are on the laptop already | [LAPTOP] | `SNAP_FROM=<folder with pictures> tools/snap_and_report.sh [--paid] [--send]` | as 2.3 | |

What the form can show from one frame: the verdict, the DO NOT USE block (found by colour and shape, free),
type and material and the checklist rows (paid visual checker), and the label only if it is in the frame
at about 350 px length or more and sharp, which on the recorded bags meant the robot about 0.6 m from the ladder
and standing still.

## 3. Record a tour, copy, map, walk-by

| Step | Shell | Command | Right when | If it fails |
|---|---|---|---|---|
| 3.1 Record while a person drives the robot around the ladders by remote control | [SENSOR] | `ros/record.sh tour_<n>` , Ctrl-C at the end | it lists `/scan_cloud`, the camera topics and `/imu/data` among the recorded topics | `/scan_cloud is not visible in this shell: not recording`: this is the robot shell; `source ros/env_sensors.sh` |
| | | How to drive for a good result: each ladder whole in the picture from 1.5 to 2.5 m for a few seconds, then up to about 0.6 m in front of its label, **stand still 2 s**, then on. Measured on four bags: the label was read at 345 to 376 px length (robot 0.56 to 0.68 m from the ladder's place on the map; that is our tracker's distance, not a measured camera-to-label distance) and not at 226 to 275 px; the longest crops of two tours were smeared by motion and useless | | |
| 3.2 Copy the bag | [LAPTOP] | `scp -r <user>@<robot address>:<folder of the bag> bags_robot/ssp_bags/` | the folder holds `metadata.yaml` and the `.db3` file | a `.db3.zstd` file: unpack it first (`PROGRESS.md`, "the new bag", says how) |
| 3.3 Frames, odometry, map, walk-by, one form per ladder (free) | [LAPTOP] | `tools/walk_by_bag.sh bags_robot/ssp_bags/tour_<n>` | ends with a summary: number of ladders, one PDF path per ladder under `out/walkby/tour_<n>/ladder_NN/pdf/`; the map picture is `out/bag/tour_<n>/map/top_view.png` | `REFUSED: ... jar`: `tools/rebuild_protocol_jar.sh` or `gradle -p protocol jar`. Fewer ladders than stand there: look for `not a ladder record` in the output. More records than ladders: a track of 2 to 4 sightings at the image edge is a second record of a ladder (seen on all four bags); the pictures in `ladder_NN/photos/` show which. It takes about one minute per 100 frames on the laptop's GPU. Every ladder is finished at the end of the tour, with all the tour showed of it |
| 3.4 The same with the paid checkers | [LAPTOP] | `set -a; . ./.env; set +a; tools/walk_by_bag.sh bags_robot/ssp_bags/tour_<n> --out out/walkby/tour_<n>_paid --paid` (add `--send` for Telegram) | at most two paid requests per ladder, 16 per run | as 2.4 |
| 3.5 Video and map picture for the pitch | [LAPTOP] | `tools/make_demo_video.sh out/bag/tour_<n>` | `out/walkby/tour_<n>/demo/walk.mp4` and `map.png` | `tracks.json` missing: the walk-by of that folder is older than 29 Nov; run 3.3 again. Look at the video before showing it: a person the detector misses is not pixelated |

## 4. Click-to-go

Needs `/scan_cloud`, `/imu/data` (domain 1) and the bridge to the robot (domain 0) in ONE domain. As the
robot is set up they are in two: first do `HANDOVER.md`, "Two ROS domains", way 1 or way 2, with the
challenge lead. Until then this scenario runs only in simulation (4.0).

| Step | Shell | Command | Right when | If it fails |
|---|---|---|---|---|
| 4.0 In simulation, no robot | [LAPTOP], ROS 2 sourced | `PYTHON=.venv/bin/python tools/click_to_go_sim.sh` | RViz opens with the map; click "2D Goal Pose" on the light floor: a green path appears and the yellow outline walks along it (run on 29 Nov: a goal 2.95 m away reached in about 10 s at 0.3 m/s, a goal inside a box refused; `out/examples/click_to_go/rviz_sim.png`). "Camera" says "No Image": the simulated robot has no camera | no map in RViz: `out/click_sim/localize.log`; "could not build the map": kiss-icp is missing in that Python |
| 4.1 A map of the room | [LAPTOP] | scenario 3.1 to 3.3 once; copy `out/bag/tour_<n>/map` to the robot PC | | |
| 4.2 Shadow first: nothing is sent to the robot | one-domain shell | `ros2 launch ros/click_to_go.launch.py map:=<map folder> tf_topic:=/ssp/tf tf_static_topic:=/ssp/tf_static` | RViz: the map, the scan on the walls, the outline where the robot stands. The bridge says `SHADOW MODE`. A clicked goal draws a path and the bridge prints `would send: Move ...` | the scan does not lie on the walls: "2D Pose Estimate" where the robot really stands. Displays with "No transform": `ros/frames_node.py` is not running or the driver's `world` frame interferes (`HANDOVER.md`, "One TF tree") |
| 4.3 Real: **free way, remote control in hand** | one-domain shell | the same command with `enable:=true` | the robot walks to the clicked goal at up to 0.3 m/s and stops by itself; it stops when something is within 0.70 m ahead | it does not move: read the follower's line in the terminal (`obstacle`, `localisation INVALID`, `turning first`). `localisation INVALID` for more than a few seconds: stop, and set the pose with "2D Pose Estimate" (the localiser finds its way back by itself only while the scan still fits the map near the last believed pose). Ctrl-C ends everything; the bridge sends StopMove |

## 5. Review on the phone (Telegram), simulation only for motion

The site manager looks at the ladders of one walk-by on the phone and can override the robot's verdict.
**Robot motion from Telegram is simulation only**: `tools/telegram_review.py` never talks to the real robot.
With `--sim` its goals go to the simulated robot of `tools/click_to_go_sim.sh` (ROS_DOMAIN_ID 87, this
computer only); without `--sim` a goal is only printed and the bot answers "robot motion disabled".

```bash
# terminal 1: the simulated robot (add nothing: RViz opens; --no-rviz without it)
PYTHON=/home/oguz/site-safety-patrol/.venv/bin/python tools/click_to_go_sim.sh
# terminal 2: the bot (token and chat id from .env; only that chat is answered)
/home/oguz/site-safety-patrol/.venv/bin/python tools/telegram_review.py --records out/walkby/tour4_paul_model_paid --sim
```

On the phone, in the chat with the bot: `/start` -> a ladder (e.g. "L3: PLEASE CHECK") -> its photo, verdict
and reasons -> "Send robot there" (answers "on the way", then "arrived" or the planner's refusal) or
"OK" / "NOT OK" (the form of that ladder comes back as a PDF) -> "Back".

- **The override is recorded, the robot's verdict is kept**: `<ladder folder>/override.json` (who, when,
  robot's verdict, manager's verdict; every override is kept), one more line in the record's `remarks`, and
  the form written again by the Java protocol under `<ladder folder>/review/pdf/`. The form's result line
  is still the robot's; its line "Standort/Abteilung" reads `Manuell gesetzt: <verdict> | Roboter: <verdict>`.
  The name and the time do not fit into that field: they are in `override.json` and in the remarks.
- **One simulator and one bot at a time.** A second `tools/click_to_go_sim.sh` is refused by the script (two
  simulated robots on one ROS domain mix their scans). A second bot on the same token is refused by Telegram:
  the bot then prints "HTTP 409 ... only one telegram_review.py per token may run" and keeps trying.
- If "Send robot there" answers `refused ... no valid pose to plan from`: the localiser has lost its pose.
  End the simulator with Ctrl-C and start it again, or set the pose with "2D Pose Estimate" in RViz.
- `--sim` needs ROS 2 in the bot's shell (`source /opt/ros/jazzy/setup.bash`); without it the bot says so and ends.
- The goal is 1.5 m from the ladder's map position, on the side of the map's origin, facing the ladder.
  The simulated room is not the room of the bag: the goal's numbers are the bag's, the walls are not.
  Tried 29 Nov without Telegram: two of tour4's goals reached, a goal in an obstacle and one 29 m away refused.

## After the demo: what to send back

The folder of the recorded bag, `out/snap/<time>/` of scenario 2, and the terminal output of any step that
failed.

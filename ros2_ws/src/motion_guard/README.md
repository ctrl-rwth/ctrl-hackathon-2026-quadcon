# motion_guard: safety layer for the B2's motion

Sits between navigation and the robot. Navigation says where it wants to go; the guard decides how
much of that is safe, and `sport_bridge` is the **only** node that sends walking commands to the B2.

```
navigation ──/cmd_vel_nav──► guard_node ──/cmd_vel_safe──► sport_bridge ──/api/sport/request──► B2
                               ▲   ▲   ▲
        /scan_cloud (lidar) ───┘   │   └── /safety/estop, /safety/person_detected
        /lowstate (IMU, battery, motor temperatures)
                               │
                               └──► /safety/status (JSON, 20 Hz) + ~/.ros/motion_guard_events.csv
```

**Principle: when in doubt, stop.** Missing or old data can only slow the robot down or stop it.
The Unitree remote control (and its damping button) stays the primary emergency stop; this layer
is a second line of defence, it does not replace a person holding the remote.

## What it checks

| Check | Rule (defaults in [config/guard.yaml](config/guard.yaml)) | Result |
|---|---|---|
| E-stop | `/safety/estop` true, latched until `ros2 service call /safety/reset std_srvs/srv/Trigger` | STOP |
| Tilt | body roll/pitch > 20° (from the IMU quaternion) | STOP |
| Battery | < 10 % stop, < 20 % half speed (simulator: not reported, ignored) | STOP / SLOW |
| Motors | any leg motor > 85 °C stop, > 70 °C half speed | STOP / SLOW |
| Fresh data | no lidar, robot state or navigation command for 0.5 s | STOP |
| Speed | max 0.6 m/s forward, 0.3 m/s sideways, 0.8 rad/s turning | clamped |
| Soft start | speeds grow by at most 0.8 m/s² (stopping is always immediate) | smoothed |
| Obstacles | from the body edge, in the direction of travel: < 0.45 m stop; from 1.2 m down to 0.45 m the speed limit drops from 0.6 to 0.1 m/s, so the robot still reaches the stop line. Moving *away* is always allowed | STOP / SLOW |
| Turning | on the spot the corners sweep ~0.05 m beyond the front/back and ~0.40 m beyond the sides; turning slows when less than 0.25 m is left after that sweep, stops below 0.05 m | SLOW / STOP |
| People | `/safety/person_detected` true (from the camera team) → 30 % speed | SLOW |
| Guard crash | `sport_bridge` stops the robot if `/cmd_vel_safe` is silent for 0.3 s | STOP |
| Bridge shut down | Ctrl-C or `kill` on `sport_bridge` → sends `StopMove` before exiting | STOP |

Not covered by software: `kill -9` of `sport_bridge` or a lost Wi-Fi link. Test on the real B2
what it does then (walking slowly, kill the bridge) and keep the remote in hand.

## Files

| File | What |
|---|---|
| `motion_guard/guard_core.py` | All safety rules, plain Python, no ROS. **Start reading here.** |
| `motion_guard/cloud_utils.py` | Lidar points → free distance front/back/left/right (numpy) |
| `motion_guard/guard_node.py` | ROS 2 node: subscribes, calls `guard_core`, publishes |
| `motion_guard/sport_bridge.py` | ROS 2 node: `/cmd_vel_safe` → B2 sport service (`Move` 1008, `StopMove` 1003) |
| `motion_guard/fake_obstacle.py` | Test tool: a fake wall on `/scan_cloud` |
| `motion_guard/guard_view.py` | Live terminal view of `/safety/status` (for demos and debugging) |
| `motion_guard/demo_wall.py` | 45 s scripted demo: approach, stop, back away, worker, e-stop |
| `config/guard.yaml` | Every threshold and topic name |
| `test/` | 40 unit tests (pytest; also run by `python -m pytest -q` from the repo root) + `sim_smoke_test.sh` (end-to-end, against the simulator) |

## Build and test (in the kit's `unitree-ros` container)

The container mounts `~/Desktop/safety/ws` as `/ws`. Copy the package there, then:

```bash
rsync -a --delete ros2_ws/src/motion_guard/ ~/Desktop/safety/ws/src/motion_guard/   # on the Mac
docker exec -it unitree-ros bash                                                     # then inside:
cd /ws && colcon build --packages-select motion_guard && source install/setup.bash
python3 -m pytest -q src/motion_guard/test/          # unit tests, < 1 s
bash src/motion_guard/test/sim_smoke_test.sh          # end-to-end against the MuJoCo B2, ~30 s
```

`sim_smoke_test.sh` drives a fake wall closer while "navigation" asks for 0.5 m/s and prints the
guard's status at each step: IDLE → SLOW (0.47 m/s at 1 m) → OK → STOP at 0.3 m → backing away
allowed → E-STOP → reset → IDLE.

## Run

```bash
ros2 launch motion_guard guard.launch.py                     # dry run: logs, sends nothing
ros2 launch motion_guard guard.launch.py drive:=true         # really drives the B2
ros2 launch motion_guard guard.launch.py fake_obstacle:=true # simulator, fake wall at 1 m
ros2 topic echo /safety/status --field data                  # watch the decisions live
```

## Demo: the robot stops in front of a wall (simulator)

The simulated B2 cannot walk and has no lidar, so `demo_wall` plays navigation, the camera team
and the operator, and moves a fake wall closer at the speed the guard lets through. Two terminals:

```bash
# Terminal 1: the screen to film (make the window at least 80 columns wide)
docker exec -it unitree-ros bash -ic "source /ws/install/setup.bash && ros2 run motion_guard guard_view"
# Terminal 2: the 45 s scenario (dry run is forced: the demo's lidar is fake)
docker exec -it unitree-ros bash -ic "source /ws/install/setup.bash && ros2 launch motion_guard guard.launch.py demo:=true"
```

What you see: 2.5 m → full speed → braking from 1.05 m → STOP at 0.45 m (navigation still asks
0.5 m/s) → backing away allowed → worker visible: 30 % speed → e-stop → reset → stops at the wall
again. Record with macOS `Cmd+Shift+5` → "Record Selected Portion".

A short STOP with `NO_ROBOT_STATE, NO_LIDAR, NO_COMMAND` all at once means the computer was too
busy to run the guard on time (MuJoCo's software rendering uses ~6 of the Docker VM's 8 cores).
Stopping is the right reaction; on the real robot MuJoCo is not running.

**For the jury, film the real thing too:** B2 + real wall or ladder + `guard_view` on the laptop,
filmed together with a phone, and a tape measure showing the stop distance.

## Closest to the real robot: the kit's B2, walking, with a LiDAR

`test/kit_b2_sim.py` takes the SMAROBIX kit's B2 (Unitree's model and the kit's scene) and adds
the two things the kit does not simulate: Unitree's sport service (it obeys the real
`/api/sport/request` Move/StopMove messages; the body moves kinematically, no leg physics) and a
LiDAR with the bag's 32 rings on the B2's head (`/scan_cloud`). It also publishes `/lowstate` and
`/sportmodestate`. The guard and the bridge run **unchanged with `drive:=true`**, on DDS domain 2
so they never touch the kit's own simulator (domain 1).

```bash
# once: the robot side runs in the kit's robot container, which has the virtual desktop
docker exec unitree-robot mkdir -p /tmp/live
docker cp ros2_ws/src/motion_guard/test/kit_b2_sim.py unitree-robot:/tmp/live/
docker exec unitree-robot bash -c 'python3 -m venv --system-site-packages /tmp/live/rosvenv && /tmp/live/rosvenv/bin/pip install mujoco "numpy<2"'

# robot side: window on the kit desktop, route played by itself (drop --auto to drive with the arrows)
docker exec -d unitree-robot bash -c 'source /opt/ros/humble/setup.bash; source /opt/unitree_ws/install/setup.bash; export ROS_DOMAIN_ID=2 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp CYCLONEDDS_URI=file:///opt/kit/cyclonedds-lo.xml DISPLAY=:2; cd /tmp/live && exec /tmp/live/rosvenv/bin/python kit_b2_sim.py --auto > /tmp/live/kit_b2.log 2>&1'

# our side, exactly as on the robot, really driving
docker exec -it -e ROS_DOMAIN_ID=2 unitree-ros bash -ic "source /ws/install/setup.bash && ros2 launch motion_guard guard.launch.py drive:=true"
docker exec -it -e ROS_DOMAIN_ID=2 unitree-ros bash -ic "source /ws/install/setup.bash && ros2 run motion_guard guard_view"

# stop the robot side (the window ignores a plain kill)
docker exec unitree-robot pkill -9 -f "python kit_b2_sim"
```

Watch it on the kit's noVNC page. The route: walk over three 8 cm bars (stepped over, not
obstacles), stop 0.44 m before the stairs while navigation still asks 0.5 m/s, turn round (slowly
while the stairs are close), stop 0.44 m before the big block. Without the guard
(`ros2 run motion_guard sport_bridge --ros-args -p dry_run:=false -p cmd_topic:=/cmd_vel_nav`)
the B2 walks into the stairs after 2.6 s and stays stuck there.

Assumption to check on the real B2: a Move keeps the robot walking for 0.5 s (`MOVE_HOLD`).

## Closed loop in Oguz's site simulator

`test/oguz_sim_check.py` drives the same route twice through Oguz's MuJoCo site (branch
`oguz/sim-e2e`, real ladders, the bag's 32-ring LiDAR), without and with the guard. No ROS needed:

```bash
pip install mujoco numpy opencv-python-headless pyyaml
PYTHONPATH=<oguz/sim-e2e checkout>:ros2_ws/src/motion_guard python ros2_ws/src/motion_guard/test/oguz_sim_check.py run.json
```

Last result (default site): without guard it hits step ladder L5 at 8.2 s and the outer wall at
21.1 s; with guard no contact, closest 0.41 m, a column 0.23 m beside the path does not slow it,
and a 1 s LiDAR outage stops it (0.5 s after the last scan, the `cloud_timeout`).

**Watch it in 3D on your laptop** (`test/oguz_sim_live.py`, MuJoCo window, guard zones and LiDAR
points drawn in the scene). On a Mac, once:

```bash
git worktree add --detach ../oguz-sim origin/oguz/sim-e2e      # Oguz's code next to ours
/opt/homebrew/bin/python3.11 -m venv ~/.venvs/b2sim
~/.venvs/b2sim/bin/pip install mujoco numpy opencv-python-headless pyyaml
```

Then (`mjpython` is needed on macOS for the window; use `python` on Linux):

```bash
~/.venvs/b2sim/bin/mjpython ros2_ws/src/motion_guard/test/oguz_sim_live.py --oguz ../oguz-sim --auto
~/.venvs/b2sim/bin/mjpython ros2_ws/src/motion_guard/test/oguz_sim_live.py --oguz ../oguz-sim            # drive with the arrow keys
~/.venvs/b2sim/bin/mjpython ros2_ws/src/motion_guard/test/oguz_sim_live.py --oguz ../oguz-sim --auto --no-guard
```

Optional, to see the real B2 instead of a box: `bash ../oguz-sim/tools/fetch_b2_model.sh` (31 MB).

If Homebrew's Python is broken (`pip` fails with `invalid literal for int()` in `truststore`, or
`import plistlib` fails on `libexpat`), show the window on the kit's virtual desktop instead, with
nothing installed on the Mac:

```bash
docker exec unitree-robot mkdir -p /tmp/live
docker cp ../oguz-sim unitree-robot:/tmp/live/oguz_sim
docker cp ros2_ws/src/motion_guard unitree-robot:/tmp/live/motion_guard
docker exec unitree-robot bash -c 'python3 -m venv /tmp/live/venv && /tmp/live/venv/bin/pip install mujoco numpy opencv-python-headless pyyaml'
docker exec -d unitree-robot bash -c 'cd /tmp/live && DISPLAY=:2 /tmp/live/venv/bin/python motion_guard/test/oguz_sim_live.py --oguz /tmp/live/oguz_sim --auto > /tmp/live/live.log 2>&1'
```

Then open the kit's noVNC page (`http://localhost:6081/vnc.html`, or the port your compose file
publishes) and click Connect. Stop it with `docker exec unitree-robot pkill -f oguz_sim_live`.

## Replay the payload rosbag

Replay the payload rosbag (it has `/scan_cloud`, `/imu/data` and `/tf`, but no `/lowstate`).
Not tested yet: check the `lidar` field of `/safety/status` for the frame names first.

```bash
ros2 bag play <bag_folder> --clock --loop
ros2 run motion_guard guard_node --ros-args --params-file install/motion_guard/share/motion_guard/config/guard.yaml \
  -p state_source:=imu -p use_sim_time:=true
```

## First run on the real B2 (checklist)

1. Someone holds the Unitree remote the whole time. Agree on who presses damping.
2. Start in dry run. Robot standing, nothing within 2 m: `/safety/status` must say IDLE with all
   distances `null` or > 1.2 m. If `front` shows ~0.1–0.3 m with nothing there, the floor or the
   robot's own body is seen as an obstacle: raise `obstacle_z_min` or `body_half_length`.
   If `lidar` says `no TF base_link <- ...`, fix `base_frame` (see `ros2 run tf2_tools view_frames`).
3. Walk a person slowly towards the robot's front, back and sides: the matching distance must drop.
4. `drive:=true` with `max_vx: 0.3`. Drive towards a wall with navigation (or
   `ros2 topic pub -r 20 /cmd_vel_nav geometry_msgs/msg/Twist "{linear: {x: 0.3}}"`):
   the robot must stop ≥ 0.45 m before it. Measure the real gap with a tape: that is our evidence.
5. Only then raise the speed limits.

## Troubleshooting

- `rcl node's rmw handle is invalid`: too many leftover ROS nodes on the simulator's loopback DDS.
  `pkill -f lib/motion_guard/` in the container, then start again.
- The robot does not move with `drive:=true`: check `/safety/status` (reasons), then that the B2 is
  in normal sport mode (not damping) and nothing else is sending `/api/sport/request`.

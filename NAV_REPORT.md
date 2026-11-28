# Navigation report

Branch `night/sim-e2e`, started 28 Nov 2026. Not pushed, not merged. This file grows step by
step; a step is only listed as done when its acceptance test was run. Only what was run is
reported, with the command.

## Step 1. Mapping: done

`ssp/mapping.py`, `ssp/imu.py`, `ssp/motion.py`, `tools/build_map.py`.

```bash
python tools/build_map.py out/bag/rosbag2_2026_11_28-00_48_42          # real bag -> <run>/map/
python tools/sim_teach.py out/nav/default/teach --site default         # simulated teach drive (the teleoperator's stand-in)
python tools/build_map.py out/nav/default/teach
python tools/score_map.py out/nav/default/teach --site default         # truth, for scoring only
```

Per scan: guess the motion (turn from the IMU, translation as in the last interval), unbend
the scan with its per-point times, register it with KISS-ICP's ICP against the map so far,
add it. The grid takes the points 0.15 to 1.6 m above the floor that the same scan sees.
The map frame starts on the floor under the LiDAR at the first scan; no extrinsic is used.

**Acceptance**

| Test | Required | Measured |
|---|---|---|
| Site `default`: occupied cells within 0.2 m of a true obstacle | 95 % | **100 %** of 2825 cells |
| Real bag: end pose to start pose | under 0.3 m | **0.26 m** |

The 0.2 m is now the exact distance from the cell centre to the nearest footprint of the
floor plan. The 95.5 % and 96.7 % quoted in `NIGHT_REPORT.md` were measured more loosely
(obstacles grown by 0.1 m, then a window of two cells).

**The turn comes from the IMU, and that is what makes the map good.**
`yaw_rate = angular_velocity . gravity_unit`, both in the IMU frame, so no mounting is needed.

| Simulated teach drive, 4674 scans, 158 m | with the IMU | turn guessed from the last scan (plain KISS-ICP) |
|---|---|---|
| Path error after one rotation and shift, RMS / largest | 0.032 / 0.171 m | 0.070 / 0.386 m |
| Heading error, RMS / largest | 0.23 / 1.55 deg | 1.35 / 11.3 deg |
| Length of the estimated path (true: 158.4 m) | 164.0 m | 207.4 m |
| Points in the voxel map (fewer = sharper) | 364 115 | 465 356 |

With an IMU that reports no orientation (gravity from the low-passed accelerometer; script
typed into the shell): 0.035 / 0.231 m and 0.20 / 1.48 deg, the grid still 100 %.

| Real bag, 364 scans | with the IMU | without |
|---|---|---|
| End to start | 0.259 m | 0.256 m |
| Length of the estimated path | 16.9 m | 18.7 m |
| Points in the voxel map (fewer = sharper) | 477 462 | 514 499 |
| LiDAR above the floor, seen in the scans | 0.724 m (0.704 to 0.745) | the same |

On the bag there is no truth. The shorter path and the smaller map say the same as the
simulation (less jitter), but they do not prove it.

Weak: no loop closure, so the error grows with the drive. 3 of the 1558 grid scans of the
simulated drive showed no floor and fell back to the odometry's height. People who stood
still while the bag was recorded are in its map as obstacles.

### The simulated IMU (checked before step 2)

Asked: does the simulator give angular velocity and linear acceleration at 100 Hz in the
layout of the bag's `imu.csv`? **Yes, no field was missing**: the same eleven columns
(`stamp, qx, qy, qz, qw, wx, wy, wz, ax, ay, az`), 100.0 Hz (the bag: 99.8 Hz with single
gaps of 20 ms), rad/s and m/s^2, orientation filled in both.

But three things in the values were not what a real IMU gives, and all three flattered the
navigation. Changed in `sim/robot.py` and `sim/sensors.py` (preset `BAG`):

| | Before | Now |
|---|---|---|
| Angular velocity | roll, pitch and yaw rate written into x, y, z; exact, no error | the rotation between two samples in the IMU's own frame (what a gyroscope measures), plus a constant error of (0.90, 0.15, 0.26) deg/s and noise of (0.26, 0.04, 0.06) deg/s per sample |
| Acceleration | gravity plus white noise of the bag's walking level, also at rest | gravity, plus the robot's own change of velocity, plus noise at the bag's resting level (0.005 to 0.012 m/s^2) or walking level (0.95, 1.29, 2.33 m/s^2) |
| Mounting | IMU axes = body axes | rolled 2, pitched -3, yawed 35 deg; told to nobody |

The gyroscope numbers are the mean and the standard deviation of the bag's first 0.9 s, in
which the robot is at rest (acceleration noise 0.01 m/s^2). One second of one recording; the
mean may be the robot settling, not a bias. `CONFIRM`. The mounting is made up on purpose:
the real one is unknown, so the stack must not depend on it, and now it cannot.

The step 1 numbers above were measured again with this IMU. With the exact gyroscope they
were 0.031 / 0.224 m and 0.22 / 1.63 deg: the realistic errors change nothing that matters.

Both acceptance tests of step 1 were run again on 28 Nov after a power cut, from a clean copy of
the commit: the same numbers, and a map that is identical bit for bit. (The 2790 cells that
stood in the table above were from the run before the simulated IMU was changed.)

## Step 2. Localisation: done, with one exception under (c)

`ssp/localize.py`, `ssp/navconfig.py`, `config/nav.yaml`, `tools/localize_run.py`,
`tools/score_localization.py`, `tools/start_pose_sweep.py`.

```bash
python tools/sim_teach.py out/nav/default/drive2 --site default --seed 1       # the taught loop again, other sensor noise
python tools/localize_run.py out/nav/default/drive2 --map out/nav/default/teach/map
python tools/score_localization.py out/nav/default/drive2 --teach out/nav/default/teach      # truth, for scoring only
B=out/bag/rosbag2_2026_11_28-00_48_42
python tools/build_map.py $B --end 18.15 --out $B/map_first_half
python tools/localize_run.py $B --map $B/map_first_half --start 18.2 --start-pose map-end
python tools/start_pose_sweep.py out/nav/default/drive2 --map out/nav/default/teach/map       # 18 minutes on 22 cores
```

Per scan: guess the motion since the last valid pose (translation as in the last interval,
turn from the IMU, `ssp/motion.py`), unbend the scan with it, register it against the map
with KISS-ICP's ICP from that guess, then measure the fit: the share of scan points with a
map point within 0.10 m (inlier share) and their mean distance (mean residual). The map is
filled once and never written to (a test compares it before and after). A fix is INVALID if
too few points, too few inliers, inliers too far off, or a result further from the guess
than the robot can have moved. An INVALID fix hands out the last valid pose unchanged, with
its age; nothing is extrapolated. The start pose comes from `config/nav.yaml`
(`localisation.start_pose`: `map-start`, `map-end` or x, y, yaw).

**Acceptance**

| Test | Required | Measured |
|---|---|---|
| (a) Simulation, site `default`, the taught loop driven again: position error | RMS under 0.10 m, largest under 0.30 m | **0.026 m / 0.174 m**; heading 0.18 / 0.94 deg; 4673 scans scored, none INVALID |
| (b) Real bag: map from the first 18.15 s, the rest localised (181 scans) | report | inlier share: median **0.89**, 5 % of the scans below 0.79, lowest 0.77. Mean residual: median **3.8 cm**, largest 4.5 cm. INVALID: **0 of 181** |
| (c) Time per scan on this laptop | under 100 ms | following: mean 14.9 ms, 99 % under 37 ms, slowest **65 ms** (simulation, 4673 scans); mean 20.3 ms, slowest 46 ms (bag). **The first fix: 208 ms (simulation), 213 ms (bag)** |
| (d) Start pose wrong by 0.2 m and 10 deg | converges | **16 of 16 tries right** in simulation; no wrong pose accepted anywhere in the tables below |

(c) is not met for one kind of fix, and that is by design. The first fix, and every fix after
an INVALID one, is a search: the registration is run from the guess turned by 0, +-7 and
+-14 deg, coarse then fine, and the best fit wins. It costs ten registrations instead of one.
(Why five starts: the comment in `ssp/localize.py` records that one registration alone settled
in a neighbouring minimum 1.5 deg and 4 cm off in 2 of 16 tries and looked perfect to the
limits. That was measured before the power cut and not repeated today.) During a search the
pose is INVALID or not there yet, so the follower commands zero: the robot stands. If "under
100 ms for every scan" is to hold without exception, the five starts can be spread over five
scans (0.5 s until the first pose). Not done; say so if it should be.

**What the numbers of (a) do and do not show.** The second drive is the same scripted tour
with other sensor noise, so it stays on the path the map was made from. How the localiser
does off that path is only tested in closed loop (step 6). The errors are measured in the
map, laid onto the world with one rotation and one shift fitted over the mapping drive; the
map's own distortion (0.032 m RMS, 0.171 m largest) is therefore part of them: the largest
error, 0.174 m, is about what the map itself is off at its worst place.

**(b) on the real bag has no truth.** What it shows: in a hall with people walking, in a map
that is 18 s old, every scan of the second half was accepted, with 77 to 93 % of its points
explained by the map. That is why the inlier limit is relative: a fix is refused when its
inlier share is more than 0.15 below the median of the last 50 valid ones, or below 0.60 in
any case. In simulation the share is 0.98 to 1.00 and a fixed limit of 0.9 would do; in the
hall it would refuse everything.

**The delay tau, for the follower (step 4).** A pose describes the END of a scan. It is ready
after the runtime above and is then used until the next one is ready, 0.10 s later. So the
pose in use is between 0.015 s and 0.10 s + 0.065 s = **0.17 s** old (worst case measured;
0.07 s on average). What the robot adds between a command and its motion is not known;
step 7 tests 0.2 s. `CONFIRM` on the robot.

**(d) Where it stops converging.** The robot stands; the localiser is started from the right
pose moved by a distance (eight directions) and turned by an angle (both ways) and given
five scans. "Right" = within 5 cm and 1 deg of the pose found from the right start (no truth
needed). Cells: right / refused / WRONG BUT ACCEPTED, out of 16 tries (8 or 2 or 1 in the
first row and column).

Simulation, `out/nav/default/drive2` in the map of the mapping drive:

```
registration alone: pulled in / tries
turn \ distance       0.00 m     0.10 m     0.20 m     0.30 m     0.40 m     0.50 m     0.75 m     1.00 m
     0 deg              1/1        8/8        8/8        8/8        8/8        8/8        8/8        8/8
     5 deg              2/2      16/16      16/16      16/16      16/16      16/16      16/16      16/16
    10 deg              2/2      16/16      16/16      16/16      16/16      16/16      16/16      15/16
    15 deg              2/2      16/16      16/16      16/16      16/16      16/16      16/16      16/16
    20 deg              2/2      16/16      16/16      16/16      16/16      16/16      16/16      14/16
    30 deg              2/2      16/16      16/16      14/16      14/16      13/16      12/16      12/16
    45 deg              0/2       0/16       3/16       2/16       1/16       0/16       1/16       1/16

with the limits: right / refused / WRONG BUT ACCEPTED
turn \ distance       0.00 m     0.10 m     0.20 m     0.30 m     0.40 m     0.50 m     0.75 m     1.00 m
     0 deg            1/0/0      8/0/0      8/0/0      8/0/0      8/0/0      8/0/0      0/8/0      0/8/0
     5 deg            2/0/0     16/0/0     16/0/0     16/0/0     16/0/0     16/0/0     0/16/0     0/16/0
    10 deg            2/0/0     16/0/0     16/0/0     16/0/0     16/0/0     16/0/0     0/16/0     0/16/0
    15 deg            2/0/0     16/0/0     16/0/0     16/0/0     16/0/0     15/1/0     0/16/0     0/16/0
    20 deg            1/1/0     10/6/0     11/5/0     12/4/0     12/4/0     10/6/0     0/16/0     0/16/0
    30 deg            0/2/0     0/16/0     0/16/0     0/16/0     0/16/0     0/16/0     0/16/0     0/16/0
    45 deg            0/2/0     0/16/0     0/16/0     0/16/0     0/16/0     0/16/0     0/16/0     0/16/0
```

Read: without the limits the registration finds the right pose from every start up to 0.75 m
and 20 deg off, and from most at 1 m. At 30 deg it still does from nearby starts; at 45 deg it
does not. With the limits a start up to 0.5 m and 15 deg off always ends right. Beyond 0.5 m
or 20 deg the first fix is refused (that is the limit `search_jump`), and at 20 deg about a
third are refused because the correction itself is at the limit. No start in the table ended
in a wrong pose that was accepted.

The same sweep on the organisers' bag was started and stopped after 19 minutes without a
result, to free the machine for the closed-loop runs. It is not reported here.

Weak: a pose that is 0.1 m or 1 deg off fits as well as the right one, so the quality
numbers cannot see small errors. A place that looks the same a step further on (a long
corridor) is not told apart. The limits (`Limits`) come from one simulated site and one 36 s
bag: `CONFIRM` on the real course.


## Step 3. Planning: done

`ssp/planner.py`, on the A* and the grid of `ssp/gridmap.py`.

```bash
python -m pytest -q tests/test_planner.py            # 10 tests
```

Occupied cells are grown by the robot's half width plus a margin (0.23 m + 0.20 m, both
`CONFIRM`), and every cell the mapping drive never saw is blocked. A* over what is left,
8-connected; then waypoints that a straight free line can skip are dropped. A goal in a
blocked cell is moved to the nearest free cell if one lies within 0.5 m, and the plan says by
how much (`Plan.goal_moved_m`); a start in a blocked cell is treated the same way. No plan
comes with the reason (`Plan.why`).

The step has no number to meet; what the tests check is its acceptance: an open room is two
waypoints; a path round a wall keeps the grown distance and has a tenth of the A* cells or
fewer; a goal 0.15 m from a wall is moved and reported; a goal in the middle of a 2 m block
gives no plan and says why; an unseen gap in a wall is not planned through; a 0.6 m passage
is closed for this robot and open for a smaller one.

Changed in `ssp/gridmap.py`: obstacles were grown by whole cells (0.43 m became 0.5 m); they
are now grown by the distance asked for.

Weak: the planned point is the body centre and the map is grown by half the WIDTH. The B2 is
1.1 m long; turning on the spot it sweeps 0.55 m. Next to a wall a planned turn can therefore
bring nose or tail closer than the margin. Nothing here replans around something that was
not there while mapping; the follower's stop zone is what keeps the robot off it.

## Step 4. Waypoint follower: done

`ssp/follow.py`.

```bash
python -m pytest -q tests/test_follow.py             # 14 tests
```

`v_body = sat(Kp R(yaw)^T (p_goal - p))`, `wz = sat(Kyaw wrap(yaw_goal - yaw))`, limits at
half of `ssp.interfaces.SpeedLimits` (0.30 and 0.15 m/s, 0.5 rad/s), `sat` shortening the
vector without turning it. Zero inside 0.15 m and 5 deg. Zero, with the reason in
`Command.stop`, when the localisation is INVALID, the pose older than 0.3 s, no scan for
0.3 s, LiDAR points in the stop zone, or the goal reached. The base's own watchdog
(`ssp.interfaces.Watchdog`, 0.5 s) stays the second line.

**Gain.** With a pose that is tau old the error obeys `e'(t) = -Kp e(t - tau)`: stable while
`Kp < pi / (2 tau)`, no overshoot while `Kp tau <= 1/e` (derivation in the module docstring).
tau = 0.17 s from step 2 plus 0.2 s for the robot's reaction (step 7's case) = 0.37 s, so the
limit is 4.2 1/s. Chosen `Kp = Kyaw = 1.0`: gain margin 4.2 (12 dB), and exactly the largest
gain without overshoot at that delay. A test integrates the delayed loop: 0.9 of the limit
dies out, 1.1 of it grows, the chosen gain does not overshoot; and a point robot with a pose
0.17 s old and commands 0.2 s late stops at the goal without passing it.

**The stop zone, checked on the organisers' bag** (364 scans, the robot walking at a median of
0.46 m/s; the numbers come from running `ssp.follow.points_in_stop_zone` over every scan of
the bag, typed into the shell):

| Strip | Scans with 3 or more points in it |
|---|---|
| straight ahead, 0.70 m, robot's own returns masked as a SPHERE of 0.35 m | 152 of 363 (42 %): its own legs |
| straight ahead, 0.70 m, own returns masked as the BOX that the bag shows | **2 of 364 (0.5 %)**, a real object (54 points) |
| straight ahead, 0.26 m (the shortest strip) | 0 of 364 |
| to the left / to the right, 0.51 m (side steps of at most 0.3 m only) | 32 / 3 of 364 |

The first row is what the first version did: it would have stopped the real robot every
other scan. The robot's own shoulders are in more than 80 % of the bag's scans, 0.12 to 0.28 m
to either side of the LiDAR and from 0.17 m behind to 0.07 m ahead of it; nothing of it is
seen ahead. The lower height limit stays 0.15 m: with 0.08 m, three or more points lie in the
strip between 0.35 and 0.70 m ahead in 14 of 364 scans (3.8 %), and in 13 when the floor is
fitted afresh in every scan.

**Two rules that the formula does not contain.** The LiDAR sees nothing behind +-135 deg, so
the translation is withheld when it would point further back than 90 deg. And further than
0.30 m from the goal the robot only translates when the goal is within 35 deg of straight
ahead: it turns first. `Command.held` says when. Both `CONFIRM`.

Weak: only the direction of travel is watched; nothing lower than 0.15 m or thinner than
three LiDAR points stops the robot; the side strips see the robot's own legs or whoever
walks beside it in 9 % of the bag's scans.

## Step 5. Mission: done

`ssp/mission.py`, `config/nav.yaml`.

```bash
python -m pytest -q tests/test_mission.py            # 20 tests, 10 of them the rule below
```

`teach_waypoints`: a waypoint whenever the driven trajectory is 0.5 m or 20 deg away from
the last one (measured against the last waypoint, so a standing robot's jitter adds none).
`Mission`: every 0.1 s one scan and the IMU samples since the last go to the localiser, its
pose, the goal and the scan to the follower, the command to the base. The patrol walks the
taught waypoints in order and takes a camera frame whenever the view has changed; then, for
every ladder the pipeline found, it goes to a whole-ladder view in front of the labelled side
and on to the label reading distance, stands still 1 s before every picture and makes the
inspection calls of the old simulated mission, in their order. What the mission knows of the
robot is `RobotIO`: scans, IMU samples, images in; velocity commands out; a clock.

The point that is steered is the body centre, `lidar_forward_m` (0.34 m, `CONFIRM`) behind
the LiDAR, because the robot turns about its centre.

Every stop is logged with its reason (`Mission.events`). A leg blocked for 5 s is given up;
so is one on which a motion is commanded for 3 s without the pose changing. Without a valid
pose for 10 s the patrol ends where the robot stands.

**No truth in steps 1 to 5.** `tests/test_mission.py` parses `ssp/mission.py`, `planner.py`,
`follow.py`, `localize.py`, `mapping.py`, `motion.py`, `imu.py`, `navconfig.py` and
`gridmap.py` and fails if one of them imports `sim`, reads `.truth`, `.footprints` or
`.ground_truth`, or opens `poses.csv` or `ground_truth.json`; and it fails if importing them
loads a simulator module.

**Closed loop without the simulator.** The same tests run the mission on a point robot in a
synthetic room (map from a taught drive, then scans in and commands out through the real
localiser, planner and follower): all taught waypoints reached with the believed pose never
more than 0.06 m from the true one; a crate that was not there while mapping stops the
robot, the leg is given up after 5 s, and neither LiDAR nor body centre comes nearer than
0.28 m; with nonsense from the LiDAR for 3 s it stands and goes on, for 60 s the patrol ends
after 10 s without a step; a robot that is held stops pushing after 3 s.

Three things differ from the owner's text, each for a reason:
- The label reading pose uses an arrival distance of 0.08 m instead of 0.15 m. A label is
  read from within 0.54 m; the pose aimed at is 0.40 m; 0.15 m of slack would often leave
  the camera too far.
- A waypoint that was taught while stepping sideways or backwards is walked to nose first
  and turned to the taught heading afterwards; a short step backwards is not taken at all.
  In the organisers' bag the robot moved in every direction of its body.
- The old mission's second label picture was taken after a 4 cm side step made with an
  open-loop command. Now it is taken 1 s later from the same place.

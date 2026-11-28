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
| Site `default`: occupied cells within 0.2 m of a true obstacle | 95 % | **100 %** of 2790 cells |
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

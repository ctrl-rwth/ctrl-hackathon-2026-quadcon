# Inspection of the organisers' bag (28 Nov 2026)

Bag: `rosbag2_2026_11_28-00_48_42` (sqlite3, one `.db3`, 4.3 GB), downloaded by Ogi as a zip. It is
kept outside git in `data/bags/`. Commands that produced the numbers below:

```
python tools/inspect_bag.py data/bags/rosbag2_2026_11_28-00_48_42
```

plus two one-off scripts for the distortion model, the per-ring elevation angles, the floor
plane under the LiDAR and 20 evenly spaced colour frames (written to `out/bag_frames/`,
not in git because people are visible in them).

## What is in it

Duration 36.6 s, 71 375 messages. The robot walks and turns in the hall.

| Topic | Type | Count | Hz |
|---|---|---|---|
| `/camera_depth/head/color/image_raw` | Image, 1280 x 720, `rgb8` | 1090 | 29.8 |
| `/camera_depth/head/color/camera_info` | CameraInfo | 1090 | 29.8 |
| `/camera_depth/head/depth/image_rect_raw` | Image, 848 x 480, `16UC1` (mm) | 1085 | 29.7 |
| `/camera_depth/head/depth/camera_info` | CameraInfo | 1085 | 29.7 |
| `/camera_depth/head/extrinsics/depth_to_color` | realsense2 Extrinsics | 1 | - |
| `/scan_cloud` | PointCloud2, frame `lidar_link` | 364 | 10.0 |
| `/rslidar_packets` | raw RoboSense packets | 31 667 | 866 |
| `/imu/data` | Imu, frame `imu_link` (Xsens) | 3645 | 99.7 |
| `/filter/quaternion`, `/filter/euler` | Xsens orientation filter | 3645 | 99.7 |
| `/imu/acceleration`, `/imu/angular_velocity`, `/imu/mag` | Xsens raw | 3640 | 99.6 |
| `/tf` | only `world -> imu_link` (rotation only) | 3645 | 99.7 |
| `/tf_static` | only the camera's internal frames | 1 | - |

Not in the bag: odometry, `cmd_vel`, any Unitree state topic, the D457's own IMU, an aligned
depth topic, a point cloud from the camera.

## Camera

- Colour: 1280 x 720, `plumb_bob`, fx 643.64, fy 642.90, cx 643.50, cy 361.96,
  D = [-0.05437, 0.06552, -0.00077, 0.00008, -0.02152]. That is 89.7 deg horizontal and
  58.5 deg vertical field of view (2 atan(640 / 643.64), 2 atan(360 / 642.90)).
  The sheet value of 65 deg vertical was for 1280 x 800; the driver runs 1280 x 720.
- Depth: 848 x 480, fx = fy = 431.05, cx 425.93, cy 241.04, no distortion. Values in mm.
  Three frames checked: 91-98 % of the pixels valid, nearest valid value 1.19-1.44 m (nothing
  was closer in those frames, so the minimum range is not tested by this bag).
- **Depth is NOT aligned to colour.** It has its own size, intrinsics and frame
  (`head_depth_optical_frame`). The colour frame sits 59.1 mm to the side of the depth frame
  (`head_link -> head_color_frame`: t = (-0.0003, -0.0591, 0.0000) m, rotation about 0.15 deg).
  We have to register depth to colour ourselves (project depth pixels through the two
  intrinsics and this transform).
- The realsense `Extrinsics` message could not be decoded with the default type store (custom
  message type); the same transform is in `/tf_static`, which is what we use.

## LiDAR

- `/scan_cloud`: about 38 900 points per scan, all finite, fields
  `x, y, z, intensity` (float32), `ring` (uint16), `timestamp` (float64, absolute seconds).
  So **ring: yes, per-point time: yes** (span 0.100 s per scan).
- **It is a Helios 5515**: 32 rings from -52.7 deg to +14.9 deg. Median elevation per ring:
  -52.7, -51.0, -48.2, -45.3, -42.4, -39.1, -36.3, -33.2, -30.4, -27.4, -24.7, -21.6, -18.8,
  -15.8, -12.8, -9.8, -7.9, -6.5, -5.1, -3.9, -2.7, -1.3, 0.0, 1.3, 2.7, 4.0, 5.4, 6.9, 8.9,
  10.9, 13.0, 14.9. Dense (about 1.3 deg) around the horizon, about 3 deg apart below.
- Azimuth: 0.2 deg per step; the cloud covers 266 deg. The rear sector (azimuth beyond +-135 deg
  from the x axis) is empty: blocked by the payload box or cropped by the driver.
- **LiDAR height above the floor while walking: 0.72 m** (plane fit to the lowest nine rings
  between 0.8 and 2.5 m, nine scans: 0.711-0.734 m, median 0.721 m, rms 1 cm). This confirms
  the tape reading (0.71-0.72 m) taken on the stand. The floor normal tilts 0.2-1.3 deg from
  the LiDAR's z axis during the walk.
- Range in one scan: 0.22 m to 37 m, median 3.2 m.

## IMU

`/imu/data` at 100 Hz with orientation filled (covariance 0). Acceleration mean
(-0.35, 0.05, 9.78) m/s^2, standard deviation (0.95, 1.29, 2.33) m/s^2 and yaw-rate standard
deviation 0.50 rad/s: the robot is walking and turning, so gravity must come from the filtered
orientation (`/filter/quaternion` or `/imu/data.orientation`), not from a single accelerometer
sample.

## TF and odometry

- `/tf` only carries `world -> imu_link` with zero translation: the Xsens orientation.
- `/tf_static` only links `head_link` to the camera's depth and colour frames.
- **Nothing connects `lidar_link`, `head_link` and `imu_link`.** The camera-to-LiDAR and
  IMU-to-LiDAR extrinsics are not in the bag; our measured guess (camera 6.5 cm above and 8 cm
  ahead of the LiDAR axis) stays in use and stays `CONFIRM`.
- No odometry topic. The pose has to come from LiDAR odometry (KISS-ICP).

## What the colour frames show (20 evenly spaced frames, looked at one by one)

- A large hall with a red tiled floor, banners, tables and many people. Not the 10 x 10 m
  course from the brief: no columns or big bags are visible.
- **Ladders are visible** in frames 229-401 and 687-859 (of 1090): a two-sided aluminium
  stepladder / multipurpose ladder standing free, a leaning ladder against a blue door, and a
  second A-frame ladder further back. Distances roughly 2-5 m.
- **No label close-up.** No sticker is readable in any of the 20 frames.
- Several frames show motion blur while the robot turns, and people walk through the view.

## Consequences

1. Simulator sensor settings now follow the bag: colour 1280 x 720 with the intrinsics and
   distortion above, depth 848 x 480 in its own frame 59 mm to the side, Helios 5515 ring
   table, 266 deg azimuth coverage, 10 Hz, ring + absolute per-point time.
2. The pipeline needs a depth-to-colour registration step before any box or mask from the
   colour image is used on depth.
3. Label reading cannot be tested on this bag. Detection, geometry and odometry can.
4. Questions for the challenge lead: where are `lidar_link`, `head_link` and `imu_link`
   relative to each other; which azimuth sector of the LiDAR is cut and why; is there an
   odometry or state topic from the B2 that was simply not recorded.

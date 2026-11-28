# Inspection of the organisers' bag (28 Nov 2026)

Bag: `bags/rosbag2_2026_11_28-00_48_42` (sqlite3, one `.db3`, 4.3 GB). Not in git.
Every number below comes from one of these commands (outputs in `out/bag/...`, not in git):

```
python tools/inspect_bag.py bags/rosbag2_2026_11_28-00_48_42                      # topics, rates, intrinsics, fields, TF
python tools/extract_frames.py bags/rosbag2_2026_11_28-00_48_42 --every 3         # -> out/bag/<name>/
python tools/bag_look.py out/bag/rosbag2_2026_11_28-00_48_42 --overlays 285 342 402 744 801 858
python tools/run_odometry.py out/bag/rosbag2_2026_11_28-00_48_42                  # KISS-ICP
```

The full report with what worked and what did not is `BAG_REPORT.md` in the repo root.

## What is in it

Duration 36.6 s, 71 375 messages. The robot walks out about 5 m and back, turning a lot.

| Topic | Type | Count | Hz |
|---|---|---|---|
| `/camera_depth/head/color/image_raw` | Image, 1280 x 720, `rgb8` | 1090 | 29.8 |
| `/camera_depth/head/color/camera_info` | CameraInfo | 1090 | 29.8 |
| `/camera_depth/head/color/metadata` | realsense2 Metadata (custom) | 1090 | 29.8 |
| `/camera_depth/head/depth/image_rect_raw` | Image, 848 x 480, `16UC1` | 1085 | 29.7 |
| `/camera_depth/head/depth/camera_info` | CameraInfo | 1085 | 29.7 |
| `/camera_depth/head/depth/metadata` | realsense2 Metadata (custom) | 1085 | 29.7 |
| `/camera_depth/head/extrinsics/depth_to_color` | realsense2 Extrinsics (custom) | 1 | - |
| `/scan_cloud` | PointCloud2, frame `lidar_link` | 364 | 10.0 |
| `/rslidar_packets` | RslidarPacket (custom), raw | 31 667 | 866 |
| `/imu/data` | Imu, frame `imu_link` (Xsens) | 3645 | 99.7 |
| `/filter/quaternion`, `/filter/euler` | Xsens orientation filter | 3645 | 99.7 |
| `/imu/acceleration`, `/imu/angular_velocity`, `/imu/mag`, `/imu/time_ref` | Xsens raw | 3640-3645 | 99.6 |
| `/status` | XsStatusWord (custom) | 3645 | 99.7 |
| `/tf` | TFMessage | 3645 | 99.7 |
| `/tf_static` | TFMessage | 1 | - |
| `/pressure`, `/temperature`, `/imu/utctime`, `/filter/free_acceleration`, `/parameter_events`, `/events/write_split` | - | 0 | - |

Not in the bag: odometry, `cmd_vel`, any Unitree state topic, the D457's own IMU, an aligned
depth topic, a point cloud from the camera.

## Custom message types

The bag stores no type definitions, so `rosbags` needs the Humble type store, and four types
are not in it:

| Type | Used by | How it is handled |
|---|---|---|
| `realsense2_camera_msgs/msg/Extrinsics` | depth-to-colour extrinsic | registered from its two-line definition in `config/bag.yaml` (`float64[9] rotation`, `float64[3] translation`), then decoded |
| `realsense2_camera_msgs/msg/Metadata` | per-frame JSON | registered the same way (`std_msgs/Header header`, `string json_data`), then decoded |
| `rslidar_msg/msg/RslidarPacket` | raw LiDAR packets | not decoded: `/scan_cloud` already has the points |
| `xsens_mti_ros2_driver/msg/XsStatusWord` | IMU status bits | not decoded: not needed |

The two definitions were written from the realsense-ros message files; that they are right is
shown by the result: the decoded extrinsic equals the transform in `/tf_static` to six decimals.

## Camera

- Colour: 1280 x 720, `plumb_bob`, fx 643.64, fy 642.90, cx 643.50, cy 361.96,
  D = [-0.05437, 0.06552, -0.00077, 0.00008, -0.02152]. That is 89.7 deg horizontal and
  58.5 deg vertical field of view. The sheet value of 65 deg vertical was for 1280 x 800.
- Depth: 848 x 480, fx = fy = 431.05, cx 425.93, cy 241.04, no distortion.
- **Depth scale:** the depth metadata topic carries only frame number, clock domain, time
  stamps, `actual_fps` and `raw_frame_size` (814 080 = 848 x 480 x 2 bytes); it does **not**
  carry the depth unit. We assume millimetres, the realsense-ros default for `16UC1`. CONFIRM.
  Supporting evidence: with millimetres the floor plane comes out 0.771 m below the camera,
  which matches the tape measure (0.78 m).
- The colour metadata has the same keys: no exposure time, no gain.
- Colour and depth stamps are identical (median offset 0.0 ms over 364 frame pairs): the two
  streams are hardware-synchronised.
- **Depth is NOT aligned to colour.** It has its own size, intrinsics and frame.

### depth_to_color, in full

From the `Extrinsics` message (rotation is stored column by column):

```
rotation    = [0.999996, -0.000665, -0.002628, 0.000658, 0.999996, -0.002683, 0.002630, 0.002681, 0.999993]
translation = [-0.059129, 0.000085, 0.000461]   (metres)
```

As a matrix, with p_colour = R p_depth + t in the optical frames (x right, y down, z forward):

```
R = [  0.999996   0.000658   0.002630 ]      t = [ -0.059129 ]
    [ -0.000665   0.999996   0.002681 ]          [  0.000085 ]
    [ -0.002628  -0.002683   0.999993 ]          [  0.000461 ]
```

The chain `head_depth_optical_frame -> head_color_optical_frame` through `/tf_static` gives the
same numbers. Meaning: the colour sensor sits 59.1 mm to the right of the depth sensor, turned
by about 0.2 deg. `ssp/registration.py` uses exactly this.

## TF

- **`/tf` contains one pair only: `world -> imu_link`**, 3645 messages. Translation is always
  (0, 0, 0). The rotation changes: it is the Xsens orientation. Over the bag: yaw from -49 deg
  to -8 deg (with turns in both directions in between), roll -1.1 to +2.4 deg, pitch +0.1 to
  +3.3 deg.
- `/tf_static` has four transforms, all inside the camera: `head_link -> head_depth_frame`,
  `head_depth_frame -> head_depth_optical_frame`, `head_link -> head_color_frame`
  (t = (-0.0003, -0.0591, 0.0000) m), `head_color_frame -> head_color_optical_frame`.
- **Nothing connects `lidar_link`, `head_link` and `imu_link`.** The camera-to-LiDAR and
  IMU-to-anything extrinsics are not in the bag.

## LiDAR

- `/scan_cloud`: about 38 900 points per scan, all finite, fields `x, y, z, intensity`
  (float32), `ring` (uint16), `timestamp` (float64).
- **`timestamp` is absolute time in seconds (Unix epoch, same clock as the header), one value
  per point.** In scan 200: header stamp 1795823342.9467, point stamps 1795823342.9467 to
  1795823343.0473. So the header stamp is the time of the first point and a scan spans 0.100 s.
  For deskewing we use `timestamp - min(timestamp)` of each scan.
- The sweep starts at azimuth -3.6 deg (just right of straight ahead) and turns clockwise seen
  from above. The seam between two scans is therefore straight ahead.
- **It is a Helios 5515**: 32 rings from -52.75 deg to +14.86 deg (1615 would be -16..+15).
  Median elevation per ring, ring 0 first: -52.75, -50.99, -48.19, -45.26, -42.40, -39.11,
  -36.29, -33.23, -30.41, -27.36, -24.66, -21.62, -18.78, -15.75, -12.75, -9.80, -7.85, -6.49,
  -5.10, -3.93, -2.65, -1.32, 0.00, 1.32, 2.65, 3.95, 5.43, 6.92, 8.84, 10.86, 12.96, 14.86.
  Picture: `out/bag/<name>/look/lidar_rings.png`.
- Azimuth step 0.2 deg. The cloud covers 270 deg: **the rear sector beyond +-135 deg from
  straight ahead is empty** (payload box, or cropped by the driver). 761 to 1293 points per ring,
  90 % of the 32 x 1330 possible returns.
- **LiDAR height above the floor while walking: 0.721 m** (plane fit to the lowest nine rings
  between 0.8 and 2.5 m; 0.711-0.734 m over the bag, rms 1 cm). With the lowest ring at
  -52.75 deg **the floor first appears 0.55 m from the LiDAR axis** (0.721 / tan 52.75 deg).
- Range in one scan: 0.22 m to 37 m, median 3.2 m. Intensity 1 to 215.

## IMU

`/imu/data` at 100 Hz with orientation filled (covariance 0). Acceleration mean
(-0.35, 0.05, 9.78) m/s^2, standard deviation (0.95, 1.29, 2.33) m/s^2 and yaw-rate standard
deviation 0.50 rad/s: the robot is walking and turning, so gravity must come from the filtered
orientation, not from single accelerometer samples. Because the IMU-to-camera transform is
unknown, the pipeline takes "up" from the floor plane in the depth image instead.

## Depth image: what the data shows

- Valid pixels: median 94 %, minimum 84 % per frame (364 frames).
- **Nearest valid depth: 0.55 m** (frame 885, a ladder rail at the left image border). Only one
  frame has any value below 0.5 m (101 pixels, down to 0.35 m, looks like noise). Nothing in
  view was provably nearer than 0.55 m, so this bag does not show where the minimum range is.
- A band at the left border never has depth, and every near object has a band without depth on
  its left side (the part of the background the second imager cannot see).
- **Ladders do not look like "mostly gaps" in depth.** At 2 m the stepladder in frame 342 is
  one filled blob with a few holes (its far half shows through the near half); the gaps between
  the steps are resolved only from nearer (frame 858, about 1.4 m). Thin parts are wider in
  depth than in colour.
- Noise on the floor (the only large flat surface): residual to the fitted plane, perpendicular
  to it, **9.2 mm at 2 m and 18.9 mm at 3 m** (median over 342 frames). The floor is seen at a
  grazing angle; along the optical axis this is about 24 mm at 2 m and 74 mm at 3 m, i.e. about
  0.25-0.33 px of disparity. **At 1 m the floor is not in view** (the lower image edge meets the
  floor 1.38 m ahead), so there is no 1 m value.

## Camera pose from the floor plane (no extrinsics needed)

RANSAC plane through the lower part of each depth image, 342 of 364 frames with more than 60 %
inliers:

| | median | 5 %-95 % |
|---|---|---|
| Camera height above the floor | **0.771 m** | 0.746-0.782 m |
| Pitch (+ = looking down) | **+0.38 deg** | -0.52 ... +1.23 deg |
| Roll | -0.36 deg | -1.06 ... +0.53 deg |

Our tape measure said 0.78 m with the robot on its stand: the same within 1 cm. **The camera is
level**; the spread is the body moving while walking.

## What the colour frames show (24 evenly spaced frames, looked at one by one)

- A large hall with a red tiled floor, banners, tables and many people. Not the 10 x 10 m
  course from the brief: no columns or big bags.
- The robot stands for about 5 s, then turns and walks; the view sweeps over the ladders twice
  (t = 8-14 s and t = 24-29 s), the second time nearer.
- **Three ladders are visible**: a two-sided aluminium stepladder standing free about 2 m from
  the robot (seen from two sides, t = 8-14 s and t = 24-29 s; the robot passes it at 0.6-1.3 m
  in frames 846-885), and two ladders at a blue door about 5 m away: an A-frame and a leaning
  ladder with green tape on one rail.
- **No label is visible.** The closest views of the stepladder (frames 846-873) are motion
  blurred and show no sticker on a rail; nothing could be cropped and read.
- Lighting is even (ceiling strips, no hard shadows). Several frames are blurred while the robot
  turns; 5 of 364 have less than half the median sharpness.

## Consequences

1. Simulator sensor settings follow the bag (`sim/sensors.py`, preset `BAG`).
2. The pipeline registers depth to colour itself (`ssp/registration.py`).
3. "Up" comes from the floor plane in depth; no IMU extrinsic is needed for the leaning angle.
4. Label reading cannot be tested on this bag. Detection, geometry and odometry can.
5. Questions for the challenge lead are listed in `BAG_REPORT.md`.

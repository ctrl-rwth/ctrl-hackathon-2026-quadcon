# Bag report: first look at the organisers' bag

Bag: `bags/rosbag2_2026_11_28-00_48_42` (36.6 s, 4.3 GB, sqlite3). Branch `bag/first-look`.
Written 28 Nov 2026. Details per sensor are in `context/bag-inspection.md`; this file is the
summary: what the bag contains, what worked, what did not, and what we have to ask.

Only things that were run are reported. Outputs are in `out/bag/rosbag2_2026_11_28-00_48_42/`
(not in git; the frames show people).

## Commands

```
(1) python tools/inspect_bag.py bags/rosbag2_2026_11_28-00_48_42
(2) python tools/extract_frames.py bags/rosbag2_2026_11_28-00_48_42 --every 3
(3) python tools/bag_look.py out/bag/rosbag2_2026_11_28-00_48_42 --overlays 285 342 402 744 801 858
(4) python tools/run_odometry.py out/bag/rosbag2_2026_11_28-00_48_42
(5) python tools/run_odometry.py out/bag/rosbag2_2026_11_28-00_48_42 --no-deskew --out odometry_no_deskew
(6) python tools/detect_ladders.py out/bag/<name>/colour out/bag/<name>/detect_640 --imgsz 640
(7) python tools/detect_ladders.py out/bag/<name>/colour out/bag/<name>/detect_1280 --imgsz 1280
(8) python tools/detection_sheets.py out/bag/<name> out/bag/<name>/look/detect \
      --detections 640=.../detect_640/detections.json 1280=.../detect_1280/detections.json \
      --frames 228:427:18 702:901:18 0,60,120,162,480,540,600,630,660,930,990,1050
(9) python tools/measure_boxes.py out/bag/<name> --detections out/bag/<name>/detect_640/detections.json --min-conf 0.5
(10) python tools/measure_boxes.py out/bag/<name> --frame 858 --box 630 0 940 715      (and four more boxes, below)
(11) python tools/sim_tour.py out/sim/run ; python tools/run_odometry.py out/sim/run [--no-deskew --out odometry_no_deskew]
(12) PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q          -> 190 passed
```

## What the bag contains

| | Value | From |
|---|---|---|
| Colour | 1280 x 720 `rgb8`, 29.8 Hz, fx 643.64 fy 642.90 cx 643.50 cy 361.96, `plumb_bob` distortion | (1) |
| Depth | 848 x 480 `16UC1`, 29.7 Hz, fx = fy = 431.05, cx 425.93, cy 241.04, **not aligned to colour** | (1) |
| Depth to colour | colour sensor 59.1 mm to the right of the depth sensor, 0.2 deg rotation; message and `/tf_static` agree | (1), decode in `ssp/bagio.py` |
| Colour/depth sync | same stamps, median offset 0.0 ms over 364 pairs | (2) |
| LiDAR | `/scan_cloud` 10 Hz, about 38 900 points, `x y z intensity ring timestamp` | (1) |
| LiDAR model | **Helios 5515**: 32 rings, -52.75 to +14.86 deg | (3) |
| LiDAR coverage | 270 deg; rear sector beyond +-135 deg empty; 0.2 deg steps | (3) |
| Per-point time | float64, absolute Unix seconds; header stamp = first point; scan lasts 0.100 s; sweep starts at -3.6 deg, clockwise | one-off script, see `context/bag-inspection.md` |
| IMU | Xsens, 100 Hz, orientation filled | (1) |
| `/tf` | only `world -> imu_link`, rotation only (the Xsens orientation) | (1) |
| `/tf_static` | only the camera's internal frames | (1) |
| Missing | odometry, any LiDAR-camera-IMU transform, aligned depth, Unitree topics, `cmd_vel` | (1) |
| Scene | hall with people; one stepladder near the path, two ladders at a door about 5 m away | (3), looked at |
| Labels | **none visible** | (3), looked at |

## What worked

**Extraction (2).** 15 s for 364 colour frames (every third), 364 depth images, 364 clouds,
3645 IMU rows; 846 MB.

**Depth-to-colour registration (`ssp/registration.py`).** Unit tests on synthetic planes pass,
and in the simulator the registered depth agrees with the depth seen from the colour camera
(99.8 % of pixels within 2 cm). On the bag: six overlays (3), depth edges and hole borders
drawn on colour. **Do the edges line up?** On the stepladder at 2 m (frame 342) the depth
outline follows the outer rails within about 5-10 px, and it is fatter than the ladder: the
depth blob covers the gaps between the rungs. At 1.4 m (frame 858) rails and single steps are
outlined, again a few pixels wide of the true edge. People and the table line up the same way.
So: aligned to a few pixels, not pixel-exact, and the remaining error is the depth camera's
(fattened edges, a band without depth left of each object), not a shift of the whole image.
91-94 % of colour pixels get a depth value. There is no target in the bag to put a number on it.

**Camera pose from the floor (3), no extrinsics.** 342 of 364 frames:

| | median | 5-95 % |
|---|---|---|
| Camera height | 0.771 m | 0.746-0.782 m |
| Pitch (+ = down) | +0.38 deg | -0.52 ... +1.23 deg |
| Roll | -0.36 deg | -1.06 ... +0.53 deg |

Our tape measure said 0.78 m: confirmed within 1 cm. The camera is level.

**LiDAR (3).** Height above the floor 0.721 m (tape: 0.71-0.72 m). Floor first seen 0.55 m from
the LiDAR axis. Ring table in `context/bag-inspection.md`; picture `look/lidar_rings.png`.

**KISS-ICP (4), (5).** Licence MIT (read in the installed package). 364 scans in 7.9 s
(46 scans/s on the laptop).

| | with deskew (4) | without (5) |
|---|---|---|
| Path length | 18.8 m | 17.0 m |
| Sum of turns | 869 deg | 808 deg |
| End to start | 0.26 m | 0.19 m |
| Largest step between scans | 0.14 m | 0.14 m |
| 5 cm cells occupied by all scans | 814 434 | 989 465 |

The map (`odometry/map_top.png`) looks consistent: walls are single thin lines, no doubled
corners. The same points occupy 18 % fewer cells with deskewing, so the per-point time is doing
its job. We do not know whether the robot really ended where it started, so 0.26 m is not a
loop-closure error. Height drifts up to 0.22 m in the middle of the run and is 0.00 m at the end.

**Detector (6)-(8), `yolov8m-oiv7.pt`, confidence >= 0.15.** Whole bag: imgsz 640 gives 278 boxes
in 132 of 364 frames, imgsz 1280 gives 226 boxes in 113 frames. Counted by looking at 36 boxed
frames (three sheets, `look/detect_1..3.jpg`):

| | imgsz 640 | imgsz 1280 |
|---|---|---|
| Near stepladder, first pass (12 frames, 2 of them blurred) | found in 11 | found in 10 |
| Near stepladder, second pass (11 frames, last one cut and blurred) | found in 10 | found in 8 (missed at 1.3 m and closer) |
| The two ladders at the door, about 5 m (9 frames) | at least one found in 7 | in 2 |
| Boxes on something that is not a ladder (36 frames) | 0 | 0 |
| Frames without ladders (12) | 0 boxes | 0 boxes |

**640 is better than 1280 on this bag**, for the near and for the far ladders. Misses are the
motion-blurred frames and, at 1280, the ladder that fills the image. The two-sided ladder is
usually returned as two or three overlapping boxes (whole ladder plus each half), so boxes
have to be merged per ladder by position, not counted.

**Ladder geometry on real depth (9), (10).** `geometry.measure_scene` (floor removal, wall
removal, front-of-slice filter, nearest tall piece) on the detector's 163 boxes with
confidence >= 0.5: 91 are further than 2 m and are not measured, 71 give a measurement.
All 71 say "on the floor" or "not determined" for the base, none says "on a raised surface"
(correct: there is no pallet in the bag). 16 have an angle with sigma below 3 deg: median
66.1 deg, range 64.1-70.2 deg, 12 of them from the second pass between 1.3 and 1.9 m. Hand-drawn
boxes on the same ladder: 65.1 +- 1.6 deg (frame 846), 65.6 +- 1.5 deg (frame 858), 65.4 +- 8.9 deg
(frame 801), 64.9 +- 14.1 deg (frame 822). The true angle is not known, so this shows
repeatability, not accuracy. From the side (first pass) the two angle estimates disagree by
20-30 deg and the reported sigma says so.

## What did not work, or cannot be answered from this bag

- **Label reading: not possible.** No label is visible in any frame. Nothing was cropped, no
  VLM call was made (`ANTHROPIC_API_KEY` is not set anyway).
- **Depth minimum range: not shown.** The nearest valid depth is 0.55 m (frame 885); nothing
  provably nearer was in view. Our note says 0.52 m at full resolution; the bag neither
  confirms nor contradicts it for 848 x 480.
- **Depth noise at 1 m: no flat surface.** The floor enters the image 1.38 m ahead. At 2 m and
  3 m the residual to the floor plane is 9.2 mm and 18.9 mm perpendicular to the floor, which
  is about 24 mm and 74 mm along the optical axis (0.25-0.33 px of disparity). That is three to
  four times the 0.08 px rule of thumb and includes whatever waviness the depth image has.
- **Depth scale is assumed**, not read: the metadata topic does not carry it.
- **Geometry beyond 2 m is refused on purpose.** In the simulator a pallet under a ladder was
  missed from 2.2 m at an angle and from 2.6 m head-on, and the answer was "on the floor".
  Until that is checked on a real pallet, nothing is measured from further than 2 m.
- **Geometry first attempt failed on real data.** "Remove the wall plane, take the largest
  piece" picked the background (door recess, pipes, 20 cm depth noise at 5 m). The version that
  works keeps, at every height, only what is near the front, and takes the nearest tall piece.
- **The ladder's type is not measured.** Of a two-sided ladder only the near half survives the
  front filter, so geometry cannot tell it from a leaning ladder. The type has to come from the
  detector or the VLM.
- **`tools/detect_ladders.py` ran out of GPU memory** on 364 frames (Ultralytics takes a list of
  paths as one batch). Fixed: batches of 8.
- **Simulator odometry is worse than the bag suggests** (11): absolute trajectory error 9.3 cm
  RMS over a 68 m path (8.3 cm without deskew), with single steps of 20-30 cm, mostly in the
  corridor and the two small rooms. Deskewing does not help there although the simulated skew
  is undone correctly when the true motion is given (median 0.55 cm). Not understood yet.

## Simulator now follows the bag (task 8)

`sim/sensors.py`: preset `BAG` is the default, the old values are preset `SHEET`, selected with
`SSP_SIM_SENSORS=sheet` (one switch; delete the `SHEET` block to remove them for good).
Colour 1280 x 720 with the real camera matrix and lens distortion; depth 848 x 480 from its own
camera with the real extrinsic, not aligned; Helios 5515 ring table, rear 90 deg empty, 0.2 deg,
10 Hz, sweep from -3.6 deg clockwise with time per point and motion during the sweep; IMU rows
at 100 Hz; camera 0.77 m and LiDAR 0.72 m above the floor; body pitch/roll/height swaying by
the amounts seen in the bag. The simulator writes the same folder layout as (2), so (3), (4)
and (9) run on it unchanged. Tests: 190 passed (12).

## Guesses still in the code (all marked `CONFIRM`)

- Depth unit = millimetres.
- Camera 8 cm ahead of the LiDAR axis (tape); colour sensor 12 mm right of the LiDAR axis
  (photo + `/tf_static`); IMU frame = body frame in the simulator.
- Depth sensor model in the simulator: 0.3 px disparity noise (from the floor residuals),
  2 px fattening, 1 % speckle holes, minimum 0.52 m, maximum 10 m.
- Exposure 15 ms (motion blur), brightness spread 12 %, pixel noise 2 grey levels.
- LiDAR range noise 1 cm (floor residual), dropout 2 %.
- Geometry thresholds: floor band 4 cm, wall within 5.7 deg of vertical, pallet = level patch
  of at least 0.25 m2, no measurement beyond 2.0 m, angle uncertainty 1.5 deg plus 4 deg per
  metre beyond 1.5 m.
- Expected camera height 0.77 m +- 0.10 m and tilt below 8 deg for a floor fit to be believed.

## Questions for the challenge lead

1. **Transforms.** Where are `lidar_link`, `head_link` (camera) and `imu_link` relative to each
   other? Nothing in the bag connects them. Is there a URDF or a calibration file?
2. **Aligned depth.** Can the RealSense driver be started with `align_depth.enable:=true`, or
   do we register depth ourselves (we can; it costs about 60 ms per frame in Python)?
3. **A longer bag with ladders and label close-ups.** This one has no readable label and no
   pallet. We need: the robot standing still 0.7-1.0 m in front of a rail with a label, a
   ladder on a pallet seen from 1.5 m, and a ladder of known angle.
4. **Odometry.** Is there a Unitree odometry or state topic that was simply not recorded?
5. **The LiDAR's empty rear sector.** Blocked by the payload box or cropped in the driver?
   (It decides how much of a room one scan sees.)
6. **Depth unit and depth mode.** Is `16UC1` in millimetres, and can depth run at 1280 x 720
   (less noise per metre, but a larger minimum range)?
7. **Course.** The bag was recorded in the open hall, not on a 10 x 10 m course with columns
   and big bags. Does the course exist yet, and will labels be on the ladders?

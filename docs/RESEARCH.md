# Research note: related work for Site Safety Patrol

Written 28 Nov 2026. Links were opened that day (one exception is marked); the tag says how
much was read. Numbers
are quoted from the sources, not reproduced by us. Published work supports the current plan
(teleoperated tour, simple LiDAR odometry, rule-based verdict defaulting to `PLEASE_CHECK`).
Two findings can be acted on cheaply: KISS-ICP turns off motion compensation when the cloud
has no per-point time, which is the RoboSense driver's default build; and vision-language
models read printed text well but positions on dials and scales badly, which is what the
round sticker and the year-month grid require. No source was found on ladder detection in
point clouds.

## 1. Quadrupeds for construction-site inspection

- [Vega Torres and Pfitzner, 2024](https://arxiv.org/abs/2409.15253) `[read: paper]`.
  Compared six quadrupeds by specification and drove a Unitree Go1 with a LiDAR-camera-IMU rig
  over a 12,500 m² site; manual operation was reliable enough, autonomous navigation was not.
- [Naderi et al., 2025](https://arxiv.org/abs/2512.13974) `[read: paper]` (implementation and
  results sections). A Unitree Go2 with a RoboSense Helios-32, RTAB-Map and Nav2 waypoints
  feeds frames to a VLM that judges safety and writes a report; in a lab with staged ladder
  violations it flagged 71 of 78 unsafe frames in the easiest scenario and 79% in the hardest.
- [Halder et al., 2023](https://par.nsf.gov/biblio/10404184) `[read: abstract only]`.
  Process maps for inspection with a quadruped as "inspector assistant", validated by expert
  interviews; no technical development.

Proposal before Sunday 12:00: none for the code. The Naderi numbers could be cited in the
pitch as the reason a VLM never decides `OK` alone.

## 2. LiDAR and LiDAR-inertial odometry for walking robots

- [KISS-ICP](https://arxiv.org/abs/2209.15397) `[read: paper]`. Point-to-point ICP with
  constant-velocity deskewing and an adaptive correspondence threshold; no IMU, no loop
  closure. Tested on cars, a drone, a segway and handheld sensors, not on a legged robot; the
  authors say the deskewing holds while motion within one sweep is small.
- [FAST-LIO2](https://arxiv.org/abs/2107.06829) `[read: abstract only]`. Tightly coupled
  iterated Kalman filter registering raw points to an incremental k-d tree map; the abstract
  claims robustness in cluttered indoor scenes and ARM support.
- [Leg-KILO](https://github.com/ouguangjun/Leg-KILO) `[read: docs/README]`.
  Kinematic-inertial-LiDAR odometry for legged robots, since refactored into a LiDAR-IMU SLAM.
  Supported LiDAR types: `velodyne`, `ouster`, `hesai`, `livox`; RoboSense is not listed.
- [rslidar_sdk](https://github.com/RoboSense-LiDAR/rslidar_sdk) `[read: docs/README]` (README
  and `doc/howto/05_how_to_change_point_type.md`). Point type is fixed at build time;
  `CMakeLists.txt` on `main` has `set(POINT_TYPE XYZI)`, and only `XYZIRT` adds `ring` and
  `timestamp`.

Proposal before Sunday 12:00: the team could check the cloud fields of the first bag.
KISS-ICP's ROS wrapper (`ros/src/Utils.hpp`, read) disables deskewing when no
`t`/`timestamp`/`time` field exists. If it is missing, options are asking whether the driver
can be rebuilt with `XYZIRT`, or turning slowly during the mapping tour. A LiDAR-inertial method is not
proposed: extrinsics, time sync and an ARM64 build do not fit in 30 hours.

## 3. Navigation in cluttered indoor sites

- [Nav2, "The Marathon 2"](https://arxiv.org/abs/2003.00368) `[read: abstract only]`.
  ROS 2 navigation stack orchestrated by a behaviour tree, tested over a marathon distance.
- [Nav2 Waypoint Follower docs](https://docs.nav2.org/rolling/configuration_and_development/configuration_guide/core_servers/waypoint_follower/)
  `[read: docs/README]`. Follows a waypoint list and runs a plugin at each stop; the shipped
  `PhotoAtWaypoint` plugin saves a camera image on arrival, and `stop_on_failure` selects skip
  or stop. Pages read are for the rolling release, not Humble.
- [ArtPlanner](https://arxiv.org/abs/2303.01420) `[read: abstract only]`. Sampling-based
  legged planner with learned foothold scores, used in the DARPA Subterranean Challenge
  Finals: four ANYmals, 90 minutes, no planning or locomotion failure.

Proposal before Sunday 12:00: none. If waypoint replay is attempted, "stop, photograph,
continue, skip on failure" is the established pattern, and Naderi et al. stop the robot when
velocity commands time out.

## 4. Ladder and scaffold detection

- [Ultralytics Open Images V7 docs](https://github.com/ultralytics/ultralytics/blob/main/docs/en/datasets/detect/open-images-v7.md)
  and [class list](https://github.com/ultralytics/ultralytics/blob/main/ultralytics/cfg/datasets/open-images-v7.yaml)
  `[read: docs/README]`. Five YOLOv8 checkpoints pretrained on 601 classes; class 298 is
  `Ladder`, there is no scaffold class. Overall mAP50-95 runs from 18.4 (YOLOv8n) to 36.3
  (YOLOv8x); no figure for `Ladder` alone. The code is AGPL-3.0.
- [Anjum et al., 2022](https://doi.org/10.1109/ACCESS.2022.3164676) `[read: abstract only]`
  (IEEE page did not load for our fetcher; abstract read from the DOAJ record). SSD detector
  plus a height module checks how high a worker stands on an A-type ladder.
- [Lin et al., 2025](https://arxiv.org/abs/2503.14716) `[read: abstract only]`. Mask R-CNN and
  a Hough transform check from site photos whether scaffold cross braces are present.

Thin: no source found on detecting ladders in LiDAR clouds or measuring a leaning angle from
depth. Published image work targets workers on ladders, not ladder condition.

Proposal before Sunday 12:00: none on the method. Cheap safeguards: count detector recall on
frames from the first bag before trusting it, and keep an operator "ladder here" trigger under
teleop so "every ladder found" does not depend on the detector.

## 5. Reading labels, stickers and gauges

- [MeasureBench](https://arxiv.org/abs/2510.26865) `[read: paper]`. 2,442 instrument-reading
  questions over 18 VLMs. The best model reaches 30.2% on real images; units are read above
  90% and digital displays up to 80.2%, but dials and linear scales typically 10-32%, because
  models misplace pointers and confuse adjacent ticks.
- [OCRBench](https://arxiv.org/abs/2305.07895) `[read: abstract only]`. Evaluates multimodal
  models on 29 text datasets; reports weaknesses on handwritten and non-semantic text.
- [Claude vision docs](https://platform.claude.com/docs/en/build-with-claude/vision.md)
  `[read: docs/README]`. Images above the model's long-edge limit (1,568 px, or 2,576 px on
  Claude 4.7 and later) are downscaled before processing; the docs warn about mistakes on
  rotated images and images under 200 px, and call spatial outputs approximate.

Proposal before Sunday 12:00: (a) send a native-resolution crop of the label, rotated upright,
not the full frame; (b) read month and year twice from different crops and return
`PLEASE_CHECK` on disagreement; (c) score the reader on nesseler's 14 photos separately for
printed text and for sticker or grid position, to learn which fields can ever justify `OK`.

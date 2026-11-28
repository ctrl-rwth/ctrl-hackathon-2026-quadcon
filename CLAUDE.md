# Site Safety Patrol — project context

CTRL Construction Robotics Hackathon 2026, RWTH Aachen, 27–29 Nov 2026. Challenge: Site Safety
Patrol, partner nesseler, robot Unitree B2. A quadruped walks a mock construction site, finds
every ladder, assesses it and fills nesseler's inspection protocol automatically, with photo
evidence.

**Hand-in: Sunday 29 Nov, 12:00.** Required: code repo with README, demo video of at most
2 minutes on the real hardware. Optional: slides, live demo.

Details live in `context/`. Read `context/README.md` for the index. This file is the summary.

## How we are judged (each 1–5)

| Weight | Criterion |
|---|---|
| 30% | It works on real hardware |
| 25% | Reliability |
| 20% | Technical quality (specs, code, data) |
| 15% | Creativity |
| 10% | Pitch |

The challenge jury also looks at: no unsafe ladder marked safe, every ladder found, a protocol
the site manager can use, degree of autonomy. Special prizes include "cleanest code".

## Constraints that shape every decision

1. **We do not connect to the robot.** We hand files to the supervisor (challenge lead Timur
   Kuzu) and he runs them. So: nothing goes to the robot unless it works on a recorded bag; one
   command to run; a README; logs written to disk. First delivery is perception only, with no
   motion commands.
2. **Development is bag-driven.** The provided simulation only makes the B2 stand: no walking,
   LiDAR, camera or ladders. The organisers will provide a bring-up repo and bags (not received
   when this file was written).
3. **The robot computer is a Jetson Orin (ARM64).** x86 Docker images and x86 wheels do not run.
4. **Reference distro is ROS 2 Humble.** Ogi's laptop is Ubuntu 24.04 with ROS 2 Jazzy sourced
   in the shell. Core code therefore stays pure Python with no ROS import; bags are read with
   the `rosbags` library.
5. **A wrong "OK" is the worst error.** When in doubt the verdict is `PLEASE_CHECK`.
6. Robots only in supervised slots; robot area closed at night. Never climb a ladder.
7. Supervisor recommends teleoperation for mapping. Autonomy is the last priority.

## Hardware (organisers' sheet)

Unitree B2, NVIDIA Jetson Orin, RoboSense Helios-32 LiDAR, Intel RealSense D457 (RGB-D, 95 mm
baseline, depth FOV 87° × 58°, RGB FOV 90° × 65°, built-in IMU, GMSL/FAKRA). The D457 gives no
valid depth closer than about 52 cm at full depth resolution: label close-ups are RGB only. An Xsens IMU (USB) and a Teltonika router with its own SIM sit in the payload box.
Walking is Unitree's built-in controller through `unitree_sdk2` / `unitree_ros2`; everything
above walking is ours.

Measured from photos, about ±1 cm, robot was on a support stand (standing height NOT confirmed):

- D457 optical centre about 0.78 m above the floor; LiDAR optical centre about 0.71–0.72 m.
- Camera about 6.5 cm above and about 8 cm ahead of the LiDAR axis.
- Extrinsic starting guess, camera in LiDAR frame (x forward, z up): identity rotation,
  translation (+0.08, 0, +0.065) m. Refine by overlaying LiDAR points on the image.

Unknown until we see a bag: Helios variant (5515 or 1615), topic names, whether depth is aligned
to colour, whether the point cloud has `ring` and per-point time, the TF tree, camera tilt.

## The task

About 10 × 10 m course with columns, big bags and walls. 6–8 stepladders and leaning ladders in
these states: checked this month, overdue, empty inspection grid, dirty label, loose spreader,
leaning too steep or too flat, standing on a pallet. Labels are on the aisle side; the
organisers said they will stick them low enough for the camera to read.

Four of the seven states are label states, so **reading the inspection sticker is the core
check**. Labels are as narrow as the rail with millimetre-scale text; the reading distance with
the D457 RGB has to be measured in the first robot slot.

The protocol follows nesseler's checklist (BGI 694 template): ladder data, criteria 1 rails,
2 rungs/steps, 3 spreader, 4 fittings, 5 feet, 6 accessories, 7 marking, then 8 result. The PDF
and 14 example photos are in `context/01-official/organisers-repo/site-safety-patrol/nesseler-data/`.

## Priorities

1. End to end under teleop: tour, detect ladder, label close-up, read sticker, protocol with photos.
2. Reliability: default `PLEASE_CHECK`, ground-truth table for the course ladders.
3. Clean repo and README.
4. Measured checks: leaning angle (depth + gravity), base height (pallet), spreader strap.
5. Autonomy: replay of taught waypoints.

## Code layout

```
photos + depth + point cloud  ->  LadderRecord  ->  ssp/java_protocol.py  ->  Java protocol (protocol/)
                                                                              verdict, CSV, PDF, Telegram
```

| File | Does | Owner |
|---|---|---|
| `protocol/` | Java: label reader (OpenAI + barcodes + ladder catalog), the only decision rules, CSV, PDF, Telegram | Paul, Mara |
| `ssp/java_protocol.py` | records -> Java input JSON -> verdicts back; Java label reader behind the patrol's interface | all |
| `ssp/record.py` | `LadderRecord`, the patrol's data contract | all |
| `ssp/geometry.py` | points -> leaning angle with sigma, base height above floor | Oguz |
| `ssp/patrol.py`, `ssp/tracker.py`, `ssp/detector.py` | the patrol pipeline: detection, tracking, fusion into records | Oguz |
| `tools/run_patrol.py` | sim / bag / live -> records -> Java protocol (-> Telegram) -> evaluation | Oguz |
| `tools/inspect_bag.py` | summary of a bag: topics, rates, intrinsics, cloud fields, TF | Sita |

## Rules for working in this repo

- Code, comments, README and commit messages in English. When talking to Oguz (Ogi), answer in
  Turkish and keep technical terms in English; with other teammates use English.
- Ogi wants the reasoning, not only the result: why a method works, what each term means, when
  it fails. Show calculation steps. Do not invent numbers; if something is not in the data, say so.
- **No `Co-Authored-By: Claude`, `Claude-Session` or "Generated with Claude" lines in commits or PRs.**
- `ssp/record.py` is the contract between people. Do not change a field without saying so first.
- `python -m pytest -q` must pass before anything is merged to `main`. One branch per person.
- On machines with ROS sourced, pytest fails at start-up with `Error while loading plugin
  "pytest11"`. Fix: `export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` (see README).
- Use a venv (`.venv/`); Ubuntu 24.04 refuses `pip install` outside one.
- Every threshold that is our guess is marked `CONFIRM` in code. Keep doing that.
- No navy blue in generated pages or reports.
- Do not copy code from `juno-wego/b2_driver` or `juno-wego/b2_simulation`: no licence file. Read only.

## Unverified, do not present as fact

- Leaning angle band 65–75° is our assumption, not from nesseler's material. To confirm with
  nesseler (check-in Saturday 13:30), together with: empty grid -> `PLEASE_CHECK` or `NOT_OK`;
  inspection due this month still valid; pallet threshold 5 cm; which criteria are required for `OK`.
- Nothing has run on real data. Geometry tests use synthetic points with 1 cm noise.
- `angle_sigma_deg` adds a fixed 1.5° systematic term. It is a guess; measure it on a ladder of
  known angle.
- The label prompt has only been tested against hand-written answers, not a real model.
- Camera height 0.78 m was read with the robot on a stand.

## Known weakness to fix first

`geometry.measure_ladder()` takes the plane with the most RANSAC inliers. A ladder is mostly
gaps, so inside a detector's bounding box most depth pixels belong to the wall behind it. RANSAC
then picks the wall, PCA finds a vertical strip, and the angle comes out near 90°: a false "too
steep". Separate foreground from background by depth before fitting (the ladder is nearer than
the wall), and tune it on a real frame from a bag, not on synthetic data.

## Next steps

1. When the bag arrives: `python tools/inspect_bag.py <bag>` and record the output in `context/`.
2. `tools/extract_frames.py`: bag -> colour images, aligned depth, camera intrinsics, timestamps.
3. Ladder detector on extracted frames (start: Ultralytics model pretrained on Open Images V7,
   which has a "Ladder" class).
4. Label reading is measured on nesseler's photos (protocol/README.md); next: on the robot's camera.
5. Foreground separation in `geometry.py` on a real ladder frame.
6. Tracker: detections across frames -> one `LadderRecord` per ladder.

# Site Safety Patrol — core

Ladder inspection for the CTRL Construction Robotics Hackathon 2026 (challenge: Site Safety Patrol, Unitree B2).

This is the robot-independent core: pure Python, no ROS needed. It runs on a laptop from
recorded data, which is how we develop (we do not connect to the robot ourselves; the
supervisor runs what we hand over).

```
photos + depth + point cloud  ->  LadderRecord (one per ladder)  ->  decide()  ->  protocol.html
        perception                     ssp/record.py              ssp/decide.py   ssp/protocol.py
```

## Run it

```bash
pip install -r requirements.txt
python -m pytest -q                                   # 41 tests, < 2 s, no network
python tools/make_protocol.py examples/records.json out/protocol.html --date 2026-11-28
python tools/inspect_bag.py /path/to/bag_folder       # first thing to do with any new bag

export ANTHROPIC_API_KEY=...                          # label reader with a real VLM
python tools/read_labels.py context/01-official/organisers-repo/site-safety-patrol/nesseler-data/photos out/label_readings.json

pip install ultralytics                               # detector (large: torch); weights download on first run
python tools/detect_ladders.py context/01-official/organisers-repo/site-safety-patrol/nesseler-data/photos out/detections
```

## What is where

| File | Does | Owner |
|---|---|---|
| `ssp/record.py` | `LadderRecord`: the one data structure everybody reads and writes. Change it only together. | all |
| `ssp/decide.py` | Record -> `OK` / `PLEASE_CHECK` / `NOT_OK` with reasons. All thresholds live in `Rules`. | Paul, Mara |
| `ssp/protocol.py` | Records -> self-contained HTML protocol following nesseler's checklist. | Paul, Mara |
| `ssp/label_reader.py` | Label photo -> `Sticker` via a vision-language model. Provider-agnostic: pass in `ask(prompt, image_paths) -> str`. | Judy |
| `ssp/vlm_claude.py` | The `ask` function on the Anthropic SDK (Claude as the VLM). Needs `ANTHROPIC_API_KEY`. | Judy |
| `ssp/geometry.py` | Depth/LiDAR points -> leaning angle with uncertainty, base height above floor. | Oguz |
| `tools/inspect_bag.py` | Topics, rates, camera intrinsics, point cloud fields, TF of a bag. | Sita |
| `tools/make_protocol.py` | `records.json` -> verdicts -> HTML. | Paul, Mara |
| `tools/read_labels.py` | Runs the label reader with Claude over a photo folder, keeps raw answers. | Judy |
| `tools/detect_ladders.py` | Ladder boxes from an Ultralytics YOLOv8 model pretrained on Open Images V7 (has a `Ladder` class). | Judy |

Still to write: the two adapters to the real robot (`LiveSource`, `UnitreeB2` in
`ssp/interfaces.py`; they say what is missing in `config/robot.yaml`). Not run yet with a real
model: label reading and the checks from pictures (no API key was available).

Navigation (mapping, localisation, planning, following, the patrol in closed loop, the hand-over
for the real robot): what runs, what was measured and what is weak is in `NAV_REPORT.md`.

## The whole pipeline in one command

```bash
python tools/run_patrol.py --source sim --site s1 --out out/patrol/s1        # simulated site (default, s1..s5, seed:<n>)
#   closed loop: the robot steers by its own pose in its own map (--pose estimated --map built, the defaults).
#   --pose truth / --map floorplan: the simulator's pose or floor plan instead, for comparison only.
#   --config config/nav.sim.yaml: the simulated robot's size.  --disturb delay|slow|fast|dead_band|slip|people|all
#   --view: watch it live in Rerun; every run saves <out>/view.rrd either way (--no-rrd to skip)
python tools/run_patrol.py --source bag --folder out/bag/<name> --out out/patrol/bag   # extracted bag (+ tools/run_odometry.py for poses)
python tools/run_patrol.py --source live --out out/patrol/live               # not possible yet: prints what is missing
python tools/evaluate.py out/patrol/s1 out/patrol/s2 --out out/patrol/evaluation.md    # against the simulator's ground truth
```

Output per run: `records.json`, `ladder_<id>.json`, `pdf/ladder_<id>.pdf` (nesseler's form, filled,
plus an appendix page), `protocol.html`, `photos/`, `run.json`; in simulation also
`ground_truth.json`, `top_view.png`, `evaluation.md`.

```
SensorSource -> detector -> measure (floor, angle, base) -> tracker -> label reader, item inspector -> decide -> protocol
 sim | bag | live        ssp/detector.py   ssp/geometry.py   ssp/tracker.py   (behind interfaces)   ssp/decide.py  ssp/outputs.py
```

| File | Does |
|---|---|
| `ssp/interfaces.py` | `SensorSource` and `RobotBase`, the watchdog (commands expire after 0.5 s, hard speed limits), `FolderSource`, and the stubs `LiveSource` / `UnitreeB2` that say what is missing. |
| `config/robot.example.yaml` | Everything unknown about the real robot, one key each. Copy to `config/robot.yaml`. |
| `ssp/patrol.py` | The pipeline: `observe()` per frame, fusing of views per ladder, records. |
| `ssp/checklist.py`, `ssp/items.py` | nesseler's 23 checklist sub-items and the three rule tables. |
| `ssp/pdf_form.py`, `ssp/outputs.py` | Filled PDF form per ladder, JSON, HTML overview. |
| `ssp/gridmap.py` | Occupancy grid from LiDAR scans, A*. |
| `ssp/planner.py` | A path on that grid as a few waypoints: obstacles grown by half the robot's width plus a margin; a blocked goal is moved to the nearest free cell and the plan says so. |
| `ssp/follow.py` | Velocity commands to a goal pose (a P law on a holonomic base, half the speed limits), and every reason to command zero: pose INVALID or old, no scan, LiDAR points in the stop zone, goal reached. |
| `ssp/mission.py` | The patrol: waypoints taught from a driven trajectory, a viewpoint per ladder, and the loop that turns scans, IMU samples and images into velocity commands. Every stop is logged with its reason. Knows no simulator. |
| `ssp/localize.py` | Pose in a map built before: every scan registered against the fixed map (KISS-ICP's ICP), with a quality value; a fix it does not believe is flagged INVALID. |
| `ssp/observations.py`, `ssp/privacy.py`, `ssp/notify.py` | Fire-safety observations from the second nesseler checklist, blurring of people, Telegram messages (off by default). |
| `sim/generate.py`, `sim/truth.py` | Seeded site generator (12 ladders per site) and ground truth in the protocol's schema. |
| `sim/mission.py`, `sim/adapters.py` | Survey + per-ladder inspection in simulation; the simulator behind the two interfaces. |
| `sim/standins.py`, `sim/fixtures.py` | Stand-ins for the vision-language model: they read ground truth with injected errors. |
| `tools/sim_gallery.py` | One contact sheet per site: every ladder with its ground truth. |
| `ssp/imu.py`, `ssp/motion.py` | Turning about the vertical from an IMU whose mounting is unknown; the guess of the LiDAR's motion between two scans. |
| `ssp/mapping.py`, `tools/build_map.py` | Map of one recorded drive: trajectory, point map, occupancy grid, picture (`<run>/map/`). |
| `tools/localize_run.py`, `tools/start_pose_sweep.py` | Localise a recorded drive in a map; how wrong the start pose may be. |
| `ssp/navconfig.py`, `config/nav.yaml` | Settings of the navigation stack: what differs per robot or site (start pose, tape-measure values). A key the code does not know is an error. |
| `tools/sim_teach.py` | The teleoperator's stand-in: drives a tour of a simulated site and records LiDAR and IMU. |
| `sim/closedloop.py`, `sim/disturb.py`, `sim/people.py` | The simulated robot as the mission sees a robot (scans, IMU, images in; velocity commands out), the switchable disturbances of the base, people walking through. |
| `ssp/viz.py`, `tools/view.py` | Live viewer and `.rrd` recording (Rerun): `python tools/view.py out/bag/<name>` replays a recorded folder. It only reads. |
| `tools/nav_table.py` | One table for the closed-loop runs of several sites. |
| `ros/`, `tools/bag_dry_run.py`, `HANDOVER.md` | For the real robot: two thin ROS 2 nodes (localise; follow, DRY RUN by default), the recording script, the offline proof on a bag, and one page for the supervisor. |
| `config/nav.sim.yaml` | The same settings for the simulated robot (a disc of 0.42 m). |
| `tools/score_map.py`, `tools/score_localization.py`, `sim/score.py` | Scoring against the simulator's truth; nothing in `ssp/` uses them. |
| `tools/render_dataset.py` | Synthetic ladder pictures with outlines from generated sites (never the evaluation sites). |
| `tools/train_detector.py`, `tools/eval_detector.py` | Fine-tune the detector on Open Images and synthetic pictures; compare weights on labelled pictures. See `NIGHT_REPORT.md` before using the result. |

**What is real and what is a stand-in in a simulated run.** Real: the detector (pretrained, no
training), depth registration, floor fit, angle and base height, tracking, viewpoint choice, the
decision rules and the protocol. Stand-in: reading the label and judging the checklist items
from pictures, because no model key was available; they read the simulator's ground truth and
get it wrong at fixed rates (`sim/standins.py`). The pose is the simulator's true pose and the
map is the floor plan. `NIGHT_REPORT.md` has the numbers and what they do and do not show.

## Working with a bag

Topic and frame names live in `config/bag.yaml` only. Nothing below imports ROS.

```bash
python tools/inspect_bag.py bags/<name>                    # topics, rates, intrinsics, cloud fields, TF
python tools/extract_frames.py bags/<name> --every 3       # -> out/bag/<name>/: colour, depth, cloud, imu.csv, frames.csv, meta.json
python tools/bag_look.py out/bag/<name>                    # contact sheet, depth-edge overlays, floor fit, LiDAR rings
python tools/run_odometry.py out/bag/<name>                # KISS-ICP trajectory and top-view map (pip install kiss-icp)
python tools/detect_ladders.py out/bag/<name>/colour out/bag/<name>/detect_640 --imgsz 640
python tools/measure_boxes.py out/bag/<name> --detections out/bag/<name>/detect_640/detections.json
```

The first bag is described in `context/bag-inspection.md`; what worked and what did not is in
`BAG_REPORT.md`. Two things it changed in the code: depth is **not** aligned to colour on the
robot, so `ssp/registration.py` registers it; and no transform links the LiDAR, the camera and
the IMU, so "up" is taken from the floor plane in the depth image (`ssp/floor.py`).

| File | Does |
|---|---|
| `ssp/bagio.py` | Read rosbag2 without ROS: images, clouds, transforms; custom types from the config. |
| `ssp/dataset.py` | Read an extracted folder (real bag or simulator, same layout). |
| `ssp/registration.py` | Depth image -> colour image's pixel grid. |
| `ssp/floor.py` | Floor plane from depth: "up", camera height, pitch and roll. |
| `ssp/geometry.py` | `measure_scene`: ladder in a box -> leaning angle, base height. Not beyond 2 m. |
| `ssp/odometry.py` | KISS-ICP wrapper, trajectory error, top-view map. |

## Simulation: MuJoCo mock site

The organisers' simulation only makes the B2 stand. `sim/` is our own mock site for testing the
pipeline before a bag exists: a 10 x 10 m hall with columns, big bags, a partition and pallets,
plus a corridor and two rooms, and eight ladders that cover every state in the brief.

```bash
pip install -r requirements-sim.txt
tools/fetch_b2_model.sh                    # optional: Unitree's B2 model, 31 MB, BSD-3 (else a box stand-in)
python tools/sim_tour.py out/sim/run       # scripted patrol -> rgb/, depth/, cloud/, frames.csv, ground_truth.json
python tools/sim_teleop.py --record out/sim/teleop    # drive it yourself with the arrow keys (--view: sensors live in Rerun)
```

| Ladder | Type | State | Where |
|---|---|---|---|
| L1 | leaning, 70 deg | ok, inspected this month | hall |
| L2 | leaning, 68 deg | inspection overdue (08/2026) | hall |
| L3 | leaning, 82 deg | too steep | hall |
| L4 | leaning, 56 deg | too flat | hall |
| L5 | step | inspection grid empty | hall |
| L6 | step | label dirty | hall |
| L7 | step | spreader loose | room A |
| L8 | leaning, 70 deg | standing on a pallet (14.4 cm) | room B |

Every ladder carries two stickers on its aisle-side rail: an ArUco tag (`DICT_4X4_50`, id = ladder
number, 48 mm marker on a 60 mm sticker) with its centre 40 cm above the feet, and a drawn inspection
label directly above it. The tag gives the ladder's identity, so results can be scored against
`ground_truth.json` without hand labelling.

| File | Does |
|---|---|
| `sim/layout.py` | The site as data: walls, obstacles, ladders and their true states. Edit `default_site()` to change the course. |
| `sim/ladders.py` | Ladder geometry and sticker positions. |
| `sim/textures.py` | ArUco tags, inspection labels, floor. |
| `sim/scene.py` | Site -> MuJoCo model with the robot and its sensor head. |
| `sim/sensors.py` | Sensor presets (`BAG`, `SHEET`) and the image-space effects (noise, shadow, blur, distortion). |
| `sim/robot.py` | Pose control, D457 colour + depth, LiDAR, IMU. |
| `sim/nav.py`, `sim/tour.py` | A* on the known layout and the scripted patrol. |
| `sim/recorder.py` | Writes a run in the layout of an extracted bag, plus ground truth. |

What it is and is not:

- **No walking.** The body is moved kinematically; the legs only animate. No sway, slip or
  motion blur, so angle and depth results from the simulation are optimistic.
- Sensors follow the organisers' bag (`sim/sensors.py`, preset `BAG`): colour 1280 x 720 with the
  real camera matrix and lens distortion; depth 848 x 480 from its own camera 59 mm to the side,
  **not aligned**, with stereo shadow, fattened edges and noise growing with the square of the
  range; Helios 5515 rings, rear 90 deg empty, scans skewed by the motion; IMU at 100 Hz; the
  body sways while walking. `SSP_SIM_SENSORS=sheet` switches back to the values we assumed
  before the bag. Guesses are marked `CONFIRM` in the code.
- A run is stored in the same folder layout as an extracted bag, plus ground truth
  (`ground_truth.json`, `poses.csv`, `truth/`).
- The course dimensions, the ladder sizes and the inspection label are our own. The label is a
  drawing, not a copy of a real one: reading it says nothing about reading nesseler's labels.
- The tour knows the layout. It generates data; it is not evidence that navigation works.

## The decision rule

A ladder is `OK` only if every required item was observed and passed, each in two independent
looks. Anything the robot could not see, could not read, or is unsure about gives
`PLEASE_CHECK`. A clear violation gives `NOT_OK`. An empty record is `PLEASE_CHECK`, never `OK`.

The jury's first criterion is "no unsafe ladder marked safe", so the two errors do not cost
the same: a wrong `OK` is the worst outcome, a `PLEASE_CHECK` on a good ladder costs a person
one look.

Angle: with measured angle `a`, uncertainty `sigma` and margin `m` (default 3 deg):

- `a - m - sigma >= 65` and `a + m + sigma <= 75`  ->  passes
- `a + sigma < 65 - m` or `a - sigma > 75 + m`     ->  `NOT_OK`
- otherwise                                         ->  `PLEASE_CHECK`

## To confirm with nesseler (Saturday 13:30)

These are our assumptions in `ssp/decide.py`, not nesseler's stated policy:

1. Allowed leaning angle 65–75 deg. Is that the band they use?
2. Empty inspection grid: `PLEASE_CHECK` (current) or `NOT_OK`?
3. Inspection due this month: still valid (current) or already overdue?
4. Standing on a pallet: `NOT_OK` above 5 cm (current)?
5. Which checklist items must the robot have seen for `OK`? Current: rails, rungs, fittings (damage, completeness, wear), feet, marking, plus spreader for stepladders.
6. May the robot write "in Ordnung" from photos at all? An item passes only after two independent looks, but a defect that both looks miss is still marked `OK` (`NIGHT_REPORT.md`).

## Not verified yet

- Nothing here has run on real data. The geometry tests use synthetic points with 1 cm noise.
- `angle_sigma_deg` adds a fixed 1.5 deg for gravity/extrinsic error. Measure it on a ladder of known angle in the first slot.
- The label prompt has only been tested against hand-written model answers, not against a real model on real label photos.

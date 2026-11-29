# Site Safety Patrol — Team QuadCon

CTRL Construction Robotics Hackathon 2026, challenge **Site Safety Patrol** (partner nesseler, robot Unitree B2).

## What the system does

1. A quadruped (Unitree B2 with a LiDAR and a colour-and-depth camera) is walked once around the site by a person.
2. From that walk it builds a map of the site and can then find its own position in it.
3. It walks the same route again and looks for ladders in the camera image.
4. Every ladder it sees several times becomes one ladder track with a position on the map.
5. Per ladder it keeps the best pictures: one of the whole ladder, one of the inspection label.
6. The orange inspection label is found in the picture, cut out and turned upright.
7. Two checkers look at the pictures: one reads the label (who made the ladder, when the next inspection
   is due), one goes through the points of nesseler's checklist (rails, steps, spreader, feet).
8. Fixed rules, written by the team in Java and nowhere else, turn that into a verdict:
   OK, PLEASE CHECK or NOT OK. When anything is missing or unclear the verdict is never OK.
9. nesseler's own German form is filled in per ladder, with the photos as evidence, as a PDF.
10. The PDF goes to the site manager's phone by Telegram.

```
 LiDAR + IMU ──► map and pose ───────────────┐          ssp/mapping.py, ssp/localize.py
                                             ▼
 camera ──► ladder detector ──► ladder track (one per ladder, on the map)     ssp/detector.py, ssp/tracker.py
                                             │
                                             ▼
                          best images: full view + label close-up             ssp/walkby.py
                                             │
                 ┌───────────────────────────┴───────────────┐
                 ▼                                           ▼
      label crop, upright                          full view, people pixelated
      ssp/label_crop.py                            ssp/privacy.py, ssp/tag_check.py
                 │                                           │
                 ▼                                           ▼
      checker 1: label reader                      checker 2: checklist items
      protocol/ (Java, OpenAI, barcodes)           ssp/visual_model.py + ssp/site_prompt.py (OpenAI)
                 └───────────────────────────┬───────────────┘
                                             ▼
                        rules ──► German PDF (nesseler's form) ──► Telegram   protocol/ (Java)
```

## Run each part with one command

Set-up once is under "Set up once" below. `PY` stands for `.venv/bin/python`.

| Part | Command | Needs |
|---|---|---|
| Recorded bag -> one PDF per ladder | `tools/walk_by_bag.sh <bag folder>` (add `--paid` for the two checkers, `--send` for Telegram) | a bag; `OPENAI_API_KEY` only with `--paid` |
| Whole patrol in simulation, start to end | `tools/full_patrol_sim.sh s1` | nothing else |
| Click a goal and watch the robot walk (simulated, RViz) | `tools/click_to_go_sim.sh` | ROS 2 sourced |
| Label photo -> upright label crop | `$PY -m ssp.label_crop <photos> --out out/crops` | nothing else |
| Label reading accuracy, crops against whole photos | `$PY tools/label_accuracy.py` (free: barcodes) / `--paid --max-calls 24 ...` | key for `--paid` |
| One label reading -> filled form, PDF checked against the JSON | `$PY tools/label_to_pdf.py --label L.json --overview full.jpg --label-photo crop.jpg --out out/x` | Java |
| Map from a recorded drive | `$PY tools/build_map.py out/bag/<name>` | an extracted bag |
| On the robot PC: record a run | `source ros/env_sensors.sh && ros/record.sh` | see `HANDOVER.md` |
| Tests | `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 $PY -m pytest -q tests` and `gradle -p protocol test` | |

Example forms: `out/examples/L3/pdf/01_L3.pdf`, `out/examples/L4/pdf/01_L4.pdf` (read `out/examples/README.md` first:
their label fields were typed in from the photos, not read by the reader).

## What is measured on real data, and what only in simulation

Numbers of 29 Nov; every one with its command is in `PROGRESS.md`. "Real" means phone photos of the course
ladders or bags recorded by the robot; nothing here was run on the robot itself.

| What | On real data | Only in simulation |
|---|---|---|
| Finding the label and turning it upright (`ssp/label_crop.py`) | 20 phone photos: found in 16 of 18 with a visible label, 1 wrong crop. Robot bag `all_20261128_214907`: a label candidate in 1153 of 2677 frames, at most 283 px long | |
| Reading the label (the team's reader, gpt-5.5) | 8 phone photos, whole photo against our crop: table in `PROGRESS.md` (crop: month 2 of 2 right, whole photo 1 of 2; type 7 against 5 of 8). On the robot's frames: see `PROGRESS.md`, item 6 | stand-in reader that reads the simulator's truth with injected errors |
| The "DO NOT USE" block (`ssp/tag_check.py`) | 73 phone photos: flagged 47 of 53 with the block, 0 of 20 without | |
| Ladder detector (the team's Grounding DINO, "a ladder.") | 27 images: every ladder that is the subject of an image is found at 0.25; a stool or lying ladder small in the background is missed (report in `PROGRESS.md`, item 5) | |
| One record per ladder (tracker) | 2 bags: 2 records each after two fixes (3 each before). What stands in each room was judged from the pictures; one of the four records is a scaffold tower the detector takes for a ladder | 6 simulated sites (`NIGHT_REPORT.md`) |
| Checklist items from a picture (visual checker) | before/after of our question on 8 photos: `PROGRESS.md`, item 5 | stand-in inspector |
| Verdict and German form | the team's Java rules on the cases above: L4 overdue -> NOT OK; block -> NOT OK; empty grid -> NOT OK | all simulated sites |
| Map, localisation | maps built from the recorded drives (`BAG_REPORT.md`, `NAV_REPORT.md`) | closed loop: localise, plan, follow |
| Walking a route, stopping at ladders, label close-up at 0.5 m | **nothing** | `tools/full_patrol_sim.sh` |
| Telegram | sent once on 28 Nov from a bag run (the forms were empty, see `PROGRESS.md`, item 4); not sent since | |

## Known limits

- **Nothing has walked.** The robot was driven by a person for every recording; our following code has only
  moved a simulated robot. On the robot PC the sensors and the robot's own topics are on two ROS domains
  (`HANDOVER.md`); until they are on one, our navigation cannot run there.
- **The label is small in the robot's camera.** At most 283 px for a label about 30 cm long, under 1 px per
  millimetre: the header and the round sticker can be read, the month boxes mostly not. The robot has to
  come closer, or stand still in front of the label.
- **A wrong OK is the worst error, so the verdict is strict.** Anything not seen, not read or unclear makes
  PLEASE CHECK. Most ladders therefore come out PLEASE CHECK; that is intended.
- **The "DO NOT USE" block is found by colour and shape, not by reading it.** Something else red and
  block-shaped on the ladder gives a false NOT OK. It is reported on row Z1 of the form, a borrowed row.
- **Our question to the visual checker ("dirty is not defective") makes OK easier for four checklist rows.**
  Whether a real structural defect can slip through has not been shown; see `PROGRESS.md`, item 5.
- **People in photos:** pixelated outside the ladder's box; inside it only head and shoulders. A missed
  person is not pixelated. Photos need a look before they leave the team.
- **The laptop is not the robot's computer.** Everything was run on an x86 laptop with a GPU; nothing was
  built or timed on the Jetson.
- Every threshold that is a guess is marked `CONFIRM` in the code.

Where to read on: `PROGRESS.md` (the last night's work, item by item, with every number and every
skipped step), `HANDOVER.md` (running it on the robot), `NAV_REPORT.md` (navigation), `BAG_REPORT.md`
(what the bags contain), `protocol/README.md` (rules, label reader, form).

## Parts of the repository

| Part | Folder | README |
|---|---|---|
| Ladder protocol: label reading, ladder catalog, rules → filled nesseler form (PDF), CSV, Telegram | `protocol/` | [protocol/README.md](protocol/README.md) |
| Patrol: detector, angle, pallet, tracking, simulation; decides through `protocol/` | `ssp/`, `sim/`, `tools/` | below |
| Motion safety: speed limits, obstacle stop, tilt/battery/e-stop, only bridge to the robot | `ros2_ws/src/motion_guard/` | [motion_guard/README.md](ros2_ws/src/motion_guard/README.md) |
| How the parts talk to each other (topics) | `docs/` | [docs/INTERFACES.md](docs/INTERFACES.md) |
| How we use Git | | [CONTRIBUTING.md](CONTRIBUTING.md) |

## Patrol and protocol: one pipeline

Ladder inspection for the CTRL Construction Robotics Hackathon 2026 (challenge: Site Safety Patrol, Unitree B2).

Two parts, one pipeline:

```
 Python (ssp/, sim/, tools/)                                  Java (protocol/)
 sensors -> detector -> angle, base height -> tracker      -> label reader (OpenAI, barcodes, ladder catalog)
         -> label close-ups, item looks -> LadderRecord     -> decision rules (the only rule set)
         ssp/java_protocol.py: record -> ladder JSON  ───►  -> protocol.csv, results.json, PDF (nesseler's form)
                               verdict  ◄── results.json    -> Telegram: text, PDF, photos per ladder
```

The Python part runs on a laptop from recorded data or the MuJoCo mock site (no ROS needed).
Every verdict comes from the Java protocol; `ssp/java_protocol.py` translates the patrol's records
into its input format (`protocol/README.md`, "Input format") and reads the verdicts back.

## Set up once

```bash
gradle -p protocol jar                     # Java protocol -> protocol/build/libs/ladder-protocol.jar (Java 17+)
python3 -m venv .venv
.venv/bin/pip install -r requirements-sim.txt
.venv/bin/pip install "ultralytics>=8.3"   # detector (large: torch)
```

## Tests

```bash
gradle -p protocol test                                        # Java: rules, label reader, catalog, PDF, Telegram
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q # Python: perception, simulation, bridge (needs the jar)
```

Navigation (mapping, localisation, planning, following, the patrol in closed loop, the hand-over
for the real robot): what runs, what was measured and what is weak is in `NAV_REPORT.md`.

## The whole pipeline in one command

```bash
.venv/bin/python tools/run_patrol.py --source sim --site s1 --out out/patrol/s1        # simulated site (default, s1..s5, seed:<n>)
.venv/bin/python tools/run_patrol.py --source sim --site default --out out/patrol/x --label-reader java --telegram
#   closed loop: the robot steers by its own pose in its own map (--pose estimated --map built, the defaults).
#   --pose truth / --map floorplan: the simulator's pose or floor plan instead, for comparison only.
#   --config config/nav.sim.yaml: the simulated robot's size.  --disturb delay|slow|fast|dead_band|slip|people|all
#   --view: watch it live in Rerun; every run saves <out>/view.rrd either way (--no-rrd to skip)
.venv/bin/python tools/run_patrol.py --source bag --folder out/bag/<name> --out out/patrol/bag   # extracted bag (+ tools/run_odometry.py for poses)
#   --detector dino (the default): Grounding DINO, "ladder ." (threshold 0.5, NMS IoU 0.5), then "staircase ." on the
#   frames with a candidate; a candidate goes if a staircase box on it scores more than 0.1 higher. <out>/dino_boxes.csv
#   On a bag dino looks at every frame (a recording is offline); --every N thins it. --detector yolo: YOLOv8.
#   bag: the kind of ladder (leaning, step, stool) comes from the views and the LiDAR map (ssp/maptype.py); a leaning
#   angle is only judged for a ladder known to lean. A track seen twice is a record with a note, never dropped.
#   --vision on: the visual model (OpenAI) looks once at every ladder's sharpest close-up; --dry-vision: only says which photo
#   at most 10 OpenAI requests per run, whoever sends them (ssp/openai_budget.py)
.venv/bin/python tools/run_patrol.py --source live --out out/patrol/live               # not possible yet: prints what is missing
.venv/bin/python tools/evaluate.py out/patrol/s1 out/patrol/s2 --out out/patrol/evaluation.md    # against the simulator's ground truth
```

`--label-reader java` reads the rendered label close-ups with the Java label reader (needs
`OPENAI_API_KEY`, costs money; default is a stand-in). `--telegram` sends every ladder (needs
`TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`, never in code or git) and the site observations.
A label photo alone (no robot): see `protocol/README.md` (`label` command, then the protocol).

Output per run: `records.json`, `ladder_<id>.json` (patrol records with the Java verdict),
`ladders/` (Java input), `protocol.csv`, `results.json`, `pdf/` (nesseler's form, filled),
`photos/`, `run.json`; in simulation also `ground_truth.json`, `top_view.png`, `evaluation.md`.

```
SensorSource -> detector -> measure (floor, angle, base) -> tracker -> label reader, item inspector -> Java protocol
 sim | bag | live        ssp/detector.py   ssp/geometry.py   ssp/tracker.py   (behind interfaces)   ssp/java_protocol.py
```

| File | Does |
|---|---|
| `protocol/` | Java: label reader, ladder catalog, decision rules, CSV, PDF, Telegram. See `protocol/README.md`. |
| `ssp/java_protocol.py` | Bridge: records -> ladder JSON -> Java -> verdicts back; `JavaLabelReader` (Java label reader behind the patrol's interface). |
| `ssp/record.py` | `LadderRecord`: what the patrol knows about one ladder. Change it only together. |
| `ssp/interfaces.py` | `SensorSource` and `RobotBase`, the watchdog (commands expire after 0.5 s, hard speed limits), `FolderSource`, and the stubs `LiveSource` / `UnitreeB2` that say what is missing. |
| `config/robot.example.yaml` | Everything unknown about the real robot, one key each. Copy to `config/robot.yaml`. |
| `ssp/patrol.py` | The pipeline: `observe()` per frame, fusing of views per ladder, records. |
| `ssp/checklist.py`, `ssp/items.py` | nesseler's 23 checklist sub-items, which apply to which ladder, which a camera cannot judge. |
| `ssp/outputs.py` | Writes the patrol's files around the Java protocol's outputs. |
| `ssp/gridmap.py` | Occupancy grid from LiDAR scans, A*. |
| `ssp/planner.py` | A path on that grid as a few waypoints: obstacles grown by half the robot's width plus a margin; a blocked goal is moved to the nearest free cell and the plan says so. |
| `ssp/follow.py` | Velocity commands to a goal pose (a P law on a holonomic base, half the speed limits), and every reason to command zero: pose INVALID or old, no scan, LiDAR points in the stop zone, goal reached. |
| `ssp/mission.py` | The patrol: waypoints taught from a driven trajectory, a viewpoint per ladder, and the loop that turns scans, IMU samples and images into velocity commands. Every stop is logged with its reason. Knows no simulator. |
| `ssp/localize.py` | Pose in a map built before: every scan registered against the fixed map (KISS-ICP's ICP), with a quality value; a fix it does not believe is flagged INVALID. |
| `ssp/observations.py`, `ssp/privacy.py`, `ssp/notify.py` | Fire-safety observations from the second nesseler checklist, blurring of people, Telegram messages for site observations (ladders: Java). |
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

## Fill ladder JSON from a camera image

The visual pipeline from `main` uses Grounding DINO to find a ladder and GPT‑4.1 to inspect its crop.
Install the optional dependencies, build the protocol JAR, and set `OPENAI_API_KEY` in your environment.
The original [standalone visual model guide](docs/VISUAL_MODEL.md) covers the folder-based `main.py` script.

```sh
python -m pip install -r requirements-vision.txt
gradle -p protocol jar
python tools/enrich_ladder.py --image path/to/frame.jpg --ladder-id L-42 --out out/visual-L42
```

Use `--crop path/to/ladder.jpg` instead of `--image` if the frame contains multiple ladders or
you already have a crop. Add `--records path/to/records.json --ladder-id L-42` to enrich the unique
matching record in an existing patrol. The tool writes a separate output directory and keeps the
original JSON and photos. With `--crop`, adding `--inspection path/to/example_inspection.json`
imports a saved model report without contacting the API.

The output includes `records.json`, `ladder_*.json`, the saved crop and raw `visual_inspection.json`,
plus CSV and PDFs generated by the Java protocol. For live model calls, `visual_inspection.json`
also stores the API's input, cached input and output token counts. The model fills missing visual fields. Plaque data,
position and physical function checks still come from their existing sources. A single image leaves
the record open for review unless the existing rules already identify a reason to reject it.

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

## Simulation: the whole patrol with the kit's B2, the motion guard and a 3D window

One command, in the SMAROBIX kit's Docker container (kit containers up), from the repository root:

```bash
bash tools/sim_patrol_docker.sh            # site "default"; watch it on the kit's noVNC page
bash tools/sim_patrol_docker.sh s1         # another site; the report lands in out/patrol/<site>-<time>/
```

It is `tools/run_patrol.py --source sim` (survey, detector, tracker, geometry, label close-ups,
Java protocol, PDFs, evaluation) with the kit's B2 model and, set from `tools/sim_patrol_live.py`
without changing `sim/` or `ssp/`:

- every walking command goes through the motion guard (`ros2_ws/src/motion_guard`) fed with the
  simulated LiDAR: PATROL profile (stop 0.45 m, 0.6 m/s) while travelling, INSPECT profile (stop
  0.20 m, 0.25 m/s) at a ladder so the camera reaches the label;
- a navigator made for the B2's size (`B2Navigator`): paths keep to the middle of aisles where the
  1.2 m body can turn, pure pursuit instead of turning on every corner, arrival within 0.25 m,
  back off and replan when stuck, survey points where the robot has room to look round. With the
  guard, the original Navigator reached 2 of 23 survey points (it plans for a 0.42 m circle and
  turns on the spot next to columns, which the guard refuses); `B2Navigator` reaches 21 of 23;
- each ladder is inspected as soon as it is found (`--order as-found`), from up to 8 directions
  all around it (`--views 8`), then the robot walks on; at the end it goes home and the report is
  written. Options: `--headless`, `--nav oguz`, `--order survey-first`, and every option of
  `tools/run_patrol.py`. Extra output: `guard_report.json` (stops, closest distance, contacts),
  `patrol_replay.mp4` (the whole patrol from above, with verdicts at the end) and `scene3d/`
  (LiDAR map as PLY + robot, path, ladders as JSON, rewritten every 10 s for a live web page:
  see [docs/SCENE3D.md](docs/SCENE3D.md)).
- the window needs memory: with 4 GB for Docker, use `--headless` and watch the replay video.

## Simulation: MuJoCo mock site

**Quick start** (one command per step; it picks the Python that has what the step needs,
`mjpython` for windows on a Mac, the YOLO weights, and opens the results):

```bash
python tools/sim.py view                 # the construction site: every ladder with its truth, and a top view
python tools/sim.py drive                # drive the B2 yourself: arrows (each press adds a step), ENTER stop, - / = zoom
python tools/sim.py patrol --watch       # mapping drive, then the robot scans and inspects on its own (live in Rerun)
python tools/sim.py bench                # scan time, ladders found, contacts of the B2's outline, FALSE OK
python tools/sim.py sites                # other sites: default, s1..s5, the hard set H04..H18
```

`construction` (`sim/construction.py`) is a 16 x 12 m concrete shell with a side room, a stair,
18 ladders (every kind, state and set-up fault of the other sites), 18 things that are not
ladders (brick stack, IBC, cable drum, fence, scaffold, staircase, ...) and two walking workers.
The patrol walks a **scan route** (`ssp/coverage.py`): a few stops from which the camera sees every
wall and obstacle of the map once, instead of the whole mapping drive again; `--route taught`
walks the mapping drive as before. Measured results and what they cost: `docs/SIM_HARDSET_REPORT.md`.
Patrol and bench need `pip install -r requirements-sim.txt -r requirements-vision.txt`.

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

One rule set, in Java (`protocol/README.md`, "Decision rules"), for the patrol, the label photos
and the simulator's ground truth. In short: any phase-1 defect, an overdue or empty inspection
grid, an angle outside the band or a ladder on a pallet gives `NOT_OK`; anything not seen, not
readable, uncertain or a doubt of the perception (`perception_notes`) gives `PLEASE_CHECK`;
`OK` only if every applicable item was seen and passed with a photo. The patrol adds no rule of
its own: one look at an item is enough (`ssp.patrol.MIN_OK_LOOKS = 1`; raise it to ask for more).

The jury's first criterion is "no unsafe ladder marked safe", so the two errors do not cost
the same: a wrong `OK` is the worst outcome, a `PLEASE_CHECK` on a good ladder costs a person
one look.

## To confirm with nesseler (Saturday 13:30)

1. May the robot write "in Ordnung" from photos at all? A defect that both looks miss is still
   marked fine (`NIGHT_REPORT.md`, 2.2). Today almost nothing becomes `OK`: function and
   lubrication of fittings cannot be judged by a camera and stay open.
2. Allowed leaning angle: Java uses 60–70 deg for steps and 65–75 deg for rungs (DGUV 208-016),
   inside ± 2 sigma. The Python patrol used 65–75 deg with a 3 deg margin before.
3. Empty inspection grid: `NOT_OK` (agreed in the team; the patrol said `PLEASE_CHECK` before).
4. Inspection due this month: still valid.
5. Standing on a pallet: `NOT_OK` above 5 cm.
6. Defect of a phase-2 item (e.g. lubrication, wear): `PLEASE_CHECK` (Java) or "Reparatur notwendig"
   (the patrol's former section-8 mapping)?

## Not verified yet

- Nothing here has run on real data. The geometry tests use synthetic points with 1 cm noise.
- `angle_sigma_deg` adds a fixed 1.5 deg for gravity/extrinsic error. Measure it on a ladder of known angle in the first slot.
- The label reader is measured on nesseler's 10 label photos (`protocol/README.md`), not yet on the robot's camera.

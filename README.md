# Team-QuadCon

CTRL Hackathon 2026, challenge **Site Safety Patrol** (nesseler): a Unitree B2 checks every ladder
on the site and delivers the inspection protocol as live data.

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

## The whole pipeline in one command

```bash
.venv/bin/python tools/run_patrol.py --source sim --site s1 --out out/patrol/s1        # simulated site (default, s1..s5, seed:<n>)
.venv/bin/python tools/run_patrol.py --source sim --site default --out out/patrol/x --label-reader java --telegram
.venv/bin/python tools/run_patrol.py --source bag --folder out/bag/<name> --out out/patrol/bag   # extracted bag
.venv/bin/python tools/run_patrol.py --source live --out out/patrol/live               # not possible yet: prints what is missing
.venv/bin/python tools/evaluate.py out/patrol/s1 out/patrol/s2 --out out/patrol/evaluation.md    # against ground truth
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
| `ssp/observations.py`, `ssp/privacy.py`, `ssp/notify.py` | Fire-safety observations from the second nesseler checklist, blurring of people, Telegram messages for site observations (ladders: Java). |
| `sim/generate.py`, `sim/truth.py` | Seeded site generator (12 ladders per site) and ground truth in the protocol's schema. |
| `sim/mission.py`, `sim/adapters.py` | Survey + per-ladder inspection in simulation; the simulator behind the two interfaces. |
| `sim/standins.py`, `sim/fixtures.py` | Stand-ins for the vision-language model: they read ground truth with injected errors. |
| `tools/sim_gallery.py` | One contact sheet per site: every ladder with its ground truth. |
| `tools/teach_and_replay.py` | Teach a route, map it with the LiDAR, replay it on that map. |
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

The organisers' simulation only makes the B2 stand. `sim/` is our own mock site for testing the
pipeline before a bag exists: a 10 x 10 m hall with columns, big bags, a partition and pallets,
plus a corridor and two rooms, and eight ladders that cover every state in the brief.

```bash
pip install -r requirements-sim.txt
tools/fetch_b2_model.sh                    # optional: Unitree's B2 model, 31 MB, BSD-3 (else a box stand-in)
python tools/sim_tour.py out/sim/run       # scripted patrol -> rgb/, depth/, cloud/, frames.csv, ground_truth.json
python tools/sim_teleop.py --record out/sim/teleop    # drive it yourself with the arrow keys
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
`OK` only if every applicable item was seen and passed with a photo. The patrol adds its own
caution before that: an item is "ok" only after two independent looks.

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

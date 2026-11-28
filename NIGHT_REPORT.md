# Night report

28 Nov 2026, branch `night/sim-e2e`: 14 commits on top of `main`, not pushed, not merged,
`main` untouched. Bag details are in `BAG_REPORT.md`. Only things that were run are reported.

**Three things to know before anything else**

1. **The pipeline marked an unsafe ladder OK once in simulation** (rust on the fittings,
   overlooked in a single look). The rules were tightened and the last run has no false OK,
   but it also has no `OK` at all, and the cause is not removed, only made less likely.
   Section 2.2. This needs a team decision.
2. **No vision-language model was called** (`ANTHROPIC_API_KEY` is not set; 0 image calls).
   Reading the label, judging the checklist items from pictures and the fire-safety observer
   are stand-ins that read the simulator's ground truth and get it wrong at rates we guessed.
   Every number about labels and defects shows how the pipeline handles such errors, not how
   well a model sees.
3. **Nothing ran on the robot.** One real bag (36.6 s, open hall): 3 records for 3 ladders,
   all `PLEASE_CHECK`.

## 1. What runs now

```bash
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python -m pytest -q                                                   # 283 passed

python tools/run_patrol.py --source sim --site s1 --out out/patrol/s1  # default, s1..s5, seed:<n>
python tools/evaluate.py out/patrol/default out/patrol/s1 out/patrol/s2 out/patrol/s3 out/patrol/s4 out/patrol/s5 --out out/patrol/evaluation.md

python tools/extract_frames.py bags/<name>                            # once per bag
python tools/run_odometry.py out/bag/<name>                           # poses from the LiDAR
python tools/run_patrol.py --source bag --folder out/bag/<name> --out out/patrol/bag --date 2026-11-28

python tools/run_patrol.py --source live --out out/patrol/live        # stops and lists what config/robot.yaml lacks
python tools/teach_and_replay.py out/sim/teach --site default         # --pose truth|estimated, see 2.6   (removed on 28 Nov: see NAV_REPORT.md)
python tools/sim_gallery.py out/sim/gallery
```

Each run writes `records.json`, `ladder_<id>.json`, `pdf/ladder_<id>.pdf` (nesseler's form,
filled, plus an appendix page), `protocol.html` (ladders, and "Site observations" as a
separate section), `photos/`, `run.json`; in simulation also `ground_truth.json`,
`top_view.png`, `site_observations.json`, `evaluation.md`. `tools/evaluate.py` exits with
code 1 if any unsafe ladder was marked OK.

## 2. Measured

### 2.1 Six simulated sites, 68 ladders

`for s in default s1 s2 s3 s4 s5; do python tools/run_patrol.py --source sim --site $s --out out/patrol/$s; done`
and then the `tools/evaluate.py` line of section 1, at commit `5d4c20d`: 17.5 min for the six
runs (147 min of simulated time, 2016 m driven, 3473 frames). Detector: pretrained, no
training. Pose: simulator truth. Label reader, inspector, site observer: stand-ins.

| Site | Ladders | Found | Missed | Second record for one ladder | Records without a ladder | Unsafe marked OK | Sound marked NOT_OK |
|---|---|---|---|---|---|---|---|
| default | 8 | 8 | 0 | 0 | 0 | 0 | 1 |
| s1 | 12 | 11 | 1 | 0 | 6 | 0 | 0 |
| s2 | 12 | 11 | 1 | 2 | 2 | 0 | 1 |
| s3 | 12 | 12 | 0 | 1 | 3 | 0 | 0 |
| s4 | 12 | 11 | 1 | 4 | 4 | 0 | 0 |
| s5 | 12 | 11 | 1 | 2 | 0 | 0 | 1 |
| **all** | 68 | 64 | 4 | 9 | 15 | **0** | 3 |

- **`OK` was not given once.** Of the 12 ladders that are in order, 9 got `PLEASE_CHECK`,
  2 `NOT_OK`, 1 was not found. What stood in the way of the 11 found ones: label not readable
  (8), a checklist item left uncertain (wear of the steps 6, joints 5, feet 4, fittings 4),
  angle too close to a limit (5). "No unsafe ladder marked OK" is therefore a weak statement
  about this run; 2.2 says what it is worth.
- Of the 38 ladders that are not in order: 29 `NOT_OK`, 8 `PLEASE_CHECK`, 1 not found.
- Missed: both ladders lying on the floor, and two step stools 0.6 m high.
- Records without a ladder: 14 `PLEASE_CHECK`, 1 `NOT_OK`. In an earlier run they stood on a
  column, big bags, a shelf, a scaffold, the exit door and the first-aid box; not looked up
  again for this run. Second records: two-sided ladders seen from both sides.
- Leaning angle, 36 ladders: median error 0.5°, largest 5.1° (the one seen from one place
  only), all 36 within the stated uncertainty.
- Base height: right for 46 ladders, wrong for 0, not answered for 18. Of the 5 ladders on a
  pallet, 3 got `NOT_OK` and 2 `PLEASE_CHECK`.
- Label (stand-in): 80 labels located, 34 readings with a date. State and date right for
  26 ladders, wrong for 1 (a sound label read as torn), left open for 37.
- Checklist items (stand-in): 21 defects in the found ladders, 20 reported, **1 overlooked in
  both looks and written as fine** (foot cap missing; the verdict was `PLEASE_CHECK` for other
  reasons). 7 defects reported that are not there; they caused all 3 `NOT_OK` on sound ladders.
- Site observations (stand-in), 60 item results: 41 right, 0 wrong, 19 left open; no urgent
  observation reported (the sites contain none).

### 2.2 The false OK, and what remains of it

The run before the last one (`tools/evaluate.py`, same six sites) printed
`64/68 ladders found ... FALSE OK 1`. The ladder: site s5, L8, platform ladder, ground truth
"rust on the fittings". Its label was read (next inspection 12/2026), it stood on the floor,
and the one look at its condition reported item 4.1 (fittings: damage or corrosion) as fine.
Every rule passed, so the verdict was `OK`. Earlier runs had no false OK mostly because
almost no ladder got as far as `OK` (unreadable labels).

Changed (commit `86a0588`):

- An item passes only if **two independent looks**, made from different photos, both say so
  (`ssp.patrol.MIN_OK_LOOKS`). A defect seen in either look stays a defect.
- The fittings items a camera can judge are now required for `OK`; they were optional.

What remains, computed from the stand-in's own rates (`sim/standins.py`, all guesses): the
chance that a defect is overlooked and reported "fine" with enough confidence is

| Defect | one look | two looks |
|---|---|---|
| rust on the fittings | 26 % | 6.6 % |
| foot cap missing | 19 % | 3.7 % |
| rail bent | 16 % | 2.6 % |
| pictogram strip missing | 13 % | 1.7 % |
| rung missing, spreader loose or missing | 6 % | 0.4 % |

The run after that had no false OK but showed the next way to one: site s1, L11, a ladder
**on a pallet recorded as standing on the floor**. Five views saw only the pallet's narrow
side and said "floor"; five others said "something 0.6 to 1.2 m wide at the base, cannot
tell", and the fusing ignored them. The verdict was `PLEASE_CHECK` only because two weak
items happened to be uncertain. Changed (commit `5d4c20d`): one such doubtful view is enough
to take "on the floor" back.

So the zero in 2.1 is one draw, not a guarantee. Two looks of a real model at the same ladder
are also less independent than two throws of a die. **Until the miss rate of the real model
has been measured on photos of real defects, an `OK` from this pipeline means "label valid,
set-up fine, no defect noticed twice", not "ladder in order".** Whether the robot may tick
"Leiter i. O." at all is question 1 in section 4.

### 2.3 The real bag

`python tools/run_patrol.py --source bag --folder out/bag/rosbag2_2026_11_28-00_48_42 --out out/patrol/bag --date 2026-11-28`
(57 s): 182 frames, 117 boxes, 3 records, all `PLEASE_CHECK` (no label in the bag, nothing
judged from pictures), 3 PDFs.

- The three records are not one per ladder: the near two-sided ladder gives two (its two
  sides, 1.4 m apart), the two ladders at the door give one (never nearer than 3.2 m).
- Near ladder: 65.9° ± 1.5° from 9 views, standing on the floor. No reference angle exists.
- People were found and pixelated in 43 of the 59 evidence photos.

### 2.4 Geometry: measure the ladder, not what stands beside it

Found through the largest angle error of the six-site run at commit `9e8a7cf`: site s2, L4,
true 68.4°, reported 84.0° ± 2.1° (6 views). The box was around the ladder; the nearest tall
thing inside the widened box was the edge of a big bag, and the ladder was dropped as
background. Now the ladder is looked for inside the box as the detector drew it, and a
surface without gaps gets no angle. Numbers from scripts typed into the shell (not kept as
tools; the scenes are tests in `tests/test_geometry_scene.py`):

- The same ladder from five places within 2 m: 67.7, 68.8, 68.4, 68.3, 68.3°.
- 71 angles of leaning-type ladders on four sites (views at -30, 0, +30°, 1.3 and 1.7 m,
  sigma under 5°): median error 0.28°; more than 3° off: 2 before, 1 after. The one left is a
  detector box around a shelf next to a ladder (88.8°).
- Share of the outline covered by points ("fill"): simulated ladders 0.34 median, 0.48 at most
  (183 measurements); the real ladders in the bag 0.27 median, 0.51 at most (38); the edge
  of the big bag 0.93 to 1.0 (3). Threshold 0.8.
- Real-data regression caught on the way: the first version of the rule lost the record of
  the two ladders at the door of the bag (3 records became 2). Fixed with a position-only
  fallback; the bag gives 3 records again.

### 2.5 Detector: pretrained against fine-tuned (Phase 6)

Data: 1680 synthetic pictures from 24 generated sites and 350 from 5 others
(`python tools/render_dataset.py data/synth --train-seeds 10-33 --val-seeds 40-44 --per-site 70`,
2 min 35 s), and every Open Images V7 picture with a "Ladder" box: 754 train, 21 validation,
72 test (`docs/DATA_SOURCES.md`). Training: 25 epochs from `yolov8m-oiv7.pt`
(`python tools/train_detector.py data/ladder_mix --name mix --parts real,synth`, 20 min; and
`--name real --parts real`, 8 min).

`python tools/eval_detector.py data/ladder_mix/images/test_real yolov8m-oiv7.pt runs/ladder/real/weights/best.pt runs/ladder/mix/weights/best.pt`
(and the same with `test_synth`), at confidence 0.15 or more:

| Weights | Real test: 72 pictures, 83 ladders | Synthetic test: 210 pictures, 392 ladders |
|---|---|---|
| pretrained | found 35, false boxes 7, AP50 0.52 | found 226, false boxes 25, AP50 0.69 |
| fine-tuned on real | found 64, false boxes 17, AP50 0.77 | found 319, false boxes 30, AP50 0.83 |
| fine-tuned on real + synthetic | found 67, false boxes 20, AP50 0.80 | found 373, false boxes 25, AP50 0.97 |

On the robot's own camera (bag, `run_patrol --source bag ... --weights <file>`): 3 records
with the pretrained weights, 4 with either fine-tuned file. The fourth is a chair with a
slatted back. In simulation with the real + synthetic weights (measured before commit
`86a0588`, output not kept): s1 9 records without a ladder against 6, s5 1 against 0, the same
number of ladders found.

**Decision: the pretrained weights stay the default.** Fine-tuning finds almost twice as many
ladders in web photos but adds a record for a chair on the one real recording we have. The
files are `runs/ladder/{real,mix}/weights/best.pt` (not in git). Synthetic pictures did not
hurt on real ones (67 against 64 of 83 is within noise). No segmentation model was trained:
Open Images has no ladder outlines, the synthetic outlines are rendered but only their boxes
were used. "False boxes" on Open Images may be ladders nobody labelled. On nesseler's 14
photos the three files put boxes on 5, 8 and 11 photos; which of them are right was not
checked.

### 2.6 Teach and replay, with localisation in the taught map (Phase 5; redone later on 28 Nov)

*Later note: `tools/teach_and_replay.py` and the `PoseTracker` described here were replaced by
the navigation stack of `NAV_REPORT.md` (`tools/sim_teach.py`, `tools/build_map.py`,
`tools/localize_run.py`). The numbers below are those of the night; the commands no longer exist.*

The replay no longer needs the simulator's pose. `ssp/localize.py` registers every LiDAR scan
against the taught point map (KISS-ICP's `Registration.align_points_to_map` on a
`VoxelHashMap` that is filled once and never updated) and returns a pose with a quality value:
the share of scan points that have a map point within 10 cm, and their mean distance. A fix
is refused when that share is under 85 %, when the mean distance is over 5 cm, or when the
pose is more than 0.2 m or 12 deg from the last one; the robot then stops, stands and tries
again with up to ten scans, and stays where it is if none of them is accepted.

```bash
python tools/teach_and_replay.py out/sim/teach                                # teach, maps, replay by the estimated pose
python tools/teach_and_replay.py out/sim/teach --replay-only --pose truth     # same map, steering by the true pose
python tools/teach_and_replay.py out/sim/teach --replay-only --start-error 0.141 0.141 10
python tools/teach_and_replay.py out/sim/teach --replay-only --no-gyro
```

Teach (site default): 3008 scans, 109 m. KISS-ICP against the true path: 0.33 m RMS, 0.76 m at
most, 0.04 m at the end; after fitting one rotation and one shift 0.084 m RMS, 0.31 m at most.
That fit defines the map frame, so **every pose error below includes this distortion of the
map**. 96.7 % of the grid's occupied cells lie within 0.2 m of a true obstacle.

Replay of the 80 taught waypoints. "Reached" is scored with the true pose.

| The navigator steers by | the true pose (localiser only scored) | the estimated pose |
|---|---|---|
| Waypoints reached within 0.2 m | 73 of 80 | 73 of 80 |
| No plan on the built map | 7 | 7 |
| Legs given up (blocked for 3 s) | 0 | 1 |
| Quality stops | 0 (no fix refused) | 1, went on after one standing scan |
| Pose error, RMS / largest | 0.079 / 0.224 m | 0.090 / 0.255 m |
| Heading error, RMS / largest | 0.89 / 2.84 deg | 0.85 / 3.72 deg |
| Runtime per scan: mean / median / 95 % / largest | 20 / 18 / 37 / 107 ms | 25 / 22 / 51 / 107 ms |
| Scans (simulated time) | 3213 (321 s) | 4472 (447 s) |

Runtime is `PoseTracker.update` alone (deskew, thinning, registration, quality) on this laptop
(i9-12950HX, all cores); not measured on a Jetson.

Start pose wrong by 0.2 m and 10 deg (the robot is put down beside the taught start and told
it stands on it):

- Full replay, 0.141 m ahead, 0.141 m left, +10 deg: 0.090 m and 0.41 deg off after the five
  standing scans, then 73 of 80 waypoints, 1 quality stop, error 0.087 m RMS / 0.288 m largest.
- Full replay, the opposite direction and -10 deg: 0.136 m and 1.55 deg off after the standing
  scans, then 73 of 80, 3 quality stops (each recovered), 0.089 m RMS / 0.32 m largest,
  heading error 6.4 deg at worst.
- Standing only, eight start errors (script typed into the shell): all seven with 0.2 m and
  10 deg, and one with 0.4 m and 10 deg, were accepted and ended 0.05 to 0.14 m and 0.0 to
  1.6 deg from the true pose (0.09 m and 0.5 deg without any start error). 20 and 30 deg off
  were refused ("only 44 % of the scan matches the map"): the robot would not have moved.

**So: it converges, but not to one point.** From different sides the registration settles in
poses up to 0.1 m and 1.6 deg apart, all with a perfect quality value.

What made it work, and what did not:

- **The rotation during each scan comes from the gyroscope.** KISS-ICP unbends a scan with the
  motion of the previous scan; whenever a turn starts, stops or reverses that is wrong.
  Without the gyroscope (`--no-gyro`) the replay was lost after 56 s at waypoint 17: 14 of 80
  reached, 9 quality stops, heading error 3.2 deg RMS and 15.7 deg at worst. On 700 recorded
  scans the heading error was 1.08 deg RMS that way and 0.18 deg with the gyroscope. **The
  simulated gyroscope is exact; 0.2 deg/s of constant error and 0.1 deg/s of noise were
  added. The Xsens' real values and its mounting are not known to us.**
- KISS-ICP's adaptive pairing distance is not used: after a wrong prediction it opened to
  metres and the registration settled 0.5 m and 17 deg from the truth with 73 % inliers.
- Estimating the motion from the scan itself in two passes was tried and dropped (unstable).

What the quality value can and cannot see (30 scans placed at the right pose plus an offset,
no registration): 0.1 m or 1 deg off is invisible (inlier share 0.99 to 1.00); 0.2 m off is
refused in 13 of 30 cases, 2 deg in 3 of 30; 0.3 m or 5 deg always. The mean distance hardly
moves (3.4 to 5.0 cm) and decides nothing.

Weak points: in the corridor the position along it jitters by 0.1 to 0.2 m from scan to scan;
the navigator answers by turning back and forth, which is why the same route takes 447 s
instead of 321 s. Nothing in the simulated site moves or has changed since teaching. The
localiser was not run on the organisers' bag.

Bag odometry (18.8 m, back to within 0.26 m of the start) and the comparison with and
without deskewing are in `BAG_REPORT.md`.

### 2.7 People in evidence photos

61 bag frames (every 6th), counted with a script typed into the shell: the Open Images model
that finds the ladders also finds a person in 37; YOLOv8m trained on COCO in 43 at 640 px
(all 37 among them) and in 48 at 1280 px. A person standing behind a ladder was found only by
the COCO model at 1280 px. `ssp/privacy.py` now uses that. A person
the detector misses is not pixelated: **look at the photos before they leave the team.**

## 3. Failed, weak, or not run

- **Label reading, item checks, site observer: stand-ins only** (see the top). With a real
  model the site observer as written would send 78 to 96 batches of 6 frames per site, more
  than the 300-image budget; it has to be thinned first.
- **Site observations (Phase 8): none of it was tested on the real course.** The Telegram
  notifier never sent a message (no token); it was tested against a fake sender only.
- **`LiveSource` and `UnitreeB2` are stubs.** They raise and name the missing keys of
  `config/robot.yaml`.
- **Ladders missed in simulation**: see 2.1. A ladder lying on the floor was not found in any run.
- **Records for things that are not ladders**, and **two records for one two-sided ladder**:
  see 2.1. Merging harder would merge two ladders standing side by side, which is worse.
- **A label is readable only between about 0.53 m and 1.0 m above the floor** with a level
  camera at 0.77 m, if reading needs 1.2 px/mm (a guess). At 0.40 m it is not; on a flat
  ladder or a ladder on a pallet the robot cannot get close enough.
- **Pose in simulated patrols (`run_patrol`) is the simulator's truth; the map is the floor
  plan.** Only the waypoint replay (2.6) localises in a taught map.
- **Not generated in simulation**: cracked rail, bent rung, worn feet, uneven ground, a top
  that does not rest on the wall, round rails, rope ladders, two ladders side by side, people.
- The remarks in the German form are English sentences.
- `CLAUDE.md` still lists as open what is done here ("Known weakness", "Next steps"). It was
  not edited.
- Paul's Java protocol code was read and its form positions, item ids and type filter were
  ported; it was not built or run (no Gradle on this machine).

## 4. Guesses still in the code, and questions

Every one is marked `CONFIRM` (`grep -rn CONFIRM ssp sim tools config`, 76 lines):

- **Decision** (`ssp/decide.py`, `ssp/checklist.py`, `ssp/patrol.py`): angle band 65 to 75°
  with a 3° margin (leaves a window about 1° wide for `OK`); pallet threshold 5 cm; empty grid
  = `PLEASE_CHECK`; due this month = valid; which groups are required; the mapping to section 8;
  2 looks per item; views more than 10° apart give no angle; an angle from one view gets
  twice the uncertainty; fewer than 6 sightings or confidence under 0.65 = "may not be a ladder".
- **Geometry** (`ssp/geometry.py`, `ssp/floor.py`): nothing measured beyond 2 m; systematic
  angle error 1.5° plus 4° per metre beyond 1.5 m; fill 0.8; box share 0.5; pallet = level
  patch of 0.25 m² at 8 cm or more; all segmentation thresholds.
- **Tracking and map** (`ssp/tracker.py`, `ssp/gridmap.py`): merge radius 0.8 m, 3 sightings,
  obstacle heights 0.15 to 1.6 m, range 6 m, tilt allowance.
- **Localisation** (`ssp/localize.py`, `tools/teach_and_replay.py`): inlier distance 10 cm, at
  least 85 % inliers, at most 0.2 m and 12 deg between two scans, 0.5 m and 20 deg for the
  start pose, pairing distances 0.5 / 1.0 / 2.0 m, 10 standing scans before giving up, the
  error added to the gyroscope.
- **Robot** (`ssp/interfaces.py`, `tools/run_patrol.py`, `config/`): speed limits 0.6 / 0.3 m/s
  and 1.0 rad/s; camera 8 cm ahead and 1.2 cm right of the LiDAR; depth unit.
- **Simulation only** (`sim/sensors.py`, `sim/standins.py`): every noise value, the 1.2 px/mm
  reading limit, every error rate of the stand-ins.
- **Observations** (`ssp/observations.py`): confidence 0.7, urgent 0.85, two batches for a problem.

Questions, most urgent first:

1. **nesseler: may the robot tick "Leiter i. O." from photos at all**, or should its best
   result be "no defect found, visual check by a person"? (2.2)
2. **Challenge lead: how high will the labels be stuck?** We can read 0.53 to 1.0 m.
3. nesseler: the five points in the README (angle band, empty grid, due this month, pallet
   threshold, required items).
4. Challenge lead: the seven points at the end of `BAG_REPORT.md` (transforms, aligned depth,
   a bag with a label close-up, a pallet and a known angle, odometry topic, ...).

## 5. Decisions made without asking

- **Record contract.** `ssp/record.py` got new fields; nothing was renamed or removed and old
  JSON still loads: `Check.source`, `Sticker.torn`, status `not_applicable`, and on
  `LadderRecord`: `location`, `length_m`, `shortened_to_m`, `article_number`, `purchase_date`,
  `retirement_date`, `inspector_name`, `tread_type`, `has_wheels`, `has_accessories`, `setup`,
  `items`, `result`, `remarks`, `inspected_on`, `open_for_person`. **The team has not agreed
  to this yet.** `docs/RECORD_SCHEMA.md` describes it.
- One pipeline, in Python. Paul's coordinates and item catalogue were ported with credit
  (`docs/DATA_SOURCES.md`), not his program run.
- Two independent looks per item; fittings required; two agreeing readings for a label date;
  two batches for a site problem. Each makes `OK` or "fine" harder to reach, never easier.
- Loose spreader = item 3.1. A defect reported on an item the robot cannot judge is kept.
  Set-up faults (angle, pallet) tick no box in section 8 and write "Aufstellung korrigieren".
- No geometry beyond 2 m. The ladder is measured inside the detector's box only. A surface
  without gaps and views that contradict each other give no angle. "On the floor" needs three
  views that say so and none that shows something wide or level at the base.
- A track that is vertical and narrow in every close view is not a ladder. A weakly supported
  track is reported with a note, not dropped.
- Hand-made site: label at 0.80 m, tag at 0.40 m as asked (a label at 0.40 m cannot be read).
- A generated site is checked for reachability; what cuts it in two is removed.
- The pretrained detector stays the default (2.5). People are found with a second model.
- Open Images "Ladder" pictures were downloaded for the experiment (licence read, not in git).
- The stand-in inspector's false-defect rate was lowered from 0.01 to 0.003 per item after it
  gave about 15 % false `NOT_OK`.
- The 4.3 GB bag was committed by mistake once and removed again before any push; `bags/`
  is ignored now.

## 6. First things in the morning

1. Read 2.2 and decide with Paul and Mara what `OK` may mean, before the nesseler check-in
   (13:30). The rule lives in `ssp/decide.py` and `ssp/patrol.py` (`MIN_OK_LOOKS`).
2. Tell the team about the new record fields (section 5) before anyone builds on the branch.
3. Ask where the labels will be, and for a bag with a label close-up, a pallet and a ladder
   of known angle.
4. Set `ANTHROPIC_API_KEY` and run `python tools/read_labels.py` on nesseler's 14 photos: the
   first real number on label reading. Then photos of real defects for the miss rate.
5. Open `out/patrol/s1/protocol.html` and one PDF in `out/patrol/s1/pdf/`: is this what a
   site manager wants to receive?
6. First robot slot: record a bag, run `extract_frames`, `run_odometry`, `run_patrol --source
   bag` on it. Perception only, no motion.

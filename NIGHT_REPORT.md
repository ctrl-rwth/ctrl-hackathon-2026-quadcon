# Night report (28 Nov 2026, branch `night/sim-e2e`, not merged, not pushed)

Written when the usage limit of the session was reached, so it is shorter than planned and
some phases are unfinished. Only things that were run are reported. Bag details: `BAG_REPORT.md`.

## 1. What runs now

```
python tools/run_patrol.py --source sim --site s1 --out out/patrol/s1      # default, s1..s5, seed:<n>
python tools/run_patrol.py --source bag --folder out/bag/<name> --out out/patrol/bag
python tools/run_patrol.py --source live --out out/patrol/live             # prints what is missing in config/robot.yaml
python tools/evaluate.py out/patrol/default out/patrol/s1 ... --out out/patrol/evaluation.md
python tools/sim_gallery.py out/sim/gallery ; python tools/teach_and_replay.py out/sim/teach
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q                        -> 247 passed
```

Per ladder: `ladder_<id>.json`, nesseler's PDF form filled (checked by rendering every page),
`protocol.html`, `records.json`. Schema: `docs/RECORD_SCHEMA.md`.

## 2. Measured

- **Hand-made site, full pipeline** (`run_patrol --source sim --site default`, 2 min 25 s):
  8/8 ladders found, 0 missed, 0 duplicates, 1 record without a ladder, **FALSE OK 0**,
  NOT_OK on a sound ladder 0, urgent false alarms 0. Angles 69.5 / 67.9 / 81.8 / 55.8 / 70.8 deg
  for true 70 / 68 / 82 / 56 / 70; pallet 14.7 cm for true 14.4 cm.
- **Generated sites, earlier code state** (before the last fixes): s1 10/12 found (missed: the
  ladder lying on the floor, and a stepladder wrongly dropped as "vertical structure", since
  fixed), 3 records without a ladder; s2 11/12 found (missed: the 0.6 m step stool), 2 records
  without a ladder. FALSE OK 0 in both.
- **A final run of all six sites was still running when this was written.** Its result will be
  in `out/patrol/evaluation.md`; it is NOT reported here.
- **Real bag** (`run_patrol --source bag`, 45 s): 182 frames, 117 boxes, 3 records for the 3
  ladders in the bag, but not one to one: the near stepladder became two records (its two
  sides), the two ladders at the door became one. All PLEASE_CHECK (no label, nothing judged).
  Near ladder 66.2 +- 1.5 deg from 9 views, on the floor.
- **Detector `yolov8m-oiv7.pt`, untrained baseline**: bag and nesseler photos in `BAG_REPORT.md`
  and above (640 beats 1280; nesseler whole-ladder photos 4/4 at 640, 2/4 at 1280; no box on a
  non-ladder). In simulation it found 162 of 313 ladder views (52 %), every ladder several times.
- **KISS-ICP**: bag 18.8 m path, map 18 % sharper with deskew; simulation 9.3 cm RMS over 68 m.
- **Teach and replay** (`teach_and_replay.py`, default site): odometry without alignment 0.48 m
  RMS, 1.26 m max, 0.03 m at the end; 71 % of the map's occupied cells lie within 0.2 m of a
  true obstacle; **replay reached 5 of 81 waypoints, 76 had no plan on the built map.**

## 3. Failed or not run

- **Waypoint replay does not work yet** (see above): the built map blocks most goals.
- **Detector training (Phase 6): not run.** `docs/DATASETS_SEARCH.md`: Open Images "Ladder" has
  boxes only, no masks; no public data with ladder defects was found.
- **No vision-language model was called** (`ANTHROPIC_API_KEY` not set): 0 image calls. Label
  reading, item checks and the fire-safety observer are stand-ins that read ground truth with
  injected errors (`sim/standins.py`, `sim/fixtures.py`). Numbers that depend on them say
  nothing about a real model.
- **Site observations (Phase 8)**: none of it was tested on the real course. No Telegram
  message was sent; the notifier was only tested against a fake sender.
- Not generated in simulation: cracked rail, bent rung, worn feet, uneven ground, top not
  resting on the wall, round rails, two ladders side by side.
- Pose in simulated patrols is the simulator's truth, the map is the floor plan.
- Record remarks are English inside a German form.

## 4. Still guessed (`CONFIRM` in code) and questions

Guesses: reading needs 1.2 px/mm; angle band 65-75 deg with 3 deg margin (leaves an "OK" window
of about 1 deg); empty grid = PLEASE_CHECK; pallet threshold 5 cm; section 8 mapping; no
geometry beyond 2 m; all sensor-model values in `sim/sensors.py`; tracker radii; speed limits.
Questions for the challenge lead: `BAG_REPORT.md`. Added: **how high will the labels be?** With
a level camera at 0.77 m a label is readable only between about 0.53 m and 1.0 m, and on a flat
(56 deg) ladder or one on a pallet the robot cannot get close enough at all.

## 5. Decisions made without asking

Python stays the one pipeline; the team's Java protocol was used for its form positions and
item catalogue, not run. Loose spreader = item 3.1. Set-up faults tick no box in section 8.
Hand-made site: label at 0.80 m (tag stays at 0.40 m). Weakly supported tracks are reported,
not dropped. A vertical, narrow thing is not a ladder. The bag was committed by mistake and
removed again before anything was pushed; `bags/` is now ignored.

## 6. First in the morning

1. Read `out/patrol/evaluation.md` (false OK must be 0) and look at `out/patrol/*/top_view.png`.
2. Ask where the labels will be and get a bag with a label close-up and a pallet.
3. Run the label reader with a real model on nesseler's photos.
4. Fix or drop the waypoint replay; teleoperation is enough for the demo.

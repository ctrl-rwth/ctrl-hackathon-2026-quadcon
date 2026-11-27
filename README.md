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
python -m pytest -q                                   # 39 tests, < 1 s
python tools/make_protocol.py examples/records.json out/protocol.html --date 2026-11-28
python tools/inspect_bag.py /path/to/bag_folder       # first thing to do with any new bag
```

## What is where

| File | Does | Owner |
|---|---|---|
| `ssp/record.py` | `LadderRecord`: the one data structure everybody reads and writes. Change it only together. | all |
| `ssp/decide.py` | Record -> `OK` / `PLEASE_CHECK` / `NOT_OK` with reasons. All thresholds live in `Rules`. | Paul, Mara |
| `ssp/protocol.py` | Records -> self-contained HTML protocol following nesseler's checklist. | Paul, Mara |
| `ssp/label_reader.py` | Label photo -> `Sticker` via a vision-language model. Provider-agnostic: pass in `ask(prompt, image_paths) -> str`. | Judy |
| `ssp/geometry.py` | Depth/LiDAR points -> leaning angle with uncertainty, base height above floor. | Oguz |
| `tools/inspect_bag.py` | Topics, rates, camera intrinsics, point cloud fields, TF of a bag. | Sita |
| `tools/make_protocol.py` | `records.json` -> verdicts -> HTML. | Paul, Mara |

Still to write (needs the bags): `tools/extract_frames.py` (bag -> images + depth), the ladder
detector, the tracker that merges detections into one record per ladder.

## The decision rule

A ladder is `OK` only if every required item was observed and passed. Anything the robot
could not see, could not read, or is unsure about gives `PLEASE_CHECK`. A clear violation
gives `NOT_OK`. An empty record is `PLEASE_CHECK`, never `OK`.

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
5. Which checklist items must the robot have seen for `OK`? Current: rails, rungs, feet, marking, plus spreader for stepladders.

## Not verified yet

- Nothing here has run on real data. The geometry tests use synthetic points with 1 cm noise.
- `angle_sigma_deg` adds a fixed 1.5 deg for gravity/extrinsic error. Measure it on a ladder of known angle in the first slot.
- The label prompt has only been tested against hand-written model answers, not against a real model on real label photos.

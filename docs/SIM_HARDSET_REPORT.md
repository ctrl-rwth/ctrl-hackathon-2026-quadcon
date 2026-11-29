# Simulation hard set: report (28 Nov 2026)

**Simulation results are not evidence for the real robot.** They show where the pipeline breaks
on primitives in a built-in renderer; only bags and robot slots say how it does on the course.

## What was built (branch `sim/hardset`)

- `sim/hardset.py`: 18 named sites, fixed camera passes (4.0 to 1.4 m, a frame per 0.25 m), run through
  the real detector, depth geometry, tracker and Java protocol. `bag` = perception only (as on today's bags);
  `inspect` = plus label close-ups and items from the stand-ins. H04 stool by a door, H05 two-sided stepladder
  front then side, H06 shelf 0.2 m beside, H07 big-bag edge, H08 known false positives, H09 types, H10 staircase,
  H11 distractors alone, H12 distractors 0.1-0.5 m beside ladders, H13 set-up faults, H14 lying ladders,
  H15-H17 the same ladders under normal / backlight / low light, H18 people crossing, REG01-03 = default, s1, s2.
- `sim/distractors.py`: staircase, slatted chair, fence panel, trestle, pallet on edge, radiator. Ground truth
  `objects.json`: every non-ladder (`is_ladder=false`, people as class `person`).
- Ground truth: `rung_type` (DGUV 208-016), `setup_fault`, `base_object`, `top_gap_m`, `half_open`, lying pose,
  `n_steps`, `standing_height_m`, and `gt_verdict` = the stricter of the protocol's verdict on the truth record
  and what the facts demand. Layher 1043/1064 and Guenzburger sizes as sourced. `sim/scene.py`: lighting presets
  (at most 8 lights with the headlight; one shadow-casting light in the new presets; `normal` unchanged).
- `tools/evaluate.py`: `--hardset`, `--compare A B`; OK against a PLEASE_CHECK or NOT_OK truth is now FALSE OK.
- `tools/render_dataset.py`: hard training rooms, side views, distractors and staircases as unlabelled negatives,
  `labels/` (polygons) + `labels_det/` (boxes), `manifest.json`; evaluation seeds refused.

```
MUJOCO_GL=cgl python tools/evaluate.py --hardset --out out/hardset/baseline      # 18 sites, 6 min (needs ultralytics)
python tools/evaluate.py --compare out/hardset/baseline out/hardset/after
python tools/sim_gallery.py out/sim/gallery hardset
python tools/render_dataset.py data/synth_hard --train-seeds none --val-seeds none --hard-train-seeds 100-119 --hard-val-seeds 120-123
```

## Baseline (YOLOv8m-OIV7, 920 frames, true pose; full table: `out/hardset/baseline/hardset.md`)

| Sites | Ladders | Found | Dup. | Angle on a ladder that does not lean (bag) | Records w/o ladder | GT NOT_OK found NOT_OK, bag / inspect |
|---|---|---|---|---|---|---|
| H04-H10 | 11 | 9 | 0 | 6/6 | 0 | - |
| H11, H12 | 8 | 8 | 0 | 4/4 | 0 | - |
| H13 set-up faults | 6 | 6 | 0 | 2/2 | 0 | 0/6 / 0/6 |
| H14 lying | 3 | 1 | 0 | 1/1 | 0 | - |
| H15 / H16 / H17 light | 3 each | 3 each | 0 | 2/2 each | 0 | - |
| H18 people | 3 | 2 | 0 | 1/1 | 0 (person: 0) | - |
| REG01-03 | 32 | 30 | 2 | 12/13 | 1 (shelf) | 1/18 / 10/18 |

False OK: 0 in both modes. Leaning angle error, 32 ladders: median 0.5 deg, largest 2.2 deg.

## Pipeline bugs found (reported, not fixed here)

1. **Type never set without a label read** (`ssp/patrol.py` fuses an angle for type `unknown`): in bag mode 32 of
   33 ladders that do not lean got a leaning angle, 68 to 78 deg (H05 S1 69.2, H09 S3/S4/P1 69.5/68.8/70.4).
   REG03 L9 is NOT_OK for "78.1 deg, too steep" on a stepladder: right verdict, wrong reason. A ladder fallen onto
   a big bag (H14 Y3) gets 24.4 deg in both modes.
2. **YOLO misses 2-step stools and the Layher 2x3 depends on the background**: H04 T1, H09 T3, REG03 L12 not found;
   the 2x3 is found in H04 and H15 (15 sightings, 0.97) but not in H18 (2 sightings, max 0.41, also in frames
   without a person). Low light (H17) cut the 2x3 to 6 sightings at 0.63.
3. **Duplicate records**: REG03 L9 (0.8 m apart) and L10 (0.95 m). H05 did not reproduce today's case.
4. **Set-up faults stay PLEASE_CHECK** (safe, not sharp): H13 6/6. Base height open on bricks (0.071 m) and a crate
   (0.30 m); the record has no tread type, so 60-70 deg for steps cannot apply (F6 measured 71.6 deg).
5. **Lying ladders flat or on one rail are not detected** (H14 Y1, Y2, REG02 L5). One record on a shelf (REG02).

**Not reproduced in simulation**: false records on column, big bags, door, first-aid box, chair, staircase,
fence, trestle, pallet, radiator or people (0 in H08, H10-H12, H18); shelf or big-bag edges spoiling the angle
(H06 -0.4, H07 -0.1 deg). The real false positives came largely from DINO, not run here (no CUDA). Lighting does
not change the simulated depth, so H15-H17 test only the colour image.

## After merging `oguz/nav` (2493288: kind of ladder before any angle check, one record per two-sided ladder)

`evaluate.py --compare out/hardset/baseline out/hardset/after_oguz`: no angle on a ladder that does not lean any more
(bag 32 -> 0, inspect 1 -> 0); in bag mode 11 standing ladders now typed correctly, 1 wrong (REG03 L10 multipurpose
called `step`). But in bag mode the 32 leaning ladders lost their angle too (type stays `unknown` without a label),
so "too steep / too flat" can no longer come from a bag; inspect mode keeps 29 of 31. Verdicts, duplicates (2), misses
(7 of 72) and FALSE OK (0) unchanged. Autonomous patrol on H05 (`run_patrol.py --source sim --site H05`): 346 of 358
waypoints, pose error 0.025 m RMS, ladder found, but the robot touched the two-sided stepladder 6 times while
inspecting it and read no label. `kiss-icp` (needed for mapping) is in no requirements file.

## Remaining unrealism

Camera at fixed poses, robot standing (kinematic, no gait, no navigation); close-ups placed from the ground truth;
label reader and item inspector read ground truth with injected errors (not a VLM, blind to light); drawn labels;
built-in renderer, box/capsule primitives; people glide (no gait) and yield to the robot; Layher rail 30 mm wide
carries a 60 mm label; 1043 hinge height = length x sin 70 deg (CONFIRM).

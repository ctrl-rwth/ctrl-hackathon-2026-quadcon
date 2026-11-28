# Simulation hard set: report (28 Nov 2026)

**Simulation results are not evidence for the real robot.** They show where the pipeline breaks
on primitives in a built-in renderer; only bags and robot slots say how it does on the course.

## What was built (branch `sim/hardset`)

- `sim/hardset.py`: 13 named sites with fixed camera passes (4.0 to 1.4 m, one frame per 0.25 m), run
  through the real detector, depth geometry, tracker and Java protocol. `bag` mode = perception only (as
  on today's bags); `inspect` mode = plus label close-ups and items from the stand-ins.
  H04 stool by a door, H05 two-sided stepladder front then side, H06 shelf 0.2 m beside, H07 big-bag edge,
  H08 known false positives, H09 stepladder/stool types, H10 staircase, H11 distractors alone,
  H12 distractors 0.1-0.5 m beside ladders, H13 set-up faults, REG01-03 = default, s1, s2.
- `sim/distractors.py`: staircase, slatted chair, fence panel, trestle, pallet on edge, radiator (shelf,
  scaffold, railing already existed). Ground truth `objects.json`: every non-ladder, `is_ladder=false`.
- Ground truth (`sim/truth.py`, `sim/layout.py`): `rung_type` (DGUV 208-016), `setup_fault`, `base_object`,
  `top_gap_m`, `half_open`, `n_steps`, `standing_height_m`, and `gt_verdict` = the stricter of the protocol's
  verdict on the truth record and what the facts demand. Layher 1043/1064 and Guenzburger sizes as sourced.
- `tools/evaluate.py`: `--hardset`, `--compare A B`; OK against a PLEASE_CHECK or NOT_OK truth is now FALSE OK.
- `tools/render_dataset.py`: hard training rooms (`--hard-train-seeds`), side views, distractors and staircases
  as unlabelled negatives, `labels/` (polygons) + `labels_det/` (boxes), `manifest.json`; eval seeds refused.

```
MUJOCO_GL=cgl python tools/evaluate.py --hardset --out out/hardset/baseline      # 13 sites, about 5 min (needs ultralytics)
python tools/evaluate.py --compare out/hardset/baseline out/hardset/after
python tools/sim_gallery.py out/sim/gallery hardset
python tools/render_dataset.py data/synth_hard --train-seeds none --val-seeds none --hard-train-seeds 100-119 --hard-val-seeds 120-123
```

## Baseline (YOLOv8m-OIV7, 753 frames, true pose; full table: `out/hardset/baseline/hardset.md`)

| Site | Ladders | Found | Dup. | Angle on a standing ladder (bag) | Records w/o ladder | NOT_OK found as NOT_OK, bag / inspect |
|---|---|---|---|---|---|---|
| H04 | 2 | 1 | 0 | 1/1 | 0 | - |
| H05 | 1 | 1 | 0 | 1/1 | 0 | - |
| H06, H07, H10 | 4 | 4 | 0 | 1/1 | 0 | - |
| H08, H11 | 0 | 0 | 0 | - | 0 | - |
| H09 | 4 | 3 | 0 | 3/3 | 0 | - |
| H12 | 8 | 8 | 0 | 4/4 | 0 | - |
| H13 | 6 | 6 | 0 | 2/2 | 0 | 0/6 / 0/6 |
| REG01-03 | 32 | 30 | 2 | 12/13 | 1 (shelf) | 1/18 / 10/18 |

False OK: 0 in both modes. Leaning angle error over 28 leaning ladders: median 0.5 deg, largest 2.2 deg.

## Pipeline bugs found (reported, not fixed here)

1. **Type never set without a label read** (`ssp/patrol.py`, angle fused for type `unknown`): in bag mode
   24 of 25 detected standing ladders got a leaning angle, 68.5 to 78.1 deg (H05 S1 69.2, H09 S3/S4/P1 69.5/68.8/70.4,
   H04 Tritt 2x3 68.5). REG03 L9 (stepladder on a pallet) is NOT_OK for "78.1 deg, too steep": right verdict, wrong reason.
2. **YOLO misses 2-step stools**: H04 T1, H09 T3, REG03 L12: 0 of 3 found. The Layher 2x3 was found.
3. **Duplicate records**: REG03 L9 (two records 0.8 m apart) and L10 (multipurpose, 0.95 m). H05 did not reproduce it.
4. **Set-up faults stay PLEASE_CHECK** (safe, not sharp): H13 6/6 with GT NOT_OK. Base height is left open on
   bricks (0.071 m) and a crate (0.30 m); the record has no tread type, so the 60-70 deg band for steps cannot
   apply (H13 F6 measured 71.6 deg, Stufenanlegeleiter).
5. A lying ladder (REG02 L5) is not detected; one record on a shelf (REG02).

**Not reproduced in simulation**: false records on a column, big bags, door, first-aid box, chair, staircase,
fence, trestle, pallet or radiator (0 in H08, H10, H11, H12); shelf or big-bag edges spoiling the angle
(H06 -0.4, H07 -0.1, H12 at most -1.7 deg). The real false positives came largely from DINO, which was not run
here (no CUDA). A clean simulation result on these is no evidence that the real ones are fixed.

## Remaining unrealism

Camera put at fixed poses with the robot standing (kinematic, no gait, no navigation); label close-ups placed
from the ground truth (teleoperator stand-in); label reader and item inspector read ground truth with injected
errors (not a VLM); drawn labels; MuJoCo's built-in renderer with box/capsule primitives and simple lighting;
Layher rail 30 mm wide carries a 60 mm label (overhangs); hinge height of the 1043 derived from length x sin 70
deg (CONFIRM). Tier 2 (lying ladders, lighting presets, moving people) was not done.

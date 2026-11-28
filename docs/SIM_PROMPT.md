ADDITIONS FROM TODAY (28 Nov)
- Branch night/sim-e2e, on top of the navigation steps. Do not change ssp/localize.py,
  ssp/planner.py, ssp/follow.py or ssp/mission.py. The full suite stays green per commit.
- The laptop shut down twice under full load. Limited cores, one job at a time, power
  profile balanced. All results under out/ or runs/, never /tmp.
- T1.4 distractors: add a staircase (we recorded real stairs as a negative test).
- T1.1 hard set: add H09 ladder_on_pallet_14cm. A 14.4 cm pallet was below the obstacle
  height limit and the robot touched the ladder on it. Evaluate must count contacts.
- T2.2: move "glossy floor and glass walls" up to Tier 1 as T1.7. Every real bag except
  one was recorded on a reflective floor with glass around. Model: depth dropout and
  wrong depth on the floor, LiDAR points mirrored below the floor, LiDAR passing through
  glass. Rates CONFIRM. Report floor-fit inlier share with and without it.

ROLE: You are working in our hackathon repo (MuJoCo mock construction site, pure Python, no ROS).
Goal: make the simulation a harder, more diagnostic test for the ladder-inspection pipeline and
produce training images for cases the detector misses. Time box: Tier 1 ≤ 4 h, Tier 2 ≤ 2 h.

HARD RULES (do not violate):
- Do NOT change decision rules or verdict logic. Nothing may make verdict OK easier to reach.
- tools/evaluate.py must still exit non-zero if any unsafe ladder (GT NOT_OK or PLEASE_CHECK) is marked OK.
- Every number not taken from the source list below must be marked `# CONFIRM` in code.
- Every new state must appear in: sim/truth.py ground truth (protocol schema), tools/sim_gallery.py,
  and the per-state table of tools/evaluate.py.
- Add tests (pytest) for each tier. Commit per tier with plain messages; no AI attribution lines.
  Do not push or merge.
- Large assets stay out of git (.gitignore). Record every downloaded asset with URL and licence in
  docs/DATA_SOURCES.md. Only CC0 (Poly Haven, ambientCG) or clearly permissive assets. Prefer primitives.
- Report only what you actually ran. Keep evaluation seeds disjoint from training seeds.

SOURCED DIMENSIONS AND RULES (use these; cite in code comments):
- DGUV Information 208-016: leaning angle 65–75° for rung ladders (Sprossen), 60–70° for step ladders
  (Stufen); step depth ≥ 80 mm = Stufe, 20–<80 mm = Sprosse; Tritt ≤ 4 steps, standing height ≤ 1 m;
  stepladder must not be used as leaning ladder; unsuitable bases: crates, single bricks, brick stacks,
  tables, loose boards; unsafe top supports: glass, wires, masts, poles, unlocked doors; not behind doors
  or on scaffolds; ladders > 3 m usable as leaning ladders made since 2018-01-01 need a wider base
  (stabiliser bar or conical design).
- TRBS 2121-2: ≥ 1 m overhang above exit when used as access; ladders on traffic routes must be secured.
- Stabiliser width (Hymer summary of EN 131-1): 0.1 × length + ladder outer width, max 1200 mm.
- Layher TOPIC 1043 (two-sided step ladder): step pitch 250 mm, step depth 80 mm, rail height 76 mm,
  rail width 30 mm; (steps, length m, standing height m): 2x3 0.75/0.25, 2x4 1.00/0.50, 2x5 1.25/0.70,
  2x6 1.50/0.95, 2x7 1.75/1.20, 2x8 2.00/1.40; 2x3 clear width 298 mm, bottom outer width 0.46 m.
- Layher TOPIC 1064 (one-sided with platform): platform 248 × 300 mm; 3 steps 1.45/0.70, 5 steps
  1.95/1.20, 7 steps 2.45/1.65; bottom outer width 0.46–0.72 m; rail height 76 mm.
- Günzburger rung leaning ladder: rung pitch 280 mm, square rung 30 × 30 mm, outer width 420–500 mm,
  rail height 58–98 mm, lengths 1.93–6.98 m, stabiliser 850/930/1200 mm.
- Günzburger 2-part extension ladder (Schiebeleiter): extended 2.96–11.90 m, retracted 1.94–6.95 m.
- Günzburger multi-purpose: 2.30–4.75 m as leaning ladder, 1.20–2.30 m as stepladder.
- HSE: max ground side slope 16°, back slope 6° (UK guidance, use only for test ranges).
- MuJoCo: max 8 active lights incl. headlight; headlight casts no shadow; each shadow-casting light adds
  a render pass; texture/material limit 1000; built-in renderer ignores newer PBR material fields.

TIER 1 (must have)
T1.1 Regression and hard set.
  - Add sim/hardset.py with named fixed sites (seeds): H01 lying_flat, H02 lying_side, H03 fallen_on_bigbag,
    H04 tritt_2x3_and_0.6m_stool, H05 two_sided_both_approaches, H06 shelf_0.2m_beside_ladder,
    H07 bigbag_edge_in_box, H08 known_false_positive_objects (column, big bags, shelf, scaffold,
    exit door, first-aid box, slatted chair), plus REG01–REG03 copies of today's standard sites.
  - tools/evaluate.py: per-state table (detected, duplicate, angle error, base-height error, verdict,
    false records) and a --compare flag that prints before/after for two run folders.
  Acceptance: `python tools/evaluate.py --hardset` runs on all named sites; a baseline run is stored
  under runs/baseline_hardset/ and its numbers are printed in your final report.
T1.2 Lying and fallen ladders.
  - sim/ladders.py: pose classes lying_flat, lying_side, leaning_against_wall_stored (rails vertical,
    stored, not in use), fallen_across(object). Sprossen and Stufen variants.
  - GT: verdict PLEASE_CHECK unless a visible defect exists → NOT_OK  # CONFIRM with team
    plus observation "trip hazard / not in use".
  Acceptance: gallery shows each; segmentation-based boxes are tight; unit test checks GT schema.
T1.3 Tritt / step stools: 2x3 and 2x4 Layher 1043 dimensions, 1–3 step stool 0.6 m  # CONFIRM.
  Acceptance: present in H04 and in dataset with correct boxes.
T1.4 Distractor pack (sim/distractors.py): shelf, scaffold frame with ladder-like ledgers, mesh fence
  panel, trestle, pallet on edge, slatted chair, railing, radiator, window frame. Placed next to ladders
  (0.1–0.5 m, CONFIRM) and alone. GT: is_ladder=false.
  Acceptance: H06/H07/H08 build; evaluate counts false records per distractor class.
T1.5 Set-up faults: stepladder closed and leaning on wall (NOT_OK), standing on bricks/crate (NOT_OK),
  top on pipe/pole (NOT_OK), top 0.1 m off the wall (NOT_OK, CONFIRM), stepladder half-open with slack
  strap as static catenary of capsules (NOT_OK), Stufenanlegeleiter at 72° (GT NOT_OK per DGUV;
  add GT field rung_type and report pipeline result without changing rules).
  Acceptance: each maps to checklist item and verdict in GT; gallery + evaluate rows exist.
T1.6 render_dataset.py: generate images for lying ladders, Tritte, distractors (as unlabelled
  negatives), adjacent clutter; YOLO boxes + polygon outlines from segmentation; train seeds disjoint
  from hard-set and REG seeds (assert in code).
  Acceptance: dataset manifest lists counts per class/pose; a test asserts seed disjointness.

TIER 2 (if time)
T2.1 Component defects not yet generated: bent rung (two angled segments), cracked rail (gap + dark
  decal), worn/missing foot cap, wire/tape repair (coloured wrap), mortar contamination, "gesperrt" tag,
  missing stabiliser on >3 m leaning ladder (PLEASE_CHECK). Note in code: the VLM stand-in reads GT, so
  these only test close-up coverage and PLEASE_CHECK fallback.
T2.2 Lighting/material randomisation: presets normal, backlight_opening, low_light, harsh_shadow;
  ≤ 8 lights, one shadow caster; aluminium specular variation; depth dropout mask on thin shiny geoms
  and reflection noise on glossy floor (rates CONFIRM).
T2.3 Moving people: mocap capsule mannequins (hi-vis colour), scripted paths crossing ladders.
T2.4 Two ladders side by side (0.3 m) and overlapping; ladder in front of door / in corridor
  (PLEASE_CHECK); wedge-box sloped ground (side slope range 0–16°, CONFIRM).
Acceptance for each: appears in gallery, GT, evaluate table, and at least one named seed.

TIER 3 (explicitly out of scope)
Blender/BlenderProc, Isaac Sim, Unity, Madrona; photoreal label copies; legged physics for B2;
flex/composite ropes; rope ladders; SMPL humans; Objaverse/Sketchfab assets.

FINAL REPORT (write to docs/SIM_HARDSET_REPORT.md):
- What was implemented per tier, commands run, before/after numbers on the hard set.
- Remaining unrealism: kinematic base, drawn labels, built-in renderer, GT-reading VLM stand-ins,
  heuristic sensor artefacts. State clearly: simulation results are not evidence for the real robot.

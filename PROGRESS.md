# PROGRESS — overnight job, branch `oguz/nav`

Started Sun 29 Nov 2026, 00:20 CET. Everything runs on the laptop; the robot is off.

**Power (00:37): AC is back, the battery is charging.** Earlier: **Power warning (00:20):** the laptop was found on battery: AC offline, battery 34 %,
about 50 minutes left at 33 W. Nothing in this job can plug it in. Every finished item is
committed and pushed to `origin oguz/nav`, so a switch-off loses at most the item in work.
To continue after a switch-off: start from the first item below that is not `done`.

**Paid OpenAI calls: see the ledger `out/openai_calls.json` and the line at the end of each item.** Until 01:28 `OPENAI_API_KEY` in the shell of this job was the three-character
placeholder `...`, not a key. Eight requests were sent before this was noticed (item 3); OpenAI refused each
with `401 invalid_api_key`, 0 tokens, no cost. **At 01:28 Oguz gave a key of his own**; it is in `.env`
(not in git) and the paid steps are being run now, within the 80. Items 3, 4 and 5 below were written before
that and say "skipped"; what was run afterwards is under "After 01:28" further down.

| # | Item | State |
|---|---|---|
| 1 | Label test set with ground truth (`data/label_truth.json`) | done |
| 2 | Find, crop and straighten the label (`ssp/label_crop.py`) | done |
| 3 | Label reading accuracy, crops against uncropped photos | done on 8 photos (24 paid requests); see "After 01:28" |
| 4 | PDF filled from the images; L4 overdue, "DO NOT USE" block | adapter fixed; L4 overdue shown; DO NOT USE shown (free, own row Z4). Forms for L3 and L4 with fields READ FROM THE IMAGE by the paid reader: **not made** (the key was invalidated first) |
| 5 | Dirty is not defective: the question sent to the visual checker | done: measured before/after on 8 photos (24 paid requests); the first version made a real defect milder and was corrected |
| 6 | Walk-by on the real bags again | done on three bags; three more faults found on the third bag, fixed in code at 03:01, **not yet re-run on the bag** |
| 7 | Full patrol in simulation, one command | command and report tool written (`tools/full_patrol_sim.sh`), **not run** |
| 8 | Robot handover: `env_robot.sh`, `env_sensors.sh`, `record.sh`, HANDOVER.md | done (taken before item 4, see log) |
| 9 | README for jury and teammates; `tools/click_to_go_sim.sh` | README done; the RViz check of `click_to_go_sim.sh` **not run**, the script and its test change are still uncommitted |
| 10 | Simulator realism, `docs/SIM_PROMPT.md` Tier 1 (only if 1–9 are done) | not started: 7 and 9 are not done |

## Log

(one section per item, written when the item ends)

### Item 1 — label ground truth (done 00:26, no paid call)

- `data/label_truth.json`: four ladders with fields, plus the photo -> ladder table. `data/` is in
  `.gitignore`; this one file was added with `git add -f` so it survives a switch-off. The photos stay out of git.
- Short photo ids p01..p20 = the 20 files in sorted order (`photos` block of the JSON).
- What the 20 photos show: **L6** (HACA, "Dreiteilige Schiebeleiter", the aluminium ladder with the orange
  label) p01 p02 p03 p09; **L4** p04 p05 p06 p07 p08; **L2** p10 p11 p12 p14; **L3** p13 p15..p20.
- **The ladder with the "DO NOT USE" block is in none of the 20 photos.** Its entry has every field unknown.
- p06 and p14 show no label (ladder from behind / from above). p13 is Layher's own sticker: same data as L3,
  but no ladder-id box.
- Each field carries its source. `user` = what Oguz read. `read by Claude from pNN` = legible in a crop but
  confirmed by nobody: for L2 the crop of p11 shows type "Holz-Stehleiter", header "Krämer / Layher",
  length 2,92 m, steps "2 x 10", 18,1 kg, sticker circle "keine Prüfplakette". Oguz had marked these as not
  legible; they are kept apart so the accuracy table can be read with and without them.
- Not decided, left null: L6 article number (…275050006, first digit 6 or 8), L6 weight (15,5 or 15,6),
  L2 months 06 and 12 (hidden by the second rail), so L2 "grid empty" is not scored.

### Item 2 — label crop (done 00:27, no paid call)

`ssp/label_crop.py` (`find_labels`, `best_label`, CLI `python -m ssp.label_crop <images> --out <dir>`),
tests in `tests/test_label_crop.py` (11 pass). How it finds the label: (1) HSV colour, hue 8..14 with
saturation >= 150; measured on the photos the label has hue 11..14, wood and the orange "Layher" print on the
rail 15..18, so hue separates them and saturation removes most of the rest; (2) connected region ->
minimum-area rotated rectangle, kept if elongated (1.5..9) and at least 55 % filled; (3) the rectangle is
extended along its long axis over rows that are black or label orange (header, article bar, table);
(4) regions with no black band near an end are dropped; (5) warp to an upright rectangle, black header on
top; (6) crops shorter than 1280 px are enlarged. All numbers are marked CONFIRM in the code.

**20 phone photos** (crops: `out/label_test/crops_photos/pNN_crop.jpg`, overview
`out/label_test/sheets/crops_all.jpg`, numbers `out/label_test/crops_photos.json`):

| Result | Count | Photos |
|---|---|---|
| Label visible, found, upright, whole label | 13 | p01 p02 p03 p04 p05 p07 p08 p09 p13 p16 p17 p19 p20 |
| Label visible, found, turned upright from 90 degrees; right edge missing because the second rail hides it in the photo; crop is wider than the label (wood of the same hue joined the region) | 3 | p10 p11 p12 |
| Label visible, **missed** | 2 | p15 p18 |
| No label in the photo, none reported (correct) | 1 | p06 |
| No label in the photo, **wrong crop** (a strip of wood) | 1 | p14 |

So of 18 photos with a visible label: 16 found, 2 missed; 1 wrong crop in 2 photos without a label.
Why the misses: in p15 and p18 the label, the orange holder cap above it and part of the rail print form one
region that is only 52-53 % filled, under the 55 % limit. I did not lower the limit to get them. The label
length in the photo ranged from 202 px (p20) to 1565 px (p11).

**Robot images** (`out/walkby/*/ladder_*/photos/*_label.jpg` and `*_full.jpg`, 9 files, 1280 x 720): 0 labels
found, 0 wrong crops. Looking at the nine images (`out/label_test/sheets/walkby.jpg`): none shows an
inspection label at a size where a rectangle with a header can be seen. The two `*_label.jpg` images are
close views of a bare rail. In `conf_send/ladder_01/000174_full` the Layher rail shows small orange patches
only. So on the robot images the cropper has had nothing to find yet; it is untested there.

### Item 3 — label reading accuracy (00:33; free part done, paid part SKIPPED)

- **Skipped, needs a key:** reading the label fields with the team's reader (OpenAI) on crops and on whole
  photos; the per-field table correct / wrong / not read; the test of a changed prompt. No number exists for
  any of these. **Whether cropping helps the text reading is not known.**
- **Ready to run when a key is set** (one command, counts its requests and refuses to start over the limit):
  `python tools/label_accuracy.py --paid --max-calls 24 --photos p17 p16 p07 p08 p11 p10 p03 p01`
  = 8 whole photos x (1 locate + 1 read) + 8 crops x 1 read = 24 requests; two photos per ladder, one close
  and one from further away. Without `--photos` it takes all 18 photos with a visible label (52 requests).
  Output: `out/label_test/accuracy/accuracy.md`.
- **Run, free** (`python tools/label_accuracy.py`, the reader's barcode stage, ZXing, on 18 photos and 16
  crops): the only barcode decoded is the EAN-13 `4035209400166` on Layher's own sticker (p13), and **only
  in the crop**, not in the whole photo. From its GS1 prefix the reader sets manufacturer = Layher. The
  course labels (L2, L3, L4, L6) carry no barcode, so for them this stage returns nothing either way.
- Two gaps between the reader and the fields asked for, found by reading its output format (team code not
  edited): (1) it has **no field for the year on the round sticker**; that year appears only in the free
  text `label_reading.inspection_marking`, and its prompt tells the model never to use the "Endkontrolle"
  sticker for the next inspection. (2) its `ladder_id` is the serial or internal number (LE534306, 123);
  **the course's box "L3" at the top right is not asked for** by its prompt. Getting the box needs a changed
  prompt in our adapter; that was not written, because without a key it could not be tested.

### Item 8 — robot handover (done 00:35, taken out of order)

**Order changed on purpose.** At 00:33 the battery was at 24 % and falling about 1 % per 80 s. Item 8 is
pure writing and is needed at the robot on Sunday morning; items 4 to 7 are longer and partly heavy. So 8
came before 4. The times first written for items 1 to 3 were guesses of mine; they are now the commit times.

- `ros/env_robot.sh` (domain 0, `rmw_cyclonedds_cpp`, `CYCLONEDDS_URI` on `eno1`; interface changeable with
  `SSP_ROBOT_IFACE`) and `ros/env_sensors.sh` (domain 1, default RMW). Both are sourced and print what they set.
  CONFIRM: the exact `CYCLONEDDS_URI` string used on the robot was not saved; the file uses the form of
  Unitree's own setup script.
- `ros/record.sh` refuses to start when `/scan_cloud` is not visible, says which domain and RMW the shell
  has and what to source. `--unitree-only` records the robot's topics on purpose. Tested here with a
  stand-in `ros2` command: no `/scan_cloud` -> exit 1, nothing recorded; `/scan_cloud` there -> records, with a
  note that `/sportmodestate` is missing; `--unitree-only` -> records. **Not run on the robot or with real ROS.**
- `HANDOVER.md`, new first section "Two ROS domains on the robot PC": the measured facts, the table "which
  shell runs what", and the two ways onto one domain with commands, each marked CONFIRM with the challenge
  lead: (1) sensor bring-up on domain 0 with CycloneDDS; (2) relay of `/scan_cloud` and `/imu/data` with
  `domain_bridge` and `ros/sensor_bridge.yaml`. Neither was tried. The organisers' bring-up command is not
  known to us and is a placeholder in the text.

### Item 4 — the PDF filled from the images (00:48; adapter fixed and tested, two things NOT shown)

**Why the PDFs that reached Telegram were empty** (traced on `out/walkby/conf_send/ladder_01`, files
`walkby.json`, `ladders/001_UNIDENTIFIED-1.json`, `results.json`):

| Stage | What was there |
|---|---|
| Label image chosen | `000096_label.jpg`: the sharpest frame from under 1 m (range 0.13 m). It shows a bare rail, no label. Nothing checked that a label is in it. |
| Reader returned | Nothing: `checker.called = false`, "dry run (no --paid)". The run sent to Telegram without calling either checker. |
| Java protocol received | No `label` block, no `items`: only `photo_overview`, `detection` (two booleans) and six perception notes. |
| In the PDF | Id `UNIDENTIFIED-1`, every checklist row "offen", verdict PLEASE_CHECK. Correct for that input: there was no input. |

Three faults in **our adapter** (`ssp/walkby.py`), none in the team's code:
1. It called **one** checker per ladder: the label reader if a close-up existed, else the visual checker.
   A ladder with a close-up never got a checklist finding; a ladder without never got a label.
2. The "label close-up" was any sharp near frame, not a frame with a label in it.
3. Six fields of the reader's `label` block had no way into the Java input: `ladder_type`, `material`,
   `tread_type`, `ladder_id_barcode`, `ladder_id_confidence`, `master_data_confidence`. The form's tick boxes
   for type and material could only come from our own detection.

**Fixed** (tests in `tests/test_walkby.py`, `tests/test_tag_check.py`; whole suite: 403 passed before the last
fix of my own new test, then the 54 tests of the touched modules passed; the whole suite was not run again):
- Per ladder the largest upright crop of the orange label is kept (`ssp/label_crop.py`, every frame, any
  range) and sent to the reader with `--no-locate`; under 150 px label length it is kept as evidence and not
  sent (CONFIRM). Without a crop the old close-up frame is sent as before.
- Both checkers are called: label reader on the crop **and** visual checker on the full view. Cap raised
  from 8 to 16 paid calls per run (two per ladder, CONFIRM).
- The six fields are handed through (`java_protocol.LABEL_PASS_THROUGH`). `ssp/record.py` was **not** changed.
- `tools/label_to_pdf.py`: one label JSON + photos -> form, then the PDF's text is extracted and compared
  with the JSON, field by field.

**Shown: L4 overdue.** `out/examples/L4/pdf/01_L4.pdf`: verdict NOT_OK, reason from the Java rules "Z3.2 ...
Prüfung überfällig seit 08/2024", form line "Nächste Prüfung: Siehe Prüfplakette 08/2024", tick at "Leiter
sofort aussondern". `out/examples/L3/pdf/01_L3.pdf`: NOT_OK, "Prüfraster leer, keine gültige Prüfung
eingetragen". Both committed with their `pdf_check.md`; every label field of the JSON is in the PDF text.
**But the label fields of these two PDFs come from `data/label_truth.json`, not from the reader** (no key),
and their checklist rows are all "offen" (the visual checker is paid). See `out/examples/README.md`.
A side finding: the Java rules turn a label defect without a photo into PLEASE_CHECK; with the photo, NOT_OK.

**NOT shown: the ladder with the "DO NOT USE" block.**
- No image of it exists in the 20 photos or in the nine walk-by images I looked at.
- `ssp/tag_check.py` is the separate check: inside the ladder's box, red regions (hue within 6 of 0,
  saturated), block-shaped, at least 0.15 % of the box; "red and black" if one of the four strips touching
  the block is at least half black. Free, no model. It cannot read the words. Tested on drawn pictures only;
  every number in it is a guess (CONFIRM).
- A hit becomes a perception note; the Java rules make that at least PLEASE_CHECK, and the note is printed
  on the form ("Hinweis: Erkennung: possible 'DO NOT USE' tag ..."). Checked: the note does not soften a NOT_OK.
- **It does not come out as NOT_OK ("take out of use").** The team's rules have no input that means "a person
  has blocked this ladder", and the nesseler checklist has no row for it; mapping the tag to an unrelated
  row (7.1 Betriebsanleitung) would be a new rule of mine. To decide with Paul and Mara: one new input in
  the Java protocol (for example `"blocked_by_tag": true` -> NOT_OK), which our adapter can then fill.

### Item 5 — dirty is not defective (00:51; question changed, measurement SKIPPED, detector report done)

**Changed: the question, not a threshold.** `ssp/site_prompt.py` = the team's prompt (untouched, in
`ssp/visual_model.py`) plus one section; `ssp/walkby.py` now sends it. The section says:
- a DEFECT is: rail/rung/step/platform bent, kinked, cracked, split or broken; a missing part (rung, step,
  foot cap, hinge or locking part, spreader strap or chain); a foot cap hanging off or worn through; a
  spreader strap torn, detached or slack with the ladder open; a makeshift repair (tape, wire, clamp, splint
  holding a part together);
- NOT a defect, and no reason for UNCLEAR: dried paint, plaster, mortar, dust; scratches and scuffs without
  a dent or crack; stickers, tags and marking tape lying flat; a dirty strap;
- `NO_CONTAMINATION` is DEFECT only for what a hand or shoe slips on (oil, grease, wet paint, mud);
- no UNCLEAR for a part plainly in view, for four whole-part items only: `RAILS_DEFORMATION`,
  `RUNGS_DEFORMATION`, `SPREADER_COMPLETE`, `FEET_COMPLETE` (my choice, CONFIRM with Paul and Mara). The team's
  rule "an overview cannot establish OK" for sharp edges, wear, fine cracks, joints and small fittings is
  kept word for word.

**SKIPPED, needs a key: the before/after count** per checklist item (OK / DEFECT / UNCLEAR) on the full-view
photos. Ready: `python tools/prompt_compare.py --max-calls 16 <8 full views> --defect <photo of a ladder
with a real defect>` (two requests per photo; refuses over the limit).

**"Nothing may make OK easier for a ladder with a real defect": I cannot show that.** Two parts of the
section do make OK easier: dry paint under `NO_CONTAMINATION` (on purpose), and the four whole-part items
when the part is in view (a rail bent in a direction the picture does not show could now be OK instead of
UNCLEAR). Nothing was measured, and I know of no photo of a course ladder with a real structural defect to
measure it on. Until that is done the section is untested. If in doubt, switch back with one line: pass
`visual_checker=ssp.visual_model.analyze_ladder` to `WalkBy`.

**Detector threshold: not lowered. Report** (`tools/detector_thresholds.py`, free; the team's Grounding
DINO, prompt "a ladder.", run once at 0.15 and its boxes sorted into bands; 20 phone photos + the 7 robot
full views = 27 images; sheets in `out/detector_thresholds/`; I judged the boxes by eye on the sheets):

| Band | Boxes | What they are |
|---|---|---|
| >= 0.25 (today) | 41 | every ladder that is the subject of an image has a box, including the **lying wooden ladder** in all four of its photos (p10 p11 p12 p14: 0.93 whole, 0.74 oblique) and the **low step stool** (0.78..0.91 in the photos, 0.89 in robot image `conf_dry/ladder_02/000855_full`). Several ladders carry 2 or 3 boxes (sections of the extension ladder, a rail seen close). |
| 0.20..0.25 (added by 0.20) | 11 | **2 are ladders missed at 0.25**: the lying wooden ladder in the background of p05 (0.23) and the low step stool in the background of robot image `conf_send/ladder_02/000534_full` (0.21). 8 are extra boxes on parts of a ladder that already has one. 1 (p15, top edge) is on furniture: a false box. |
| 0.15..0.20 (added by 0.15) | 15 | **no further ladder**. All are extra boxes on parts of a boxed ladder or strips of wall and floor next to a rail (p13, p18, p19: false boxes). |

Missed at every band: the step stool cut by the left image border in `conf_dry/ladder_01/000774_full`. So
at 0.25 the detector misses the lying ladder and the low stool only when they are small in the background
or cut by the border; 0.20 would recover two such sightings for 9 extra boxes, 0.15 adds 15 boxes and nothing.

## After 01:28: Oguz awake — a new bag, the DO NOT USE pictures, a working key

Three things arrived at 01:24..01:28: the bag `bags_robot/ssp_bags/all_20261128_214907` (labels stuck lower
on the rails), two zip files with 73 phone photos of ladders with and without the "DO NOT USE" block
(unpacked into `data/do_not_use/`, not in git), and an OpenAI key.

### Item 4, second part — the DO NOT USE block (done 01:42, free; shown end to end)

**What the block is** (from the 73 photos): a box clipped around a rail. One face is black with the white
words DO NOT USE and a red rim; the other faces are plain red.

**How it is found** (`ssp/tag_check.py`, colour and shape, no model): inside the ladder's box,
(a) *red face*: pixels with hue within 6 of 0, saturation >= 140, value >= 80 (measured on the block:
hue 0..5, saturation 166..255, value 143..217; the red-brown floor tiles are at 9..10, the orange label at
11..14), connected, block-shaped (filled >= 60 %, sides at most 4:1, shorter side >= 8 px);
(b) *black face*: very dark block (value < 45; the block's black measured 6..14, the dark carpet 55..69) that
has red on its rim (>= 3 %) **and** bright pixels inside (1..35 %, the lettering). It does not read the words.

**Measured on the 73 photos** (whole image, no ladder box; I judged hits by eye on 300 px thumbnails,
`out/do_not_use/tag_sheet_0.jpg`, `tag_sheet_1.jpg`; boxes in `tag_boxes.json`):

| | Photos | Flagged |
|---|---|---|
| Block visible | 53 | **47** |
| No block in the photo | 20 | **0** |

Missed (6): d09 and d19 (block a few pixels large), d16, d31, d39 (black face not found), d65 (cut by the
image border). Extra boxes inside flagged photos: the red sign on the wall in d32, d42, d44 (outside the
ladder; the walk-by only looks inside the ladder's box), one background object in d24. **Limits of this
number:** the colour limits were set from five of these same photos, so this is not a test on unseen data;
they are phone photos, not the robot's camera.

**"Train the model": not done as a trained network, on purpose.** 53 positive photos with no boxes drawn
are too few to train and honestly test a detector tonight, and at 2 m the block is about 30 x 50 px in the
robot's image, where colour is the strongest cue anyway. The colour check is free, runs on every frame and
can be read line by line. If a trained detector is wanted, these 73 photos with the boxes in
`out/do_not_use/tag_boxes.json` are the start of its training set.

**What a hit does: the ladder is NOT_OK, directly** (Oguz's decision of 01:28). The team's Java code is not
edited and has no input "blocked by a tag", so the hit is handed over as a DEFECT on the hard row **Z1**
("Keine Flickung oder Bandage am Holm", `RAILS_NO_PATCH`): the one hard row about a foreign object fixed
around a rail. By the team's own rule a hard DEFECT with confidence >= 0.8 is NOT_OK. Confidence 0.9 is my
reading of the table above (0 false alarms in 20 photos bounds the false-alarm rate at about 15 %); it is
not a model's number. The form then prints: "Z1 ... – Sperrkennzeichnung DO NOT USE am Holm: Leiter ist
gesperrt, nicht verwenden (per Farbe und Form erkannt ...)" and ticks "Leiter sofort aussondern".
**To confirm with Paul and Mara: row Z1 is a borrowed row; a row of its own would be cleaner.**
The paid visual checker is asked the same question as a second opinion (`OUT_OF_USE_TAG` in
`ssp/site_prompt.py`) and is the only step that can read the words.

**Shown:** `python tools/photos_to_pdf.py --full <d33> --out out/examples/DO_NOT_USE_dry` (no paid call):
team detector box 0.83, block found (black face), verdict **NOT_OK**, reason as above, PDF written.
Tests: `tests/test_tag_check.py`, three tests in `tests/test_walkby.py` (the real Java rules run in them).

### Item 6 — walk-by on the real bags (01:42; old bags done dry, new bag running)

**The two known faults, fixed and checked on the bags** (dry runs: no paid call, no Telegram):

1. *One stepladder, two records.* Reproduced without the GPU by replaying the logged detector boxes
   (`out/walkby/diag/replay.py`). Two causes, both in `ssp/tracker.merge_two_sided`:
   - `ladderWithSticker`: the two tracks are 1.58 m apart (the halves of a tall two-sided ladder), over the
     fixed limit of 1.5 m, and one track saw both halves in only 1 of 14 views ("unknown", not "step").
     New second rule, "one box where two were expected": merged if one track is "step", the other "step" or
     "unknown", and in at least 3 frames one of them got a box while the place of the other was in the
     picture (within 35 degrees of the optical axis) and got none. Counts on the bag: 47 of 49 frames one
     way, 1 of 4 the other. **Changed after seeing the data:** my first version asked for 3 frames in both
     directions and did not merge (1 of 4); the duplicate is the small track, so asking it for the evidence
     defeats the rule. The numbers 35 degrees and 3 were fixed before and not touched.
   - `conferenceRoomNew` (all frames): both tracks are "step", 1.40 m apart, but the footprint test allowed
     1.38 m: one track measured 1.39 m between the halves (65 views), the short one 0.46 m (4 views), and
     each track was given its own half. Now both get the larger measured size (`same_ladder_reach`): one
     ladder cannot put its two feet-lines further apart than its own spread plus the position uncertainty.
     This loosens a guard: two real ladders closer than one ladder is wide, never boxed in one frame, would
     be merged.

   | Bag | Frames | Records before | Records now | What they are |
   |---|---|---|---|---|
   | `conferenceRoomNew` | 372 | 3 | **2** | the Layher step ladder (second pass: "the same ladder as number 1, already reported"), the step stool. I judged from the pictures that these are the two ladders of the room; there is no list to check against |
   | `ladderWithSticker` | 165 | 3 | **2** | a scaffold tower at 2.8 m (not a ladder: the detector takes it for one), the two-sided ladder (tracks 1 and 2 merged) |

   Still weak: a ladder is reported 3 s after it was last seen; what a later pass sees of it is thrown away.
   In `conferenceRoomNew` the record of the Layher ladder is from its first 12 sightings (type unknown, no
   whole view); the better views of the second pass are not used.
2. *Pixelation on the rail.* People are now pixelated outside the ladder's box only
   (`ssp/privacy.blur_regions(keep=...)`), and the label crop is never pixelated. **One deliberate exception
   to "never inside a ladder box":** head and shoulders of a person inside the box stay pixelated (top 30 % of
   the person's box). Without it the first re-run showed a person at the window, inside the box of the
   leaning ladder (`conf_v2/ladder_01/000174_full.jpg`), fully recognisable, and with `--paid` that crop goes
   to OpenAI. Labels sit low and heads high, so this rarely touches a label. Switch:
   `ssp.privacy.HEAD_FRACTION_IN_KEPT_BOX = 0.0`. Such photos are flagged `person_inside_ladder_box`.

**Per ladder, old bags** (`out/walkby/conf_v2`, `out/walkby/lws_v2`; all PLEASE_CHECK, all dry):

| Bag / ladder | Images kept | Label crop | Would be asked | PDF |
|---|---|---|---|---|
| conf 1 (Layher step ladder) | evidence photo 0.97 m, close-up frame 0.13 m | none found in any frame | label reader on the close-up + visual checker | `out/walkby/conf_v2/ladder_01/pdf/` |
| conf 2 (step stool) | evidence photo 4.29 m | none | visual checker | `.../ladder_02/pdf/` |
| lws 1 (tower) | evidence photo 2.84 m | none | visual checker | `out/walkby/lws_v2/ladder_01/pdf/` |
| lws 2 (two-sided ladder) | full view 1.95 m | none | visual checker | `.../ladder_02/pdf/` |

In these two bags no inspection label is in view at a size the cropper accepts, and no DO NOT USE block.
They were not run paid: the label reader would have nothing to read.

**The new bag `all_20261128_214907`** (270.8 s, zstd-compressed; unpacked to `out/bag_raw/`, every third
colour frame extracted: 2677 frames, odometry and map built here):
- Free scan of all 2677 frames with `ssp/label_crop.py` (`out/bag_labels/`): **a label candidate in 1153
  frames**; label length in the image: 174 under 60 px, 107 at 60..100, 270 at 100..150, 627 at 150..250,
  145 at 250..283 px; none longer than 283 px. On a sheet of the 14 longest along the walk
  (`out/bag_labels/all_20261128_214907/_sheet.jpg`) I see the labels of L6 (HACA), L4 (blue sticker) and L3
  (pink sticker), upright; 3 of the 14 are smeared by motion. At 283 px for a label about 30 cm long that is
  under 1 px per mm: the header and the big sticker may be readable, the month boxes hardly. Measured next.
- Because of the smeared ones, the walk-by now sends the sharpest of the crops that are at least 90 % as
  long as the longest, not the longest.
- Paid walk-by on this bag (every 2nd extracted frame, up to 16 requests): running; result below when done.

### Item 3, paid part — label reading accuracy (01:45; 24 paid requests, total 24 of 80 used)

`python tools/label_accuracy.py --paid --max-calls 24 --photos p17 p16 p07 p08 p11 p10 p03 p01`: the team's
reader (gpt-5.5, 1 run) on eight phone photos, two per ladder (one close, one further away), once on the
whole photo (its own locate stage + read = 2 requests) and once on our upright crop (`--no-locate`,
1 request). No request failed. Tokens: whole photos 82 038 in / 17 533 out, crops 39 308 in / 12 600 out.
Result files: `out/label_test/accuracy/accuracy.md`, `rows.json`, `out_full/`, `out_crop/`.

Counts are correct / wrong / not read / "empty on the label and nothing returned" (right, but it cannot be
told apart from not read, so it is not counted as correct). 8 photos per column.

| Field | Whole photo | Upright crop | Not scored (truth unknown) |
|---|---|---|---|
| ladder id, the box "L3" (as a field of the reader) | 0 / 4 / 4 / 0 | 0 / 4 / 4 / 0 | 0 |
| ladder id, the box, **taken from the reader's transcription by our adapter** | **3** / 0 / 5 / 0 | **4** / 0 / 4 / 0 | 0 |
| type | 5 / 1 / 2 / 0 | **7 / 0 / 1** / 0 | 0 |
| manufacturer | 6 / 0 / 0 / 2 | 6 / 0 / 0 / 2 | 0 |
| article number | 2 / 1 / 1 / 2 | 2 / 1 / 1 / 2 | 2 |
| length | 2 / 0 / 2 / 2 | 2 / 0 / 2 / 2 | 2 |
| number of steps | 1 / 1 / 2 / 4 | **2 / 0** / 2 / 4 | 0 |
| sticker year (searched in the reader's free text) | 4 / 0 / 0 / 0 | 3 / 0 / 1 / 0 | 4 |
| next inspection year | 2 / 0 / 0 / 6 | 2 / 0 / 0 / 6 | 0 |
| next inspection month | 1 / **1** / 0 / 4 | **2 / 0** / 0 / 4 | 2 |
| grid empty or not | 5 / 0 / 1 / 0 | **6 / 0 / 0** / 0 | 2 |

**Does cropping help? On these eight photos, yes, a little, and it costs half.** Better with the crop:
type (+2 correct, the one wrong answer gone), steps (+1, the wrong one gone), grid empty (+1), and the
**next inspection month: on p08 the whole photo was read as 07, the crop as 08 (the truth)**; that is the
field where a wrong reading is dangerous. Worse with the crop: the sticker year on one photo (p16). The same
on both: manufacturer, article number, length, year. Requests: 1 instead of 2 per label; input tokens 48 %.
Eight photos, one run each: differences of one photo are not statistics.

What neither reads: on the photos from further away (p16: label 212 px long, p10, p01: 271 px) most fields
come back empty, and **the article number of L3 on p16 came back wrong both ways** (1062.006 from the whole
photo, 1053.008 from the crop; truth 1062.008), with the reader's confidence at 0.35 and 0.72.

**The ladder id of the protocol (the box at the top right).** The team's reader has no field for it: its
`ladder_id` is the serial or internal number (LE534306, 123, E122/001950), so against the box it is 0 of 8.
Their prompt was not changed. Instead our adapter takes the box from the reader's own transcription of the
label (`label_reading.label_text`) when exactly one id of the form L<number> is in it
(`tools/photos_to_pdf.course_id`): **3 of 8 on whole photos, 4 of 8 on crops, none wrong**; the rest stay
empty (the header was not transcribed on the far photos). No extra request. This is in
`tools/photos_to_pdf.py`; the walk-by (`ssp/walkby.py`) still uses the reader's id.

### Item 5, paid part — the question to the visual checker, measured (01:51; 24 paid requests)

`tools/prompt_compare.py` on eight full-view phone photos without people (`out/prompt_compare/in/`: the L4
stool twice, the lying wooden ladder L2, the L6 extension ladder, a multi-purpose ladder, two two-sided
ladders, a painted stool). The team's prompt and ours, one request each per photo (16), then our corrected
version again on the same photos (8; the team's answers were reused). Files: `out/prompt_compare/`
(`prompt_compare_v2.md`, `prompt_compare.md` = version 3, `answers*.json`, `remarks.json`).

Per checklist item, OK / DEFECT / UNCLEAR over the 8 photos (rows where nothing changed are left out:
`RAILS_NO_PATCH` 8/0/0, `RUNGS_DAMAGE` 8/0/0, `RUNGS_DEFORMATION` 8/0/0 and the fine-detail rows that are 8
times UNCLEAR in all three columns: `RAILS_SHARP_EDGES`, `RUNGS_SHARP_EDGES`, `RUNGS_RAIL_JOINT`, `FITTINGS_WEAR`):

| Item | Team's prompt | Ours, version 2 | Ours, version 3 (in use) |
|---|---|---|---|
| NO_CONTAMINATION (soft) | 3 / **5** / 0 | 8 / 0 / 0 | 8 / 0 / 0 |
| RAILS_DAMAGE (hard) | 7 / 1 / 0 | 8 / 0 / 0 | 8 / 0 / 0 |
| RAILS_DEFORMATION (hard) | 7 / 1 / 0 | 8 / 0 / 0 | 8 / 0 / 0 |
| FEET_COMPLETE (hard) | 7 / 0 / 1 | 7 / 0 / 1 | 5 / **2** / 1 |
| FEET_WEAR_DAMAGE (soft) | 2 / 1 / 5 | 0 / 1 / 7 | 0 / 1 / 7 |
| SPREADER_COMPLETE (hard) | 5 / 1 / 1 | 5 / 0 / 3 | 6 / 0 / 2 |
| SPREADER_DAMAGE (hard) | 5 / 0 / 1 | 4 / 0 / 4 | 2 / 0 / 6 |
| FITTINGS_COMPLETE (hard) | 4 / 0 / 4 | 4 / 0 / 4 | 6 / 0 / 2 |
| FITTINGS_DAMAGE_CORROSION (hard) | 2 / 0 / 6 | 0 / 0 / 8 | 0 / 0 / 8 |
| RAILS_WEAR (soft) | 2 / 0 / 6 | 0 / 0 / 8 | 0 / 0 / 8 |
| RUNGS_WEAR (soft) | 1 / 0 / 7 | 0 / 0 / 8 | 0 / 0 / 8 |
| ACCESSORIES_COMPLETE (soft) | 2 / 0 / 4 | 4 / 0 / 4 | 5 / 0 / 2 |
| MARKING_INSTRUCTIONS (soft) | 3 / 0 / 5 | 3 / 0 / 5 | 4 / 0 / 4 |
| OUT_OF_USE_TAG (ours) | not asked | 7 / 1 / 0 | 7 / 1 / 0 |

What the numbers say:
- **Paint and dirt are no longer defects.** `NO_CONTAMINATION`: 5 DEFECT of 8 with the team's prompt (the
  two stools, a two-sided ladder, the wooden ladder: paint and dust), 0 with ours.
- **Version 2 made a real defect milder. This is the thing the task said must not happen, and it happened.**
  The L6 ladder (photo p01) has two feet wrapped in grey duct tape instead of foot caps
  (`out/prompt_compare/look_p01_feet.jpg`). The team's prompt gave it three DEFECTs: `RAILS_DEFORMATION` and
  `RAILS_DAMAGE` (hard rows, NOT_OK) and `FEET_WEAR_DAMAGE` (soft). Version 2 kept only the soft one: the
  ladder would have gone from NOT_OK to PLEASE_CHECK. On the multi-purpose ladder d13 the team's
  `SPREADER_COMPLETE` DEFECT became UNCLEAR.
- **Version 3** adds: tape wrapped around a foot or a rail end is a missing cap (`FEET_COMPLETE` DEFECT) and
  a makeshift repair, and "this section takes surface findings away and nothing else". Measured on the same
  photos: p01 now has the hard DEFECT `FEET_COMPLETE` ("right front foot cap visibly mangled/damaged"), d13
  has `FEET_COMPLETE` DEFECT ("front left and rear right feet have no visible foot caps"). So on both photos
  where the team's prompt reported a hard defect, version 3 reports one too, on the row that names the
  fault. The rails of p01 are OK in version 3; looking at the photo, the rails are straight and the fault is
  at the feet.
- **Not hiding behind UNCLEAR:** for the four whole-part rows there was little to gain; `RAILS_DEFORMATION`
  and `RUNGS_DEFORMATION` were answered on all 8 photos before and after, `FEET_COMPLETE` 7 of 8 both.
  Where the count moved, it moved to UNCLEAR on fine-detail rows (wear, corrosion: 5 OK from an overview with
  the team's prompt, 0 with ours), which is what the team's own rule asks for.
- **The model's own "DO NOT USE" answer is not reliable alone:** on the wooden ladder (p14) it reported an
  out-of-use tag, remark "Orange/black out of use tag labeled 'Javer'": that is the orange Layher sleeve at
  the end of the rail. None of the 8 photos has the block. So a tag reported by the model only is now a doubt
  on the form (PLEASE_CHECK); NOT_OK needs the colour check (`ssp/tag_check.py`), and when both agree the
  model's words are added to the remark.

**Can I show that nothing makes OK easier for a ladder with a real defect? No.** What is shown: on the two
photos with a visible fault, version 3 keeps a hard defect where version 2 lost it. What is not shown:
anything beyond these 8 photos; every photo was asked once, and the same question can be answered
differently the next time; the wording of version 3 was written after seeing p01, so p01 is not an
independent test of it; `RAILS_NO_PATCH` stayed OK on the taped feet in every version. The switch back to
the team's prompt is one argument: `WalkBy(..., visual_checker=ssp.visual_model.analyze_ladder)`.

## After 02:00: three fixes asked for by Oguz (in his order, one commit each)

### Fix 1 — DO NOT USE block: only inside a ladder box and on a rail; counted per box (02:44)

`ssp/tag_check.py`, rewritten. What changed against the version of 01:36:
- **Inside a ladder box:** only the box of the team's detector is searched. For the photos the boxes come
  from the team's Grounding DINO ("a ladder.", 0.25): 88 boxes on the 73 photos, every photo has one
  (`out/do_not_use/ladder_boxes.json`).
- **On a rail** (`rail_through`): edges (Canny) around the block, straight pieces (Hough) that cross the
  block's footprint, grouped by direction; the block counts if one direction has pieces reaching 0.4 block
  lengths beyond it at both ends. The rail's direction is kept for the evidence cut.
- **One block per clip:** every red region is a seed; the largest black region touching it is the plate
  (compact, bright lettering inside); plate and seed are one box. Before, the red side and the plate of one
  clip could be two boxes.
- **Shape by convex hull** (80 % filled) instead of 60 % of the rotated rectangle, which a block seen at an
  angle failed.
- **A red side is plain:** red with bright lettering on it is dropped. That was the maker's red "STIER"
  sticker on the rail of the platform ladder (d24, d32), which is on a rail and inside the box.

**Per box, on the 73 photos** (judged by eye: `out/do_not_use/tag_sheet_after_0.jpg`, `_1.jpg`, and
`zoom_second_boxes.jpg` for the photos with two boxes; "before" = commit 0e992b7, sheets `tag_sheet_0/1.jpg`):

| | Boxes | True (on the block) | False | Second box on the same block | Blocks missed (of 53 photos that show one) |
|---|---|---|---|---|---|
| Before (whole image, no rail rule) | 54 | 47 | **6** | 1 (d08) | **6**: d09 d16 d19 d31 d39 d65 |
| After (ladder box + rail + plain red) | 53 | **51** | **1** | 1 (d01) | **2**: d39 d65 |

The six false boxes before: the red cabinet on the wall in d32, d42, d44 (now outside the ladder's box); the
"STIER" sticker in d24 and d32 (now dropped as red with lettering); a person in a red jacket behind the
ladder in d36. **The one false box left is that jacket in d36**: it is inside the ladder's box, plain red,
compact, and the ladder's platform bar runs through it. On a phone photo I have nothing to separate it
with; on the robot the depth image could (a thing behind the ladder is further away). Not written.
Still missed: d39 (the plate touches a black pole in the picture and is one ragged region with it) and d65
(the block is cut by the image border). d31, named in the instruction, is found now; d39 is not.
The 20 photos without a block: 0 boxes, before and after.

Tried and taken out again, so that it is not tried a third time: (a) a second pass with a lower black limit
(25) for plates that merge with dark background: recovered neither d31 nor d39; (b) asking for one rail
edge on either side of the block's centre: lost two true boxes (d08, d21) and did not remove the jacket.

**Limits of these numbers:** the same 73 photos were used to set the limits and to count, so this is not a
test on unseen data; I drew no ground-truth boxes, the judging is by eye on thumbnails and four zooms; phone
photos, not the robot's camera. On the bag `all_20261128_214907` the walk-by found no block on any of its
five ladders (run with the older version of this check).
Tests: `tests/test_tag_check.py` (6), `tests/test_walkby.py` (12): 18 pass.

### Fix 2 — month grid by position, year from the round sticker (`ssp/label_grid.py`, 02:44)

`read_grid(upright label crop)` -> grid found or not, marked month(s) from the box position, confidence.
Free, no model, no digit is read. How: (1) the crop is brought to 360 px width; (2) ink = pixels darker
than their surroundings; (3) the grid is twelve SEPARATE boxes (2 x 6, small gaps): drawn outlines of such
an arrangement are slid over the ink at every box size from 5.5 % to 11 % of the crop width; the score of a
place is the inked share of the outlines minus the inked share of the narrow bands just inside them (that
is what tells boxes from a black bar or a block of text); the best place is then corrected by whole boxes
(worst-outlined box) and must have its second-worst box outlined to 55 % and print in at least 10 of 12
boxes; (4) a box is marked if at least 5 % of its middle is pen-coloured (hue 90..175, blue to violet);
(5) month = 1 + 6 x row + column; confidence = grid fit x how clearly the marked box stands out.
Two earlier tries are gone and named in the docstring: "three long horizontal lines" found nothing (the
boxes share no lines); plain cross-correlation of the outlines preferred an empty patch. Ink as a second
cue for a mark was dropped: every box holds two printed digits, and at 263 px it called box 06 marked.

**Measured, pen colour** (five located grids on the phone photos): pen-coloured share 0.00 in all 58
unmarked boxes, 0.14 and 0.28 in the two marked ones (L4, box 08, photos p04 and p07).

**20 phone photos** (`python tools/label_grid_photos.py`; 17 have a crop; scored: the 12 crops of L3, L4
and L6; L2 is not scored because two of its boxes are hidden, p13 is Layher's own sticker with three grids):

| Result | Crops | Which (label length in the photo) |
|---|---|---|
| Right | 5 | L4 -> **08**: p04 (674 px), p07 (1000 px). Grid empty: L6 p03 (422 px), L3 p17 (755 px), L3 p19 (263 px) |
| Wrong | 0 | |
| Grid not found (nothing returned) | 7 | p01 271, p02 329, p05 293, p08 369, p09 329, p16 212, p20 202 px |

**From what label length it works: from about 400 px.** Every crop of 422 px and more was right (4 of 4);
of the 8 crops from 202 to 369 px one was located (p19, an empty grid, which is weak evidence) and 7 were
not. The same picture from a second angle: the crop of p07 shrunk to smaller sizes
(`tools/label_grid_photos.py`, second part) gives 08 at 1000, 500 and 400 px, nothing at 350 px and below, and nothing
at 700 px (fit 0.549 against the limit 0.55: the limit sits at the edge even for a good photo). Shrinking
a sharp photo is kinder than a real far photo, so 400 px is the optimistic end.

**Robot crops** (`python tools/label_grid_robot.py`, the 1041 label crops of 100 px and more cut from the
bag `all_20261128_214907`): **grid found in 0 of 1041** (269 crops at 100..150 px, 425 at 150..200, 202 at
200..250, 145 at 250..283). On the robot's frames the label is at most 283 px long; the method needs about
400. With the camera's focal length (645.6 px at 1280 x 720) and a label about 0.30 m long (estimated from
a rail width of 76 mm and the label's proportions, not measured), 400 px means standing about
645.6 x 0.30 / 400 = 0.48 m from the label; the longest crop of the bag, 283 px, corresponds to 0.68 m.

**Year from the large number on the round sticker** (`sticker_year`, same file): the sticker is the largest
blue or pink blob in the upper part of the crop; the four bright shapes of equal height in a row in its
upper half are scaled to 16 x 24 and compared with drawn digits (DejaVu Sans Bold); all four must match,
each must beat the second-best digit, the number must be 20xx. **Result: 2024 on p07 (digits 14 px high,
overlap 0.67), nothing on the other 8 crops that show a sticker** (p04, the next closest L4 photo: "no four
bright shapes of equal height in a row"; the L3 crops: digits not separated or too small). So the year
reader works on one photo. It never returned a wrong year. On the robot crops of 250 px and more: 0 of 145.

**Not wired into the walk-by.** With 0 of 1041 on the robot's own frames there is nothing it could add
there today, and a month without a year is not an inspection date. It is a tested function with a
measured working range; using it next to the paid reader (agree -> keep, disagree -> PLEASE_CHECK) is the
next step once the robot stands 0.5 m in front of a label. Tests: `tests/test_label_grid.py` (7, drawn
labels; one of them pins the known failure: a black pen is not seen).

### Fix 3 — the form: type and material, the tag photo upright, a row of its own for the lock tag (02:47)

- **Lock tag in its own row: done, and it needed a change in the team's Java code.** There is no way to add
  a row from outside. On branch `oguz/nav` only: `CheckItem.OUT_OF_USE_TAG` ("Z4", hard, "Keine
  Sperrkennzeichnung an der Leiter (z.B. DO NOT USE)"), `Applies.REPORTED_ONLY` (the row counts only when
  the detection reports it; no report = "ENTFÄLLT, von der Erkennung nicht gemeldet", so it opens nothing on
  ladders without a tag), one case in `ApplicabilityRules`, one text in `ItemEvaluator`. Four files, each
  change marked CONFIRM with Paul and Mara. **This breaks the earlier rule "do not edit the team's code"; it
  was done because the instruction asked for a row of its own.** The row is printed under the heading
  "Zusatzpunkte (DGUV Information 208-016)", which is not where a lock tag comes from; a section of its own
  would be one more change of theirs.
- **Z1 stays as the fallback:** `ssp.java_protocol.tag_item_id()` looks into the jar for the new row and
  uses Z1 (`RAILS_NO_PATCH`) when it is not there. Checked both ways: the rebuilt jar gives NOT_OK with the
  reason on Z4 and "ENTFÄLLT" without a report; the old jar, given the new row, drops it (PLEASE_CHECK),
  which is why the fallback is needed.
- **The jar was rebuilt without gradle** (this laptop has none): `tools/rebuild_protocol_jar.sh` compiles
  all 52 main source files with `javac --release 17` against the libraries inside the existing jar and
  keeps the old jar as `protocol/build/libs/ladder-protocol.before.jar`. **The team's Java tests were not
  run** (they need JUnit, which gradle fetches). The Python tests that run the Java rules pass with the new
  jar: `tests/test_walkby.py`, `test_java_protocol.py`, `test_pipeline.py`, `test_checklist.py`.
- **Tag evidence photo upright: done** (`ssp.tag_check.upright`): the cut around the block is turned by the
  rail's direction so that "up the rail" points right. Looked at on six photos
  (`out/do_not_use/upright_sheet.jpg`): on d33, d63, d30 and d26 the words DO NOT USE read left to right;
  d70 shows the red side (no words); on d17 (ladder lying, rail at 27 degrees) the words are still slanted.
  The words would come out upside down if the plate were mounted the other way round; not seen in the photos.
- **Type and material ticked when the full view shows them:** they come from the visual checker's own
  classification of the full view (confidence 0.8 or more) and were already handed on. Checked on a form of
  the paid walk-by: `out/walkby/all_v1/ladder_03/pdf/`: "Tritt" and "Aluminium" are ticked (rendered and
  looked at). **Without the paid checker nothing knows type and material, and nothing is ticked**; that is
  what the earlier example forms showed. No free classifier was written.
- **Example:** `out/examples/DO_NOT_USE/pdf/01_UNIDENTIFIED-1.pdf` (photo d33): NOT_OK, reason on Z4, tag
  photo upright in the annex (rendered and looked at). Its type and material are NOT ticked and its
  checklist rows are open, because both paid requests of that run were refused: see the next section.

### The OpenAI key stopped working (02:47)

Between 01:59 (ladder 3 of the walk-by, answered) and 02:39 (ladders 4 and 5, refused) OpenAI began to
answer `401 token_invalidated`. Refused and not paid: 2 requests of the walk-by and 2 of the example above.
I checked that the key is in no tracked file and in no commit of any branch (`git log --all -S`): it is
only in `.env` (ignored by git) and in the chat. Why it was invalidated I do not know. **Paid requests of
the whole job: 52 of 80** (item 3: 24, item 5: 24, walk-by: 4); 12 further requests were refused and cost
nothing (8 at 00:28 with the placeholder, 4 now). Every paid step still open needs a new key in `.env`.

### Item 6 — the paid walk-by on the new bag `all_20261128_214907` (02:48)

`python tools/walk_by.py --folder out/bag/all_20261128_214907 --out out/walkby/all_v1 --date 2026-11-29
--every 2 --paid`: 1339 frames (every 2nd of the extracted ones), 1209 detector boxes, 3395 s on the wall
clock (it shared the CPU with my other work for the last third), no Telegram. 6 checker calls, 4 answered
(paid) and 2 refused (the key had been invalidated by then). Code state: the walk-by of 01:42, so with the
visual question version 2, the reader's own id instead of the course box, and the block check before fix 1.
All five records are **PLEASE_CHECK**; no DO NOT USE block was found on any (none is on these ladders, as
far as I can see in the five full views). Sheet of the five full views: `out/walkby/all_v1/_sheet.jpg`.

| Record | What it is (my reading of the pictures) | Images kept | Label crop: found, range, size | Fields read | Checklist (visual checker) | PDF |
|---|---|---|---|---|---|---|
| 1 | the two-sided step ladder standing in the room | full view `000174` at 2.47 m | none | none (no label image) | 8 OK, 12 UNCLEAR, 0 DEFECT; type "Stehleiter", material **wood (wrong: it is aluminium)** | `out/walkby/all_v1/ladder_01/pdf/` |
| 2 | **the same step ladder again** (the two crops are the same ladder) | full view `000222` at 2.19 m | none | none | 8 OK, 12 UNCLEAR; same type and material | `.../ladder_02/pdf/` |
| 3 | the step stool L4 | full view `004116` at 1.98 m; close-up frame `004308` at 0.98 m | **found**, frame `004338`, 0.95 m, 179 x 43 px | reader asked: label found, **not readable** (its confidence 0.55); it named the maker "Layher", which is wrong for L4, and the form left the maker empty because of the low confidence | 8 OK, 9 UNCLEAR; "Tritt", "Aluminium" (ticked on the form, checked by eye) | `.../ladder_03/pdf/` |
| 4 | the HACA ladder L6, seen from very near | evidence photo `003834` at 2.35 m (2 sightings) | none | none | request refused (401) | `.../ladder_04/pdf/` |
| 5 | the Layher ladder L3, seen from very near | evidence photo `005388` at 3.52 m (2 sightings) | found, 67 x 29 px, **not sent** (under 150 px) | none | request refused (401) | `.../ladder_05/pdf/` |

What this run shows, plainly:
- **No label was read on the robot's frames.** The free scan had found label candidates in 1153 frames, up
  to 283 px long (L6, L4, L3). The walk-by gave a crop to a ladder in only two cases (179 px and 67 px),
  and the one that went to the paid reader came back unreadable. Two reasons, both in our adapter:
  (1) a crop is given to a ladder only when the detector has a box around that ladder in the same frame, or
  the robot is within 1.0 m of the ladder's position; in the frames with the largest crops the robot stands
  so close that the detector has no box, and the ladder's position was 1.09 m away or the track was not a
  record; (2) see the next point.
- **A track with 35 sightings gave no record** ("track 3 ... not a ladder record"). Tracks that look like a
  vertical narrow structure (86 degrees or steeper and under 0.55 m wide: the rule against columns and door
  frames, `Track.vertical_structure`) are not records. Which ladder track 3 is, is being checked by a
  replay; the HACA ladder L6 stands folded and almost upright in the phone photos, and it is the ladder
  whose label was seen largest.
- **One step ladder, two records again** (records 1 and 2). Both tracks are of kind "unknown" (no view
  showed two halves), so neither merge rule of `merge_two_sided` applies: both need at least one "step".
- The lying wooden ladder L2 is in the background of two full views and has no record of its own.
- The visual checker called the aluminium step ladder "wood" on a crop of 285 x 315 px.
- Reading distance: 179 px at 0.95 m (measured here) fits a label about 0.26 m long
  (179 x 0.95 / 645.6). For the 400 px that the month grid needs (fix 2) and the 370 px from which the paid
  reader got the month right on the phone photos, the camera has to be about 0.42 to 0.45 m from the label.

### Item 6, after the walk-by — three faults of the third bag, changed in code (03:02), NOT yet verified on the bag

Committed 03:01 (`30b5182`), unit tests pass (`tests/test_walkby.py` 13, `tests/test_ladder_kind.py` 11):
1. **A label seen from close goes to the ladder that stands in that direction** (`_ladder_in_direction`): the
   label's column in the image gives its bearing; an open ladder within 15 degrees of it and within 2.5 m
   gets the crop. Before, a crop needed a detector box in the same frame or the robot within 1.0 m.
2. **A track that carries an inspection label of 150 px or more is a ladder**, even if every view says
   "vertical and narrow" (`Tracker.known_ladders`): a column carries no label.
3. **Merge rule 2 ("one box where two were expected") now also joins two tracks of kind "unknown"**; before,
   one of them had to be "step".
- `tools/walk_by.py --replay-boxes <dino_boxes.csv>` runs the walk-by again on the logged detector boxes
  without the GPU (dry only, nobody is pixelated). **To verify the three changes:**
  `python tools/walk_by.py --folder out/bag/all_20261128_214907 --out out/walkby/all_v2 --date 2026-11-29 --every 2 --replay-boxes out/walkby/all_v1/dino_boxes.csv`
  **This was not run.** A diagnostic replay to find out which ladder the dropped track 3 is ran for 13 minutes
  and was stopped by me at 03:01 to save the battery; it had printed nothing yet. So "track 3 is the HACA
  ladder L6" is still my guess, and whether the three changes give L6 its record and its label is not known.

## Power at 03:01: on battery again, 10 %

AC went offline some time after 01:54 (then 91 %, charging). At 03:01: discharging, 10 %, about 13 minutes
at 37 W. I stopped the one running job. Everything is committed and pushed (`origin oguz/nav`), nothing
is running. Left to do after power is back, in this order:
1. the verification run above (CPU only, about 15 minutes);
2. the whole Python suite: `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q tests`. **Its last complete run
   was at 00:5x (403 passed, 1 failed in my own new test, fixed since).** After that only the test files of
   the modules I touched were run, each time green: test_walkby, test_tag_check, test_label_crop,
   test_label_grid, test_site_prompt, test_ladder_kind, test_java_protocol, test_pipeline, test_checklist;
3. item 7: `tools/full_patrol_sim.sh s1` (never run; the report tool was tried on an old run's files);
4. item 9: run `tools/click_to_go_sim.sh` once and look at the map display in RViz; commit the script;
5. with a new key in `.env`: forms for L3 and L4 from the images
   (`python tools/photos_to_pdf.py --full <p08> --label <p07> --out out/examples/L4_read --paid --max-calls 3`),
   the walk-by on the third bag with `--paid`, 28 requests are left of the 80.

## Summary (03:02)

**Works on real data (phone photos of the course ladders, three bags recorded by the robot):**
- Finding the orange label, cutting it out upright: 16 of 18 phone photos; on the robot bag a candidate in
  1153 of 2677 frames (longest 283 px).
- The team's label reader on our crop: on 8 phone photos a little better than on the whole photo and half
  the cost; the month that the whole photo got wrong (p08) is right from the crop.
- The DO NOT USE block by colour and shape: 51 true boxes, 1 false, 2 missed on 73 phone photos; the ladder
  becomes NOT_OK on a form row of its own, with the tag photo upright.
- Month of the next inspection from the position of the marked box: right on the phone photos from about
  400 px label length (5 right, 0 wrong, 7 not found).
- The rules and the German form from real inputs: L4 overdue since 08/2024 -> NOT_OK; empty grid -> NOT_OK;
  block -> NOT_OK. Type and material ticked from the visual checker's answer.
- "Dirty is not defective": 5 false contamination defects on 8 photos became 0.
- One record per ladder on the two older bags (2 records each, 3 before).

**Works only in simulation:** walking a route, localising while walking, stopping at a ladder, going to
0.5 m in front of a label. Nothing of this ran tonight; the earlier simulated runs are in `NAV_REPORT.md`
and `NIGHT_REPORT.md`. The one-command run of item 7 is written and was not started.

**Failed, or not shown:**
- **No label field was read from the robot's own frames.** The label is at most 283 px long there; the
  reader and the grid need about 370 to 400. The camera has to stand about 0.45 m in front of the label.
- On the third bag: one step ladder twice, the lying wooden ladder not at all, a track of 35 sightings
  dropped as a "vertical structure", and the big label crops given to no ladder. Three of these are changed
  in code and **not re-run**.
- The first version of our question to the visual checker turned a real defect (taped feet of L6) from
  NOT_OK into PLEASE_CHECK; corrected, measured again on the same 8 photos, which is not an independent test.
- The visual checker's own "DO NOT USE" answer was wrong on one of 8 photos (it called an orange sleeve a
  tag); it is now only a doubt. It called an aluminium ladder "wood" on a small crop.
- DO NOT USE block: d39 still missed; a red jacket behind a ladder still counted.
- The year from the round sticker without a model: 1 of 9 crops.
- Forms for L3 and L4 with fields read from the image: not made. The committed L3 and L4 forms have their
  label fields typed in from the photos (`out/examples/README.md`).
- The lock-tag row needed a change in the team's Java code; their Java tests were not run (no gradle here).
- The OpenAI key was invalidated during the night; 52 of 80 paid requests were used.
- Items 7, 9 (RViz part) and 10: not done.

## After 03:13: power back (AC on, 12 %), Oguz's second list

Order asked for: (1) replay check of the three fixes, (2) the three new bags, then a paid walk-by on the
best, (3) L3 and L4 forms read from the images, (4) `click_to_go_sim.sh`, (5) `full_patrol_sim.sh s1`,
(6) full test suite; item 10 skipped. Also: the robot's speed caps to 1.0, and the nudge measurements into
HANDOVER.md.

**Paid steps: the key in `.env` is still the one OpenAI invalidated (file unchanged since 01:30).** The paid
walk-by of (2) and all of (3) wait for a new key; I check the file again when I get there.

### Speed caps of the B2: 0.2 -> 1.0 m/s, 0.3 -> 1.0 rad/s (03:20, commit `303c93a`)

- `config/nav.b2.yaml`: `ros:` and `unitree:` `max_vx`, `max_vy`, `max_wz` = 1.0. `ros/unitree_adapter.py`: the
  hard limits a settings file cannot pass are 1.0 m/s and 1.0 rad/s (they were 0.5 and 0.8). The clipping is
  still there, at 1.0: a command above it is cut, and a cap above 1.0 in the file stops the bridge at start.
  The class defaults (used only when a settings file names no cap) stay at 0.2 / 0.2 / 0.3.
- **Changed with it, not asked for, because the old value was sized for 0.3 m/s:** the follower's stop zone.
  It was a fixed 0.70 m ahead ("0.21 body + 0.37 s at 0.3 m/s + braking 0.05 + spare"). At 1.0 m/s the robot
  travels 0.37 m before it reacts at all. Now (`ssp/follow.py`, `stopping_distance`):
  needed(v) = 0.70 + travel(v) - travel(0.3), travel(v) = v x 0.37 s + v^2 / (2 x braking). With the braking of
  `config/nav.b2.yaml` (0.40 m/s^2, see below): 0.70 m up to 0.3 m/s, 0.97 m at 0.5, **2.10 m at 1.0 m/s**.
  Something inside the old 0.70 m: stop, as before. Something further away but inside the longer zone: the
  robot is slowed to the speed it can still stop from (`Command.slowed`), not stopped.
  At 0.3 m/s and below nothing changes by construction; the simulation runs at 0.3.
- Braking 0.40 m/s^2 comes from the one nudge on the robot (0.2 m/s for 1 s: 0.025 m after the last command,
  mean speed 0.708 x 0.2 = 0.142 m/s -> 0.142^2 / (2 x 0.025)). With that run's peak speed (0.26 m/s) it
  would be 1.35; the cautious number is in the file. **Nothing was ever measured above 0.2 m/s on the robot.**
- `HANDOVER.md`: the nudge numbers (delay 0.098 s, speed ratio 0.708, peak 0.26 m/s, 0.62 s to stand,
  0.025 m after the last command, stops and stands on StopMove), the new caps, and the steps to go up in
  (0.4, 0.6, 0.8, 1.0 m/s by nudge, each with free way ahead, CONFIRM with the challenge lead).
- Tests run: `test_follow.py` (16, one new for 1.0 m/s), `test_unitree_bridge.py`, `test_navconfig.py`,
  `test_mission.py`: 52 passed. Not run on the robot, and not in the closed-loop simulation at 1.0 m/s.

### List item 1 — replay check of the three fixes on the third bag (03:30)

`python tools/walk_by.py --folder out/bag/all_20261128_214907 --out out/walkby/all_v2 --date 2026-11-29
--every 2 --replay-boxes out/walkby/all_v1/dino_boxes.csv`: the same 1339 frames and the same 1209 detector
boxes as the paid run, no model, 910 s, dry (nobody pixelated, nothing leaves the laptop).

| Fix of 03:01 | On the bag |
|---|---|
| A labelled track is a ladder even if "vertical and narrow" | **Works.** Track 3 (35 sightings) is now a record. It is the HACA ladder L6, standing folded and almost upright against the wall (full view `001776` from 2.23 m shows the whole ladder; I looked at it). My guess of 03:01 was right. |
| A label goes to the ladder in that direction | **Partly.** L6 got a crop (150 x 47 px from 1.5 m, header "HACA" visible) and the crop of the stool L4 grew from 179 to 199 px (0.99 m). **The largest crops are still given to nobody**: L6's 200 to 283 px and L3's 239 to 281 px come 20 s and more after the ladder's file was closed, or before its track exists. |
| Merge rule for two "unknown" tracks | **Works in the tracker, and showed a second fault.** Tracks 1 and 2 of the step ladder are now merged, but the ladder was still reported twice: the first report was filed under track 2, and the merged track carries number 1. |

Records in this replay: 6 (the step ladder twice, L6, L4, and the two 2-sighting records of L6 and L3
seen from very near). So one more than at 01:42 (L6 is found), the duplicate not yet gone.

**Two follow-up changes, made after this replay, unit-tested (`tests/test_walkby.py`, 14 pass), NOT yet
re-run on the bag:**
1. A ladder that was reported under one track and later merged into another is recognised as reported
   (`WalkBy.close` looks at the merged track's own number, the numbers it was merged from and every file
   whose first sighting is part of it).
2. A ladder is not finished while the robot is still within 2.5 m of it (`LABEL_ASSIGN_MAX_M`): the full
   view comes first, the walk to the label afterwards. Before, it was reported 3 s after its last box,
   and the close-up label views came too late. The three new bags below are run with these two changes.

# Overnight job 2 (instruction of 03:36) — until morning

Tag `demo-safe-0336` = commit `93ed4af`: the state that worked on the robot (bridge, nudge, camera frame ->
detector -> German form -> Telegram). Stop starting new items at 08:30; the tree is left green.
**Paid calls of job 2: 25 of 40** (updated below as they are made) (ledger `out/openai_calls.json`: 52 before this job, limit now 92).
If this file is found filled in after a switch-off: continue with the first row that is not `done`.

| # | Item | State |
|---|---|---|
| 0a | Operating speed in `config/nav.b2.yaml`: 0.3 m/s, 0.5 rad/s; hard cap 1.0 unchanged | done 03:40 (`1f38c18`) |
| 0b | Maps and free walk-by of tour3, tour4_paul_model, sensors_28nov_night | done 04:18 |
| 0c | Paid walk-by on the best of the three | done 04:29: sensors_28nov_night, 6 paid requests |
| 0d | L3 and L4 forms read from the images (paid) | done 04:09, 4 paid requests |
| A | TF tree and RViz | done 05:43: one tree on a replay of tour3, diagram and screenshot in `out/examples/tf/` |
| B | Mapping and localisation on the real bags | done 05:43: numbers on three bags, one change kept (missed scans) |
| C | Navigation in the simulator (click-to-go, taught-route patrol, stopping zone) | done 07:38: click-to-go run, whole patrol on s1 run once (488 of 804 waypoints, 43 contacts: not fixed); `default` and the hard-set sites not run |
| D | Ladders, labels, forms on the real bags | done; the live-mode replay ran at 07:56 |
| E | Demo package (DEMO.md, ros/snap.py, snap_and_report.sh, make_demo_video.sh, examples) | done 06:43 (the ssh step of snap_and_report.sh has not run: no robot) |
| F | README | done 07:38 (jury section: what it does, diagram, commands, table robot / bags and photos / simulation, limits) |
| Z | Full test suite green at the end | done 07:44: 442 passed in 371 s |

Carried over from the list of 03:13 and folded into the items above: `click_to_go_sim.sh` and
`full_patrol_sim.sh s1` -> item C; the full test suite -> item Z.

### 0a — operating speed (03:40)

`config/nav.b2.yaml`, sections `ros:` and `unitree:`: `max_vx` 0.3, `max_vy` 0.3, `max_wz` 0.5 (they were 1.0
for 21 minutes, since 03:19). The hard cap in `ros/unitree_adapter.py` stays at 1.0 m/s and 1.0 rad/s. At
0.3 m/s the follower's stop zone is the old 0.70 m (by construction of `stopping_distance`). The bridge's
code was not touched. Tests: `test_unitree_bridge.py`, `test_navconfig.py`, `test_follow.py`: 32 passed.

### 0d — L3 and L4 forms read from the images (04:09, 4 paid requests; job 2 total 4 of 40)

The new key works. `python tools/photos_to_pdf.py --full <whole ladder> --label <label photo> --out
out/examples/<L>_read --today 2026-11-29 --paid --max-calls 2`, once per ladder.

| | L4 (full view p08, label p07) | L3 (full view d45, label p17) |
|---|---|---|
| Team detector on the full view | 1 box, 0.91 | 1 box, 0.92 |
| Label crop -> team's reader (1 request) | id **L4** (course box, taken from the reader's transcription), next inspection **2024 / 08**, Tritt, Aluminium, Stufen | id **L3**, **Layher**, **1062.008**, 8 steps, 2 m, **grid empty**, Stehleiter, Stufen |
| Against `data/label_truth.json` | every field right | every field right |
| Visual checker, our question (1 request) | 13 OK, 7 UNCLEAR, 0 DEFECT; no out-of-use tag | 11 OK, 8 UNCLEAR, 0 DEFECT; no out-of-use tag |
| DO NOT USE block (colour, free) | not found | not found |
| Verdict (Java rules) | **NOT_OK**: "Prüfung überfällig seit 08/2024 (0,98)" | **NOT_OK**: "Prüfraster leer, keine gültige Prüfung eingetragen (0,97)" |
| Label fields in the PDF's text | 6 of 6 | 8 of 8 |

PDFs: `out/examples/L4_read/pdf/01_L4.pdf`, `out/examples/L3_read/pdf/01_L3.pdf`, committed with their
`check.md`. Caveats: phone photos, not robot frames; for L3 the full view is photo d45 of the two-sided
Layher ladder, and that this is the ladder carrying label L3 is my reading of the photos (orange Layher
print and green marks on the rails), not something a list confirms.

### 0b — the three bags of 28 Nov night: maps and free walk-by (04:18)

All three are uncompressed `.db3` (9.2, 7.2, 5.4 GB), sensors only (`/sportmodestate` is not in them: domain 1).
Per bag: `tools/extract_frames.py --every 3`, `tools/run_odometry.py`, `tools/build_map.py` (map and
`top_view.png` in `out/bag/<name>/map/`, the three side by side in `out/bag_raw/top_views.jpg`), then
`tools/walk_by.py` free (no paid call, no Telegram). Batch: `out/run_new_bags.sh`.

| Bag | Length | Colour frames used | LiDAR scans | Driven path | Start to end | LiDAR height seen | Walk-by: boxes, records, time |
|---|---|---|---|---|---|---|---|
| tour3 | 79.4 s | 773 | 781 | 22.7 m | 7.5 m | 0.720 m | 417 boxes, 3 records, 746 s |
| tour4_paul_model | 64.9 s | 608 | 616 | 17.1 m | 0.9 m | 0.720 m | 505 boxes, 4 records, 664 s |
| sensors_28nov_night | 48.0 s | 455 | 458 | 10.8 m | 1.7 m | 0.715 m | 407 boxes, 5 records, 512 s |

The maps (I looked at the three pictures): one room of about 10 x 13 m with closed walls in each; white
rays leave the room through the door and the glass front (the LiDAR sees through glass).

**A fault found here and fixed: the two longest "label crops" were not labels.** tour3 had a crop of 384 px
and tour4 one of 554 px. Looking at them: the robot stood so close that the label was cut by the image
border; the crop tool filled the missing part by repeating the border pixels (long smeared stripes) and
counted it as label length, and the walk-by prefers the longest crop. Fix in `ssp/label_crop.py`
(`844c6b9`): a label whose rectangle leaves the picture by more than 2 % of its length is not returned,
and outside the picture is flat grey. On the 20 phone photos this changes: found 15 of 18 (was 16; p12,
whose label runs out of the picture, is no longer returned), wrong crops 0 (was 1: p14).
tour3 and tour4 were then run again from their logged boxes (`--replay-boxes`, no GPU):

| Bag | Record | Sightings, nearest | Whole views from 1.5 to 2.5 m | Largest complete label crop | Is it readable? (my look) |
|---|---|---|---|---|---|
| tour3 | 1 (tracks 1+2 merged) | 53, 2.65 m | none | none | |
| tour3 | 2 | 10, 3.91 m | none | none | |
| tour3 | 3 | 2, 2.18 m | none | none | |
| tour4_paul_model | 1 | 62, 0.42 m | none | 107 px at 1.01 m | too small |
| tour4_paul_model | 2 | 10, 4.22 m | none | none | |
| tour4_paul_model | 3 | 4, 1.17 m | none | 237 px at 2.22 m | too small |
| tour4_paul_model | 4 | 395, 0.29 m | 12 (1.60 to 1.79 m) | 410 px at 0.56 m, sharpness 83 | **no: smeared by motion** |
| sensors_28nov_night | 1 | 7, 4.43 m | none | none | |
| sensors_28nov_night | 2 | 72, 0.95 m | none | 87 px at 1.82 m | too small |
| sensors_28nov_night | 3 | 156, 0.42 m | **56 (1.81 to 1.99 m)** | **370 px at 0.56 m, sharpness 394** | **yes: "Layher L3", "2023 Endkontrolle LE534306", "1062.008", the table row "2,00 8 19,3 1,40" are legible** |
| sensors_28nov_night | 4 | 2, 3.20 m | none | none | |
| sensors_28nov_night | 5 | 10, 1.15 m | none | 67 px at 1.30 m | too small |

No DO NOT USE block was found on any record of the three bags. All records are PLEASE_CHECK (free run).
**Best of the three: sensors_28nov_night**: the only bag with a sharp, complete label of a size the reader
handled on the phone photos (370 px), and with whole views of that ladder from 1.8 to 2.0 m. The paid
walk-by runs on it. What the three bags do not have: a full view AND a readable label for more than one
ladder; in tour3 the robot never comes near a label at all.
Open in these runs (looked at in item D): in sensors_28nov_night records 2 and 3 show the same Layher
ladder (two records for one ladder), and records 1 and 4 are the far ladder at the wall seen twice.

### 0c — paid walk-by on sensors_28nov_night (04:29, 6 paid requests; job 2 total 10 of 40; ledger 62 of 92)

`python tools/walk_by.py --folder out/bag/sensors_28nov_night --out out/walkby/sensors_28nov_night_paid
--date 2026-11-29 --paid` (no `--send`: nothing went to Telegram). 455 frames, 407 boxes, 5 records, 580 s
wall time on the laptop. Requests: the visual checker once per record (5), the team's label reader once
(1): only record 3 had a label crop of at least 150 px.

**First form whose label fields were read from a robot frame** (record 3, the two-sided Layher ladder;
label 370 x 85 px in the frame at 0.56 m, crop `000381_labelcrop.jpg`, sharpness 394):

| Field | Read from the robot's crop | Truth (`data/label_truth.json`, L3) | |
|---|---|---|---|
| Manufacturer | Layher | Layher | right |
| Type | STEPLADDER, steps | Stufen Treppenstehleiter | right |
| Steps | 8 | 8 | right |
| Length | 2 m | 2.00 m | right |
| Inspection grid | empty | empty | right |
| Article number | 1062.003 | 1062.008 | **wrong in the last digit** |
| Course id | not read | L3 | not read |
| Sticker | "2023 Endkontrolle", number "LE??????" (reader: "not safely legible") | 2023, LE534306 | year right, number not read |

Reader's own confidence 0.82, its note: "Bild ist unscharf". Verdict by the Java rules: **NOT_OK**, reason
"Z3.2 Prüfplakette ... Prüfraster leer, keine gültige Prüfung eingetragen (0,82)", which is the truth for
this ladder (empty grid). The form (I looked at the pages): Stehleiter and Aluminium ticked, 8 steps,
2.00 m, Layher, 1062.003, "Raster leer", "NICHT OK". Because the course id was not read, the form is named
UNIDENTIFIED-1. Copied to `out/examples/robot_bag_sensors_28nov_night/` (form.pdf, ladder.json, the full
view with the person pixelated, the label crop, the reader's raw answer).

The other four records: PLEASE_CHECK, no label large enough to send (87 px, 67 px, none, none); the visual
checker named type and material for each (Stehleiter or Anlegeleiter, aluminium) and reported no defect.
No DO NOT USE block found, none reported by the model.

Not right in this run, to be looked at in item D: 5 records for what I count as 3 ladders in the room
(records 2 and 3 are the same Layher ladder from two sides of the walk; records 1 and 4 are the ladder at
the far wall). One number from one ladder is not an accuracy figure.

### D — ladders, labels and forms on the real bags (written 05:20; 10 paid requests, job 2 total 20 of 40, ledger 72 of 92)

**DO NOT USE block per box on the bag frames** (`python tools/tag_check_bags.py out/walkby/<run> ...`, free;
the check runs inside every box the walk-by kept as a ladder, on the unpixelated frame):

| Bag | Ladder boxes | Boxes with a block reported | What they are (I looked at `out/tag_bags/<run>_found.jpg`) |
|---|---|---|---|
| tour3 | 417 | 0 | |
| tour4_paul_model | 505 | 0 | |
| sensors_28nov_night | 407 | 0 | |
| all_20261128_214907 | 1209 | 5 | 3: the dark red pullover of a person standing in the ladder's box in front of a rail; 2: the end of the orange label of the lying wooden ladder |

So on the bags: 5 false in 2538 boxes, 0 true. Whether a ladder with a real block stands in any of the four
bags I cannot say from a list; I saw none in the frames I looked at, and no walk-by reported one.
Fix for the 3 (kept): a block whose centre lies inside a box of the person detector is not counted; the
entry says so and the ladder stays PLEASE_CHECK for it (`ssp/walkby.py`, `_tag_check`). Checked on the three
frames: the person detector's box holds the block in all three. Not fixed, the 2 on the lying ladder's
label: I measured how much label-orange lies around a block and it does not separate them (true blocks on
the phone photos: up to 0.31 of the surroundings orange, because a tag often hangs next to the label; the
two false ones: 0.06), and their size (22 x 13 and 28 x 18 px) is what a real tag has at 2 m. Left as a
known false alarm: 2 of 2538 boxes.
On the photos (item "three fixes", 02:50): 73 photos, 51 true, 1 false, 1 double, 2 missed. Unchanged:
`ssp/tag_check.py` itself was not touched.

**Walk-by on the four real bags, before and after four changes** (commit `12b657d`). Every run from the
boxes the detector logged on that bag (`tools/walk_by.py --replay-boxes`: no GPU, no paid call, nothing
sent), batch `out/run_replays.sh`, outputs `out/walkby/<bag>_r3`. "Before" is the last run of each bag with
the code of 04:00 (`tour3_free2`, `tour4_paul_model_free2`, `sensors_28nov_night_free`, `all_v2`).

What the measurements showed, and the change for each:

1. *tour3: no label and no full view for any ladder, although the robot stood 0.5 m in front of a label.*
   The ladder had been seen from 2.65 m, was finished 3 s after the robot turned away, and its label came
   into view 20 s later, for a ladder already reported. A recorded tour gains nothing from an early report:
   `tools/walk_by.py` now finishes every ladder at the end (`report_at_end`); `--report-when-passed` gives
   the old behaviour, which a live walk needs.
2. *One two-sided ladder was two records (tour3, sensors_28nov_night).* The tracker never merges two tracks
   that got a box in the same frame ("two ladders side by side"). Standing close to a two-sided ladder the
   camera sees its two halves as two leaning things, the top above the picture, and the detector boxes each
   half: 3 such frames on tour3, 5 on sensors_28nov_night, every box cut by the image border (looked at:
   `out/walkby/_both.jpg`). Now a shared frame counts as "two ladders" only if at least one of the two boxes
   is whole in the picture (`ssp/tracker.py`, `seen_together`).
3. *The label crop sent to the reader was a smeared one (tour4: 410 px, smeared by motion, preferred to a
   sharp 363 px one).* The crop is now chosen by detail at the size the reader gets it (variance of the
   Laplacian of the enlarged crop), among the 12 longest.
4. *A label can come into view before the detector has ever boxed its ladder.* Such crops are kept with the
   direction they were seen in and given to the ladder found there. On the four bags this rule gave a crop
   to a ladder 0 times once change 1 was in (it had given 1 on tour3 without change 1): unit-tested, not
   shown to matter on real data.

| Bag | Records before | Records after | Ladders I count in the pictures | Records with a label of 150 px or more: before -> after | Longest sharp label: before -> after | Records with a whole view from 1.5 to 2.5 m: before -> after |
|---|---|---|---|---|---|---|
| tour3 | 3 | 3 | 2 seen close (Layher two-sided, step stool) | 0 -> 2 | none -> 345 px at 0.59 m | 0 -> 2 |
| tour4_paul_model | 4 | 3 | 2 (Layher two-sided, step stool at the window) | 2 (one smeared) -> 2 | 410 px smeared -> 363 px sharp at 0.68 m | 1 -> 1 |
| sensors_28nov_night | 5 | 4 | 4 (Layher two-sided, ladder at the far wall, step stool, wooden ladder lying) | 1 -> 1 | 370 px -> 376 px at 0.57 m | 1 -> 1 |
| all_20261128_214907 | 6 | 6 | 5 (count of 02:30, from the pictures) | 2 -> 3 | 199 px -> 275 px at 0.62 m | not logged before -> 4 |

What is still wrong after the changes (from the pictures of each record):
- tour3 record 3, tour4 record 2, sensors record 3, all records 5 and 6: tracks of 2 to 4 sightings, boxes
  cut by the image border, each a second record of a ladder that has one already. A track needs 2
  sightings to become a record; I did not raise that number (it would be tuning on these four bags).
- sensors_28nov_night: the wooden ladder lying on the floor has no record (the detector does not box it).
- all_20261128_214907: tracks [1, 5] and [2] are, by the pictures, one ladder: still two records.
- No track is in two records on any of the four bags (the fault of 02:30).

**The label reader on the robot's frames** (paid; `tools/photos_to_pdf.py --full <frame> --label <frame>
--paid --max-calls 2`, 5 ladders, 2 requests each, outputs `out/walkby_read/`; plus the paid walk-by of 0c).
Truth: `data/label_truth.json`. Each cell: what was read, or that it was not readable at this range.

| Bag, ladder | Label in the frame | Id (course box) | Maker, type, steps | Sticker year | Next inspection | DO NOT USE block | Verdict |
|---|---|---|---|---|---|---|---|
| tour3, Layher two-sided | 345 x 77 px at 0.59 m | not read (truth L3) | read: Layher, 8 steps (right); Stehleiter from our geometry | read **wrong**: "Endkontrolle 2020" (truth 2023) | read: grid empty (right) | none found | NOT_OK, "Prüfraster leer" (0,86): right |
| tour3, step stool | 226 x 56 px at 0.81 m | not readable at this range | not readable at this range (reader: "sehr unscharf"); Tritt from our geometry | not readable at this range | not readable at this range | none found by colour. The visual checker claimed "tag present: DO NOT USE" (0.98): false, I looked at the frame, the stool carries only its orange label. A tag only the model sees is a note, so: | PLEASE_CHECK |
| tour4_paul_model, Layher two-sided | 363 x 87 px at 0.68 m | **read: L3 (right)** | read: Layher, 8 steps, "Stufen Treppenstehleiter" (right) | read: 2023 (right) | read: grid empty (right) | none found | NOT_OK, "Prüfraster leer" (0,83): right |
| sensors_28nov_night, Layher two-sided (0c) | 370 x 85 px at 0.56 m | not read | read: Layher, Stehleiter, 8 steps, 2 m (right) | read: 2023 (right) | read: grid empty (right) | none found | NOT_OK, "Prüfraster leer" (0,82): right |
| sensors_28nov_night, ladder at the far wall | no label seen (nearest 3.47 m) | no label seen | visual checker: "Stehleiter" in one view, "Anlegeleiter" in another, aluminium | no label seen | no label seen | none found | PLEASE_CHECK |
| sensors_28nov_night, step stool | 67 px at 1.30 m | not readable at this range | visual checker: Stehleiter, aluminium | not readable at this range | not readable at this range | none found | PLEASE_CHECK |
| all_20261128_214907, Layher two-sided | 257 x 62 px at 0.89 m | not readable at this range | reader: "stark unscharf", only "Layher" (right), marked unreadable | not readable at this range | not readable at this range | none found | PLEASE_CHECK |
| all_20261128_214907, HACA ladder at the wall | 275 x 46 px at 0.62 m | not readable at this range | reader: marked unreadable, and wrote "Munk" (**wrong**, the label says HACA) | not readable at this range | not readable at this range | none found | PLEASE_CHECK |
| all_20261128_214907, step stool | 199 x 47 px at 0.93 m | not asked | Tritt from our geometry | not asked | not asked | none found | PLEASE_CHECK |

From what label length it works on the robot's camera: **read at 345, 363 and 370 px, not at 226, 257 and 275 x 46 px.**
(The distances in the table are the walk-by's: robot to the ladder's position on the map, 0.56 to 0.68 m for
the three that were read. They are not measured camera-to-label distances.) That agrees with the 370 px found on the phone photos. Per
field on the three readable ones: maker 3 of 3, number of steps 3 of 3, empty grid 3 of 3 (so the verdict
was right 3 of 3), sticker year 2 of 3 (one wrong), course id 1 of 3 (never wrong), article number 0 of 3
(1062.003, 1042.008, 1042.008 for 1062.008), sticker serial number 0 of 3. Three readings of one label
type: a first measurement, not an accuracy figure. No label with a filled grid was read from the robot.

A fault found here and fixed (`ssp/java_protocol.py`): the reader's guess from a label it calls unreadable
was written into the form ("Munk"). Such fields are now left out; rebuilt from the stored answer with
`tools/label_to_pdf.py`: "Munk" in the PDF text before 1 time, after 0.

**Month grid and sticker year without a model** (`ssp/label_grid.py`, free) on the six best robot crops
(345, 363, 376, 275, 226, 199 px): grid found in 0 of 6 (at best 0.52 of the twelve boxes' outlines are
inked; the rule wants more), year read in 0 of 6. On the phone photos it works from about 400 px (5 right,
0 wrong, 7 not found; 02:50). So on the robot the grid and the year come only from the paid reader.

### A — TF tree and RViz (05:43)

`source /opt/ros/jazzy/setup.bash; PYTHON=<venv python> tools/tf_tree_check.sh <raw bag tour3> out/bag/tour3
--rviz --records out/walkby/tour3_r3/ladder_0*/records.json`: plays the bag's LiDAR, IMU, colour image and
its own `/tf`, `/tf_static` into `ros/frames_node.py`, `ros/localize_node.py`, `ros/follow_node.py` (click
mode, dry: it publishes only to `/ssp/cmd_vel_dry`) and RViz with `ros/ssp.rviz`; our tree is on `/ssp/tf`
and `/ssp/tf_static`, the driver's `world -> imu_link` stays on `/tf` as on the robot. ROS 2 Jazzy on the
laptop, not Humble; not run on the robot.

Result of the second run (`out/examples/tf/tree.txt`, `frames.png`, `rviz_tour3_replay.png`):
- `tf2_tools view_frames` on our topics: 8 transforms, **one tree under `map`**: map -> base_link ->
  lidar_link -> head_link -> head_color_frame / head_depth_frame -> their optical frames, and base_link ->
  imu_link. `world` is not in it. No TF warning (two notices that `ROS_LOCALHOST_ONLY` is an old name in Jazzy).
- A message arrived on every topic RViz shows: `/map`, `/ssp/pose`, `/ssp/scan_map` (the scan in the map
  frame), `/ssp/footprint`, `/ssp/ladders` (three markers with id and verdict), `/ssp/plan` (the path to a
  goal sent as RViz's "2D Goal Pose" tool sends it), the colour image. The screenshot shows them, and the
  two tools in the tool bar; RViz's "Global Status" is OK. I did not open every display's own status line.
- IMU frame: identity to `base_link`, CONFIRM (the mounting is not known).

The first run failed, and that was item B's main finding: the tree had no `map -> base_link` because the
localiser had lost the pose (54 of 152 scans valid). After the fix below: 143 of 151.

### B — mapping and localisation on the three real bags (05:43)

`OMP_NUM_THREADS=2 taskset -c 16,17 python tools/bag_nav_report.py out/bag/tour3 out/bag/tour4_paul_model
out/bag/sensors_28nov_night --out out/nav_real --tag before --threads 2 --gaps 2 5 10` (two efficiency
cores of the laptop; the Jetson was not measured). There is no ground truth on a bag: "difference" is
between the pose from a map of the FIRST half of the drive and the path of the whole-drive odometry at the
same time. Both can be wrong together.

| Bag | Scans | Path | Start to end | Valid fixes, 2nd half against the 1st-half map | Difference to the whole-drive path: median / rms / max | Heading: median / max | Time per scan: median / 95 % / max | Scans per second held (95 %) |
|---|---|---|---|---|---|---|---|---|
| tour3 | 781 | 22.73 m | 7.47 m | 390 of 390 (100.0 %) | 0.016 / 0.018 / 0.051 m | 0.079 / 0.462 deg | 89.2 / 182.0 / 955.4 ms | 5.5 |
| tour4_paul_model | 616 | 17.07 m | 0.85 m | 308 of 308 (100.0 %) | 0.016 / 0.022 / 0.067 m | 0.131 / 0.724 deg | 113.7 / 222.3 / 1439.5 ms | 4.5 |
| sensors_28nov_night | 458 | 10.83 m | 1.7 m | 173 of 229 (75.5 %) | 0.01 / 0.013 / 0.029 m | 0.051 / 0.476 deg | 83.4 / 1046.9 / 1354.8 ms | 1.0 |

What the scans show (every 5th scan of each bag):

| Looked for | tour3 | tour4_paul_model | sensors_28nov_night | Reading |
|---|---|---|---|---|
| Points under the floor (mirror images in a shiny floor), share: median / max | 0.0 / 0.0009 | 0.0001 / 0.0008 | 0.0 / 0.0003 | none: at most 0.09 % of a scan. This room has carpet; a shiny floor was not recorded |
| Points beyond 20 m (through glass), share: median / max | 0.0 / 0.0034 | 0.0 / 0.0 | 0.0 / 0.0 | at most 0.34 %, and the code drops everything beyond 20 m. Nearer returns through the glass front do reach the map (the white rays in `top_view.png`): they are outside the room and cost nothing here |
| Nearest return (1st percentile): median | 0.1738 m | 0.1738 m | 0.177 m | the robot itself; everything nearer than 0.6 m is dropped (`MIN_RANGE_M`), so the blind ring is 0.6 m in the code |
| Share of the circle with returns: median | 0.7389 | 0.7389 | 0.7389 | 26 % of the circle (about 94 degrees, behind the robot) never has a return: the missing rear sector, the same in every scan |
| Scans without a floor found | 0 | 0 | 0 | |

People: sensors_28nov_night is the bag with people sitting and walking in the room, and the only one with
refused fixes at every scan (42 "too few inliers", 14 "too far from the guess" of 229). I did not separate
the people from the other cause that fits, the second half seeing places the first half did not.

**What hurts, by these numbers: time, not the scans.** The localiser needs 83 to 114 ms per scan in the
median and 182 to 1047 ms at the 95th percentile on two cores, the LiDAR sends a scan every 100 ms. So on
two cores scans are missed, and missed scans were fatal: the allowed distance between a fix and its guess
was a fixed 0.20 m (0.50 m while searching), whatever time had passed. In the replay for item A one gap of
1.0 s put a good fix 0.22 m from the guess; it was refused, and every fix after it too, although they
fitted the map (inlier share 1.00, 0.03 m), because the robot kept walking away from the last believed pose.

**The one change (kept): the allowed distance grows with the time since the last believed fix**, by 1.0 m/s
(the bridge's hard cap) for every second beyond one scan period (`ssp/localize.py`, `Limits.max_speed_m_s`,
CONFIRM). The inlier and residual tests are unchanged: time never excuses a bad fit. Before -> after, same
command with `--tag after_gap`:

| Bag | Every scan: valid | Every 2nd scan | Every 5th scan (0.5 s apart) | Every 10th scan (1 s apart) |
|---|---|---|---|---|
| tour3 | 390 -> 390 of 390 | 194 of 195 -> 194 of 195 | 53 of 78 -> 73 of 78 | 4 of 39, lost for good after scan 4 -> 36 of 39 |
| tour4_paul_model | 308 -> 308 of 308 | 153 of 154 -> 153 of 154 | 57 of 62 -> 61 of 62 | 5 of 31, lost for good after scan 8 -> 29 of 31 |
| sensors_28nov_night | 173 -> 188 of 229 | 88 of 115 -> 93 of 115 | 35 of 46 -> 37 of 46 | 3 of 23, lost for good after scan 6 -> 18 of 23 |

Accuracy: tour3 and tour4_paul_model identical to the millimetre (median 0.016 m both, max 0.051 and
0.067 m). sensors_28nov_night: median 0.010 -> 0.011 m, max 0.029 -> 0.035 m over all valid fixes, because 15
more fixes count. Scan by scan (`out/nav_real/common_fixes.py`): the 173 fixes valid under both rules have
the same error (median 0.0098 -> 0.0099 m, max 0.029 -> 0.028 m); the 15 gained ones are within 0.035 m of
the whole-drive path (14 had been refused as "0.52 to 0.72 m from the guess", 1 for inliers); 0 lost. I
read that as "equal or better on all three bags" and kept it; by the bare summary numbers the sensors
bag's error is 1 mm (median) and 6 mm (max) larger.
Live, replay of tour3 into `ros/localize_node.py` with RViz running: 54 of 152 scans valid and the pose lost
for good before; 143 of 151 after. All 17 tests of `tests/test_localize.py` pass, one new.

Not changed, and why: no filter for floor ghosts or far points (the numbers show none); the rear sector
and the 0.6 m ring are what the sensor gives. Not measured: the Jetson's time per scan. If it is slower
than these two cores, the localiser there runs on every 2nd to 5th scan, which the table above covers.

### C — navigation in the simulator (part 1, written 06:16)

**`tools/click_to_go_sim.sh`, run once with RViz** (ROS 2 Jazzy, domain 87, laptop only; simulated point
robot in the synthetic 8 x 6 m room of the tests, speed limits of `config/nav.b2.yaml`: 0.3 m/s, 0.5 rad/s):
- the map showed in RViz (`out/examples/click_to_go/rviz_sim.png`: map, scan, robot outline at the goal,
  planned path; "Camera" says "No Image", this simulated robot has none);
- a goal sent the way RViz's "2D Goal Pose" sends it, at (2.50, 0.80): "accepted: 1 waypoint(s), 2.95 m",
  commanded 0.3 m/s, "the goal is reached" within 10.3 s (the follower's log line comes every 2 s);
- a goal inside a box, (0.50, 2.02): "refused: not in a free map cell: an obstacle. No goal: the robot stands";
- the localiser: 994 of 994 scans valid.
- What failed and was fixed: on Ctrl-C the script waited for RViz for ever (RViz does not end on that
  signal); it now ends it after 3 s. Run a second time to check: the script ends by itself, no RViz left.
- `tests/test_ros_core.py` with ROS sourced (the same nodes with a scripted operator): 15 passed.
I did not log contacts or the closest distance to an obstacle in this run: the synthetic room's two boxes
were not near the path, and the follower's log of the run was overwritten by the second start.

**Hard-set sites:** they live on the branch `sim/hardset` (`sim/hardset.py`), which is not merged into
`oguz/nav`; I did not merge it tonight. A ladder on the 14.4 cm pallet is in the sites of this branch:
L8 of `default`, L11 of `s1`.

### E — demo package (part 1, written 06:16)

`DEMO.md`: four scenarios, every command marked [LAPTOP], [ROBOT] or [SENSOR], with "right when" and "if it
fails"; brought up to date with what the bags showed (stand still about 0.6 m from the ladder for the label;
second records; the nudge's distance and turn are computed, not measured).

**`ros/snap.py` and `tools/snap_and_report.sh`** (laptop; not run against the robot):
- `ros/snap.py --seconds 2` with the system's `python3` (rclpy and numpy only, ROS 2 Jazzy) against the colour
  topic played from the bag tour4_paul_model: 12 frames written as `.ppm` with `frames.json` (stamp, size,
  encoding `rgb8`, frame id), exit code 0. `tests/test_snap.py` (4 tests): rgb8, bgr8 and padded rows come
  back unchanged through OpenCV; an unknown encoding is not guessed.
- `SNAP_FROM=<those frames> tools/snap_and_report.sh` (free): the sharpest of the 12 frames kept (sharpness
  69 to 230), the team's detector found the ladder (1 box, 0.90), no DO NOT USE block, form written
  (`out/snap/20261129_060103/report/pdf/01_UNIDENTIFIED-1.pdf`), verdict PLEASE_CHECK, nothing sent.
  The first two steps of the script (ssh to the robot, copy back) have NOT run: there was no robot.
- `ros2 launch ros/click_to_go.launch.py map:=out/bag/tour3/map tf_topic:=/ssp/tf tf_static_topic:=/ssp/tf_static
  rviz:=false` on the laptop with the bag tour3 playing: the four nodes start; the bridge says `SHADOW MODE`
  (it needs no Unitree package for that) and at the end "0 Move and 3 StopMove requests decided, none
  sent"; the follower refused the goal with "no valid pose to plan from". No valid pose in that try: the
  bag was already 4 s into the drive when the localiser's first scan came, 1.46 m from the map's start,
  and a first fix further than 0.5 m from the given start pose is refused by design (on the robot: "2D
  Pose Estimate"). With the nodes started before the bag (`tools/tf_tree_check.sh`, item A): 143 of 151 valid.
  Found and fixed in that try: the frames node printed a traceback when ros2 launch ended it.

Examples committed under `out/examples/` (index: `out/examples/README.md`): the form of ladder L3 read from
the robot's frames (tour4), the paid walk-by's form with its `ladder.json` (sensors_28nov_night), the two
forms read from phone photos (L3, L4), the DO NOT USE form, the TF tree and two RViz pictures.
Still to do in E: `tools/make_demo_video.sh` (not run), the map pictures with path and ladders.

### C — part 2: `tools/full_patrol_sim.sh s1`, first run stopped unfinished (06:28)

Started 05:47 with `PYTHON=<venv> taskset -c 16-23 tools/full_patrol_sim.sh s1`. What ran:
- mapping drive (the teleoperator's stand-in): 6429 scans, 642.8 s of simulated time, a taught path of
  223.2 m through the site with its 12 ladders; done by 05:57;
- map from that drive: written 05:57 (`out/patrol/full_s1/teach/map`);
- the patrol itself: from 05:57 to 06:28 it got to camera frame 514 (420 detector boxes logged, 258 evidence
  photos), at 2.6 CPU cores, between 4 and 25 frames a minute. I stopped it at 06:28: at that rate a 223 m
  route with 24 stops would have taken well over another 40 minutes, and the run writes its records, forms
  and its report only at the end. **So the whole patrol on s1 has no result: no goals-reached, contact or
  distance numbers.** Nothing in the output shows a failure; it was too slow for the night.
- One thing the script got wrong and I changed: Python's output went through a pipe and was held back, so
  `run.log` showed two lines in 40 minutes and I could not see how far the patrol was (see part 3).

### E — part 2: paid walk-by of tour4 with the night's code, the video and the map picture (06:43; 5 paid requests, job 2 total 25 of 40, ledger 77 of 92)

`python tools/walk_by.py --folder out/bag/tour4_paul_model --out out/walkby/tour4_paul_model_paid --date
2026-11-29 --paid` (GPU detector, people pixelated, no Telegram): 608 frames, 505 boxes, **3 records** (the
same three as the replay in D), 738 s. 5 requests: visual checker 3, label reader 2.
- Record 1, the Layher two-sided ladder (tracks 1 + 3, 477 sightings, full view from 1.75 m, label
  363 x 87 px): course id **L3** read again, Layher, Stehleiter, 8 steps, 2 m, grid empty. But this second
  reading of the SAME crop differs from the one in D: reader's confidence 0.75 (0.83 before), "2019
  Endkontrolle" (2023 before; truth 2023), serial "LE454354" (truth LE534306), article 1042.603 (truth
  1062.008). Under the rules' 0.80 the label counts as "not safely read": verdict **PLEASE_CHECK** (NOT_OK
  before), and the rules name the form UNIDENTIFIED-1 although L3 was read. So on this label the verdict
  flips between NOT_OK and PLEASE_CHECK from one request to the next; it was never OK.
- Records 2 and 3: PLEASE_CHECK; record 2's label (237 px) "not readable" by the reader's own word.
- No DO NOT USE block found, none reported by the model. 72 evidence photos had people pixelated.

Two faults of our adapter found here and fixed (`ssp/java_protocol.py`, `ee56a3b`, 15 tests pass):
an id the reader itself gives under 0.80 is not taken (of 11 stored readings with an id, the 10 with 0.88
or more were right, the one with 0.70 was this wrong serial); and the reader's confidence in its own id
is no longer attached to the course id. Checked with the team's jar on the stored input: the form is
still UNIDENTIFIED-1, because their rule then falls back to the reading's 0.75. Whether a course id read
from large print should name the form in that case is a question for Paul and Mara; I did not invent a
confidence for it. The walk-by now says in its entry when the form's name differs from the id read.

`tools/make_demo_video.sh out/bag/tour4_paul_model out/walkby/tour4_paul_model_paid`: `walk.mp4` (608 frames,
10 fps, 60.8 s, 8.6 MB, H.264; a ladder box with "ladder n: id verdict" in 540 frames, people pixelated in
100 frames) and `map.png` (map, path, three ladder rings). I looked at three frames and the map: boxes and
labels are right; in a label close-up there is no box (the detector has none there). I did not watch the
whole video: **look at it for unpixelated people before it is shown.** The video is on the laptop only;
the map picture and one frame are in `out/examples/maps/`.

### C — part 3: a short whole patrol on s1, and what the contacts are (06:52)

The first run was slow because of the viewer's recording (`view.rrd`), not the patrol: with `--no-rrd` the
same patrol runs at about real time. `tools/full_patrol_sim.sh s1 out/patrol/full_s1_short --teach
out/patrol/full_s1/teach --max-waypoints 80 --no-rrd`, 394 s on the wall clock, exit 0, report
`out/patrol/full_s1_short/patrol_report.md`. Speed limits of `config/nav.patrol.yaml` (the simulated robot's,
not the B2's 0.3 m/s file). Pose from the localiser on every scan, map built from the mapping drive.

| | Short run: the first 80 of the taught waypoints of s1 |
|---|---|
| Taught waypoints reached | 80 of 80, never lost; 66.1 m driven, 394 s simulated (139 s on the route) |
| Pose error against the simulator's truth | rms 0.022 m, max 0.066 m |
| Ladders | 12 in the site; this short route passes some of them: 5 records, 4 of them a real ladder, 1 record without a ladder, 0 duplicates, 0 false OK, 0 NOT_OK on a sound ladder |
| Stops by the follower | 12 for an obstacle in the stop zone, 7 legs given up after 5 s, 0 for a lost or stale pose |
| **Contacts, simulator's disc of 0.42 m** | **19 (27 steps), all with two ladders: L11 (the ladder on the 14.4 cm pallet) and L8** |
| **Contacts of the B2's outline (1.10 x 0.45 m), scored afterwards** | **4 (15 ticks), least clearance 0.00 m** |
| Contacts with people | 0; no closest-distance-to-people number is logged by the run |
| Label pictures | located 3, read 0 (the cropper found no label in the three label photos) |

**Where the contacts happen** (events and `trajectory.csv` of the run): never on the taught route, always on
the extra legs the patrol adds at a ladder (to the whole-ladder viewpoint at 1.5 m, to the label). At
169.5 and 171.0 s the robot is turning through about 190 degrees almost on the spot next to a ladder; the
B2's 1.10 m long outline sweeps what the simulator's disc does not. At 268 and from 371 s the follower
reports "obstacle ... the nearest 0.00 m away": it is already touching when it first sees enough points.
I did not prove the cause of those; what fits: L11 stands on a pallet 0.144 m high, and the map and the
stop zone count a point as an obstacle only from 0.12 m above the floor, so a pallet shows 2.4 cm of itself.

**Tried and not built: a turn guard** (no turn while something is inside the circle the body sweeps, radius
0.60 to 0.65 m around the body centre). Measured first on the three real bags, counting obstacle points the
way the follower does (`out/nav_real/turn_circle.py`): 3 or more points inside 0.65 m in 70 %, 77 % and 88 %
of the scans (inside 0.60 m: 20 %, 23 %, 36 %); the third-nearest point is 0.61 to 0.63 m from the body
centre in the median. That is the robot itself, outside the box the follower cuts out as "own returns".
Such a guard would have refused most turns on the real robot. So: **no change to the follower tonight**;
the contacts above stand as measured. Before the ladder legs are ever tried on the robot: a better mask of
the robot's own returns, and a decision about low obstacles (pallets). The taught route and click-to-go do
not use those legs.

### C — part 4: the whole patrol on s1, start to end (07:38)

`tools/full_patrol_sim.sh s1 out/patrol/full_s1_all --teach out/patrol/full_s1/teach --no-rrd`: exit 0,
2830 s on the wall clock for 3044 s of simulated time. Report `out/patrol/full_s1_all/patrol_report.md`,
scoring `evaluation.md`. Label reader and item inspector are the simulator's stand-ins (ground truth with
injected errors); the detector is the team's Grounding DINO on rendered images.

| | Whole route of s1: 12 ladders, taught path 223 m |
|---|---|
| Taught waypoints reached | **488 of 804**; never lost; 269.3 m driven |
| Pose error against the simulator's truth | rms 0.019 m, max 0.119 m; 0 stops for an invalid or stale pose |
| Ladders found | **9 of 12**, 3 missed, 0 duplicate records, **8 records without a ladder** (17 records in all) |
| Verdicts, truth -> ours | NOT_OK -> PLEASE_CHECK 7, PLEASE_CHECK -> PLEASE_CHECK 2, NOT_OK -> not found 1, PLEASE_CHECK -> not found 2. **False OK: 0.** No ladder was reported NOT_OK |
| Stops by the follower | 56 for an obstacle in the stop zone, 366 legs given up, 125 goals moved, 1 held, 1 no progress |
| **Contacts, simulator's disc of 0.42 m** | **43, with three ladders: L11 (on the 14.4 cm pallet), L5, L9**; 30 moves refused by the simulator |
| **Contacts of the B2's outline (1.10 x 0.45 m)** | **33, least clearance 0.00 m** |
| Contacts with people | none listed among the contacts; no closest-distance number is logged |
| Labels | located 3, read 0, "no viewpoint" for 14 |

Reading: the localiser holds (2 cm rms over 50 minutes of walking), and no unsafe ladder is called OK. The
rest is not good enough to show: 4 of 10 taught waypoints are not reached, the robot touches three ladders,
almost every label stop fails ("no viewpoint" 14 of 17), and half of the records are not ladders. All of
that is on the legs the patrol adds around a ladder and in the detector on rendered images; it was not
looked into further tonight (part 3 says what was tried). `config/nav.patrol.yaml` itself notes that an
earlier complete run of `default` gave up 84 of 661 waypoints.

Not run: the site `default` (a second 50-minute run did not fit), the hard-set sites (other branch).
**No change was made to planning or following in this job**, so nothing could increase the contacts; the
only navigation change is the localiser's allowance for missed scans (B).

### D — addendum: the two fixes of 02:30 in the live mode, on a real bag (07:56)

`tools/walk_by.py --folder out/bag/all_20261128_214907 --every 2 --report-when-passed --replay-boxes
out/walkby/all_v1/dino_boxes.csv` (a ladder is reported 3 s after the robot left it, as a live walk has to):
- **No second report for a merged ladder: holds.** The Layher ladder is reported once (record 1, track 2,
  7 sightings from 2.47 m); when tracks 1 and 5 are later merged with it, the run says "the same ladder as
  number 1, already reported" for both and writes nothing more. No track is in two records.
- **The record stays open while the robot is within 2.5 m: holds** for the ladder it applies to: the HACA
  ladder (record 2) was closed only after 11.0 s without a sighting and has its label crop (275 px), as in
  the run that reports at the end.
- What the live mode costs, on the same bag: the Layher ladder's record was written before the robot went to
  its label, so it has no label (257 px in the at-end run). 5 records here, 6 in the at-end run.

### Z — full test suite (07:44)

`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 <venv python> -m pytest -q tests`: **442 passed in 371 s**, at commit
`b7ce413`'s code (the commits after it change PROGRESS.md only). Without ROS sourced; with ROS sourced
`tests/test_ros_core.py` passed earlier (15 tests, 05:46). The team's Java tests were not run (no gradle here).

## Summary of overnight job 2 (written 07:56)

Nothing was run on the robot tonight: there was no robot. Everything "on the robot" below is from the
supervised slot of 28 Nov. Nothing was sent to Telegram, nothing was pushed to `team`. Paid requests of this
job: 25 of 40 (ledger `out/openai_calls.json`: 77 of 92). The Java sources in `protocol/` were not touched
in this job. Full test suite at the end: 442 passed in 371 s (07:44).

### Works on the robot (measured there on 28 Nov, state `demo-safe-0336`)
- Preflight, the bridge in shadow mode, the bridge enabled with one nudge of 0.2 m/s for 1 s (answer after
  0.098 s, 0.708 of the commanded speed, peak 0.26 m/s, stands 0.62 s and 0.025 m after the last command,
  stops and stands on StopMove).
- One camera frame -> ladder detector -> German form -> Telegram, done by hand.
- Tonight's changes do not touch `ros/unitree_bridge.py`, `ros/unitree_adapter.py`, `ros/preflight.py` or
  `ros/nudge.py`; the operating speed in `config/nav.b2.yaml` is 0.3 m/s and 0.5 rad/s, the hard cap 1.0.

### Works on real bags and photos (replayed on the laptop)
- **Walk-by on four recorded tours** (D): 3, 3, 4 and 6 ladder records where I count 2, 2, 4 and 5 ladders;
  before tonight's four changes tour3 had no label and no full view for any ladder, now two of each.
- **Label read from the robot's own frames** (0c, D, E): read at 345, 363 and 370 px label length, not at
  226 to 275 px. On the readable ones: maker, number of steps and the empty grid right every time, so NOT_OK
  for the right reason 3 of 3 times; sticker year 2 of 3; course id 1 of 3; article and serial numbers never.
  A second request on the same crop gave confidence 0.75 instead of 0.83 and PLEASE_CHECK instead of NOT_OK.
- **Forms**: L3 and L4 from phone photos with every label field right (0d); one form from the robot's frames
  named L3 (`out/examples/robot_bag_tour4_L3/`).
- **DO NOT USE block**: 2538 ladder boxes of the four bags, 5 false, 0 true; the 3 on a person are no longer
  counted (D).
- **Map and position** (B): three bags, second half against a first-half map: 390/390, 308/308, 188/229
  valid; with every 10th scan 92, 94, 78 % valid and never lost for good (before: lost on all three).
- **TF and RViz** (A): one tree on a replay of tour3, every RViz topic carried a message.
- **Demo tools** (E): `ros/snap.py` on a replayed camera topic, `tools/snap_and_report.sh` from those frames
  to a form, `tools/make_demo_video.sh` on tour4 (61 s video, map picture), `ros2 launch
  ros/click_to_go.launch.py` in shadow mode on a replay.

### Works only in simulation
- Click-to-go (`tools/click_to_go_sim.sh`): a goal reached at 0.3 m/s, a goal in an obstacle refused, RViz
  shows the map (C, part 1).
- The whole patrol on s1 (`tools/full_patrol_sim.sh`): run once, 50 minutes: position right to 0.019 m rms and never lost,
  9 of 12 ladders found, false OK 0. Not good: 488 of 804 taught waypoints reached, 43 contacts of the
  simulator's disc with three ladders and 33 of the B2's outline, 8 records without a ladder, 0 labels read
  (C, part 4).
- Short run, first 80 waypoints: 80 of 80 reached, pose error 0.022 m rms, **19 contacts of the
  simulator's disc and 4 of the B2's outline, all at two ladders on the legs to the viewpoints** (C, part 3).

### Failed or not done
- **Contacts with ladders in the simulated patrol** are not fixed. A turn guard was measured on the real
  bags first and would have blocked 70 to 88 % of the scans (the robot sees itself); not built.
- The hard-set sites (branch `sim/hardset`) were not run: not merged into this branch. The site `default`
  was not run tonight. No closest-distance-to-people number exists: the run does not log one.
- `tools/snap_and_report.sh` against the robot (its ssh step), `ros/first_waypoint.launch.py` as a whole,
  anything under ROS 2 Humble or on the robot's computer: not run.
- One record per ladder: every bag still has one or two extra records (tracks of 2 to 4 sightings); the
  ladder lying on the floor has none.
- The free month-grid and year readers find nothing on the robot's crops (0 of 6).
- A course id read from a label reading under 0.80 confidence still gives a form named UNIDENTIFIED: the
  team's rule; a question for Paul and Mara, as is the row Z4.
- The whole patrol on s1 took two tries: the first was stopped after 40 minutes (the viewer's recording
  made it five times slower); 366 legs were given up in the run that finished.
- In the live mode (a ladder reported as soon as the robot has passed it) a ladder whose label is visited
  later gets no label (D, addendum); the recorded-tour mode reports at the end and does not have this.

### For the demo today
1. `DEMO.md`, scenario 1 and 2 are the ones that have run on the robot. Scenario 3 (record, walk-by, video)
   has run on four bags. Scenario 4 only after the two ROS domains are joined (`HANDOVER.md`).
2. When recording: every ladder whole in the picture from 1.5 to 2.5 m, then about 0.6 m in front of its
   label, **standing still for 2 s**.
3. Look at every photo and at the video before it leaves the laptop: a person the detector misses is not
   pixelated.

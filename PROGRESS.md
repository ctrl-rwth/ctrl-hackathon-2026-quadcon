# PROGRESS — overnight job, branch `oguz/nav`

Started Sun 29 Nov 2026, 00:20 CET. Everything runs on the laptop; the robot is off.

**Power (00:37): AC is back, the battery is charging.** Earlier: **Power warning (00:20):** the laptop was found on battery: AC offline, battery 34 %,
about 50 minutes left at 33 W. Nothing in this job can plug it in. Every finished item is
committed and pushed to `origin oguz/nav`, so a switch-off loses at most the item in work.
To continue after a switch-off: start from the first item below that is not `done`.

**Paid OpenAI calls so far: 0 of 80.** `OPENAI_API_KEY` in the shell of this job is the three-character
placeholder `...`, not a key. Eight requests were sent before this was noticed (item 3); OpenAI refused each
with `401 invalid_api_key`, 0 tokens, no cost. I did not look for a key anywhere else. Every paid step below
is therefore **skipped**, and each item says what exactly.

| # | Item | State |
|---|---|---|
| 1 | Label test set with ground truth (`data/label_truth.json`) | done |
| 2 | Find, crop and straighten the label (`ssp/label_crop.py`) | done |
| 3 | Label reading accuracy, crops against uncropped photos | **partly: paid part skipped, no usable key** |
| 4 | PDF filled from the images; L4 overdue, "DO NOT USE" block | **partly**: adapter fixed and tested; reading from the image and the DO NOT USE case not shown |
| 5 | Dirty is not defective: the question sent to the visual checker | **partly**: question changed, detector report done; before/after NOT measured (paid) |
| 6 | Walk-by on the real bags again | not started |
| 7 | Full patrol in simulation, one command | not started |
| 8 | Robot handover: `env_robot.sh`, `env_sensors.sh`, `record.sh`, HANDOVER.md | done (taken before item 4, see log) |
| 9 | README for jury and teammates; `tools/click_to_go_sim.sh` | not started |
| 10 | Simulator realism, `docs/SIM_PROMPT.md` Tier 1 (only if 1–9 are done) | not started |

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

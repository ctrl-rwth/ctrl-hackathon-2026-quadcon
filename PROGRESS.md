# PROGRESS — overnight job, branch `oguz/nav`

Started Sun 29 Nov 2026, 00:20 CET. Everything runs on the laptop; the robot is off.

**Power warning (00:20):** the laptop was found on battery: AC offline, battery 34 %,
about 50 minutes left at 33 W. Nothing in this job can plug it in. Every finished item is
committed and pushed to `origin oguz/nav`, so a switch-off loses at most the item in work.
To continue after a switch-off: start from the first item below that is not `done`.

**Paid OpenAI calls so far: 0 of 80.**

| # | Item | State |
|---|---|---|
| 1 | Label test set with ground truth (`data/label_truth.json`) | done |
| 2 | Find, crop and straighten the label (`ssp/label_crop.py`) | not started |
| 3 | Label reading accuracy, crops against uncropped photos | not started |
| 4 | PDF filled from the images; L4 overdue, "DO NOT USE" block | not started |
| 5 | Dirty is not defective: the question sent to the visual checker | not started |
| 6 | Walk-by on the real bags again | not started |
| 7 | Full patrol in simulation, one command | not started |
| 8 | Robot handover: `env_robot.sh`, `env_sensors.sh`, `record.sh`, HANDOVER.md | not started |
| 9 | README for jury and teammates; `tools/click_to_go_sim.sh` | not started |
| 10 | Simulator realism, `docs/SIM_PROMPT.md` Tier 1 (only if 1–9 are done) | not started |

## Log

(one section per item, written when the item ends)

### Item 1 — label ground truth (done 00:55, no paid call)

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

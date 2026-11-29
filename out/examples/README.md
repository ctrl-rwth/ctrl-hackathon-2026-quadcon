# Two filled forms: L3 and L4

Made on 29 Nov 2026 with `tools/label_to_pdf.py` (commands in PROGRESS.md, item 4).

**Where the label fields come from: from `data/label_truth.json`, typed into `src/L3_label.json` and
`src/L4_label.json` in the format of the team's label reader. They were NOT read from the image by the
reader**: the job had no usable `OPENAI_API_KEY`. The confidence 0.95 in those files is a placeholder for
"a person read it", not a model's number. Everything after that is the real path: our adapter
(`ssp/java_protocol.py`) -> the team's Java rules -> the team's German form.

**The checklist rows 1 to 7 are all "offen"**: they are judged by the visual checker, which is a paid call
and was not run.

| File | Verdict (Java rules) | Reason printed on the form |
|---|---|---|
| `L3/pdf/01_L3.pdf` | NOT_OK | Z3.2: Prüfraster leer, keine gültige Prüfung eingetragen |
| `L4/pdf/01_L4.pdf` | NOT_OK | Z3.2: Prüfung überfällig seit 08/2024 |

`L3/pdf_check.md` and `L4/pdf_check.md`: field by field, what was read, what the Java protocol received,
whether it is in the text of the PDF. Type, material and tread are tick boxes: their words are printed on
every form, so the text check cannot tell a tick from no tick. For L4 the ticks "Tritt" and "Aluminium" and
"Leiter sofort aussondern" were checked by eye on a rendering of the PDF; for L3 "Stehleiter" was not looked at.

Photos: overview of L3 is the manufacturer's sticker on its rail (p13), of L4 the whole ladder (p08); the
label photos are the upright crops of p17 and p07 from `ssp/label_crop.py`. No person is in any of them.

## DO NOT USE block (added 29 Nov, 02:45)

`DO_NOT_USE/pdf/01_UNIDENTIFIED-1.pdf`, made with `python tools/photos_to_pdf.py --full <photo d33> --out
out/examples/DO_NOT_USE --paid --max-calls 2` from one phone photo of the two-sided ladder with the block.
Verdict NOT_OK; the reason is on the row of its own, Z4 "Keine Sperrkennzeichnung an der Leiter (z.B. DO NOT
USE)"; the tag photo in the annex is turned so that the words read left to right. The block was found by
colour and shape (free). **The two paid requests of this run were refused** (`401 token_invalidated`: the key
had stopped working), so the checklist rows are open, type and material are not ticked, and the form
carries the note "the visual checker failed ... HTTP 401". Row Z4 exists only in a jar built from this
branch (`tools/rebuild_protocol_jar.sh` or `gradle -p protocol jar`); with the team's jar the same hit is
reported on Z1. CONFIRM the row with Paul and Mara.

## L3 and L4 read from the images (29 Nov, 04:09)

`L4_read/pdf/01_L4.pdf` and `L3_read/pdf/01_L3.pdf`: made with `tools/photos_to_pdf.py --full <whole ladder>
--label <label photo> --paid --max-calls 2`. Here every label field was READ by the team's reader from our
upright crop of the label photo, and the checklist rows were judged by the visual checker from the full
view (2 paid requests per ladder). `check.md` beside each PDF lists the fields and whether each is in the
PDF's text.

| Form | Photos | Read from the label | Checklist | Verdict (Java rules) |
|---|---|---|---|---|
| L4 | full view p08, label p07 | id L4 (the course box, from the reader's transcription), next inspection 08/2024, Tritt, Aluminium, Stufen | 13 OK, 7 UNCLEAR | NOT_OK: "Prüfung überfällig seit 08/2024" |
| L3 | full view d45 (the two-sided Layher ladder; that it is the ladder of label L3 is my reading of the photos), label p17 | id L3, Layher, 1062.008, 8 steps, 2 m, grid empty, Stehleiter, Stufen | 11 OK, 8 UNCLEAR | NOT_OK: "Prüfraster leer, keine gültige Prüfung eingetragen" |

The older `L3/` and `L4/` folders hold the forms whose label fields were typed in by hand (see the top).

## From the robot's own frames (recorded bags of 28 Nov, 29 Nov morning)

| Folder | What | How it was made |
|---|---|---|
| `robot_bag_tour4_L3/` | `form_L3.pdf`: the Layher two-sided ladder of the bag tour4_paul_model. Full view from 1.75 m (a person at the image edge is pixelated), label 363 x 87 px in the frame at 0.68 m. Read from the label by the team's reader: course id **L3**, Layher, 8 steps, grid empty. Verdict NOT_OK, "Prüfraster leer": right for this ladder | `tools/photos_to_pdf.py --full <frame 001209> --label <frame 000351> --paid --max-calls 2`; the two frames were chosen by the walk-by (`tools/walk_by.py`) |
| `robot_bag_sensors_28nov_night/` | `form.pdf`: the same ladder in the bag sensors_28nov_night, through the whole walk-by with `--paid`. Read: Layher, Stehleiter, 8 steps, 2 m, grid empty; the course id was not read, so the form is named UNIDENTIFIED-1; the article number is wrong in its last digit (1062.003 for 1062.008) | `tools/walk_by.py --folder out/bag/sensors_28nov_night --paid` |
| `tf/` | `frames.png`: the TF tree of our nodes on a replay of the bag tour3 (one tree under `map`); `rviz_tour3_replay.png`: RViz with `ros/ssp.rviz` during that replay (map, scan in the map frame, planned path, ladder markers with id and verdict, camera image, the two tools) | `tools/tf_tree_check.sh <bag> out/bag/tour3 --rviz --records ...` |
| `click_to_go/` | `rviz_sim.png`: RViz during `tools/click_to_go_sim.sh` after a goal was reached (simulated robot in a synthetic room) | `tools/click_to_go_sim.sh` |

All numbers and what was wrong in these runs: `PROGRESS.md`, items 0c, A, B, C, D.

## Map pictures and the demo video (29 Nov, 06:42)

`maps/three_bags_top_views.jpg`: the maps built from the three bags of 28 Nov night, with the driven path.
`maps/tour4_paul_model_map_with_ladders.png`: the map of tour4_paul_model with the path and the three ladder
records of the paid walk-by (`tools/make_demo_video.sh out/bag/tour4_paul_model out/walkby/tour4_paul_model_paid`).
`maps/tour4_video_frame.jpg`: one frame of the video that command wrote (`walk.mp4`, 61 s, 8.6 MB, not in git:
`out/walkby/tour4_paul_model_paid/demo/walk.mp4` on the laptop): the tracked box with "ladder 1: L3 PLEASE_CHECK".

The same label crop was read twice by the paid reader, and the two answers differ: `robot_bag_tour4_L3/`
(05:16: confidence 0.83, "2023 Endkontrolle", form L3, NOT_OK for the empty grid) and the walk-by of 06:40
(confidence 0.75, "2019 Endkontrolle", a different wrong serial number; under the rules' 0.80, so the form
is UNIDENTIFIED-1 and PLEASE_CHECK). Both read L3, Layher, 8 steps, 2 m, grid empty. Neither says OK.

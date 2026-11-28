# Ladder inspection protocol

Turns the detection results (one JSON file per ladder) into the nesseler ladder protocol:

```
JSON per ladder ──► rules (decision document + norms) ──► protocol.csv
                                                      ├─► pdf/NN_<ladder-id>.pdf  (original nesseler form, filled)
                                                      └─► Telegram (optional)
```

The decision is made once, in Java. CSV, PDF and Telegram only present the same result.

**Safety principle: when in doubt, never OK.** Missing, invalid, contradictory or low-confidence
input can only lead to `PLEASE_CHECK` or `NOT_OK`, never to `OK`.

## Build and run

Needs Java 17+ to run (builds on any newer JDK; tested with JDK 25 and Gradle 8.14).

```bash
gradle -p protocol test          # all tests
gradle -p protocol jar           # -> protocol/build/libs/ladder-protocol.jar (self-contained)

java -jar protocol/build/libs/ladder-protocol.jar \
     --input protocol/examples --output out --location "Halle 3" [--telegram]
```

| Option | Meaning |
|---|---|
| `--input DIR\|FILE` | JSON files from detection, one per ladder (`*.json`, sorted by name) |
| `--output DIR` | writes `protocol.csv` and `pdf/` |
| `--today YYYY-MM-DD` | reference date for overdue checks (default: today) |
| `--min-confidence X` | confidence threshold, default `0.8` |
| `--location TEXT` | "Standort/Abteilung" on the form |
| `--no-pdf` | CSV only |
| `--telegram` | send results; needs `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` |

Exit codes: `0` ok · `1` fatal (no CSV) · `2` a PDF failed · `3` Telegram failed. With 2 and 3 the CSV is complete.

## Reading the inspection label (`label` command)

```bash
export OPENAI_API_KEY=...            # never commit it
java -jar protocol/build/libs/ladder-protocol.jar label --photos label_photos/ --output ladders/
java -jar protocol/build/libs/ladder-protocol.jar --input ladders/ --output out/
```

One label photo per ladder in, one ladder JSON per photo out (the `label` block of the format below).

1. **Barcodes (ZXing, no AI):** a non-EAN barcode becomes `ladder_id_barcode` (wins over the VLM text);
   an EAN is stored as `ean` (model number only). Tried at 12 angles and two sizes. On the nesseler phone
   photos only the euroline EANs were readable, so barcodes are a free cross-check, not the main source.
2. **Locate (first VLM stage):** the model returns boxes for the type label and the inspection marking.
   Those regions are cropped with margin and enlarged (OpenAI shrinks every image to ~768 px on the short
   side, so a crop shows small digits and handwriting far better). If locating fails: two image halves.
   `--no-locate` switches this off.
3. **Read (second VLM stage, default `gpt-4.1`, `--model` to change):** whole photo + crops, strict JSON
   schema. The model first transcribes the label text and the inspection grid, then fills the fields.
   `null` is allowed and asked for. The prompt warns that the "Endkontrolle" sticker is the factory check
   and contains **no concrete example values** (the model once copied an example serial number).
4. **Deterministic clean-up:** manufacturer near-misses are mapped to known names ("eurolite" →
   "euroline"); article numbers with the wrong format for Layher (`NNNN.NNN`) / euroline (7–8 digits),
   implausible step counts or lengths are dropped (`label_reading.corrections`).
5. **Ambiguous month marking:** the model lists all marked months (`marked_months`). More than one →
   no single month; the rules then say NOT_OK if all candidates are overdue, otherwise PLEASE_CHECK. Never OK.
6. **Cross-check:** asked `--runs` times (default 2). Fields where the answers differ become `null`;
   if an answer is missing, the confidence is removed. Transcriptions, regions, corrections and
   disagreements are kept in `label_reading` for traceability.

Cost with gpt-4.1: about 1 locate call + 2 read calls with 3 images each, roughly 2 cents per photo.
`--max-photos` (default 30) protects the budget, `--no-vlm` reads barcodes only.

### Measuring accuracy (`eval` command)

`protocol/eval/ground_truth.json` holds the correct values for 10 nesseler photos (8 labels, 2 whole
ladders where nothing must be invented), read by hand from zoomed crops.

```bash
java -jar protocol/build/libs/ladder-protocol.jar label --photos PHOTOS --output ladders/
java -jar protocol/build/libs/ladder-protocol.jar eval --truth protocol/eval/ground_truth.json --json ladders/
```

Per field it counts correct / wrong / missing / invented, and **dangerous errors** (label read as valid
when it is not). The inspection outcome is computed with the real protocol rules.

Results on the 10 photos (gpt-4.1, 28.11.2026):

| Version | inspection | ladder ID | rungs | other fields | dangerous |
|---|---|---|---|---|---|
| v1: whole photo + halves, 1 run | 10/10 | 3/4 (one digit wrong) | 4/5 | manufacturer 6/7 | 0 |
| v2: + locate/crops, clean-up, 1 run | 10/10 | 9/10 (one **invented** ID copied from the prompt) | 5/5 | all 100 % | 0 |
| v3: + prompt without examples, 2 runs | **10/10** | **10/10** | 4/5 (18 read as 19) | material 2/3 (left empty) | **0** |

The model's own confidence is not reliable (it once said 1.0 for a wrong reading), which is why the
cross-check, the clean-up and the strict rules exist. Re-run `eval` after every change to the prompt.

## Input format (schema_version 1)

See `examples/` for complete files (one per course state). All fields are optional except
`schema_version`; a missing field simply means "not known" and can never produce OK.
Photo paths are relative to the JSON file. Parsing is strict (no comments, no duplicate keys).

```jsonc
{
  "schema_version": 1,
  "inspected_at": "2026-11-28T10:12:00+01:00",
  "photo_overview": "photos/L1_full.jpg",
  "label": {                          // from the VLM + barcode reader
    "present": true, "readable": true, "confidence": 0.94,
    "photo": "photos/L1_label.jpg",
    "ladder_id": "LE734255",           // VLM text
    "ladder_id_barcode": "LE734255",   // ZXing; wins if both differ (difference is flagged)
    "manufacturer": "Layher",
    "ladder_type": "STEPLADDER",       // or German name, see below
    "material": "ALUMINIUM",
    "tread_type": "STEPS",             // STEPS | RUNGS
    "rungs": 10, "length_m": 2.5, "article_number": "1043.010",
    "inspection_grid_empty": false,
    "next_inspection_year": 2027,      // "27" is accepted
    "next_inspection_month": 11
  },
  "detection": {                      // ladder-level facts from the ML model
    "ladder_type": "STEPLADDER", "ladder_type_confidence": 0.96,
    "material": "ALUMINIUM", "material_confidence": 0.90,
    "tread_type": "STEPS", "tread_type_confidence": 0.92,
    "has_wheels": false, "has_accessories": false
  },
  "placement": {
    "angle_deg": 68.0, "angle_sigma_deg": 1.0,   // angle to the floor, leaning ladders only
    "on_pallet": false, "ground_confidence": 0.93,
    "photo": "photos/L1_full.jpg"
  },
  "items": [                          // one entry per check item, from the ML model
    {"id": "SPREADER_FUNCTION", "finding": "DEFECT", "confidence": 0.88,
     "remark": "Spreizgurt nicht gespannt", "photo": "photos/L1_spreader.jpg"}
  ]
}
```

`ladder_type`: `LEANING_LADDER` (Anlegeleiter), `MULTIPURPOSE_LADDER`, `EXTENSION_LADDER`, `PLATFORM_LADDER`,
`ROPE_LADDER`, `SECTION_LADDER`, `STEPLADDER` (Stehleiter), `STEP_STOOL` (Tritt), `OTHER`.
`material`: `ALUMINIUM`, `STEEL`, `PLASTIC`, `STAINLESS_STEEL`, `WOOD`.
`finding`: `OK`, `DEFECT`, `UNCLEAR`.

### Item IDs for `items`

| No. | ID | Phase |
|---|---|---|
| 1.1–1.5 | `RAILS_DEFORMATION`, `RAILS_DAMAGE`, `RAILS_SHARP_EDGES`, `RAILS_WEAR`, `RAILS_WOOD_PROTECTION` | 1,1,2,2,2 |
| 2.1–2.5 | `RUNGS_DEFORMATION`, `RUNGS_DAMAGE`, `RUNGS_SHARP_EDGES`, `RUNGS_RAIL_JOINT`, `RUNGS_WEAR` | 1,1,2,1,2 |
| 3.1–3.3 | `SPREADER_COMPLETE`, `SPREADER_FUNCTION`, `SPREADER_DAMAGE` | 1,1,1 |
| 4.1–4.5 | `FITTINGS_DAMAGE_CORROSION`, `FITTINGS_COMPLETE`, `FITTINGS_FUNCTION`, `FITTINGS_WEAR`, `FITTINGS_LUBRICATION` | 1,1,1,2,2 |
| 5.1–5.3 | `FEET_COMPLETE`, `FEET_WEAR_DAMAGE`, `FEET_FUNCTION` | 1,2,1 |
| 6.1 | `ACCESSORIES_COMPLETE` | 2 |
| 7.1 | `MARKING_INSTRUCTIONS` | 2 |
| Z1, Z2 | `RAILS_NO_PATCH`, `NO_CONTAMINATION` | 1, 2 |

Z3 (label) and S1/S2 (angle, ground) are computed from `label` and `placement`; sending them in `items` is an error.

## Decision rules

Based on `leiterpruefung_entscheidungslogik.md` (team document) with the agreed changes:

1. **Per item:** `DEFECT` needs confidence ≥ threshold. `OK` needs confidence ≥ threshold **and** a photo.
   Everything else is unclear (`NOT_CHECKED`). Several observations: the worst wins.
2. **Type filter** (document section 5): items that do not apply are `NOT_APPLICABLE`.
   If the type/material/equipment is unknown, the item is unclear, never "not applicable".
   Label and detection must agree on type/material/tread, otherwise unknown.
3. **Z3 label:** missing/unreadable → check list. **Empty grid or overdue → hard defect (NOT_OK).**
   The marked month counts as valid. Reference date = later of `--today` and `inspected_at`.
4. **S1 angle** (DGUV 208-016): steps 60–70°, rungs 65–75°. Interval angle ± 2σ:
   inside → OK, fully outside → NOT_OK (too steep/flat), crossing a limit or σ missing → unclear.
   Unknown tread: OK only within 65–70°, NOT_OK only outside 60–75°.
5. **S2 ground:** on a pallet → NOT_OK.
6. **Verdict:** any phase-1 defect → `NOT_OK`; else anything unclear, any phase-2 defect or any input
   problem → `PLEASE_CHECK`; else `OK` ("kein Mangel erkannt").
7. **Identity:** ID from the label (barcode preferred). No readable ID → `UNIDENTIFIED-n` (+ PLEASE_CHECK).
   The same ID in several files is kept as `ID`, `ID#2`, … and flagged, never merged.

OK means only "no defect detected". The robot is a screening tool and does not replace the inspection
by a competent person (TRBS 2121 Part 2, TRBS 1203); every output says so.

## Output

* **CSV** (`protocol.csv`, internal only, not sent to the site manager): `;`-separated, UTF-8 with BOM (Excel),
  decimal comma. One row per ladder and item, one `ALLG` row per input problem, one `K8` result row per ladder.
  Formula injection is neutralised.
* **PDF** (one per ladder, for the site manager): the original nesseler form, filled like on paper.
  Column "1. Prüfung": a **cross in the box means "checked and fulfilled"**; defect / open / not applicable
  get no cross and a coloured word (Mangel / offen / entfällt), plus the confidence. Grey heading rows stay
  empty. Section 8: the matching result is crossed (OK → "Leiter i. O.", NOT_OK → "sofort aussondern",
  PLEASE_CHECK → "prüfen" at Bemerkungen); "Bemerkungen" is crossed when there are findings (see appendix);
  "Nächste Prüfung" is the label date for OK, otherwise "sofort". Page 1: master data and type/material
  crosses; unknown fields say "nicht erfasst". Appendix pages: reasons, check list, items outside the form,
  photos. Note: the template contains orphan form widgets that would cover our marks; they are flattened first.
* **Telegram** (site manager): for **every** ladder the verdict, the PDF and photos (OK: overview;
  PLEASE_CHECK: up to 2; NOT_OK: up to 3), then a text summary. The CSV is not sent.
  Failures are reported and never lose data. The token is never logged.

## Code map

| Package | Content |
|---|---|
| `model` | catalog of check items (numbers, phases, form texts, type filter), enums |
| `input` | strict JSON parser, fail-safe reader (`InputReader`) |
| `rules` | `ItemEvaluator`, `LabelRules`, `PlacementRules`, `ApplicabilityRules`, `ProfileResolver`, `Identity`, `Decision`, `Inspector`, `ProtocolRun` |
| `output` | `CsvWriter`, `PdfFormWriter` + `FormLayout` (measured coordinates), `TelegramNotifier`, `Texts` |

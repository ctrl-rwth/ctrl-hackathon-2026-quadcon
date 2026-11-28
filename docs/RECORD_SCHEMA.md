# Record schema: checklist field -> JSON key

One `LadderRecord` (`ssp/record.py`) fills one copy of nesseler's form
("Kontrollblatt / Checkliste zur Überprüfung von Leitern und Tritten", 3 pages). The rule tables
are in `ssp/checklist.py`; the form positions are in `ssp/pdf_form.py`.

"Robot" in the last column means: can the robot fill this without a person. "Label" = only if
the label was read; "no" = left empty and listed under `open_for_person`.

## Page 1: ladder data

| Checklist field | JSON key | Filled by | Robot |
|---|---|---|---|
| Inventar-Nummer der Leiter | `inventory_number` | label reader | label |
| Standort/Abteilung | `location` | patrol configuration (site name, room) | yes |
| Aufstiegsart (one of nine) | `ladder_type`: `leaning` `multipurpose` `extension` `platform` `rope` `sectional` `step` `stool` `other` | detector / VLM, label | yes |
| Werkstoff (one of five) | `material`: `aluminium` `steel` `plastic` `stainless` `wood` | VLM, label | yes |
| Anzahl der Sprossen/Stufen | `rung_count` | VLM, label | partly |
| Leiterlänge / gekürzt auf | `length_m`, `shortened_to_m` | geometry, label | length yes, shortening no |
| Hersteller/Händler | `manufacturer` | label reader | label |
| Artikel-/Typ-Nummer | `article_number` | label reader | label |
| Datum der Anschaffung | `purchase_date` | person | no |
| Datum der Aussonderung | `retirement_date` | person | no |
| Name des Sachkundigen/Beauftragten | `inspector_name` | person | no |
| Nächste Prüfung: siehe Prüfplakette | `sticker.next_month`, `sticker.next_year` (+ `found`, `readable`, `grid_empty`, `dirty`, `torn`, `confidence`, `evidence`) | label reader | label |

Not on the form, needed by the rules: `tread_type` (`rungs`/`steps`), `has_wheels`,
`has_accessories`, `setup` (`leaning`/`standing`), `position_map`, `first_seen`, `last_seen`, `photos`.

## Pages 2-3: criteria

Each sub-item is `items["<ID>"]` with `status` (`ok`, `defect`, `uncertain`, `not_assessed`,
`not_applicable`), `source` (`vlm`, `geometry`, `label`, `none`), `confidence`, `note`,
`evidence`. `criteria["<group>"]` is the worst item of the group (kept for older readers).

| No. | Checklist row | JSON key (`items[...]`) | Applies to | Robot |
|---|---|---|---|---|
| 1.1 | Holme: Verformung | `RAILS_DEFORMATION` | all | yes (camera, geometry) |
| 1.2 | Holme: Beschädigung (z.B. Risse) | `RAILS_DAMAGE` | all | yes |
| 1.3 | Holme: Scharfe Kanten, Splitter, Grat | `RAILS_SHARP_EDGES` | all | weak: small features |
| 1.4 | Holme: Abnutzung | `RAILS_WEAR` | all | weak |
| 1.5 | Holme: Schutzbehandlung (bei Holz) | `RAILS_WOOD_PROTECTION` | wood only | weak |
| 2.1 | Sprossen/Stufen/Plattform: Verformung | `RUNGS_DEFORMATION` | all | yes |
| 2.2 | Sprossen/Stufen/Plattform: Beschädigung | `RUNGS_DAMAGE` | all | yes (missing rung) |
| 2.3 | Sprossen/Stufen: Scharfe Kanten, Splitter, Grat | `RUNGS_SHARP_EDGES` | all | weak |
| 2.4 | Sprossen/Stufen: Verbindung zum Holm | `RUNGS_RAIL_JOINT` | all | weak |
| 2.5 | Sprossen/Stufen: Abnutzung | `RUNGS_WEAR` | all | weak |
| 3.1 | Spreizsicherung: Vollständigkeit/Befestigung | `SPREADER_COMPLETE` | Stehleiter, Podestleiter, Mehrzweckleiter | yes (strap missing or hanging) |
| 3.2 | Spreizsicherung: Funktionsfähigkeit | `SPREADER_FUNCTION` | same | **no: always `not_assessed`** |
| 3.3 | Spreizsicherung: Beschädigung | `SPREADER_DAMAGE` | same | yes |
| 4.1 | Beschlagteile: Beschädigung/Korrosion | `FITTINGS_DAMAGE_CORROSION` | all but one-piece Anlegeleiter | yes (rust) |
| 4.2 | Beschlagteile: Vollständigkeit/Befestigung | `FITTINGS_COMPLETE` | same | weak |
| 4.3 | Beschlagteile: Funktionsfähigkeit | `FITTINGS_FUNCTION` | same | **no: always `not_assessed`** |
| 4.4 | Beschlagteile: Abnutzung | `FITTINGS_WEAR` | same | weak |
| 4.5 | Beschlagteile: Schmierung | `FITTINGS_LUBRICATION` | same | **no: always `not_assessed`** |
| 5.1 | Füße/Rollen: Vollständigkeit/Befestigung | `FEET_COMPLETE` | all | yes (missing foot cap) |
| 5.2 | Füße/Rollen: Abnutzung/Beschädigung | `FEET_WEAR_DAMAGE` | all | weak |
| 5.3 | Füße/Rollen: Funktionsfähigkeit | `FEET_FUNCTION` | ladders with rollers | **no: always `not_assessed`** |
| 6.1 | Zubehör: Vollständigkeit/Befestigung | `ACCESSORIES_COMPLETE` | ladders with accessories | weak |
| 7.1 | Kennzeichnung: Betriebsanleitung (z.B. Piktogramm) | `MARKING_INSTRUCTIONS` | all | yes (pictogram strip present) |

"weak" = the camera can look, but at patrol distance a clean result is unlikely; expect
`uncertain`, which gives `PLEASE_CHECK` for the groups that are required for `OK`
(rails, rungs, fittings, feet, marking, and the spreader where there is one).

An item is written as `ok` only when two independent looks (made from different photos) both
say so (`ssp.patrol.MIN_OK_LOOKS`); the confidence is the lower of the two and the evidence
lists the photos of both. "ok" in one look only is written as `uncertain`. A defect reported
by any look stays a defect.

## Section 8 and our extras

| Checklist field | JSON key | Filled by | Robot |
|---|---|---|---|
| Leiter i. O. und verwendungsfähig | `result == "ok"` | `decide.apply` (verdict `OK`) | yes |
| Reparatur notwendig | `result == "repair"` | `decide.apply` (`NOT_OK`, soft defect only) | yes |
| Leiter sofort aussondern | `result == "discard"` | `decide.apply` (`NOT_OK`: hard defect, inspection overdue) | yes |
| (none of the three) | `result == null` | `PLEASE_CHECK`, or `NOT_OK` only because of the set-up | yes |
| Bemerkungen | `remarks` (+ `reasons`, `verdict`) | `decide.apply` | yes |
| Nächste Prüfung (Monat/Jahr) | `sticker.next_month`, `sticker.next_year` | label reader | label |
| Leiter überprüft Datum | `inspected_on` | `decide.apply` | yes |
| extra: leaning angle | `angle.value_deg`, `angle.sigma_deg`, `angle.n_points`, `angle.view` | geometry | yes |
| extra: feet above the floor | `base_height_m` | geometry | yes |
| what a person still has to do | `open_for_person` | `decide.apply` | - |

The mapping from verdict to the three boxes is the table `SECTION8` in `ssp/checklist.py`,
marked `CONFIRM`: the form has no row for "set up wrongly" or "inspection overdue".

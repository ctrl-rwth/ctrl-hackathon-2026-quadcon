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

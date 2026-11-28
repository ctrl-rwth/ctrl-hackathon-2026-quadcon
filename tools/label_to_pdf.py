#!/usr/bin/env python3
"""One label reading + evidence photos -> the team's German form (PDF), and a check of the PDF.

    python tools/label_to_pdf.py --label L3.json --overview full.jpg --label-photo crop.jpg --out out/examples/L3

--label is a ladder JSON as the Java label reader writes it (its "label" block is used), or a
block written by hand. The record goes through the same adapter as the patrol
(ssp/java_protocol.py); the verdict, the form and its German texts are the Java protocol's.

The check: the text of the produced PDF is extracted (pdftotext) and every label field of the
JSON is searched in it. Printed and written to <out>/pdf_check.md: field, value in the JSON,
found in the PDF or not. A field that is in the JSON and not in the PDF is the fault this tool
exists to show.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ssp import java_protocol, outputs  # noqa: E402
from ssp.record import LadderRecord  # noqa: E402

# How a value of the JSON is printed on the German form (protocol/.../model/*.java, read 29 Nov).
GERMAN = {"STEPLADDER": "Stehleiter", "STEP_STOOL": "Tritt", "EXTENSION_LADDER": "Schiebeleiter",
          "LEANING_LADDER": "Anlegeleiter", "MULTIPURPOSE_LADDER": "Mehrzweckleiter", "PLATFORM_LADDER": "Podestleiter",
          "ALUMINIUM": "Alu", "WOOD": "Holz", "STEEL": "Stahl", "STEPS": "Stufen", "RUNGS": "Sprossen"}


def record_from_label(label: dict, ladder_id: str, overview: str | None, label_photo: str | None) -> LadderRecord:
    reading = java_protocol.label_json_to_reading(label, label_photo or "")
    rec = LadderRecord(ladder_id=reading.inventory_number or ladder_id)
    rec.inventory_number = reading.inventory_number
    rec.sticker = reading.sticker
    rec.sticker.evidence = [label_photo] if label_photo else []
    for name in ("manufacturer", "article_number", "material", "rung_count", "length_m"):
        if getattr(reading, name) is not None:
            setattr(rec, name, getattr(reading, name))
    if reading.ladder_type:
        rec.ladder_type = reading.ladder_type
    rec.photos = [p for p in (overview, label_photo) if p]
    return rec


def pdf_check(label: dict, pdf: Path) -> list[tuple[str, str, bool]]:
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
    flat = "".join(text.split()).lower()
    rows = []
    for key, value in label.items():
        if value is None or key in ("photo", "present", "readable", "confidence", "ladder_id_confidence",
                                    "master_data_confidence", "next_inspection_month_candidates", "ean"):
            continue
        if key == "length_m":
            wanted = [f"{value:.2f}".replace(".", ","), f"{value:.2f}", f"{value:g}".replace(".", ",")]
        elif key == "next_inspection_month":
            wanted = [f"{int(value):02d}/", f"{int(value):02d}.", f"/{int(value):02d}", f"{int(value)}/"]
        elif key == "inspection_grid_empty":
            wanted = ["nichtausgefüllt", "leer", "keineintrag", "ohneeintrag"] if value else []
            if not value:
                continue
        else:
            wanted = [str(value), GERMAN.get(str(value), str(value))]
        rows.append((key, str(value), any("".join(w.split()).lower() in flat for w in wanted)))
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--label", required=True)
    ap.add_argument("--overview")
    ap.add_argument("--label-photo")
    ap.add_argument("--id", default="UNIDENTIFIED-1", help="used only if the label gives no id")
    ap.add_argument("--out", required=True)
    ap.add_argument("--today", default=dt.date.today().isoformat())
    ap.add_argument("--site", default="Test course")
    ap.add_argument("--note", action="append", default=[], help="a doubt of the perception (makes at least PLEASE_CHECK)")
    a = ap.parse_args()

    doc = json.loads(Path(a.label).read_text(encoding="utf-8"))
    label = doc.get("label", doc)
    out = Path(a.out)
    photos = out / "photos"
    photos.mkdir(parents=True, exist_ok=True)
    names = []
    for src, tag in ((a.overview, "full"), (a.label_photo, "label")):
        if src:
            shutil.copyfile(src, photos / f"{tag}.jpg")
            names.append(f"{tag}.jpg")
        else:
            names.append(None)
    rec = record_from_label(label, a.id, names[0], names[1])
    result = outputs.write_all([rec], out, dt.date.fromisoformat(a.today), site=a.site, photo_dir="photos",
                               notes=[a.note], label_extras=[label])
    sent = json.loads(next((out / "ladders").glob("*.json")).read_text(encoding="utf-8"))
    pdfs = sorted(Path(result["pdf_dir"]).glob("*.pdf"))
    lines = [f"# {rec.ladder_id}: verdict {rec.verdict}", "",
             "Reasons (Java rules): " + ("; ".join(rec.reasons) or "none"), "",
             "| Field | read from the label | handed to the Java protocol | in the PDF text |", "|---|---|---|---|"]
    checks = pdf_check(sent.get("label", {}), pdfs[0]) if pdfs else []
    in_pdf = {k: ok for k, _, ok in checks}
    for key, value in label.items():
        if value is None or key in ("photo", "ean"):
            continue
        handed = sent.get("label", {}).get(key)
        lines.append(f"| {key} | {value} | {handed if handed is not None else '**missing**'} | "
                     f"{'yes' if in_pdf.get(key) else 'not searched' if key not in in_pdf else '**NO**'} |")
    lines += ["", f"PDF: {pdfs[0] if pdfs else 'none'}", f"Protocol errors: {result['errors'] or 'none'}"]
    (out / "pdf_check.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Label reading accuracy against data/label_truth.json: whole photos against upright crops.

    python tools/label_accuracy.py                      # free: barcode stage only (--no-vlm)
    python tools/label_accuracy.py --paid --max-calls 24 --photos p17 p16 p07 p08 p11 p10 p03 p01

Steps: (1) ssp/label_crop.py crops every photo; (2) the team's reader (`java -jar ... label`,
not edited) reads the whole photos and the crops into separate folders; (3) each field is
compared with the truth and counted as correct / wrong / not read.

Paid mode sends, per photo, `--runs` read requests, plus one locate request for whole photos
(crops are read with --no-locate: they are located already). The total is printed and checked
against --max-calls BEFORE anything is sent. A request the server refuses (bad key) is counted
as sent and reported.

What the table cannot show: the reader has no field for the year on the round sticker (it is
only in the free text `label_reading.inspection_marking`), so "sticker year" is searched there.
The reader's `ladder_id` is the serial or internal number, not the course's box "L3" at the top
right; "ladder id (box)" is counted correct only if the reader returns that box.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Truth type name -> the reader's enum (protocol/.../model/LadderType.java). Our reading of the names. CONFIRM
TYPE_ENUM = {"Stufen Treppenstehleiter": "STEPLADDER", "Holz-Stehleiter": "STEPLADDER",
             "Plattformtritt": "STEP_STOOL", "Dreiteilige Schiebeleiter": "EXTENSION_LADDER"}
FIELDS = ["ladder id (box)", "type", "manufacturer", "article number", "length", "steps", "sticker year",
          "next inspection year", "next inspection month", "grid empty"]


def _truth(ladder: dict, key: str):
    """(known, value). known False: the truth has no decided value, the field is not scored."""
    f = ladder.get(key)
    if f is None:
        return False, None
    if f["value"] is None and not f.get("absent_on_label"):
        return False, None
    return True, f["value"]


def _norm(s) -> str:
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def score_one(ladder: dict, out: dict, box_on_label: bool) -> dict[str, str]:
    """Field -> 'correct' | 'wrong' | 'not read' | 'empty on label, nothing returned' | 'not scored'."""
    lab, meta = out.get("label", {}), out.get("label_reading", {})
    res: dict[str, str] = {}

    def put(name, key, got, same=None):
        known, want = _truth(ladder, key)
        if not known:
            res[name] = "not scored"
        elif want is None:                       # the label shows the field is empty
            # An empty answer here cannot be told from "not read", so it is not counted as correct.
            res[name] = "empty on label, nothing returned" if got is None else "wrong"
        elif got is None:
            res[name] = "not read"
        else:
            res[name] = "correct" if (same(want, got) if same else _norm(want) == _norm(got)) else "wrong"

    if box_on_label:
        put("ladder id (box)", "ladder_id", lab.get("ladder_id"))
    else:
        res["ladder id (box)"] = "not scored"
    put("type", "type", lab.get("ladder_type"), lambda w, g: TYPE_ENUM.get(w) == g or _norm(w) == _norm(g))
    put("manufacturer", "manufacturer", lab.get("manufacturer"), lambda w, g: _norm(g) in _norm(w) or _norm(w) in _norm(g))
    put("article number", "article_number", lab.get("article_number"))
    put("length", "length_m", lab.get("length_m"), lambda w, g: abs(float(w) - float(g)) < 0.005)
    put("steps", "steps", lab.get("rungs"), lambda w, g: _norm(w) == _norm(g))
    text = " ".join(str(meta.get(k) or "") for k in ("inspection_marking", "label_text"))
    known, want = _truth(ladder, "sticker_year")
    if not known:
        res["sticker year"] = "not scored"
    elif want is None:
        res["sticker year"] = "not scored"       # "no sticker" cannot be told from "not read" in free text
    else:
        res["sticker year"] = "correct" if str(want) in text else "not read"
    put("next inspection year", "next_inspection_year", lab.get("next_inspection_year"), lambda w, g: int(w) == int(g))
    put("next inspection month", "next_inspection_month", lab.get("next_inspection_month"), lambda w, g: int(w) == int(g))
    put("grid empty", "grid_empty", lab.get("inspection_grid_empty"), lambda w, g: bool(w) == bool(g))
    return res


def table(rows: dict[str, dict[str, str]]) -> dict[str, dict[str, int]]:
    t = {f: {"correct": 0, "wrong": 0, "not read": 0, "empty on label, nothing returned": 0, "not scored": 0} for f in FIELDS}
    for r in rows.values():
        for f, v in r.items():
            t[f][v] += 1
    return t


def run_reader(jar: Path, photos: Path, out: Path, paid: bool, runs: int, locate: bool) -> str:
    if out.exists():
        shutil.rmtree(out)
    cmd = ["java", "-jar", str(jar), "label", "--photos", str(photos), "--output", str(out), "--no-learn"]
    cmd += (["--runs", str(runs)] + ([] if locate else ["--no-locate"])) if paid else ["--no-vlm"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    return p.stdout + p.stderr


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--truth", default=str(ROOT / "data/label_truth.json"))
    ap.add_argument("--photo-dir", default=str(ROOT / "data/label_photos"))
    ap.add_argument("--out", default=str(ROOT / "out/label_test/accuracy"))
    ap.add_argument("--photos", nargs="*", help="photo ids (p01..); default: every photo with a visible label")
    ap.add_argument("--paid", action="store_true", help="use the OpenAI reader; without it only barcodes are read")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--max-calls", type=int, default=0, help="paid requests this run may send")
    a = ap.parse_args()

    import cv2
    from ssp.java_protocol import find_jar
    from ssp.label_crop import best_label

    truth = json.loads(Path(a.truth).read_text(encoding="utf-8"))
    ids = a.photos or [p for p, v in truth["photos"].items() if v["label_visible"]]
    out = Path(a.out)
    full_in, crop_in = out / "in_full", out / "in_crop"
    for d in (full_in, crop_in):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    no_crop = []
    for pid in ids:
        src = Path(a.photo_dir) / truth["photos"][pid]["file"]
        shutil.copy(src, full_in / f"{pid}.jpg")
        c = best_label(cv2.imread(str(src)))
        if c is None:
            no_crop.append(pid)
        else:
            cv2.imwrite(str(crop_in / f"{pid}.jpg"), c.image, [cv2.IMWRITE_JPEG_QUALITY, 95])
    n_crop = len(ids) - len(no_crop)
    calls = (len(ids) * (a.runs + 1) + n_crop * a.runs) if a.paid else 0
    print(f"{len(ids)} photos, {n_crop} crops; paid requests this run: {calls}")
    if a.paid:
        key = os.environ.get("OPENAI_API_KEY", "")
        if len(key) < 20:
            sys.exit("OPENAI_API_KEY is not set (or is a placeholder): nothing sent.")
        if calls > a.max_calls:
            sys.exit(f"{calls} requests needed, --max-calls allows {a.max_calls}: nothing sent.")

    jar = find_jar()
    (out / "full.log").write_text(run_reader(jar, full_in, out / "out_full", a.paid, a.runs, locate=True), encoding="utf-8")
    (out / "crop.log").write_text(run_reader(jar, crop_in, out / "out_crop", a.paid, a.runs, locate=False), encoding="utf-8")

    rows = {"full": {}, "crop": {}}
    barcodes = {"full": {}, "crop": {}}
    errors = {"full": 0, "crop": 0}
    for kind in rows:
        for pid in ids:
            f = out / f"out_{kind}" / f"{pid}.json"
            if not f.exists():
                continue
            o = json.loads(f.read_text(encoding="utf-8"))
            ph = truth["photos"][pid]
            rows[kind][pid] = score_one(truth["ladders"][ph["ladder"]], o, ph["ladder_id_on_label"])
            barcodes[kind][pid] = [b["format"] + ":" + b["text"] for b in o.get("label_reading", {}).get("barcodes", [])]
            errors[kind] += bool(o.get("label_reading", {}).get("errors"))

    mode = f"paid reader, runs={a.runs}" if a.paid else "barcode stage only (--no-vlm): no field is read from text"
    lines = [f"# Label reading accuracy ({mode})", "",
             f"Photos: {' '.join(ids)}. Crops found for {n_crop} of {len(ids)}"
             + (f" (none for {' '.join(no_crop)})." if no_crop else "."),
             f"Paid requests sent: {calls}. Answers with an error: whole photos {errors['full']}, crops {errors['crop']}.", ""]
    tf, tc = table(rows["full"]), table(rows["crop"])
    E = "empty on label, nothing returned"
    if a.paid:
        lines += ["Counts per field: correct / wrong / not read / empty on the label and nothing returned "
                  "(right, but not told apart from not read).", "",
                  "| Field | whole photo | crop | not scored (truth unknown) |", "|---|---|---|---|"]
        for f in FIELDS:
            lines.append(f"| {f} | {tf[f]['correct']} / {tf[f]['wrong']} / {tf[f]['not read']} / {tf[f][E]} | "
                         f"{tc[f]['correct']} / {tc[f]['wrong']} / {tc[f]['not read']} / {tc[f][E]} | "
                         f"{tf[f]['not scored']} + {tc[f]['not scored']} |")
    else:
        lines += ["No field table: without the paid reader no text is read, so every field would be 'not read'.",
                  "Fields the barcode stage filled: " + ", ".join(
                      f"{f}: whole photo {tf[f]['correct']}, crop {tc[f]['correct']}" for f in FIELDS
                      if tf[f]['correct'] or tc[f]['correct']) + "."]
    lines += ["", "Barcodes decoded (ZXing, free):", "", "| Photo | whole photo | crop |", "|---|---|---|"]
    for pid in ids:
        lines.append(f"| {pid} | {', '.join(barcodes['full'].get(pid, [])) or '-'} | {', '.join(barcodes['crop'].get(pid, [])) or '-'} |")
    (out / "accuracy.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "rows.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

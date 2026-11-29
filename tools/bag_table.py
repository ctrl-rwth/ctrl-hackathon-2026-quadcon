#!/usr/bin/env python3
"""One table per walk-by run: ladder, id, type, sticker year, next inspection, block, verdict.

    python tools/bag_table.py out/walkby/<run> [more runs]

For every field the table says where the value comes from, or why there is none: "read", "not readable
at this range" (with the label's length in the frame and the range), "no label seen", or "not asked" in a
run without the paid checkers. It reads what the walk-by wrote (walkby.json, ladders/, label_read/) and
runs the two free readers on the saved label crop: ssp.label_grid.read_grid (month by box position) and
sticker_year. Nothing is sent anywhere. Writes <run>/table.md.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

GERMAN = {"STEPLADDER": "Stehleiter", "STEP_STOOL": "Tritt", "EXTENSION_LADDER": "Schiebeleiter", "LEANING_LADDER": "Anlegeleiter",
          "MULTIPURPOSE_LADDER": "Mehrzweckleiter", "PLATFORM_LADDER": "Podestleiter", "OTHER": "Sonstige"}


def table(run: Path) -> str:
    import cv2

    from ssp.label_grid import read_grid, sticker_year
    w = json.loads((run / "walkby.json").read_text(encoding="utf-8"))
    paid = bool(w.get("paid"))
    lines = [f"### `{run}` ({'paid checkers' if paid else 'free run: the paid checkers were not asked'})", "",
             "| Ladder | Label in the frame | Id | Type | Sticker year | Next inspection | DO NOT USE block | Verdict |", "|---|---|---|---|---|---|---|---|"]
    for e in w["ladders"]:
        folder = Path(e["folder"])
        sent_files = sorted((folder / "ladders").glob("*.json"))
        sent = json.loads(sent_files[0].read_text(encoding="utf-8")) if sent_files else {}
        lc, lr = e.get("label_crop"), (e.get("checker") or {}).get("label_reader") or {}
        vc = (e.get("checker") or {}).get("visual_checker") or {}
        where = "no label seen" if not lc else f"{lc['label_px_in_frame'][0]} px long at {lc['range_m']} m"
        too_small = f"not readable at this range ({where})" if lc else "no label seen"
        reading = lr.get("label") or {}
        crop = cv2.imread(str(folder / "photos" / lc["photo"])) if lc else None
        grid = read_grid(crop) if crop is not None else None
        year_free = sticker_year(crop) if crop is not None else (None, 0.0, "")

        if reading.get("course_id") or reading.get("id"):
            ident = f"read: {reading.get('course_id') or reading.get('id')}"
        elif lr.get("called"):
            ident = too_small
        elif lc and not lc.get("sent_to_reader"):
            ident = too_small
        else:
            ident = "no label seen" if not lc else "not asked" if not paid else too_small

        det = sent.get("detection") or {}
        if det.get("ladder_type"):
            kind = f"read: {GERMAN.get(det['ladder_type'], det['ladder_type'])}" + (f", {det.get('material', '').lower()}" if det.get("material") else "") \
                   + (" (visual checker)" if vc.get("called") and not vc.get("error") else " (our geometry)")
        else:
            kind = "not determined" + ("" if vc.get("called") else " (visual checker not asked)" if not paid else "")

        marking = ""
        read_dir = folder / "label_read"
        for f in sorted(read_dir.glob("*.json")) if read_dir.is_dir() else []:
            if f.name != "learned_ladders.json":
                marking = str(json.loads(f.read_text(encoding="utf-8")).get("label_reading", {}).get("inspection_marking") or "")
        years = re.findall(r"\b(20\d\d)\b", marking)
        if year_free[0]:
            year = f"read: {year_free[0]} (free reader)"
        elif years and lr.get("called"):
            year = f"read: {years[0]} (in the paid reader's text)"
        else:
            year = too_small if lc else "no label seen"

        if reading.get("year") or reading.get("month"):
            nxt = f"read: {reading.get('month') or '?'}/{reading.get('year') or '?'} (paid reader)"
        elif grid is not None and grid.found:
            nxt = f"read: month {grid.months[0]:02d} by box position, no year" if len(grid.months) == 1 else \
                  "read: grid empty (by box position)" if not grid.months else f"marks in boxes {grid.months}: no single month"
        else:
            nxt = too_small if lc else "no label seen"

        block = e.get("do_not_use_block") or {}
        blk = f"FOUND ({block['blocks'][0].get('face', '?')} side)" if block.get("found") else "none found"
        lines.append(f"| {e['number']} ({e.get('sightings')} sightings, nearest {e.get('nearest_m')} m) | {where} | {ident} | {kind} | {year} | {nxt} | {blk} | {e.get('verdict')} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    for arg in sys.argv[1:]:
        run = Path(arg)
        text = table(run)
        (run / "table.md").write_text(text, encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""One ladder from photos: full view (+ label photo) -> every check -> the team's German form.

    python tools/photos_to_pdf.py --full ladder.jpg --label label.jpg --out out/x
    python tools/photos_to_pdf.py --full ladder.jpg --label label.jpg --out out/x --paid --max-calls 3

What runs, in this order (the same steps as the walk-by, ssp/walkby.py, for one ladder):

  1. the team's detector (Grounding DINO, "a ladder.") on the full view: the ladder's box
  2. our tag check in that box (ssp/tag_check.py): the DO NOT USE block, by colour and shape. Free.
     A hit is a hard defect for the team's rules: NOT_OK.
  3. people in the full view are pixelated, outside the ladder's box (ssp/privacy.py)
  4. --paid: the visual checker on the ladder crop with our question (ssp/site_prompt.py): 1 request
  5. the orange label is cut out of the label photo (or of the full view) and turned upright
     (ssp/label_crop.py). Free.
  6. --paid: the team's label reader on the crop (--no-locate, 1 run): 1 request. Without a
     crop but with a label photo: on the whole photo (locate + read): 2 requests.
  7. record -> ssp/java_protocol.py -> the team's Java rules -> PDF; the PDF's text is then
     compared with what was handed over (tools/label_to_pdf.pdf_check).

Without --paid steps 4 and 6 are skipped and the form says so (checklist rows open, label not
read). --max-calls is checked before anything is sent. The ladder id of the protocol is the box
at the top right of the course label ("L3"): the team's reader does not return it as a field,
so it is taken from the reader's own transcription of the label (label_reading.label_text) when
exactly one such id is in it; otherwise the reader's id is kept.

--send lets the Java protocol send the form to Telegram; people are pixelated first, as with --paid.

Writes into --out: photos/, ladders/ (the Java input), results.json, pdf/, check.md, check.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ssp import java_protocol, label_crop, outputs, site_prompt, tag_check, visual_model  # noqa: E402
from ssp.record import LadderRecord  # noqa: E402
from tools.label_to_pdf import pdf_check  # noqa: E402

course_id = java_protocol.course_id      # the box "L3" from the reader's transcription


def java_label(photo: Path, out_dir: Path, locate: bool) -> dict:
    """The team's label command on one photo; the whole ladder JSON it wrote (label + label_reading)."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    cmd = ["java", "-jar", str(java_protocol.find_jar()), "label", "--photos", str(photo), "--output", str(out_dir),
           "--runs", "1", "--max-photos", "1", "--no-learn"] + ([] if locate else ["--no-locate"])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=os.environ.copy())
    (out_dir.parent / "label_java.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    files = sorted(out_dir.glob("*.json")) if out_dir.is_dir() else []
    if not files:
        raise RuntimeError(f"the label command wrote no result (exit {proc.returncode})")
    return json.loads(files[0].read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--full", required=True, help="photo of the whole ladder")
    ap.add_argument("--label", help="photo of the inspection label (default: the label is looked for in --full)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--paid", action="store_true")
    ap.add_argument("--send", action="store_true", help="the Java protocol sends the form to Telegram (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)")
    ap.add_argument("--max-calls", type=int, default=0)
    ap.add_argument("--today", default=dt.date.today().isoformat())
    ap.add_argument("--site", default="Test course")
    a = ap.parse_args()

    import cv2
    from PIL import Image

    missing = [v for v in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID") if a.send and not os.environ.get(v)]
    if missing:
        sys.exit(f"REFUSED: {', '.join(missing)} not set in this shell. Nothing was run.")
    out = Path(a.out)
    photos = out / "photos"
    photos.mkdir(parents=True, exist_ok=True)
    info: dict = {"full": a.full, "label": a.label, "paid": a.paid, "calls": 0}
    notes: list[str] = []
    extra_items: list[dict] = []
    record = LadderRecord(ladder_id="UNIDENTIFIED-1")

    # 1. The ladder's box.
    full_bgr = cv2.imread(a.full)
    if full_bgr is None:
        sys.exit(f"cannot read {a.full}")
    pil = Image.fromarray(cv2.cvtColor(full_bgr, cv2.COLOR_BGR2RGB))
    found = visual_model.detect_ladders(pil)
    if found:
        box, score = max(found, key=lambda bs: (bs[0][2] - bs[0][0]) * (bs[0][3] - bs[0][1]) * bs[1])
        info["team_detector"] = {"boxes": len(found), "confidence": round(float(score), 2), "box": [round(v) for v in box]}
    else:
        box = (0.0, 0.0, float(pil.width), float(pil.height))
        info["team_detector"] = {"boxes": 0, "note": "no ladder box: the whole photo is used"}
        notes.append("the detector found no ladder in the full view: the whole photo was checked")

    # 2. The DO NOT USE block.
    blocks = tag_check.find_blocks(full_bgr, box)
    info["do_not_use_block"] = {"found": bool(blocks), "blocks": [{"box": list(t.box), "face": t.face, "rail_angle_deg": t.rail_angle_deg} for t in blocks[:5]]}
    if blocks:
        cv2.imwrite(str(photos / "tag.jpg"), tag_check.upright(full_bgr, blocks[0]), [cv2.IMWRITE_JPEG_QUALITY, 95])
        info["do_not_use_block"]["row"] = java_protocol.tag_item_id()
        extra_items.append(tag_check.java_item(blocks, "tag.jpg", item_id=java_protocol.tag_item_id()))

    # 3. People pixelated outside the ladder's box, then the crop the checker looks at.
    shown = full_bgr
    if a.paid or a.send:                 # the picture leaves the laptop: people first
        from ssp.privacy import PersonDetector
        rgb, seen = PersonDetector().anonymise(cv2.cvtColor(full_bgr, cv2.COLOR_BGR2RGB), keep=[tuple(box)])
        shown = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        info["people_pixelated"] = bool(seen)
    cv2.imwrite(str(photos / "full.jpg"), shown, [cv2.IMWRITE_JPEG_QUALITY, 92])
    crop = visual_model.crop_ladder(Image.fromarray(cv2.cvtColor(shown, cv2.COLOR_BGR2RGB)), box)
    crop.save(photos / "crop.jpg", quality=92)

    # 5. The label crop (before the paid steps, to know how many requests are needed).
    label_src = cv2.imread(a.label) if a.label else full_bgr
    lab = label_crop.best_label(label_src) if label_src is not None else None
    label_photo, locate = None, False
    read_label = True
    if lab is not None:
        from ssp.walkby import MIN_LABEL_READ_PX
        cv2.imwrite(str(photos / "label.jpg"), lab.image, [cv2.IMWRITE_JPEG_QUALITY, 95])
        label_photo = "label.jpg"
        read_label = lab.long_px >= MIN_LABEL_READ_PX
        info["label_crop"] = {"label_px_in_photo": [round(lab.long_px), round(lab.short_px)], "from": a.label or a.full,
                              "sent_to_reader": read_label}
        if not read_label:
            notes.append(f"inspection label seen only {lab.long_px:.0f} px long (under {MIN_LABEL_READ_PX} px): not read")
    elif a.label:
        shutil.copyfile(a.label, photos / "label.jpg")
        label_photo, locate = "label.jpg", True
        info["label_crop"] = None
        notes.append("no orange label found by the cropper: the whole label photo went to the reader")
    else:
        info["label_crop"] = None
        notes.append("no orange inspection label found in the photo: the label was not read")

    need = (1 + (0 if label_photo is None or not read_label else 2 if locate else 1)) if a.paid else 0
    if a.paid and need > a.max_calls:
        sys.exit(f"{need} requests needed, --max-calls allows {a.max_calls}: nothing sent.")
    if a.paid and len(os.environ.get("OPENAI_API_KEY", "")) < 20:
        sys.exit("OPENAI_API_KEY is not set (or is a placeholder): nothing sent.")

    label_extra: dict = {}
    if a.paid:
        # 4. The visual checker, our question.
        from ssp import openai_budget
        from ssp.items import normalise
        from tools.enrich_ladder import fill_record
        openai_budget.OPENAI_REQUEST_CAP = a.max_calls
        try:
            result, usage = site_prompt.analyze_ladder_site(crop)
            info["calls"] += 1
            (out / "checker_answer.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
            fill_record(record, result, "crop.jpg")
            normalise(record)
            finding, conf, remark = site_prompt.out_of_use_tag(result)
            info["visual_checker"] = {"prompt": site_prompt.VERSION, "items_answered": len(result.get("items", [])), "usage": usage,
                                      "out_of_use_tag": {"finding": finding, "confidence": conf, "remark": remark}}
            if finding == "DEFECT":
                if extra_items:      # colour and model agree: the model's words go into the remark
                    extra_items[0] = tag_check.java_item(blocks, "tag.jpg", words=remark, item_id=java_protocol.tag_item_id())
                else:                # the model alone is a doubt, not a defect (ssp/walkby.py says why)
                    notes.append(f"the visual checker reports an out-of-use tag (\"{remark[:80]}\") where the colour check "
                                 "found no block: not counted as a defect, look at the ladder")
        except Exception as e:
            info["calls"] += 1
            info["visual_checker"] = {"error": f"{type(e).__name__}: {e}"[:300]}
            notes.append(f"the visual checker failed: {type(e).__name__}: {e}"[:200])
        # 6. The label reader.
        if label_photo and read_label:
            try:
                doc = java_label(photos / label_photo, out / "label_read", locate)
                info["calls"] += 2 if locate else 1
                label, reading_meta = doc.get("label", {}), doc.get("label_reading", {})
                label_extra.update({k: v for k, v in label.items() if v is not None})
                reading = java_protocol.label_json_to_reading(label, label_photo)
                record.sticker = reading.sticker
                record.sticker.evidence = [label_photo]
                box_id = course_id(reading_meta.get("label_text"))
                record.inventory_number = box_id or reading.inventory_number
                if record.inventory_number:
                    record.ladder_id = record.inventory_number
                for name in ("manufacturer", "article_number", "material", "rung_count", "length_m"):
                    if getattr(reading, name) is not None:
                        setattr(record, name, getattr(reading, name))
                if reading.ladder_type and record.ladder_type == "unknown":
                    record.ladder_type = reading.ladder_type
                info["label_reader"] = {"course_id_from_transcription": box_id, "reader_id": reading.inventory_number,
                                        "fields": {k: v for k, v in label.items() if v is not None and k != "photo"},
                                        "inspection_marking": reading_meta.get("inspection_marking"),
                                        "errors": reading_meta.get("errors"), "corrections": reading_meta.get("corrections")}
            except Exception as e:
                info["label_reader"] = {"error": f"{type(e).__name__}: {e}"[:300]}
                notes.append(f"the label reader failed: {type(e).__name__}: {e}"[:200])
    else:
        notes.append("dry run: the two paid checkers were not asked (checklist rows open, label not read)")

    # 7. The team's rules and form.
    record.photos = [n for n in ("full.jpg", label_photo) if n]
    result = outputs.write_all([record], out, dt.date.fromisoformat(a.today), site=a.site, photo_dir="photos", telegram=a.send,
                               notes=[notes], label_extras=[label_extra or None], extra_items=[extra_items or None])
    info["telegram"] = ("not sent (no --send)" if not a.send else
                        "ok" if result["exit"] == 0 and not any("elegram" in e for e in result["errors"]) else
                        f"FAILED (exit {result['exit']}): " + "; ".join(e for e in result["errors"] if "elegram" in e)[:300])
    sent = json.loads(next((out / "ladders").glob("*.json")).read_text(encoding="utf-8"))
    pdfs = sorted(Path(result["pdf_dir"]).glob("*.pdf"))
    checks = pdf_check(sent.get("label", {}), pdfs[0]) if pdfs else []
    by_finding: dict[str, list[str]] = {}
    for item in sent.get("items", []):
        by_finding.setdefault(item["finding"], []).append(item["id"])
    info.update(verdict=record.verdict, ladder_id=record.ladder_id, reasons=record.reasons, pdf=str(pdfs[0]) if pdfs else None,
                items_sent={k: sorted(v) for k, v in by_finding.items()}, protocol_errors=result["errors"],
                label_fields_in_pdf={k: ok for k, _, ok in checks})
    (out / "check.json").write_text(json.dumps(info, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    lines = [f"# {record.ladder_id}: {record.verdict}", "", f"Photos: full view `{a.full}`, label `{a.label or '(looked for in the full view)'}`",
             f"Paid requests: {info['calls']}. Team detector: {info['team_detector']}",
             f"DO NOT USE block (colour and shape): {'FOUND ' + str([b['face'] for b in info['do_not_use_block']['blocks']]) if blocks else 'not found'}"
             + (f"; model: {info.get('visual_checker', {}).get('out_of_use_tag')}" if a.paid else ""),
             "", "Reasons for the verdict (Java rules):"] + [f"- {r}" for r in record.reasons or ["none"]]
    lines += ["", "Checklist rows handed to the Java rules: " + ("; ".join(f"{k}: {len(v)}" for k, v in sorted(by_finding.items())) or "none"),
              "", "| Label field | handed to the Java protocol | in the PDF text |", "|---|---|---|"]
    for k, v, ok in checks:
        lines.append(f"| {k} | {v} | {'yes' if ok else '**NO**'} |")
    if not checks:
        lines.append("| (no label field) | | |")
    lines += ["", f"PDF: {info['pdf']}", f"Telegram: {info['telegram']}"]
    (out / "check.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

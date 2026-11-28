#!/usr/bin/env python3
"""Fill the patrol's ladder JSON with the visual model from main and generate the protocol."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ssp import checklist, java_protocol, outputs, visual_model
from ssp.patrol import Patrol
from ssp.record import DEFECT, NOT_ASSESSED, OK, UNCERTAIN, UNKNOWN, Check, LadderRecord, load_records

PROFILE_FIELDS = {
    "ladder_type": java_protocol.JAVA_TO_TYPE,
    "material": java_protocol.JAVA_TO_MATERIAL,
    "tread_type": {value: key for key, value in java_protocol.TREAD_TO_JAVA.items()},
    "has_wheels": None,
    "has_accessories": None,
}
FINDINGS = {"OK": OK, "DEFECT": DEFECT, "UNCLEAR": UNCERTAIN}
MIN_PROFILE_CONFIDENCE = 0.8


def confidence(value):
    return float(value) if type(value) in (int, float) and 0 <= value <= 1 else None


def fill_record(record: LadderRecord, result: dict, photo: str) -> None:
    """Merge one visual look. Existing label, geometry and definite checks supply their own evidence."""
    classification = result.get("classification")
    findings = result.get("items")
    if not isinstance(classification, dict) or not isinstance(findings, list) or not findings:
        raise ValueError("Inspection JSON needs a classification object and a non-empty items list")

    look = {}
    seen = set()
    for entry in findings:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            raise ValueError("Inspection items need a string id")
        item_id = entry["id"]
        if item_id not in visual_model.VISUAL_ITEMS:
            continue
        if item_id in seen:
            raise ValueError(f"Duplicate visual finding for {item_id}")
        seen.add(item_id)
        finding = entry.get("finding")
        status = FINDINGS.get(finding) if isinstance(finding, str) else None
        if status is None:
            continue
        conf = confidence(entry.get("confidence"))
        detail = [entry.get("remark"), entry.get("requested_view")]
        note = " | ".join(part.strip() for part in detail if isinstance(part, str) and part.strip())
        if conf is None:
            status = UNCERTAIN
        look[item_id] = Check(status, note, conf, [photo], "vlm")
    if not look:
        raise ValueError("Inspection JSON has no supported visual findings")

    defects = [item for item in checklist.ITEMS
               if item.id in record.items and record.items[item.id].status == DEFECT]
    defects.extend(checklist.ITEM_BY_ID[item_id] for item_id, check in look.items()
                   if check.status == DEFECT and item_id in checklist.ITEM_BY_ID)
    for field, values in PROFILE_FIELDS.items():
        observation = classification.get(field)
        if not isinstance(observation, dict) or (confidence(observation.get("confidence")) or 0) < MIN_PROFILE_CONFIDENCE:
            continue
        raw = observation.get("value")
        if values is None:
            value = raw if type(raw) is bool else None
        else:
            value = values.get(raw) if isinstance(raw, str) else None
        previous = getattr(record, field)
        if value is None or previous not in (None, UNKNOWN):
            continue
        setattr(record, field, value)
        if any(checklist.applicability(item, record.ladder_type, record.material, record.has_wheels,
                                       record.has_accessories) == checklist.NOT_APPLICABLE for item in defects):
            setattr(record, field, previous)

    for item_id, check in Patrol.fuse_items([look]).items():
        previous = record.items.get(item_id, Check())
        if previous.status in (NOT_ASSESSED, UNCERTAIN):
            # Keep an independently recorded doubt unless this image actually reports a defect.
            if previous.status == NOT_ASSESSED or check.status == DEFECT or not previous.evidence:
                record.items[item_id] = check
        elif previous.status == OK and check.status == DEFECT:
            record.items[item_id] = Check(DEFECT, f"Visual finding conflicts with earlier OK. {check.note}",
                                          check.confidence, list(dict.fromkeys([photo, *previous.evidence])), "vlm")
    if photo not in record.photos:
        record.photos.append(photo)


def prior_notes(path: Path, records: list[LadderRecord]) -> list[list[str]]:
    """Keep explicit review notes from the original Java inputs when regenerating the protocol."""
    notes = []
    for index, record in enumerate(records, 1):
        name = f"{index:03d}_{java_protocol._safe(record.ladder_id)}.json"
        source = path.parent / "ladders" / name
        if source.is_file():
            doc = json.loads(source.read_text(encoding="utf-8"))
            notes.append(list(doc.get("perception_notes", [])))
        elif record.verdict in {"PLEASE_CHECK", "NOT_OK"}:
            notes.append(["Vorherige Prüfung erfordert Nachkontrolle."])
        else:
            notes.append([])
    return notes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--image", type=Path, help="Camera frame with exactly one ladder for Grounding DINO")
    source.add_argument("--crop", type=Path, help="Image already cropped to the ladder being inspected")
    parser.add_argument("--inspection", type=Path, help="Saved upstream *_inspection.json or raw model JSON, with --crop")
    parser.add_argument("--records", type=Path, help="Existing patrol records.json to enrich")
    parser.add_argument("--ladder-id", help="Unique ID to enrich, or to assign when generating a new record")
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    parser.add_argument("--date", type=dt.date.fromisoformat, help="Inspection date YYYY-MM-DD")
    parser.add_argument("--site", help="Site name for the protocol")
    parser.add_argument("--no-pdf", action="store_true")
    args = parser.parse_args()
    if args.inspection and not args.crop:
        parser.error("--inspection requires the corresponding --crop")
    if args.records and not args.ladder_id:
        parser.error("--records requires --ladder-id")
    if args.out.exists():
        parser.error("--out must be a new directory")
    original_photos = args.records.parent / "photos" if args.records else None
    if original_photos and args.out.resolve().is_relative_to(original_photos.resolve()):
        parser.error("--out must be outside the input photo directory")

    try:
        from PIL import Image, ImageOps

        java_protocol.find_jar()
        image_path = args.image or args.crop
        if args.records:
            records = load_records(str(args.records))
            matches = [record for record in records if record.ladder_id == args.ladder_id]
            if len(matches) != 1:
                raise ValueError(f"Expected one record with ladder_id {args.ladder_id!r}, found {len(matches)}")
            record = matches[0]
        else:
            record = LadderRecord(args.ladder_id or image_path.stem)
            records = [record]
        dates = {r.inspected_on for r in records if r.inspected_on}
        if not args.date and len(dates) > 1:
            raise ValueError("Records contain multiple inspection dates; specify --date")
        day = args.date or (dt.date.fromisoformat(dates.pop()) if dates else dt.date.today())
        notes = prior_notes(args.records, records) if args.records else None

        saved = None
        detection = None
        usage = None
        with Image.open(image_path) as original:
            crop = ImageOps.exif_transpose(original).convert("RGB")
        if args.image:
            detections = visual_model.detect_ladders(crop)
            if len(detections) != 1:
                raise ValueError(f"Found {len(detections)} ladders; use --crop to select the intended ladder")
            box, score = detections[0]
            detection = {"model": visual_model.MODEL_ID, "box_xyxy": box, "confidence": score}
            crop = visual_model.crop_ladder(crop, box)
        if args.inspection:
            saved = json.loads(args.inspection.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                raise ValueError("Inspection file must contain a JSON object")
        if saved is not None:
            result = saved.get("inspection", saved)
        else:
            result, usage = visual_model.analyze_ladder(crop)
        if not isinstance(result, dict):
            raise ValueError("Inspection must contain a JSON object")
        evidence = f"visual_{image_path.stem}.jpg"
        photos = args.out / "photos"
        suffix = 1
        while original_photos and (original_photos / evidence).exists():
            evidence = f"visual_{image_path.stem}_{suffix}.jpg"
            suffix += 1
        fill_record(record, result, evidence)
        if original_photos and original_photos.is_dir():
            shutil.copytree(original_photos, photos)
        else:
            photos.mkdir(parents=True)
        crop.save(photos / evidence, quality=90)
        trace = {"ladder_id": record.ladder_id, "image": image_path.name, "crop": f"photos/{evidence}",
                 "detection": detection, "inspection": result}
        if saved is not None:
            trace["imported_report"] = args.inspection.name
            trace["source_report"] = saved
        else:
            trace["inspection_model"] = visual_model.INSPECTION_MODEL
            trace["prompt_version"] = visual_model.INSPECTION_PROMPT_VERSION
            trace["usage"] = usage
        (args.out / "visual_inspection.json").write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")

        export = outputs.write_all(records, args.out, day, site=args.site or record.location or "",
                                   pdf=not args.no_pdf, notes=notes)
    except (ImportError, OSError, ValueError, java_protocol.JavaProtocolError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    print(f"{record.ladder_id}: {record.verdict} · {export['records']}")
    if usage:
        cached = usage.get("input_tokens_details", {}).get("cached_tokens", 0)
        print(f"API tokens: {usage['input_tokens']} input ({cached} cached), "
              f"{usage['output_tokens']} output, {usage['total_tokens']} total")
    for message in export["errors"]:
        print(message, file=sys.stderr)
    return int(bool(export["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())

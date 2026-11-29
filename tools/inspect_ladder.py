#!/usr/bin/env python3
"""One ladder, start to finish: label photo + ladder photos -> one ladder JSON -> Java protocol.

    label photo   --> Java label reader (barcode + VLM)     --> "label" block   --+
    ladder photos --> Grounding DINO: crop to the ladder                            |
                  --> tag model ("do not use" tag)          --> "out_of_service_tag" +--> ladders/001_<id>.json
                  --> visual model (runs), skipped if tagged --> "detection",       |         |
                                                                 "items"          --+         v
                                                 Java protocol: protocol.csv, results.json, pdf/, Telegram

A ladder tagged "do not use" (ssp/tag_detector.py) is NOT_OK and is not inspected for damage:
no request to the visual model is sent for it.

Example:
    .venv/bin/python tools/inspect_ladder.py --label plakette.jpg \
        --photos vorne.jpg seite.jpg --out ~/Desktop/testlauf/komplett1 [--telegram]

Python only collects observations. The verdict comes from the Java rules, as everywhere else.
Needs OPENAI_API_KEY; --telegram needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ssp import java_protocol  # noqa: E402

# Java's names for the "detection" block, from the visual model's classification.
DETECTION_FIELDS = ("ladder_type", "material", "tread_type")
DETECTION_FLAGS = ("has_wheels", "has_accessories")
MIN_FLAG_CONFIDENCE = 0.8      # same threshold as the Java rules (--min-confidence). CONFIRM
MAX_VISUAL_REQUESTS = 20       # cost guard for one ladder: photos x runs. CONFIRM
MAX_PARALLEL = 5               # label reader + up to 4 photos at the same time
BLUR_BLOCKS_PER_LONG_SIDE = 60  # pixelation block = long side / 60 (95 px on a 5712 px photo). CONFIRM


# ---------------------------------------------------------------------------- label

def read_label(photo: Path, work: Path, runs: int, model: str | None, timeout_s: int = 600) -> dict:
    """Run the Java label command on one photo. Returns its ladder JSON (with the "label" block)."""
    jar = java_protocol.find_jar()
    inbox = work / "label_input"
    inbox.mkdir(parents=True)
    shutil.copy2(photo, inbox / photo.name)
    out = work / "label"
    cmd = ["java", "-jar", str(jar), "label", "--photos", str(inbox), "--output", str(out), "--runs", str(runs)]
    if model:
        cmd += ["--model", model]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, env=os.environ.copy())
    (work / "label.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    files = sorted(out.glob("*.json")) if out.is_dir() else []
    if proc.returncode == 1 or not files:
        raise ValueError(f"Plakette nicht gelesen (Exit {proc.returncode}), siehe {work / 'label.log'}")
    return json.loads(files[0].read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------- visual model

_people = None


def blur_people(image):
    """People in the photo are pixelated before anything is saved or sent (ssp/privacy.py).
    Returns (image, number of people found)."""
    global _people
    import numpy as np
    from PIL import Image

    from ssp.privacy import PersonDetector, blur_regions
    if _people is None:
        _people = PersonDetector()
    rgb = np.asarray(image)
    boxes = _people.boxes(rgb)
    # Blocks scale with the photo: 24 px (the patrol's value) left a face half recognisable on a
    # 5712 px phone photo (28 Nov). CONFIRM
    block = max(24, round(max(image.size) / BLUR_BLOCKS_PER_LONG_SIDE))
    return (Image.fromarray(blur_regions(rgb, boxes, block_px=block)), len(boxes)) if boxes else (image, 0)


def crop_photo(path: Path, crops: Path, detect: bool = True, detector=None, blur=None) -> tuple:
    """Find the ladder in one photo and crop it. Returns (crop image, trace dict without inspection).
    blur: image -> (image, people found), applied first; None = no blurring."""
    from PIL import Image, ImageOps

    from ssp import visual_model
    detector = detector or visual_model.detect_ladders
    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
    people = 0
    if blur is not None:
        image, people = blur(image)
    note, detection = None, None
    crop = image
    if detect:
        found = detector(image)
        if not found:
            note = "Keine Leiter erkannt, ganzes Foto geprüft"
        else:
            box, score = max(found, key=lambda bs: bs[1])
            if len(found) > 1:
                note = f"{len(found)} Leitern erkannt, die sicherste ({score:.2f}) geprüft"
            detection = {"model": visual_model.MODEL_ID, "box_xyxy": box, "confidence": score}
            crop = visual_model.crop_ladder(image, box)
    crops.mkdir(parents=True, exist_ok=True)
    crop_path = crops / f"visual_{path.stem}.jpg"
    n = 1
    while crop_path.exists():
        n += 1
        crop_path = crops / f"visual_{path.stem}_{n}.jpg"
    crop.save(crop_path, quality=90)
    return crop, {"image": str(path), "crop": str(crop_path), "detection": detection, "note": note,
                  "people_blurred": people}


def look_for_tag(crop, trace: dict, check=None) -> dict:
    """Judy's tag model on the crop; the result goes into trace["tag"] and is returned."""
    from ssp import tag_detector
    check = check or tag_detector.check
    crop_path = Path(trace["crop"])
    trace["tag"] = check(crop, crop_path.with_name(crop_path.stem.replace("visual_", "tag_", 1) + ".jpg"))
    return trace["tag"]


def analyze_crop(crop, trace: dict, analyze=None) -> dict:
    """Ask the visual model about the crop; fills trace["inspection"]."""
    from ssp import visual_model
    analyze = analyze or visual_model.analyze_ladder
    result, usage = analyze(crop)
    trace.update(model=visual_model.INSPECTION_MODEL, prompt_version=visual_model.INSPECTION_PROMPT_VERSION,
                 inspection=result, usage=usage)
    return trace


def inspect_photo(path: Path, crops: Path, detect: bool = True, analyze=None, detector=None) -> dict:
    """Find the ladder in one photo, crop it and ask the visual model. Returns a trace dict."""
    crop, trace = crop_photo(path, crops, detect, detector)
    return analyze_crop(crop, trace, analyze)


def tag_block(tags: list[dict]) -> dict | None:
    """The strongest tag score over all photos, with its photo. None if no photo was looked at."""
    if not tags:
        return None
    best = max(tags, key=lambda t: t["confidence"])
    return {"confidence": best["confidence"], "photo": best["photo"]}


# ---------------------------------------------------------------------------- merge

def detection_block(looks: list[dict]) -> dict:
    """Ladder-level facts that every photo agrees on (a photo that says nothing does not object)."""
    block = {}
    classes = [look["inspection"].get("classification") or {} for look in looks]
    for name in DETECTION_FIELDS:
        seen = [c[name] for c in classes if isinstance(c.get(name), dict) and c[name].get("value") is not None]
        if seen and len({s["value"] for s in seen}) == 1:
            block[name] = seen[0]["value"]
            block[f"{name}_confidence"] = min(float(s.get("confidence") or 0.0) for s in seen)
    for name in DETECTION_FLAGS:
        seen = [c[name] for c in classes if isinstance(c.get(name), dict) and c[name].get("value") is not None]
        if seen and len({s["value"] for s in seen}) == 1 \
                and min(float(s.get("confidence") or 0.0) for s in seen) >= MIN_FLAG_CONFIDENCE:
            block[name] = seen[0]["value"]
    return block


def items_block(looks: list[dict]) -> list[dict]:
    """One observation per item and photo; Java combines them (a defect in any photo wins)."""
    out = []
    for look in looks:
        for entry in look["inspection"].get("items") or []:
            if entry.get("finding") not in ("OK", "DEFECT", "UNCLEAR"):
                continue                      # NOT_APPLICABLE: the Java type rules decide that
            item = {"id": entry["id"], "finding": entry["finding"], "photo": look["crop"]}
            if entry.get("confidence") is not None:
                item["confidence"] = entry["confidence"]
            remark = entry.get("remark") or entry.get("requested_view")
            if remark:
                item["remark"] = remark
            out.append(item)
    return out


def ladder_json(label_doc: dict | None, looks: list[dict], inspected_at: dt.datetime,
                tag: dict | None = None, overview: str | None = None) -> dict:
    """looks: traces with an "inspection" (empty if the damage check was skipped).
    tag: tag_block(); overview: photo for the form if there are no looks."""
    doc = dict(label_doc) if label_doc else {"schema_version": 1}
    doc["schema_version"] = 1
    doc["inspected_at"] = inspected_at.isoformat(timespec="seconds")
    if overview:
        doc.setdefault("photo_overview", overview)
    if tag is not None:
        doc["out_of_service_tag"] = tag
    if looks:
        doc.setdefault("photo_overview", looks[0]["crop"])
        detection = detection_block(looks)
        if detection:
            doc["detection"] = detection
        doc["items"] = items_block(looks)
    return doc


# ---------------------------------------------------------------------------- protocol

def run_java(ladders: Path, out: Path, today: dt.date, location: str, pdf: bool, telegram: bool) -> subprocess.CompletedProcess:
    cmd = ["java", "-jar", str(java_protocol.find_jar()), "--input", str(ladders), "--output", str(out),
           "--today", today.isoformat()]
    if location:
        cmd += ["--location", location]
    if not pdf:
        cmd.append("--no-pdf")
    if telegram:
        cmd.append("--telegram")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900, env=os.environ.copy())
    (out / "protocol_java.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    return proc


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", type=Path, help="photo of the label / inspection sticker")
    p.add_argument("--photos", type=Path, nargs="*", default=[], help="photos of the whole ladder (1 or more)")
    p.add_argument("--out", type=Path, required=True, help="new output directory")
    p.add_argument("--ladder-id", default="ladder", help="file name if the label gives no ID")
    p.add_argument("--date", type=dt.date.fromisoformat, default=None, help="inspection date YYYY-MM-DD (default today)")
    p.add_argument("--site", default="", help="location on the protocol")
    p.add_argument("--label-runs", type=int, default=3, help="independent reads of the label (default 3)")
    p.add_argument("--visual-runs", type=int, default=None, help="independent looks per photo (default SSP_VISUAL_RUNS or 2)")
    p.add_argument("--model", help="model for the label reader (default: the Java default)")
    p.add_argument("--no-detect", action="store_true", help="photos are already cropped to the ladder")
    p.add_argument("--no-blur", action="store_true", help="do not pixelate people in the photos")
    p.add_argument("--no-tag", action="store_true",
                   help="do not look for a \"do not use\" tag (item A1 stays open: never OK)")
    p.add_argument("--no-pdf", action="store_true")
    p.add_argument("--telegram", action="store_true", help="send the result to Telegram")
    a = p.parse_args(argv)
    if not a.label and not a.photos:
        p.error("give --label and/or --photos")
    for path in [a.label, *a.photos]:
        if path and not path.is_file():
            p.error(f"file not found: {path}")
    if a.out.exists():
        p.error("--out must be a new directory")
    if a.telegram and not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        p.error("--telegram needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in the environment")

    # One look per photo and run is one request (the label reader runs in Java and is not counted
    # here). The cap of openai_budget (10, for a whole patrol) is set to what this ladder needs.
    from ssp import openai_budget, visual_model
    runs = a.visual_runs or visual_model.RUNS
    need = len(a.photos) * runs
    if need > MAX_VISUAL_REQUESTS:
        p.error(f"{len(a.photos)} photos x {runs} runs = {need} requests, more than {MAX_VISUAL_REQUESTS}: "
                f"fewer photos or --visual-runs")
    openai_budget.OPENAI_REQUEST_CAP = max(openai_budget.OPENAI_REQUEST_CAP, need)

    out = a.out.expanduser().resolve()
    work = out / "work"
    work.mkdir(parents=True)
    today = a.date or dt.date.today()
    try:
        # The label reader (a Java process) and the visual model (OpenAI) run at the same time, and
        # the photos are looked at in parallel: about half the wall time, same requests and results.
        from concurrent.futures import ThreadPoolExecutor
        pool = ThreadPoolExecutor(max_workers=MAX_PARALLEL)
        label_job = None
        if a.label:
            print(f"Plakette lesen: {a.label.name} ...", flush=True)
            label_photo = a.label.resolve()
            if not a.no_blur:
                from PIL import Image, ImageOps
                with Image.open(label_photo) as original:
                    image, people = blur_people(ImageOps.exif_transpose(original).convert("RGB"))
                if people:
                    print(f"  {people} Person(en) auf dem Plakettenfoto verpixelt", flush=True)
                    label_photo = work / f"{a.label.stem}_verpixelt.jpg"
                    image.save(label_photo, quality=95)
            label_job = pool.submit(read_label, label_photo, work, a.label_runs, a.model)
        from ssp import tag_detector, visual_model
        crops = []
        for photo in a.photos:
            print(f"Leiter suchen: {photo.name} ...", flush=True)
            crop, trace = crop_photo(photo.resolve(), out / "photos", detect=not a.no_detect,
                                     blur=None if a.no_blur else blur_people)
            if trace["people_blurred"]:
                print(f"  {trace['people_blurred']} Person(en) verpixelt", flush=True)
            if not a.no_tag:
                t = look_for_tag(crop, trace)
                print(f"  „Nicht benutzen“-Schild: stärkster Treffer {t['confidence']:.2f}"
                      + (" -> gesperrt" if tag_detector.tagged(t["confidence"]) else ""), flush=True)
            crops.append((crop, trace))
        tag = None if a.no_tag else tag_block([trace["tag"] for _, trace in crops])
        looks = []
        if tag is not None and tag_detector.tagged(tag["confidence"]):
            print("Leiter ist bereits als „Nicht benutzen“ gekennzeichnet: Schadensprüfung entfällt.", flush=True)
        else:
            print(f"Leiter prüfen: {len(crops)} Fotos parallel ...", flush=True)
            jobs = [pool.submit(analyze_crop, crop, trace,
                                lambda c: visual_model.analyze_ladder(c, runs=a.visual_runs))
                    for crop, trace in crops]
            for job in jobs:                       # in photo order, whatever finished first
                look = job.result()
                looks.append(look)
                findings = [i["finding"] for i in look["inspection"]["items"]]
                print(f"  {Path(look['image']).name}: {findings.count('DEFECT')} Mängel, "
                      f"{findings.count('UNCLEAR')} unklar, {findings.count('OK')} OK"
                      + (f" ({look['note']})" if look["note"] else ""), flush=True)
        label_doc = None
        if label_job is not None:
            label_doc = label_job.result()
            lab = label_doc.get("label", {})
            print(f"Plakette: ID {lab.get('ladder_id_barcode') or lab.get('ladder_id')}, nächste Prüfung "
                  f"{lab.get('next_inspection_month')}/{lab.get('next_inspection_year')}, "
                  f"Konfidenz {lab.get('confidence')}", flush=True)
        pool.shutdown()
        (work / "visual.json").write_text(json.dumps([t for _, t in crops], indent=2, ensure_ascii=False),
                                          encoding="utf-8")

        when = dt.datetime.combine(today, dt.datetime.now().time()).astimezone()
        doc = ladder_json(label_doc, looks, when, tag=tag, overview=crops[0][1]["crop"] if crops else None)
        lab = doc.get("label", {})
        name = java_protocol._safe(lab.get("ladder_id_barcode") or lab.get("ladder_id") or a.ladder_id)
        ladders = out / "ladders"
        ladders.mkdir()
        (ladders / f"001_{name}.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")

        proc = run_java(ladders, out, today, a.site, not a.no_pdf, a.telegram)
        if proc.returncode == 1 or not (out / "results.json").is_file():
            raise ValueError(f"Java-Protokoll fehlgeschlagen (Exit {proc.returncode}), siehe {out / 'protocol_java.log'}")
    except (ImportError, OSError, ValueError, RuntimeError, subprocess.TimeoutExpired,
            java_protocol.JavaProtocolError) as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1

    result = json.loads((out / "results.json").read_text(encoding="utf-8"))["ladders"][0]
    print(f"\nErgebnis {result['ladder_id']}: {result['verdict']} – {result['verdict_text']}"
          + (" (bereits gesperrt)" if result.get("out_of_service") else ""))
    for r in result["reasons"]:
        print(f"  Mangel:  {r['text']}")
    for r in result["open_items"][:8]:
        print(f"  Prüfen:  {r['text']}")
    if len(result["open_items"]) > 8:
        print(f"  ... und {len(result['open_items']) - 8} weitere offene Punkte")
    for issue in result.get("issues", []):
        print(f"  Hinweis: {issue}")
    print(f"\nCSV {out / 'protocol.csv'}\nPDF {out / 'pdf'}")
    if proc.returncode == 3:
        print("Telegram: Senden fehlgeschlagen, siehe protocol_java.log", file=sys.stderr)
    elif a.telegram:
        print("Telegram: gesendet")
    return proc.returncode          # 0 ok, 2 a PDF failed, 3 Telegram failed (CSV complete in both)


if __name__ == "__main__":
    raise SystemExit(main())

"""The team's visual model on the records of a patrol: one photo per ladder, one request each.

    photo of a track  ->  crop to the ladder's box  ->  ssp.tag_detector (local, "do not use" tag)
                      ->  ssp.visual_model.analyze_ladder (OpenAI), unless the ladder is tagged
                      ->  tools.enrich_ladder.fill_record  ->  the record's items

Used by tools/run_patrol.py (--vision on, --dry-vision) between the records and the protocol.

Which photo: the track's evidence photo by the rule of ssp.tracker.pick_evidence: only boxes
that lie whole in the picture (5 px margin), the largest, and of the largest the sharpest
(variance of the Laplacian of the grey box); if no photo shows the ladder whole, the same
among those cut off on the fewest sides. Fails when a noisy picture scores as sharp: the
Laplacian does not tell noise from detail.

The photo sent is the one saved as evidence, so people in it are blurred already if the patrol
was given an anonymiser. A ladder that was not looked at, for whatever reason, gets a note; a
note makes it at least PLEASE_CHECK in the protocol."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from ssp import openai_budget, tag_detector, visual_model
from ssp.items import normalise
from ssp.record import LadderRecord
from ssp.patrol import LEANING_FAMILY, Patrol
from ssp.record import Angle
from ssp.tracker import Track, pick_evidence



@dataclass
class Choice:
    ladder_id: str
    photo: str | None            # file in photos/, None = the track has no saved photo
    box: tuple | None = None     # x0, y0, x1, y1 in that photo
    range_m: float | None = None
    sharpness: float | None = None       # variance of the Laplacian inside the box
    candidates: int = 0
    crop: str | None = None      # file in photos/ of what is (or would be) sent
    sent: bool = False
    outcome: str = ""
    usage: dict | None = None
    tag_confidence: float | None = None  # strongest "do not use" tag box in the crop, None = not looked


def sharpness(grey) -> float:
    import cv2
    return float(cv2.Laplacian(grey, cv2.CV_64F).var())


def best_photo(track: Track, photo_dir: Path, ladder_id: str = "") -> Choice:
    """The evidence photo of this track among the photos the patrol saved: the rule of
    ssp.tracker (whole boxes only, the largest, of the largest the sharpest). If no saved photo
    shows the ladder whole, the same rule over those cut off on the fewest sides."""
    import cv2
    seen = [s for s in track.sightings if (photo_dir / f"{s.frame}.jpg").is_file()]
    choice = Choice(ladder_id, None, candidates=len(seen))
    rated = []
    for s in seen:
        whole, sharp, cut = s.whole, s.sharpness, s.cut_sides
        if whole is None or sharp is None:                 # a sighting that was not rated when it was made
            image = cv2.imread(str(photo_dir / f"{s.frame}.jpg"))
            if image is None:
                continue
            whole, sharp, cut = Patrol.box_quality(cv2.cvtColor(image, cv2.COLOR_BGR2RGB), s.box)
        rated.append((0 if whole else (cut or 1), ((s.box[2] - s.box[0]) * (s.box[3] - s.box[1]), sharp or 0.0, (s, sharp))))
    if rated:
        fewest = min(c for c, _ in rated)
        s, sharp = pick_evidence([c for cut, c in rated if cut == fewest])
        choice.photo, choice.box, choice.range_m = f"{s.frame}.jpg", tuple(round(float(v), 1) for v in s.box), s.range_m
        choice.sharpness = None if sharp is None else round(sharp, 1)
    return choice


def look_for_tag(record: LadderRecord, crop, photo_dir: Path, name: str, c: Choice, check=None) -> bool:
    """Judy's tag model on the crop (local, no request). Fills the record's tag fields.
    Returns True if the ladder is tagged: the visual model is then not asked."""
    check = check or tag_detector.check
    try:
        found = check(crop, photo_dir / name)
    except (ImportError, OSError, ValueError) as e:
        c.outcome = f"tag model failed: {e}; "                   # A1 stays open: never OK
        return False
    record.out_of_service_tag_confidence = c.tag_confidence = found["confidence"]
    record.out_of_service_tag_photo = name
    return tag_detector.tagged(found["confidence"])


def run(patrol, records: list[LadderRecord], send: bool, say=print, tag_check=None) -> list[Choice]:
    """One look of the visual model per record. send=False: only says which photo would be sent.
    records[i] belongs to patrol.tracks()[i] (ssp.patrol.Patrol.records keeps that order).
    Writes <out>/vision.json. Never raises for one ladder: what went wrong becomes a note."""
    from PIL import Image
    photo_dir = patrol.photo_dir
    choices = []
    for n, (track, record) in enumerate(zip(patrol.tracks(), records), start=1):
        c = best_photo(track, photo_dir, record.ladder_id)
        choices.append(c)
        if c.photo is None:
            c.outcome = "no photo of this ladder"
        else:
            with Image.open(photo_dir / c.photo) as image:
                crop = visual_model.crop_ladder(image.convert("RGB"), c.box)
            c.crop = f"{Path(c.photo).stem}_visual{n}.jpg"
            crop.save(photo_dir / c.crop, quality=90)
            if look_for_tag(record, crop, photo_dir, f"{Path(c.photo).stem}_tag{n}.jpg", c, tag_check):
                c.outcome = (f"\"do not use\" tag found ({c.tag_confidence:.2f}): out of service, "
                             f"visual model not asked")
            elif not send:
                c.outcome += f"would send {c.crop} ({crop.width} x {crop.height} px) to {visual_model.INSPECTION_MODEL}: 1 request"
            else:
                prefix, c.outcome = c.outcome, ""
                try:
                    from tools.enrich_ladder import fill_record
                    result, c.usage = visual_model.analyze_ladder(crop)       # counts against the cap itself
                    c.sent = True
                    fill_record(record, result, c.crop)
                    normalise(record)
                    if record.ladder_type not in LEANING_FAMILY and record.angle.value_deg is not None:
                        record.angle = Angle()               # the picture says it does not lean: no leaning-angle check
                    c.outcome = "items filled from the visual model"
                except openai_budget.CapReached as e:
                    c.outcome = str(e)
                except (ImportError, OSError, ValueError) as e:
                    c.sent = c.sent or not isinstance(e, ImportError)
                    c.outcome = f"visual model failed: {e}"
                c.outcome = prefix + c.outcome
        if send and c.outcome != "items filled from the visual model" and not tag_detector.tagged(c.tag_confidence):
            record.reasons.append(f"visual model: {c.outcome}")              # a note: at least PLEASE_CHECK
        where = f"{c.photo} box {c.box}" + (f", {c.range_m:.2f} m" if c.range_m else "") + f", sharpness {c.sharpness}, of {c.candidates} photos" if c.photo else "-"
        say(f"vision {record.ladder_id}: {where} -> {c.outcome}", flush=True)
    summary = {"mode": "on" if send else "dry", "model": visual_model.INSPECTION_MODEL, "prompt_version": visual_model.INSPECTION_PROMPT_VERSION,
               "openai_requests_this_run": openai_budget.spent(), "openai_request_cap": openai_budget.OPENAI_REQUEST_CAP,
               "ladders": [asdict(c) for c in choices]}
    (patrol.out / "vision.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    return choices

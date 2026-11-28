"""The team's visual model on the records of a patrol: one photo per ladder, one request each.

    photo of a track  ->  crop to the ladder's box  ->  ssp.tag_detector (local, "do not use" tag)
                      ->  ssp.visual_model.analyze_ladder (OpenAI), unless the ladder is tagged
                      ->  tools.enrich_ladder.fill_record  ->  the record's items

Used by tools/run_patrol.py (--vision on, --dry-vision) between the records and the protocol.

Which photo: the sharpest close-up of the track. "Close-up" = the CLOSE_UPS sightings whose box
is largest in the image (the ladder fills most pixels there); "sharpest" = among those, the
largest variance of the Laplacian of the grey crop (edges are strong where nothing is smeared).
Fails when: the largest boxes are the ones where the ladder is cut off by the image border (a
box that touches the border is not preferred, but taken if there is no other), or when a noisy
picture scores as sharp: the Laplacian does not tell noise from detail.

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
from ssp.tracker import Track

CLOSE_UPS = 5                    # how many of the largest boxes of a track count as close-ups. CONFIRM
BORDER_PX = 4                    # a box this near the image border is taken as cut off. CONFIRM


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
    """The sharpest close-up among the photos the patrol saved for this track."""
    import cv2
    seen = [s for s in track.sightings if (photo_dir / f"{s.frame}.jpg").is_file()]
    choice = Choice(ladder_id, None, candidates=len(seen))
    area = lambda s: (s.box[2] - s.box[0]) * (s.box[3] - s.box[1])
    best = None
    whole = []                                           # sightings whose box does not touch the border
    for s in seen:
        image = cv2.imread(str(photo_dir / f"{s.frame}.jpg"), cv2.IMREAD_GRAYSCALE)
        if image is None:
            continue
        h, w = image.shape
        cut = s.box[0] < BORDER_PX or s.box[1] < BORDER_PX or s.box[2] > w - BORDER_PX or s.box[3] > h - BORDER_PX
        whole.append((cut, -area(s), s, image))
    # Uncut boxes first, the largest first; the close-ups are the first CLOSE_UPS of that order.
    for cut, _, s, image in sorted(whole, key=lambda t: t[:2])[:CLOSE_UPS]:
        x0, y0, x1, y1 = (int(round(v)) for v in s.box)
        value = sharpness(image[max(0, y0):y1, max(0, x0):x1])
        if best is None or (not cut, value) > best[:2]:      # a cut-off box only if no close-up is whole
            best = (not cut, value, s)
    if best is not None:
        _, value, s = best
        choice.photo, choice.box, choice.range_m, choice.sharpness = f"{s.frame}.jpg", tuple(round(float(v), 1) for v in s.box), s.range_m, round(value, 1)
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

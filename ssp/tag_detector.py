"""Is the ladder already tagged "do not use"? Judy's YOLO model on a crop of the ladder.

    ladder crop  ->  YOLO (DinoVLM/models/best.pt, one class "do_not_use_label")
                 ->  highest box score, 0.0 if no box  ->  "out_of_service_tag" block / item A1

The Java protocol decides what the score means (protocol/.../rules/TagRules.java):
at least 0.60 = tagged: NOT_OK, and the damage check is skipped; 0.25 to 0.60 = maybe a tag,
a person has to look; lower = no tag. SKIP_INSPECTION_CONFIDENCE below must stay equal to
TagRules.TAG_MIN_CONFIDENCE: Python uses it only to save the request to the visual model.

Run on the ladder crop, not the whole photo: on the nesseler photos (none has a tag) the model
scored red things next to the ladder (wooden blocks) at 0.41 and 0.42 on the whole photo; on the
Grounding DINO crops the highest was 0.18 (red spreader strap), the rest 0.0. Not yet measured on
a photo with a real tag. Fails when the tag hangs on the side the camera did not see, or is too
small in the crop: then the ladder is inspected as usual.
"""
from __future__ import annotations

from pathlib import Path

MODEL_PATH = Path(__file__).resolve().parents[1] / "DinoVLM" / "models" / "best.pt"
CLASS_NAME = "do_not_use_label"
PREDICT_FLOOR = 0.05                 # boxes below this are not returned at all (Judy's value)
SKIP_INSPECTION_CONFIDENCE = 0.60    # = TagRules.TAG_MIN_CONFIDENCE (Judy's "DETECTED"). CONFIRM
BOX_COLOUR = (220, 30, 30)

_model = None


def _load():
    global _model
    if _model is None:
        from ultralytics import YOLO
        if not MODEL_PATH.is_file():
            raise FileNotFoundError(f"tag model not found: {MODEL_PATH}")
        _model = YOLO(str(MODEL_PATH))
        if CLASS_NAME not in _model.names.values():
            raise ValueError(f"{MODEL_PATH} has classes {_model.names}, expected {CLASS_NAME!r}")
    return _model


def detect(image) -> list[tuple[tuple[float, float, float, float], float]]:
    """PIL image -> [(box x0 y0 x1 y1, score)], strongest first."""
    result = _load().predict(source=image, conf=PREDICT_FLOOR, verbose=False)[0]
    if result.boxes is None or len(result.boxes) == 0:
        return []
    found = [(tuple(float(v) for v in box), float(score))
             for box, score in zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist())]
    return sorted(found, key=lambda bs: -bs[1])


def draw(image, boxes):
    """Copy of the image with every box and its score drawn, as evidence for the protocol."""
    from PIL import ImageDraw
    out = image.convert("RGB")
    pen = ImageDraw.Draw(out)
    width = max(2, round(max(out.size) / 300))
    for (x0, y0, x1, y1), score in boxes:
        pen.rectangle((x0, y0, x1, y1), outline=BOX_COLOUR, width=width)
        pen.text((x0 + width, max(0, y0 - 12)), f"{score:.2f}", fill=BOX_COLOUR)
    return out


def check(image, save_to: Path, detector=detect) -> dict:
    """Look for the tag on one ladder crop. Saves the crop with the boxes drawn to save_to.
    Returns {"confidence": highest score or 0.0, "photo": str(save_to), "boxes": [...]}."""
    boxes = detector(image)
    save_to.parent.mkdir(parents=True, exist_ok=True)
    draw(image, boxes).save(save_to, quality=90)
    return {"confidence": round(boxes[0][1], 3) if boxes else 0.0, "photo": str(save_to),
            "boxes": [{"box_xyxy": [round(v, 1) for v in b], "confidence": round(s, 3)} for b, s in boxes]}


def tagged(confidence: float | None) -> bool:
    """True if the visual model can be skipped: the protocol will say NOT_OK because of the tag."""
    return confidence is not None and confidence >= SKIP_INSPECTION_CONFIDENCE

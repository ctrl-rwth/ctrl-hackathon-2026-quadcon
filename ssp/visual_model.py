"""Visual ladder models from the team's upstream main.py (commit f1ed29f)."""
from __future__ import annotations

import base64
import json
from io import BytesIO

from . import checklist, openai_budget
from .java_protocol import JAVA_TO_MATERIAL, JAVA_TO_TYPE

MODEL_ID = "IDEA-Research/grounding-dino-tiny"
INSPECTION_MODEL = "gpt-4.1"

EXTRA_VISUAL_ITEMS = {
    "RAILS_NO_PATCH": "Rails: visible patch, weld or makeshift repair",
    "NO_CONTAMINATION": "Rails or treads: visible oil, paint or dirt",
}
VISUAL_ITEMS = (checklist.ITEM_BY_ID.keys() - checklist.ROBOT_CANNOT) | EXTRA_VISUAL_ITEMS.keys()
INSPECTION_PROMPT_VERSION = "compact-v3"

_checklist_text = "\n".join([
    *(f"{item.id}: {item.english}" for item in checklist.ITEMS if item.robot_can_assess),
    *(f"{item_id}: {description}" for item_id, description in EXTRA_VISUAL_ITEMS.items()),
])
INSPECTION_PROMPT = f"""
Inspect one ladder in the attached photo. Report visible findings only. A cropped,
hidden or blurry area is UNCLEAR. Declare a component missing only when its expected
mounting point or span is clearly visible. OK requires the relevant parts to be visible
and free of the specified defect. DEFECT requires a visible defect. Use NOT_APPLICABLE
only when the ladder design clearly excludes the item. Leave mechanical function, plate
reading, angle, placement and the final verdict to the other inspection stages.
For sharp edges, wear, fine cracks, joints and small fittings, require a view close enough
to resolve those details on the relevant parts. An overview alone cannot establish OK for
these checks. Mark incomplete coverage UNCLEAR even if the visible parts look intact.

Return a JSON object with "classification" and "items". For classification include only
fields supported by the photo, each as {{"value": "...", "confidence": 0.9}}.
- ladder_type: {", ".join(JAVA_TO_TYPE)}
- material: {", ".join(JAVA_TO_MATERIAL)}
- tread_type: RUNGS, STEPS
- has_wheels and has_accessories: JSON booleans only if their presence or absence is visible.

Return one item per ID below, with "id", "finding" and "confidence" (0 to 1).
For DEFECT add a short "remark" identifying the visible part and location.
For UNCLEAR add a short "requested_view" identifying the missing angle or detail.
Omit all other keys.

{_checklist_text}
""".strip()


def detect_ladders(image):
    """Return the (box, score) pairs from the upstream Grounding DINO model."""
    import torch
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    device = "cuda" if torch.cuda.is_available() else "cpu"
    processor = AutoProcessor.from_pretrained(MODEL_ID)
    model = AutoModelForZeroShotObjectDetection.from_pretrained(MODEL_ID).to(device).eval()
    inputs = processor(images=image, text="a ladder.", return_tensors="pt").to(device)
    with torch.inference_mode():
        outputs = model(**inputs)
    result = processor.post_process_grounded_object_detection(
        outputs, inputs.input_ids, threshold=0.25, text_threshold=0.25,
        target_sizes=[(image.height, image.width)],
    )[0]
    return list(zip(result["boxes"].tolist(), result["scores"].tolist()))


def crop_ladder(image, box):
    x1, y1, x2, y2 = (round(v) for v in box)
    pad_x = round((x2 - x1) * 0.08)
    pad_y = round((y2 - y1) * 0.08)
    bounds = (max(0, x1 - pad_x), max(0, y1 - pad_y),
              min(image.width, x2 + pad_x), min(image.height, y2 + pad_y))
    if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
        raise ValueError("Ladder detection has an empty crop")
    return image.crop(bounds)


def analyze_ladder(crop):
    """Return the inspection JSON and the API's token usage for one crop."""
    from openai import APIError, OpenAI, OpenAIError

    buffer = BytesIO()
    crop.save(buffer, format="JPEG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    openai_budget.spend(1, "visual model, one ladder crop")       # max_retries=0 below: one call is one request
    try:
        with OpenAI(timeout=60, max_retries=0) as client:
            response = client.responses.create(
                model=INSPECTION_MODEL,
                store=False,
                input=[{"role": "user", "content": [
                    {"type": "input_text", "text": INSPECTION_PROMPT},
                    {"type": "input_image", "image_url": f"data:image/jpeg;base64,{encoded}", "detail": "high"},
                ]}],
                text={"format": {"type": "json_object"}},
            )
    except APIError as exc:
        status = getattr(exc, "status_code", None)
        detail = f"HTTP {status}" if status else type(exc).__name__
        raise ValueError(f"Visual model request failed ({detail})") from exc
    except OpenAIError as exc:
        raise ValueError("Visual model client could not start; check OPENAI_API_KEY") from exc
    if response.status != "completed":
        raise ValueError(f"Visual model returned status {response.status}")
    result = json.loads(response.output_text)
    if not isinstance(result, dict):
        raise ValueError("Visual model did not return a JSON object")
    return result, response.usage.model_dump() if response.usage else None

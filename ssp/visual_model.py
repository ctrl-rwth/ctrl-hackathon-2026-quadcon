"""Visual ladder inspection: Grounding DINO finds the ladder, a vision-language model checks it.

Based on the team's upstream main.py (commit f1ed29f). What changed and why:

* The detector is loaded once per process, not once per photo (seconds per ladder on a Jetson).
* The model sees the whole ladder plus enlarged sections along its length (OpenAI shrinks every
  image to about 768 px on the short side, so feet, hinges and the spreader get lost otherwise).
* A strict JSON schema: the model cannot invent item ids, findings or keys.
* The model is asked `runs` times independently. OK needs every run to agree; a defect needs a
  majority; anything else is UNCLEAR. The model's own confidence is not trusted on its own: in
  tests it said 0.9 for "rails OK" on a 217 x 421 px crop where no crack could be seen.
* Small crops cannot give OK for detail items (cracks, wear, edges, joints, feet).
* The model first answers structural questions (two legs hinged at the top? spreader visible?).
  A ladder type that contradicts its own structure answer is dropped.

Nothing here decides the verdict: the Java protocol does (ssp/java_protocol.py).
"""
from __future__ import annotations

import base64
import json
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from io import BytesIO

from . import checklist, openai_budget
from .java_protocol import JAVA_TO_MATERIAL, JAVA_TO_TYPE

MODEL_ID = "IDEA-Research/grounding-dino-tiny"
INSPECTION_MODEL = os.environ.get("SSP_VISUAL_MODEL", "gpt-5.5")   # same model as the label reader
# 2 runs (29 Nov, was 3): a third of the time and cost. With 2 runs a defect needs both runs and
# OK needs both; one of two seeing a defect is UNCLEAR, so OK never gets easier. CONFIRM
RUNS = int(os.environ.get("SSP_VISUAL_RUNS", "2"))
REQUEST_TIMEOUT_S = 120

# A crop whose longer side is shorter than this cannot show cracks, wear or sharp edges. CONFIRM:
# a guess; 217 x 421 px was clearly too small, the nesseler photos (1500 x 2000) are fine.
MIN_DETAIL_LONG_SIDE_PX = 800
# Sections along the ladder: 3 overlapping windows of 40 % of its length each. CONFIRM.
SECTION_STARTS = (0.0, 0.3, 0.6)
SECTION_LENGTH = 0.4
MAX_IMAGE_SIDE_PX = 2048       # OpenAI's limit for detail "high"
JPEG_QUALITY = 90

EXTRA_VISUAL_ITEMS = {
    "RAILS_NO_PATCH": "Rails: visible patch, weld or makeshift repair",
    "NO_CONTAMINATION": "Rails or treads: visible oil, paint or dirt",
}
VISUAL_ITEMS = (checklist.ITEM_BY_ID.keys() - checklist.ROBOT_CANNOT) | EXTRA_VISUAL_ITEMS.keys()
# Items that need fine detail: a small photo may show a defect, but never proves their absence.
DETAIL_ITEMS = frozenset({
    "RAILS_DAMAGE", "RAILS_SHARP_EDGES", "RAILS_WEAR", "RAILS_WOOD_PROTECTION",
    "RUNGS_DAMAGE", "RUNGS_SHARP_EDGES", "RUNGS_RAIL_JOINT", "RUNGS_WEAR",
    "SPREADER_DAMAGE", "FITTINGS_DAMAGE_CORROSION", "FITTINGS_WEAR", "FEET_WEAR_DAMAGE",
    "RAILS_NO_PATCH", "MARKING_INSTRUCTIONS",
}) & VISUAL_ITEMS
STANDING_TYPES = {"STEPLADDER", "PLATFORM_LADDER", "MULTIPURPOSE_LADDER"}
FINDINGS = ("OK", "DEFECT", "UNCLEAR", "NOT_APPLICABLE")
PROFILE_CHOICES = {
    "ladder_type": sorted(JAVA_TO_TYPE),
    "material": sorted(JAVA_TO_MATERIAL),
    "tread_type": ["RUNGS", "STEPS"],
}
PROFILE_FLAGS = ("has_wheels", "has_accessories")
INSPECTION_PROMPT_VERSION = "sections-schema-runs-v5"   # v5 (29 Nov): slight spreader sag is normal

_checklist_text = "\n".join([
    *(f"{item.id}: {item.english}" for item in checklist.ITEMS if item.id in VISUAL_ITEMS),
    *(f"{item_id}: {description}" for item_id, description in EXTRA_VISUAL_ITEMS.items()),
])
INSPECTION_PROMPT = f"""
You inspect one ladder for a construction site safety check. Image 1 shows the whole ladder.
Further images, if any, are enlarged sections along the ladder's length, from one end to the
other (for a standing ladder: top with hinge and spreader, middle, bottom with the feet). Use the
sections for small details and image 1 for the overall shape.

Work in this order:
1. "description": describe what you see in two or three sentences: ladder, setup, visible damage.
2. "structure": answer from what is visible, null if you cannot tell.
   - two_legs_hinged_at_top: true if the ladder has two legs joined at the top (stepladder,
     platform ladder), even if it is folded, lying down or collapsed; false for one pair of rails.
   - spreader_state: the belt, chain or bar that holds the legs apart. A belt, rope or chain
     always sags a little when the ladder stands fully open: that is normal and counts as TAUT.
     SLACK only if it is clearly loose: it hangs in a deep loop, reaches down near the floor or
     far below the lowest step, or the legs are visibly not spread as far as the spreader allows.
     Otherwise BROKEN, MISSING, NOT_PRESENT (single-rail ladder) or NOT_VISIBLE.
3. "classification": only what the photo supports, each with a confidence from 0 to 1.
4. "items": one entry per item id below, each exactly once.

Rules for the findings:
- OK only if the relevant parts are clearly visible and free of the defect. An overview alone
  never shows sharp edges, wear, fine cracks, joints or small fittings: these need a section
  image close enough to see them, otherwise UNCLEAR.
- DEFECT only for a visible defect. Name the part and where it is in "remark".
- UNCLEAR if the part is hidden, cropped, blurred or too small. Say in "requested_view" which
  view would settle it.
- NOT_APPLICABLE only if the ladder design clearly excludes the item. If you cannot tell whether
  the design ever had the part (for example feet on an old wooden ladder), use UNCLEAR.
- A spreader that is SLACK, BROKEN or MISSING on a standing ladder is a DEFECT of SPREADER_COMPLETE.
  A slight sag of a belt or rope on a fully open ladder is not a defect.
- Leave the inspection label, mechanical function, angle, placement and the verdict to other
  stages.
- "remark" and "requested_view" are null when not needed.

Item ids:
{_checklist_text}
""".strip()


# ---------------------------------------------------------------------------- detection

@lru_cache(maxsize=1)
def _detector():
    import torch
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    device = "cuda" if torch.cuda.is_available() else "cpu"
    processor = AutoProcessor.from_pretrained(MODEL_ID)
    model = AutoModelForZeroShotObjectDetection.from_pretrained(MODEL_ID).to(device).eval()
    return processor, model, device


def detect_ladders(image):
    """Return the (box, score) pairs from the upstream Grounding DINO model."""
    import torch

    processor, model, device = _detector()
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


# ---------------------------------------------------------------------------- images

def sections(crop):
    """Overlapping windows along the ladder's longer side. None for a crop too small to help."""
    if max(crop.size) < MIN_DETAIL_LONG_SIDE_PX:
        return []
    w, h = crop.size
    out = []
    for start in SECTION_STARTS:
        if h >= w:
            a, b = round(h * start), round(h * min(1.0, start + SECTION_LENGTH))
            out.append(crop.crop((0, a, w, b)))
        else:
            a, b = round(w * start), round(w * min(1.0, start + SECTION_LENGTH))
            out.append(crop.crop((a, 0, b, h)))
    return out


def _data_url(image) -> str:
    image = image.convert("RGB")
    if max(image.size) > MAX_IMAGE_SIDE_PX:
        image = image.copy()
        image.thumbnail((MAX_IMAGE_SIDE_PX, MAX_IMAGE_SIDE_PX))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=JPEG_QUALITY)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def build_content(crop) -> list[dict]:
    parts = sections(crop)
    content = [{"type": "input_text", "text": INSPECTION_PROMPT},
               {"type": "input_text", "text": "Image 1: the whole ladder."},
               {"type": "input_image", "image_url": _data_url(crop), "detail": "high"}]
    for n, part in enumerate(parts, 2):
        content.append({"type": "input_text", "text": f"Image {n}: section {n - 1} of {len(parts)} along the ladder."})
        content.append({"type": "input_image", "image_url": _data_url(part), "detail": "high"})
    return content


# ---------------------------------------------------------------------------- schema

def response_schema() -> dict:
    def obj(properties):
        return {"type": "object", "additionalProperties": False,
                "required": list(properties), "properties": properties}

    number = {"type": "number"}
    nullable_text = {"type": ["string", "null"]}
    classification = {
        **{name: obj({"value": {"type": ["string", "null"], "enum": [*values, None]}, "confidence": number})
           for name, values in PROFILE_CHOICES.items()},
        **{name: obj({"value": {"type": ["boolean", "null"]}, "confidence": number}) for name in PROFILE_FLAGS},
    }
    item = obj({
        "id": {"type": "string", "enum": sorted(VISUAL_ITEMS)},
        "finding": {"type": "string", "enum": list(FINDINGS)},
        "confidence": number,
        "remark": nullable_text,
        "requested_view": nullable_text,
    })
    return obj({
        "description": {"type": "string"},
        "structure": obj({
            "two_legs_hinged_at_top": {"type": ["boolean", "null"]},
            "spreader_state": {"type": "string",
                               "enum": ["TAUT", "SLACK", "BROKEN", "MISSING", "NOT_PRESENT", "NOT_VISIBLE"]},
        }),
        "classification": obj(classification),
        "items": {"type": "array", "items": item},
    })


# ---------------------------------------------------------------------------- merging

def _conf(value):
    return float(value) if type(value) in (int, float) and 0 <= value <= 1 else None


def _lowest(entries: list) -> float:
    """Confidence given to an UNCLEAR item (Java only needs a valid number to say "unklar")."""
    confs = [c for c in (_conf(e.get("confidence")) for e in entries if e) if c is not None]
    return min(confs) if confs else 0.0


def _items_by_id(answer: dict) -> dict:
    out = {}
    for entry in answer.get("items") or []:
        if isinstance(entry, dict) and entry.get("id") in VISUAL_ITEMS and entry.get("id") not in out:
            out[entry["id"]] = entry
    return out


def _merge_item(item_id: str, entries: list, runs: int) -> dict:
    """entries: one per answered run (None where the run left the item out)."""
    defects = [e for e in entries if e and e.get("finding") == "DEFECT"]
    complete = len(entries) == runs and all(entries)
    if 2 * len(defects) > runs:
        confs = [c for c in (_conf(e.get("confidence")) for e in defects) if c is not None]
        remark = next((e["remark"] for e in defects if e.get("remark")), "")
        return {"id": item_id, "finding": "DEFECT", "confidence": min(confs) if confs else None,
                "remark": f"{remark} ({len(defects)}/{runs} Abfragen)".strip()}
    if defects:
        # A minority saw a defect: sent as a DEFECT whose confidence is scaled by the share of runs
        # (0.9 seen by 1 of 2 -> 0.45). It stays below the protocol's threshold, so the protocol
        # reports "Mangel vermutet": PLEASE_CHECK in both levels, never NOT_OK and never OK.
        confs = [c for c in (_conf(e.get("confidence")) for e in defects) if c is not None]
        remark = next((e["remark"] for e in defects if e.get("remark")), "")
        share = len(defects) / runs
        return {"id": item_id, "finding": "DEFECT",
                "confidence": round((min(confs) if confs else 0.5) * share, 3),
                "remark": f"{remark} (nur {len(defects)}/{runs} Abfragen)".strip()}
    findings = {e.get("finding") for e in entries if e}
    if complete and findings == {"OK"}:
        return {"id": item_id, "finding": "OK",
                "confidence": min((_conf(e.get("confidence")) or 0.0) for e in entries)}
    if complete and findings == {"NOT_APPLICABLE"}:
        return {"id": item_id, "finding": "NOT_APPLICABLE", "confidence": None}
    view = next((e["requested_view"] for e in entries if e and e.get("requested_view")), None)
    if not complete:
        view = view or f"Gegenprüfung unvollständig ({sum(1 for e in entries if e)} von {runs} Abfragen)"
    elif len(findings) > 1:
        view = view or "Abfragen uneinig"
    return {"id": item_id, "finding": "UNCLEAR", "confidence": _lowest(entries), "requested_view": view}


def _merge_classification(answers: list[dict], runs: int) -> dict:
    out = {}
    if len(answers) < runs:
        return out
    for name in (*PROFILE_CHOICES, *PROFILE_FLAGS):
        seen = [(a.get("classification") or {}).get(name) or {} for a in answers]
        values = {json.dumps(s.get("value")) for s in seen}
        confs = [_conf(s.get("confidence")) for s in seen]
        if len(values) == 1 and seen[0].get("value") is not None and None not in confs:
            out[name] = {"value": seen[0]["value"], "confidence": min(confs)}
    hinged = {(a.get("structure") or {}).get("two_legs_hinged_at_top") for a in answers}
    ladder_type = out.get("ladder_type", {}).get("value")
    if ladder_type is not None and hinged in ({True}, {False}):
        if (True in hinged) != (ladder_type in STANDING_TYPES):
            del out["ladder_type"]        # the model contradicts its own structure answer
    elif ladder_type is not None:
        del out["ladder_type"]            # structure unknown or disputed: do not trust the type
    return out


def merge_runs(answers: list[dict], runs: int, crop_size: tuple[int, int] | None = None) -> dict:
    """Combine independent answers into the upstream format: {"classification", "items", ...}."""
    if not answers:
        raise ValueError("Visual model gave no usable answer")
    per_run = [_items_by_id(a) for a in answers]
    items = [_merge_item(item_id, [p.get(item_id) for p in per_run], runs) for item_id in sorted(VISUAL_ITEMS)]
    small = crop_size is not None and max(crop_size) < MIN_DETAIL_LONG_SIDE_PX
    if small:
        for item in items:
            if item["id"] in DETAIL_ITEMS and item["finding"] == "OK":
                item.update(finding="UNCLEAR",
                            requested_view=f"näheres Foto: Leiter nur {max(crop_size)} px groß")
    spreader = [(a.get("structure") or {}).get("spreader_state") for a in answers]
    return {
        "classification": _merge_classification(answers, runs),
        "items": items,
        "structure": {"two_legs_hinged_at_top": [(a.get("structure") or {}).get("two_legs_hinged_at_top")
                                                for a in answers],
                      "spreader_state": spreader},
        "descriptions": [a.get("description") for a in answers],
        "runs_requested": runs,
        "runs_answered": len(answers),
        "crop_px": list(crop_size) if crop_size else None,
    }


# ---------------------------------------------------------------------------- model calls

def _ask(content: list[dict]) -> tuple[dict, dict | None]:
    from openai import APIError, OpenAI, OpenAIError

    openai_budget.spend(1, "visual model, one inspection run")    # max_retries=0 below: one call is one request
    try:
        with OpenAI(timeout=REQUEST_TIMEOUT_S, max_retries=0) as client:
            response = client.responses.create(
                model=INSPECTION_MODEL,
                store=False,
                input=[{"role": "user", "content": content}],
                text={"format": {"type": "json_schema", "name": "ladder_inspection",
                                 "schema": response_schema(), "strict": True}},
            )
    except APIError as exc:
        status = getattr(exc, "status_code", None)
        raise ValueError(f"Visual model request failed ({f'HTTP {status}' if status else type(exc).__name__})") from exc
    except OpenAIError as exc:
        raise ValueError("Visual model client could not start; check OPENAI_API_KEY") from exc
    if response.status != "completed":
        raise ValueError(f"Visual model returned status {response.status}")
    result = json.loads(response.output_text)
    if not isinstance(result, dict):
        raise ValueError("Visual model did not return a JSON object")
    return result, response.usage.model_dump() if response.usage else None


def _add_usage(total: dict, usage: dict | None) -> None:
    if not usage:
        return
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        total[key] = total.get(key, 0) + (usage.get(key) or 0)
    cached = (usage.get("input_tokens_details") or {}).get("cached_tokens") or 0
    total.setdefault("input_tokens_details", {"cached_tokens": 0})["cached_tokens"] += cached


def analyze_ladder(crop, runs: int | None = None, ask=_ask):
    """Return the merged inspection JSON and the summed token usage for one ladder crop."""
    runs = runs or RUNS
    content = build_content(crop)
    answers, errors, usage = [], [], {}
    with ThreadPoolExecutor(max_workers=runs) as pool:
        futures = [pool.submit(ask, content) for _ in range(runs)]
        for future in futures:                     # fixed order, so results are reproducible
            try:
                answer, used = future.result()
                answers.append(answer)
                _add_usage(usage, used)
            except ValueError as exc:
                errors.append(str(exc))
    if not answers:
        raise ValueError("; ".join(errors) or "Visual model gave no answer")
    result = merge_runs(answers, runs, crop.size)
    result["errors"] = errors
    return result, usage or None

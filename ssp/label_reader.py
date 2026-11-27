"""Reading the inspection label with a vision-language model.

This module holds the prompt, the expected JSON shape and a strict parser.
The actual model call is passed in as a function, so any provider works and
the parser can be tested without network access.

    ask(prompt: str, image_paths: list[str]) -> str   # returns the model's text

Rule: the parser never guesses. Anything missing, malformed or out of range
becomes "unknown", which decide() turns into PLEASE_CHECK.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from .record import Sticker

PROMPT = """You are inspecting a close-up photo of the label on a ladder rail.
Report only what is visible in the photo. If you cannot see or read something, answer null.
Do not guess dates. Do not estimate angles or dimensions.

Return one JSON object and nothing else, with exactly these keys:
{
  "label_visible": true | false,
  "label_dirty_or_damaged": true | false | null,
  "inspection_sticker_visible": true | false | null,
  "next_inspection_month": 1-12 | null,
  "next_inspection_year": four-digit year | null,
  "month_grid_visible": true | false | null,
  "month_grid_has_marks": true | false | null,
  "inventory_number": string | null,
  "manufacturer": string | null,
  "ladder_type_text": string | null,
  "pictograms_visible": true | false | null,
  "confidence": number between 0 and 1 for the month and year reading,
  "what_i_see": one short sentence
}"""

AskFn = Callable[[str, list[str]], str]


def _extract_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not m:
        raise ValueError("no JSON object in the model answer")
    return json.loads(m.group(0))


def _bool(v) -> bool | None:
    return v if isinstance(v, bool) else None


def _int(v, lo: int, hi: int) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None


def parse_answer(text: str, evidence: list[str] | None = None) -> tuple[Sticker, dict]:
    """Model text -> (Sticker, extra fields). Never raises on bad content."""
    ev = list(evidence or [])
    try:
        d = _extract_json(text)
    except (ValueError, json.JSONDecodeError):
        return Sticker(found=None, readable=False, evidence=ev), {"parse_error": True}

    visible = _bool(d.get("label_visible"))
    sticker_visible = _bool(d.get("inspection_sticker_visible"))
    month = _int(d.get("next_inspection_month"), 1, 12)
    year = _int(d.get("next_inspection_year"), 2000, 2100)
    grid_visible = _bool(d.get("month_grid_visible"))
    grid_marks = _bool(d.get("month_grid_has_marks"))
    conf = d.get("confidence")
    conf = float(conf) if isinstance(conf, (int, float)) and not isinstance(conf, bool) and 0 <= conf <= 1 else None

    if visible is not True:
        found = None                       # label not in the photo: we know nothing
    else:
        found = sticker_visible if sticker_visible is not None else None

    sticker = Sticker(
        found=found,
        readable=(month is not None and year is not None) if found else (False if found is False else None),
        next_month=month if found else None,
        next_year=year if found else None,
        grid_empty=(grid_marks is False) if grid_visible else None,
        dirty=_bool(d.get("label_dirty_or_damaged")),
        confidence=conf,
        evidence=ev,
    )
    extra = {k: d.get(k) for k in ("inventory_number", "manufacturer", "ladder_type_text", "pictograms_visible", "what_i_see")}
    return sticker, extra


def read_label(image_paths: list[str], ask: AskFn) -> tuple[Sticker, dict]:
    return parse_answer(ask(PROMPT, image_paths), evidence=image_paths)


def agree(a: Sticker, b: Sticker) -> bool:
    """Two readings from two different photos agree on month and year."""
    return (a.next_month, a.next_year) == (b.next_month, b.next_year) and a.next_month is not None


def read_label_twice(photo_a: str, photo_b: str, ask: AskFn) -> Sticker:
    """Cheap hallucination guard: read two photos separately; disagreement -> unreadable."""
    sa, _ = read_label([photo_a], ask)
    sb, _ = read_label([photo_b], ask)
    if agree(sa, sb):
        sa.evidence = [photo_a, photo_b]
        return sa
    return Sticker(found=sa.found if sa.found == sb.found else None, readable=False,
                   dirty=sa.dirty or sb.dirty, evidence=[photo_a, photo_b])

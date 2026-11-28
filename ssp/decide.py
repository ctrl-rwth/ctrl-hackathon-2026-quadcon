"""Verdict rules: LadderRecord -> OK / PLEASE_CHECK / NOT_OK with reasons.

Design rule from the challenge brief: marking an unsafe ladder as safe is the
worst mistake, so the logic is asymmetric.

  NOT_OK        at least one item is a clear, observed problem
  PLEASE_CHECK  nothing clearly wrong, but something required is missing,
                unreadable, borderline or low-confidence
  OK            every required item was observed and passed with margin

Two record shapes are accepted. A record with `items` (one Check per checklist sub-item) is
judged item by item; an older record with only the seven `criteria` groups is judged as before.
The item path is the stricter one: an item counts as passed only with a confidence and a photo.

All thresholds live in Rules so they can be changed after talking to nesseler.
Rules marked CONFIRM are our reading, not nesseler's stated policy.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from . import checklist as C
from .record import (DEFECT, LEANING, NOT_APPLICABLE, NOT_ASSESSED, OK, SETUP_LEANING, SETUP_STANDING, STEP,
                     UNCERTAIN, Check, LadderRecord)

V_OK = "OK"
V_CHECK = "PLEASE_CHECK"
V_NOT_OK = "NOT_OK"

# Ladder types that are used leaning against something, and types that stand on their own.
# A multipurpose ladder can be either: its `setup` has to be observed.
LEANING_TYPES = frozenset({LEANING, "extension", "rope", "sectional"})
STANDING_TYPES = frozenset({STEP, "platform", "stool"})


@dataclass
class Rules:
    # Leaning angle band to the horizontal for rung-type leaning ladders (BG BAU B 131). CONFIRM
    angle_min_deg: float = 65.0
    angle_max_deg: float = 75.0
    # A measurement only counts as clearly inside/outside if it clears the limit
    # by this margin plus its own sigma. Covers systematic error (gravity, extrinsics).
    angle_margin_deg: float = 3.0
    # Feet higher than this above the floor = standing on something (pallet). CONFIRM
    base_height_max_m: float = 0.05
    # Below this confidence a VLM answer is treated as uncertain.
    min_confidence: float = 0.7
    # Empty inspection grid: CONFIRM with nesseler whether this is NOT_OK.
    empty_grid_is_not_ok: bool = False
    # Group-level records only: criteria the robot must have seen and passed before it may say OK.
    # Fittings/greasing and accessories cannot be judged by a camera; they are
    # reported as "not assessed by robot" and do not block OK. CONFIRM.
    required_criteria: tuple[str, ...] = ("rails", "rungs", "feet", "marking")


@dataclass
class Outcome:
    verdict: str
    reasons: list[str]
    causes: set[str] = field(default_factory=set)   # checklist.CAUSE_* behind a NOT_OK


def _months(year: int, month: int) -> int:
    return year * 12 + (month - 1)


def _sticker(rec: LadderRecord, today: dt.date, rules: Rules, bad: list, doubt: list, causes: set) -> None:
    s = rec.sticker
    low_conf = s.confidence is not None and s.confidence < rules.min_confidence
    if s.found is None:
        doubt.append("inspection sticker not seen")
    elif s.found is False:
        doubt.append("no inspection sticker found on the label side")
    elif s.dirty:
        doubt.append("label dirty")
    elif s.grid_empty:
        if rules.empty_grid_is_not_ok:
            bad.append("inspection grid is empty")
            causes.add(C.CAUSE_EMPTY_GRID)
        else:
            doubt.append("inspection grid is empty")
    elif not s.readable or s.next_month is None or s.next_year is None:
        doubt.append("label torn, inspection date missing" if s.torn else "inspection sticker not readable")
    elif low_conf:
        doubt.append(f"sticker reading has low confidence ({s.confidence:.2f})")
    elif not (1 <= s.next_month <= 12):
        doubt.append(f"sticker month out of range ({s.next_month})")
    elif _months(s.next_year, s.next_month) < _months(today.year, today.month):
        bad.append(f"inspection overdue (next inspection was {s.next_month:02d}/{s.next_year})")
        causes.add(C.CAUSE_OVERDUE)


def _criteria_groups(rec: LadderRecord, rules: Rules, bad: list, doubt: list, causes: set) -> None:
    """Older records: one Check per group."""
    required = set(rules.required_criteria)
    if rec.ladder_type == STEP:
        required.add("spreader")
    for key, chk in rec.criteria.items():
        conf_low = chk.confidence is not None and chk.confidence < rules.min_confidence
        if chk.status == DEFECT and not conf_low:
            bad.append(f"{key}: {chk.note or 'defect'}")
            causes.add(C.CAUSE_HARD_DEFECT)      # a group-level record does not say which sub-item: assume the worse
        elif chk.status == DEFECT:
            doubt.append(f"{key}: possible defect, low confidence")
        elif chk.status == UNCERTAIN or (chk.status == OK and conf_low):
            if key in required:
                doubt.append(f"{key}: uncertain")
        elif chk.status == NOT_ASSESSED and key in required:
            doubt.append(f"{key}: not assessed")


def _items(rec: LadderRecord, rules: Rules, bad: list, doubt: list, causes: set) -> None:
    """Records with sub-items. An item passes only with status ok, a confidence at or above the
    threshold and at least one photo. Items a camera cannot judge never pass and never block."""
    for item in C.ITEMS:
        chk = rec.items.get(item.id) or Check()
        applies = C.applicability(item, rec.ladder_type, rec.material, rec.has_wheels, rec.has_accessories)
        if applies == C.NOT_APPLICABLE:
            continue
        name = f"{item.number} {item.english}"
        conf_low = chk.confidence is None or chk.confidence < rules.min_confidence
        if chk.status == DEFECT:
            if chk.confidence is not None and conf_low:
                doubt.append(f"{name}: possible defect, low confidence")
            else:
                bad.append(f"{name}: {chk.note or 'defect'}")
                causes.add(C.CAUSE_HARD_DEFECT if item.hard else C.CAUSE_SOFT_DEFECT)
            continue
        if item.id in C.ROBOT_CANNOT:
            continue
        required = item.group in C.REQUIRED_GROUPS or (item.group == "spreader" and applies == C.APPLICABLE)
        if not required:
            continue
        if chk.status == NOT_APPLICABLE:
            doubt.append(f"{name}: recorded as not applicable, but it applies to this ladder")
        elif chk.status == NOT_ASSESSED:
            doubt.append(f"{name}: not assessed")
        elif chk.status == UNCERTAIN or conf_low:
            doubt.append(f"{name}: uncertain")
        elif not chk.evidence:
            doubt.append(f"{name}: no photo evidence")


def _setup(rec: LadderRecord, rules: Rules, bad: list, doubt: list, causes: set) -> None:
    t = rec.ladder_type
    if t in LEANING_TYPES:
        leaning = True
    elif t in STANDING_TYPES:
        leaning = False
    elif t == "multipurpose":
        if rec.setup == SETUP_LEANING or rec.angle.value_deg is not None:
            leaning = True
        elif rec.setup == SETUP_STANDING:
            leaning = False
        else:
            doubt.append("set-up of the multipurpose ladder (leaning or standing) not determined")
            leaning = False
    else:
        doubt.append("ladder type unknown")
        leaning = False

    if leaning:
        a = rec.angle
        if a.value_deg is None:
            doubt.append("leaning angle not measured")
        else:
            tol = rules.angle_margin_deg + (a.sigma_deg or 0.0)
            lo, hi = rules.angle_min_deg, rules.angle_max_deg
            if a.value_deg < lo - tol:
                bad.append(f"leaning too flat: {a.value_deg:.1f}° (allowed {lo:.0f}–{hi:.0f}°)")
                causes.add(C.CAUSE_SETUP)
            elif a.value_deg > hi + tol:
                bad.append(f"leaning too steep: {a.value_deg:.1f}° (allowed {lo:.0f}–{hi:.0f}°)")
                causes.add(C.CAUSE_SETUP)
            elif not (lo + tol <= a.value_deg <= hi - tol):
                doubt.append(f"leaning angle borderline: {a.value_deg:.1f}° ± {tol:.1f}°")

    if rec.base_height_m is None:
        doubt.append("base height not measured")
    elif rec.base_height_m > rules.base_height_max_m:
        bad.append(f"ladder stands {rec.base_height_m * 100:.0f} cm above the floor")
        causes.add(C.CAUSE_SETUP)


def decide_detailed(rec: LadderRecord, today: dt.date, rules: Rules = Rules()) -> Outcome:
    """Verdict, reasons and (for NOT_OK) the kinds of cause. Does not modify the record."""
    bad: list[str] = []      # clear problems  -> NOT_OK
    doubt: list[str] = []    # missing/unclear -> PLEASE_CHECK
    causes: set[str] = set()
    _sticker(rec, today, rules, bad, doubt, causes)
    if rec.items:
        _items(rec, rules, bad, doubt, causes)
    else:
        _criteria_groups(rec, rules, bad, doubt, causes)
    _setup(rec, rules, bad, doubt, causes)
    if bad:
        return Outcome(V_NOT_OK, bad + doubt, causes)
    if doubt:
        return Outcome(V_CHECK, doubt)
    return Outcome(V_OK, [])


def decide(rec: LadderRecord, today: dt.date, rules: Rules = Rules()) -> tuple[str, list[str]]:
    """Return (verdict, reasons). Does not modify the record."""
    out = decide_detailed(rec, today, rules)
    return out.verdict, out.reasons


def measurement_remarks(rec: LadderRecord) -> list[str]:
    """Our extra measurements, worded for the form's "Bemerkungen" row."""
    out = []
    if rec.angle.value_deg is not None:
        sigma = f" ± {rec.angle.sigma_deg:.1f}°" if rec.angle.sigma_deg is not None else ""
        out.append(f"Anstellwinkel {rec.angle.value_deg:.1f}°{sigma}")
    if rec.base_height_m is not None:
        out.append(f"Fußpunkt {rec.base_height_m * 100:.0f} cm über Boden")
    return out


def open_for_person(rec: LadderRecord) -> list[str]:
    """What the robot leaves to a person: fields it cannot know and items it cannot judge."""
    out = [german for key, german in C.PERSON_FIELDS.items() if not getattr(rec, key)]
    if rec.items:
        for item in C.ITEMS:
            applies = C.applicability(item, rec.ladder_type, rec.material, rec.has_wheels, rec.has_accessories)
            if item.id in C.ROBOT_CANNOT and applies != C.NOT_APPLICABLE:
                out.append(f"{item.number} {C.GROUPS[item.group][1]}: {item.german}")
    return out


def apply(rec: LadderRecord, today: dt.date, rules: Rules = Rules()) -> LadderRecord:
    """Decide and write the result into the record: verdict, reasons and section 8 of the form."""
    out = decide_detailed(rec, today, rules)
    rec.verdict, rec.reasons = out.verdict, out.reasons
    rec.result = C.section8_result(out.verdict, out.causes)
    rec.inspected_on = today.isoformat()
    remarks = measurement_remarks(rec)
    if out.verdict == V_CHECK:
        remarks.insert(0, f"{C.PLEASE_CHECK_TEXT}: " + "; ".join(out.reasons))
    elif out.verdict == V_NOT_OK:
        head = C.SETUP_TEXT if rec.result is None else "Mangel"
        remarks.insert(0, f"{head}: " + "; ".join(out.reasons))
    rec.remarks = remarks
    rec.open_for_person = open_for_person(rec)
    return rec

"""Verdict rules: LadderRecord -> OK / PLEASE_CHECK / NOT_OK with reasons.

Design rule from the challenge brief: marking an unsafe ladder as safe is the
worst mistake, so the logic is asymmetric.

  NOT_OK        at least one item is a clear, observed problem
  PLEASE_CHECK  nothing clearly wrong, but something required is missing,
                unreadable, borderline or low-confidence
  OK            every required item was observed and passed with margin

All thresholds live in Rules so they can be changed after talking to nesseler.
Rules marked CONFIRM are our reading, not nesseler's stated policy.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from .record import DEFECT, LEANING, NOT_ASSESSED, OK, STEP, UNCERTAIN, LadderRecord

V_OK = "OK"
V_CHECK = "PLEASE_CHECK"
V_NOT_OK = "NOT_OK"


@dataclass
class Rules:
    # Leaning angle band to the horizontal for rung-type leaning ladders (BG BAU B 131).
    angle_min_deg: float = 65.0
    angle_max_deg: float = 75.0
    # A measurement only counts as clearly inside/outside if it clears the limit
    # by this margin plus its own sigma. Covers systematic error (gravity, extrinsics).
    angle_margin_deg: float = 3.0
    # Feet higher than this above the floor = standing on something (pallet).
    base_height_max_m: float = 0.05
    # Below this confidence a VLM answer is treated as uncertain.
    min_confidence: float = 0.7
    # Empty inspection grid: CONFIRM with nesseler whether this is NOT_OK.
    empty_grid_is_not_ok: bool = False
    # Criteria the robot must have seen and passed before it may say OK.
    # Fittings/greasing and accessories cannot be judged by a camera; they are
    # reported as "not assessed by robot" and do not block OK. CONFIRM.
    required_criteria: tuple[str, ...] = ("rails", "rungs", "feet", "marking")


def _months(year: int, month: int) -> int:
    return year * 12 + (month - 1)


def decide(rec: LadderRecord, today: dt.date, rules: Rules = Rules()) -> tuple[str, list[str]]:
    """Return (verdict, reasons). Does not modify the record."""
    bad: list[str] = []      # clear problems  -> NOT_OK
    doubt: list[str] = []    # missing/unclear -> PLEASE_CHECK

    # --- inspection sticker -------------------------------------------------
    s = rec.sticker
    low_conf = s.confidence is not None and s.confidence < rules.min_confidence
    if s.found is None:
        doubt.append("inspection sticker not seen")
    elif s.found is False:
        doubt.append("no inspection sticker found on the label side")
    elif s.dirty:
        doubt.append("label dirty")
    elif s.grid_empty:
        (bad if rules.empty_grid_is_not_ok else doubt).append("inspection grid is empty")
    elif not s.readable or s.next_month is None or s.next_year is None:
        doubt.append("inspection sticker not readable")
    elif low_conf:
        doubt.append(f"sticker reading has low confidence ({s.confidence:.2f})")
    elif not (1 <= s.next_month <= 12):
        doubt.append(f"sticker month out of range ({s.next_month})")
    elif _months(s.next_year, s.next_month) < _months(today.year, today.month):
        bad.append(f"inspection overdue (next inspection was {s.next_month:02d}/{s.next_year})")

    # --- checklist criteria -------------------------------------------------
    required = set(rules.required_criteria)
    if rec.ladder_type == STEP:
        required.add("spreader")
    for key, chk in rec.criteria.items():
        conf_low = chk.confidence is not None and chk.confidence < rules.min_confidence
        if chk.status == DEFECT and not conf_low:
            bad.append(f"{key}: {chk.note or 'defect'}")
        elif chk.status == DEFECT:
            doubt.append(f"{key}: possible defect, low confidence")
        elif chk.status == UNCERTAIN or (chk.status == OK and conf_low):
            if key in required:
                doubt.append(f"{key}: uncertain")
        elif chk.status == NOT_ASSESSED and key in required:
            doubt.append(f"{key}: not assessed")

    # --- setup: leaning angle ----------------------------------------------
    if rec.ladder_type == LEANING:
        a = rec.angle
        if a.value_deg is None:
            doubt.append("leaning angle not measured")
        else:
            tol = rules.angle_margin_deg + (a.sigma_deg or 0.0)
            lo, hi = rules.angle_min_deg, rules.angle_max_deg
            if a.value_deg < lo - tol:
                bad.append(f"leaning too flat: {a.value_deg:.1f}° (allowed {lo:.0f}–{hi:.0f}°)")
            elif a.value_deg > hi + tol:
                bad.append(f"leaning too steep: {a.value_deg:.1f}° (allowed {lo:.0f}–{hi:.0f}°)")
            elif not (lo + tol <= a.value_deg <= hi - tol):
                doubt.append(f"leaning angle borderline: {a.value_deg:.1f}° ± {tol:.1f}°")
    elif rec.ladder_type not in (STEP,):
        doubt.append("ladder type unknown")

    # --- setup: standing on a pallet or similar ----------------------------
    if rec.base_height_m is None:
        doubt.append("base height not measured")
    elif rec.base_height_m > rules.base_height_max_m:
        bad.append(f"ladder stands {rec.base_height_m * 100:.0f} cm above the floor")

    if bad:
        return V_NOT_OK, bad + doubt
    if doubt:
        return V_CHECK, doubt
    return V_OK, []


def apply(rec: LadderRecord, today: dt.date, rules: Rules = Rules()) -> LadderRecord:
    rec.verdict, rec.reasons = decide(rec, today, rules)
    return rec

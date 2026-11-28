"""Housekeeping for the per-item checks of a record, so every producer follows the same rules.

    ensure_items(rec)   every checklist sub-item exists (default: not assessed)
    normalise(rec)      apply the two rule tables of checklist.py, then refresh the group summary

Call `normalise` once after perception has filled what it could and before the record goes to the protocol.
"""
from __future__ import annotations

from . import checklist as C
from .record import DEFECT, NOT_APPLICABLE, NOT_ASSESSED, OK, UNCERTAIN, Check, LadderRecord

_SEVERITY = {DEFECT: 3, UNCERTAIN: 2, NOT_ASSESSED: 1, OK: 0}


def ensure_items(rec: LadderRecord) -> LadderRecord:
    for item in C.ITEMS:
        rec.items.setdefault(item.id, Check())
    return rec


def normalise(rec: LadderRecord) -> LadderRecord:
    """Make the items consistent with the checklist rules. Never turns anything into "ok".

    - A reported defect survives even when the current profile excludes the item.
    - An otherwise unreported or intact item that does not exist becomes `not_applicable`.
    - An item marked `not_applicable` although it applies (or might) goes back to `not_assessed`.
    - An item a camera cannot judge becomes `not_assessed` with a fixed note.
    """
    ensure_items(rec)
    for item in C.ITEMS:
        chk = rec.items[item.id]
        if chk.status == DEFECT:
            continue
        applies = C.applicability(item, rec.ladder_type, rec.material, rec.has_wheels, rec.has_accessories)
        if applies == C.NOT_APPLICABLE:
            rec.items[item.id] = Check(NOT_APPLICABLE, note=_why_not(item, rec))
        elif chk.status == NOT_APPLICABLE:
            rec.items[item.id] = Check(NOT_ASSESSED, note="applicability not established")
        elif item.id in C.ROBOT_CANNOT:
            rec.items[item.id] = Check(NOT_ASSESSED, note=C.NOT_ASSESSABLE_NOTE)
    sync_criteria(rec)
    return rec


def _why_not(item: C.Item, rec: LadderRecord) -> str:
    if item.applies == C.WOOD_ONLY:
        return f"only for wood; this ladder is {rec.material}"
    if item.applies == C.SPREADER_TYPES:
        return f"a {C.LADDER_TYPES[rec.ladder_type]} has no spreader"
    if item.applies == C.FITTINGS_TYPES:
        return f"a one-piece {C.LADDER_TYPES[rec.ladder_type]} has no fittings"
    if item.applies == C.WHEELED_ONLY:
        return "no rollers on this ladder"
    return "no accessories on this ladder"


def sync_criteria(rec: LadderRecord) -> None:
    """Group summary (`criteria`) = the worst item of the group. For display and for older readers;
    the protocol works on the items themselves."""
    for group in C.GROUPS:
        members = [(i, rec.items[i.id]) for i in C.ITEMS if i.group == group and i.id in rec.items]
        live = [(i, c) for i, c in members if c.status != NOT_APPLICABLE]
        if not members:
            continue
        if not live:
            rec.criteria[group] = Check(NOT_APPLICABLE)
            continue
        # Items a camera cannot judge only count when they carry a defect.
        seen = [(i, c) for i, c in live if i.id not in C.ROBOT_CANNOT or c.status == DEFECT] or live
        item, worst = max(seen, key=lambda ic: _SEVERITY[ic[1].status])
        confs = [c.confidence for _, c in seen if c.confidence is not None]
        evidence = list(dict.fromkeys(e for _, c in seen for e in c.evidence))
        note = f"{item.number} {item.german}: {worst.note}" if worst.status == DEFECT and worst.note else worst.note
        rec.criteria[group] = Check(worst.status, note, min(confs) if confs else None, evidence, worst.source)

"""Ground truth in the protocol's own schema: what a perfect inspection of a simulated ladder
would write into a LadderRecord. Used by the evaluation and by the stand-in readers; the
pipeline itself never sees it. The truth's verdict comes from the same Java protocol as the
patrol's (ssp/java_protocol.py): there is only one rule set."""
from __future__ import annotations

from ssp import checklist as C
from ssp import items as item_rules
from ssp import java_protocol
from ssp.record import DEFECT, OK, SETUP_LEANING, SETUP_STANDING, Angle, Check, LadderRecord, Sticker

from . import layout as L


def ladder_position(lad: L.Ladder) -> tuple[float, float]:
    """Where the ladder is on the map: the middle of its footprint, without a pallet."""
    plain = lad if not lad.on_pallet else L.Ladder(**{**lad.__dict__, "on_pallet": False})
    centre, _, _ = plain.footprint()
    return centre


def truth_sticker(lad: L.Ladder) -> Sticker:
    s = lad.sticker
    if s.missing:
        return Sticker(found=False)
    if s.facing_wall:
        return Sticker(found=None)                         # it exists, but cannot be seen from the aisle
    if s.torn:
        return Sticker(found=True, readable=False, torn=True)
    if s.dirty:
        return Sticker(found=True, readable=False, dirty=True)
    if s.grid_empty or s.next_month is None:
        return Sticker(found=True, readable=True, grid_empty=True)
    return Sticker(found=True, readable=True, next_month=s.next_month, next_year=s.next_year, grid_empty=False,
                   dirty=False, confidence=1.0)


def truth_record(lad: L.Ladder, site: L.Site) -> LadderRecord:
    """The record a perfect inspection would write (no verdict yet: see truth_rows)."""
    kind = lad.checklist_type
    rec = LadderRecord(
        ladder_id=lad.inventory_number or lad.ladder_id, inventory_number=lad.inventory_number or None,
        ladder_type=kind, material=lad.material, rung_count=lad.rung_count, manufacturer=lad.manufacturer or None,
        article_number=lad.article_number or None, length_m=lad.length_m, location=f"{site.name} / {lad.room}",
        position_map=tuple(round(v, 3) for v in ladder_position(lad)), has_wheels=False, has_accessories=False,
        tread_type="rungs" if lad.ladder_type == L.LEANING or kind == "multipurpose" else "steps",
        setup=SETUP_LEANING if lad.ladder_type == L.LEANING and not lad.lying else SETUP_STANDING,
        sticker=truth_sticker(lad), base_height_m=lad.base_height_m)
    if lad.ladder_type == L.LEANING and not lad.lying:
        rec.angle = Angle(value_deg=lad.angle_deg, sigma_deg=0.0, view="truth")
    defects = {L.ANOMALY_ITEMS[a][0]: L.ANOMALY_ITEMS[a][1] for a in lad.anomalies}
    if lad.spreader_loose:
        defects["SPREADER_COMPLETE"] = L.ANOMALY_ITEMS["spreader_loose"][1]
    for item in C.ITEMS:
        if item.id in defects:
            rec.items[item.id] = Check(DEFECT, defects[item.id], 1.0, ["truth"])
        else:
            rec.items[item.id] = Check(OK, confidence=1.0, evidence=["truth"])
    item_rules.normalise(rec)
    return rec


def truth_rows(site: L.Site) -> list[dict]:
    """site.ground_truth() plus, per ladder, the truth record and where the ladder is."""
    import json
    import tempfile
    from pathlib import Path
    rows = site.ground_truth()
    records = [truth_record(lad, site) for lad in site.ladders]
    with tempfile.TemporaryDirectory(prefix="truth-") as work:
        verdicts = java_protocol.verdicts(records, Path(work), site.date)
    for row, rec, verdict in zip(rows, records, verdicts):
        rec.verdict = verdict
        row["record"] = json.loads(rec.to_json())
        row["position_map"] = list(rec.position_map)
        row["truth_verdict"] = verdict
    return rows

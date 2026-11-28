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
        tread_type="rungs" if lad.tread == "rung" else "steps",
        setup=SETUP_LEANING if lad.ladder_type == L.LEANING and not lad.lying else SETUP_STANDING,
        sticker=truth_sticker(lad), base_height_m=lad.base_height_m)
    if lad.ladder_type == L.LEANING and not lad.lying:
        rec.angle = Angle(value_deg=lad.angle_deg, sigma_deg=0.0, view="truth")
    defects = {L.ANOMALY_ITEMS[a][0]: L.ANOMALY_ITEMS[a][1] for a in lad.anomalies}
    if lad.spreader_loose:
        defects["SPREADER_COMPLETE"] = L.ANOMALY_ITEMS["spreader_loose"][1]
    if lad.half_open:
        defects["SPREADER_COMPLETE"] = "ladder only half open, spreader hanging slack"
    for item in C.ITEMS:
        if item.id in defects:
            rec.items[item.id] = Check(DEFECT, defects[item.id], 1.0, ["truth"])
        else:
            rec.items[item.id] = Check(OK, confidence=1.0, evidence=["truth"])
    item_rules.normalise(rec)
    return rec


SEVERITY = ("OK", "PLEASE_CHECK", "NOT_OK")


def gt_verdict(lad: L.Ladder) -> tuple[str, str]:
    """What the facts alone demand, from sources outside our rule set: (verdict, reason).
    "OK" means the facts demand nothing; the protocol's verdict then stands."""
    if lad.setup_fault:
        return "NOT_OK", f"set-up fault: {lad.setup_fault}"
    if lad.lying:                                          # not set up at all: a person must look. CONFIRM (PLEASE_CHECK)
        how = "on its side" if lad.lying_side else (f"fallen at {lad.lying_angle_deg:.0f} deg" if lad.lying_angle_deg else "flat")
        return "PLEASE_CHECK", f"lying ({how}), not set up"
    if lad.ladder_type == L.LEANING and not lad.lying:
        lo, hi = L.ANGLE_BAND_DEG[lad.tread]
        if not lo <= lad.angle_deg <= hi:
            return "NOT_OK", f"{lad.angle_deg:.0f} deg outside {lo:.0f}-{hi:.0f} deg for {lad.tread}s (DGUV 208-016)"
    return "OK", ""


def truth_rows(site: L.Site) -> list[dict]:
    """site.ground_truth() plus, per ladder, the truth record and where the ladder is."""
    import json
    import tempfile
    from pathlib import Path
    rows = site.ground_truth()
    if not site.ladders:
        return rows
    gt = [gt_verdict(lad) for lad in site.ladders]
    records = [truth_record(lad, site) for lad in site.ladders]
    with tempfile.TemporaryDirectory(prefix="truth-") as work:
        verdicts = java_protocol.verdicts(records, Path(work), site.date)
    for row, rec, verdict in zip(rows, records, verdicts):
        rec.verdict = verdict
        row["record"] = json.loads(rec.to_json())
        row["position_map"] = list(rec.position_map)
        row["truth_verdict"] = verdict
    for row, lad, (facts, why) in zip(rows, site.ladders, gt):
        # The stricter of the protocol's verdict on the truth record and what the facts demand:
        # a fact can only make the ground truth stricter, never easier.
        row["gt_verdict"] = max(row["truth_verdict"], facts, key=SEVERITY.index)
        row["gt_reason"] = why if SEVERITY.index(facts) > SEVERITY.index(row["truth_verdict"]) else ""
    for row, lad in zip(rows, site.ladders):
        (cx, cy), size, yaw = lad.footprint()
        row["footprint"] = {"centre": [round(cx, 3), round(cy, 3)], "size": [round(v, 3) for v in size], "yaw_deg": yaw}
        row["is_ladder"] = True
        row["setup"] = row["record"]["setup"]
    return rows


# Object classes of things that are not ladders, for the count of false records per class.
WALL_FIXTURE_SIZE = {"exit_door": (0.15, 1.0), "first_aid": (0.15, 0.4), "exit_sign": (0.1, 0.45), "extinguisher": (0.25, 0.25)}


def object_rows(site: L.Site) -> list[dict]:
    """Everything on the site that is NOT a ladder (is_ladder = false): walls, columns, big bags,
    pallets, distractors (sim/distractors.py), fixtures. Each with its floor rectangle, so that a
    record can be blamed on the nearest one."""
    import math
    from .fixtures import footprint
    out = []
    for b in (*site.boxes, *site.distractors):
        out.append({"name": b.name, "class": b.kind, "is_ladder": False, "centre": [round(v, 3) for v in b.center],
                    "size": [round(b.size[0], 3), round(b.size[1], 3)], "yaw_deg": b.yaw_deg, "height_m": round(b.size[2], 3)})
    for f in site.fixtures:
        fp = footprint(f)
        if fp is None or f.kind in WALL_FIXTURE_SIZE:                # hangs on the wall: a thin strip in front of it
            dx, dy = math.cos(math.radians(f.yaw_deg)), math.sin(math.radians(f.yaw_deg))
            depth, width = WALL_FIXTURE_SIZE.get(f.kind, (0.15, 0.4))
            fp = ((f.xy[0] + depth / 2 * dx, f.xy[1] + depth / 2 * dy), (depth, width), f.yaw_deg)
        (cx, cy), size, yaw = fp
        out.append({"name": f.name, "class": f.kind, "is_ladder": False, "centre": [round(cx, 3), round(cy, 3)],
                    "size": [round(v, 3) for v in size], "yaw_deg": yaw, "height_m": None})
    return out

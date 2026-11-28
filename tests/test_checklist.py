"""The checklist rule tables, the item-level decision, section 8 and the filled PDF."""
import datetime as dt
import json
import random

import pytest

from ssp import checklist as C
from ssp import items, java_protocol, outputs
from ssp.record import (DEFECT, NOT_APPLICABLE, NOT_ASSESSED, OK, UNCERTAIN, Angle, Check, LadderRecord, Sticker,
                        load_records)

TODAY = dt.date(2026, 11, 28)
PHOTO = ["p.jpg"]


def full_record(ladder_type="step", material="aluminium", **kw) -> LadderRecord:
    """Every item seen and fine, valid sticker, on the floor."""
    r = LadderRecord("T1", ladder_type=ladder_type, material=material, has_wheels=False, has_accessories=False,
                     base_height_m=0.0,
                     sticker=Sticker(found=True, readable=True, next_month=5, next_year=2027, confidence=0.95))
    if ladder_type in ("leaning", "extension", "rope", "sectional"):
        r.angle = Angle(value_deg=70.0, sigma_deg=1.0)
    for it in C.ITEMS:
        r.items[it.id] = Check(OK, confidence=0.9, evidence=list(PHOTO), source="vlm")
    for k, v in kw.items():
        setattr(r, k, v)
    return items.normalise(r)


def _photo(tmp_path):
    p = tmp_path / "evidence.jpg"
    p.write_bytes(b"jpeg")
    return p


# ------------------------------------------------------------------ rule table 1: applicability
APPLIES_ROWS = [
    # item, type, material, wheels, accessories, expected
    ("RAILS_DEFORMATION", "leaning", "aluminium", False, False, C.APPLICABLE),
    ("RAILS_DEFORMATION", "unknown", None, None, None, C.APPLICABLE),
    ("RAILS_WOOD_PROTECTION", "leaning", "wood", False, False, C.APPLICABLE),
    ("RAILS_WOOD_PROTECTION", "leaning", "aluminium", False, False, C.NOT_APPLICABLE),
    ("RAILS_WOOD_PROTECTION", "leaning", "steel", False, False, C.NOT_APPLICABLE),
    ("RAILS_WOOD_PROTECTION", "leaning", None, False, False, C.UNKNOWN),
    ("SPREADER_COMPLETE", "step", "aluminium", False, False, C.APPLICABLE),
    ("SPREADER_COMPLETE", "platform", "aluminium", False, False, C.APPLICABLE),
    ("SPREADER_COMPLETE", "multipurpose", "aluminium", False, False, C.APPLICABLE),
    ("SPREADER_COMPLETE", "leaning", "aluminium", False, False, C.NOT_APPLICABLE),
    ("SPREADER_COMPLETE", "extension", "aluminium", False, False, C.NOT_APPLICABLE),
    ("SPREADER_COMPLETE", "sectional", "aluminium", False, False, C.NOT_APPLICABLE),
    ("SPREADER_COMPLETE", "stool", "aluminium", False, False, C.NOT_APPLICABLE),
    ("SPREADER_COMPLETE", "unknown", "aluminium", False, False, C.UNKNOWN),
    ("SPREADER_COMPLETE", "other", "aluminium", False, False, C.UNKNOWN),
    ("SPREADER_FUNCTION", "leaning", "aluminium", False, False, C.NOT_APPLICABLE),
    ("SPREADER_DAMAGE", "step", "wood", False, False, C.APPLICABLE),
    ("FITTINGS_DAMAGE_CORROSION", "leaning", "aluminium", False, False, C.NOT_APPLICABLE),
    ("FITTINGS_DAMAGE_CORROSION", "extension", "aluminium", False, False, C.APPLICABLE),
    ("FITTINGS_COMPLETE", "step", "aluminium", False, False, C.APPLICABLE),
    ("FITTINGS_LUBRICATION", "multipurpose", "aluminium", False, False, C.APPLICABLE),
    ("FITTINGS_WEAR", "unknown", "aluminium", False, False, C.UNKNOWN),
    ("FEET_COMPLETE", "leaning", "aluminium", False, False, C.APPLICABLE),
    ("FEET_FUNCTION", "platform", "aluminium", True, False, C.APPLICABLE),
    ("FEET_FUNCTION", "platform", "aluminium", False, False, C.NOT_APPLICABLE),
    ("FEET_FUNCTION", "platform", "aluminium", None, False, C.UNKNOWN),
    ("ACCESSORIES_COMPLETE", "leaning", "aluminium", False, True, C.APPLICABLE),
    ("ACCESSORIES_COMPLETE", "leaning", "aluminium", False, False, C.NOT_APPLICABLE),
    ("ACCESSORIES_COMPLETE", "leaning", "aluminium", False, None, C.UNKNOWN),
    ("MARKING_INSTRUCTIONS", "stool", "plastic", False, False, C.APPLICABLE),
]


@pytest.mark.parametrize("item_id,ladder_type,material,wheels,accessories,expected", APPLIES_ROWS)
def test_applicability_row(item_id, ladder_type, material, wheels, accessories, expected):
    assert C.applicability(C.ITEM_BY_ID[item_id], ladder_type, material, wheels, accessories) == expected


def test_the_catalogue_is_the_form():
    assert len(C.ITEMS) == 23 and len({i.id for i in C.ITEMS}) == 23
    assert [i.number for i in C.ITEMS] == sorted(i.number for i in C.ITEMS)
    assert {i.group for i in C.ITEMS} == set(C.GROUPS)
    assert len(C.LADDER_TYPES) == 9 and len(C.MATERIALS) == 5


# ------------------------------------------------------------------ rule table 2: robot cannot judge
@pytest.mark.parametrize("item_id", sorted(C.ROBOT_CANNOT))
def test_items_a_camera_cannot_judge_are_never_ok(item_id, tmp_path):
    r = full_record("platform", has_wheels=True, has_accessories=True)   # a type where all of them apply
    for status in (OK, UNCERTAIN, NOT_ASSESSED):
        r.items[item_id] = Check(status, confidence=0.99, evidence=list(PHOTO), source="vlm")
        items.normalise(r)
        assert r.items[item_id].status == NOT_ASSESSED
        assert r.items[item_id].note == C.NOT_ASSESSABLE_NOTE
    r.items[item_id] = Check(DEFECT, "seen broken", 0.9, list(PHOTO), "vlm")
    items.normalise(r)
    assert r.items[item_id].status == DEFECT                  # a reported defect is never dropped
    r.items[item_id].evidence = [str(_photo(tmp_path))]
    # Decided by the Java protocol: a phase-1 defect is NOT_OK, a phase-2 defect (lubrication) PLEASE_CHECK;
    # a reported defect is never OK.
    expected = "PLEASE_CHECK" if item_id == "FITTINGS_LUBRICATION" else "NOT_OK"
    assert java_protocol.verdicts([r], tmp_path, TODAY) == [expected]


def test_robot_cannot_is_exactly_function_and_lubrication():
    assert C.ROBOT_CANNOT == {"SPREADER_FUNCTION", "FITTINGS_FUNCTION", "FITTINGS_LUBRICATION", "FEET_FUNCTION"}


def test_normalise_marks_not_applicable_and_never_invents_ok(tmp_path):
    r = full_record("leaning")
    assert r.items["SPREADER_COMPLETE"].status == NOT_APPLICABLE
    assert r.items["RAILS_WOOD_PROTECTION"].status == NOT_APPLICABLE
    assert r.items["FITTINGS_COMPLETE"].status == NOT_APPLICABLE
    assert r.criteria["spreader"].status == NOT_APPLICABLE
    empty = items.normalise(LadderRecord("E"))
    assert all(c.status != OK for c in empty.items.values())
    assert java_protocol.verdicts([empty], tmp_path, TODAY) == ["PLEASE_CHECK"]


def test_wrongly_marked_not_applicable_goes_back_to_open(tmp_path):
    r = full_record("step")
    r.items["SPREADER_COMPLETE"] = Check(NOT_APPLICABLE)
    items.normalise(r)
    assert r.items["SPREADER_COMPLETE"].status == NOT_ASSESSED
    assert java_protocol.verdicts([r], tmp_path, TODAY) == ["PLEASE_CHECK"]


def test_hard_defect_wins_when_profile_excludes_component(tmp_path):
    r = full_record("leaning")
    r.items["SPREADER_DAMAGE"] = Check(DEFECT, "Torn strap", 0.95, PHOTO, "vlm")
    items.normalise(r)
    assert r.items["SPREADER_DAMAGE"].status == DEFECT
    assert java_protocol.verdicts([r], tmp_path, TODAY) == ["NOT_OK"]


# ------------------------------------------------------------------ backwards compatibility
def test_older_records_still_load():
    records = load_records("examples/records.json")
    assert records and all(not r.items for r in records)
    for r in records:
        again = LadderRecord.from_dict(json.loads(r.to_json()))
        assert again.to_json() == r.to_json()


def test_new_fields_round_trip():
    r = full_record("step", inventory_number="NB-1", location="Halle 3", length_m=1.9)
    r.sticker.month_candidates = [3, 4]
    again = LadderRecord.from_dict(json.loads(r.to_json()))
    assert again.items["RAILS_DAMAGE"].source == "vlm" and again.location == "Halle 3"
    assert again.sticker.month_candidates == [3, 4]


def test_bad_status_and_source_are_rejected():
    with pytest.raises(ValueError):
        Check("fine")
    with pytest.raises(ValueError):
        Check(OK, source="guess")


# ------------------------------------------------------------------ outputs
def test_write_all_writes_every_file_and_keeps_duplicates_apart(tmp_path):
    a, b = full_record("step"), full_record("leaning")
    a.ladder_id = b.ladder_id = "NB/7"
    res = outputs.write_all([a, b], tmp_path, TODAY, pdf=False)
    assert res["exit"] == 0, res["errors"]
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["ladder_NB_7.json", "ladder_NB_7_2.json", "ladders", "protocol.csv", "protocol_java.log",
                     "records.json", "results.json"]
    back = load_records(str(tmp_path / "records.json"))
    assert len(back) == 2 and all(r.verdict in ("OK", "PLEASE_CHECK", "NOT_OK") for r in back)

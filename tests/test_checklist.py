"""The checklist rule tables, the item-level decision, section 8 and the filled PDF."""
import datetime as dt
import json
import random

import pytest

from ssp import checklist as C
from ssp import items, outputs
from ssp.decide import V_CHECK, V_NOT_OK, V_OK, Rules, apply, decide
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
def test_items_a_camera_cannot_judge_are_never_ok(item_id):
    r = full_record("platform", has_wheels=True, has_accessories=True)   # a type where all of them apply
    for status in (OK, UNCERTAIN, NOT_ASSESSED):
        r.items[item_id] = Check(status, confidence=0.99, evidence=list(PHOTO), source="vlm")
        items.normalise(r)
        assert r.items[item_id].status == NOT_ASSESSED
        assert r.items[item_id].note == C.NOT_ASSESSABLE_NOTE
    r.items[item_id] = Check(DEFECT, "seen broken", 0.9, list(PHOTO), "vlm")
    items.normalise(r)
    assert r.items[item_id].status == DEFECT                  # a reported defect is never dropped
    assert decide(r, TODAY)[0] == V_NOT_OK


def test_robot_cannot_is_exactly_function_and_lubrication():
    assert C.ROBOT_CANNOT == {"SPREADER_FUNCTION", "FITTINGS_FUNCTION", "FITTINGS_LUBRICATION", "FEET_FUNCTION"}


def test_normalise_marks_not_applicable_and_never_invents_ok():
    r = full_record("leaning")
    assert r.items["SPREADER_COMPLETE"].status == NOT_APPLICABLE
    assert r.items["RAILS_WOOD_PROTECTION"].status == NOT_APPLICABLE
    assert r.items["FITTINGS_COMPLETE"].status == NOT_APPLICABLE
    assert r.criteria["spreader"].status == NOT_APPLICABLE
    empty = items.normalise(LadderRecord("E"))
    assert all(c.status != OK for c in empty.items.values())
    assert decide(empty, TODAY)[0] == V_CHECK


def test_wrongly_marked_not_applicable_goes_back_to_open():
    r = full_record("step")
    r.items["SPREADER_COMPLETE"] = Check(NOT_APPLICABLE)
    items.normalise(r)
    assert r.items["SPREADER_COMPLETE"].status == NOT_ASSESSED
    assert decide(r, TODAY)[0] == V_CHECK


# ------------------------------------------------------------------ item-level decision
@pytest.mark.parametrize("ladder_type", ["step", "leaning", "platform", "stool", "extension", "sectional"])
def test_a_complete_clean_record_is_ok(ladder_type):
    assert decide(full_record(ladder_type), TODAY) == (V_OK, [])


@pytest.mark.parametrize("change,expected", [
    (Check(OK, confidence=0.9, evidence=[], source="vlm"), V_CHECK),          # no photo
    (Check(OK, confidence=None, evidence=list(PHOTO), source="vlm"), V_CHECK),  # no confidence
    (Check(OK, confidence=0.5, evidence=list(PHOTO), source="vlm"), V_CHECK),
    (Check(UNCERTAIN, confidence=0.9, evidence=list(PHOTO)), V_CHECK),
    (Check(NOT_ASSESSED), V_CHECK),
    (Check(DEFECT, "cracked", 0.9, list(PHOTO)), V_NOT_OK),
    (Check(DEFECT, "cracked", None, []), V_NOT_OK),                           # a defect needs no proof to count
    (Check(DEFECT, "maybe", 0.3, list(PHOTO)), V_CHECK),
])
def test_one_required_item_changes_the_verdict(change, expected):
    r = full_record("step")
    r.items["RAILS_DAMAGE"] = change
    assert decide(r, TODAY)[0] == expected


def test_fittings_a_camera_can_judge_must_be_seen_and_the_others_do_not_block():
    """A ladder with rust on its fittings was marked OK in simulation while fittings were optional."""
    r = full_record("step")
    assert decide(r, TODAY)[0] == V_OK                      # function and lubrication are open: a person's job
    r.items["FITTINGS_WEAR"] = Check(NOT_ASSESSED)
    assert decide(r, TODAY)[0] == V_CHECK
    r.items["FITTINGS_WEAR"] = Check(DEFECT, "worn hinge", 0.9, list(PHOTO))
    assert decide(r, TODAY)[0] == V_NOT_OK


def test_multipurpose_needs_its_setup():
    r = full_record("multipurpose")
    assert decide(r, TODAY)[0] == V_CHECK
    r.setup = "standing"
    assert decide(r, TODAY)[0] == V_OK
    r.setup, r.angle = "leaning", Angle(value_deg=82.0, sigma_deg=1.0)
    assert decide(r, TODAY)[0] == V_NOT_OK


def test_item_path_is_never_more_willing_to_say_ok_than_the_group_path():
    """For random records: whenever the item path says OK, the older group path does too."""
    rng = random.Random(7)
    statuses = [OK, OK, OK, OK, DEFECT, UNCERTAIN, NOT_ASSESSED]
    oks = 0
    for _ in range(400):
        r = full_record(rng.choice(["step", "leaning", "platform"]))
        for it in C.ITEMS:
            if rng.random() < 0.15:
                r.items[it.id] = Check(rng.choice(statuses), confidence=rng.choice([None, 0.4, 0.9]),
                                       evidence=rng.choice([[], list(PHOTO)]))
        items.normalise(r)
        by_items = decide(r, TODAY)[0]
        group_only = LadderRecord.from_dict({**json.loads(r.to_json()), "items": {}})
        if by_items == V_OK:
            oks += 1
            assert decide(group_only, TODAY)[0] == V_OK
    assert oks > 20                                         # the test did see OK cases


# ------------------------------------------------------------------ rule table 3: section 8
def test_section8_ok():
    r = apply(full_record("step"), TODAY)
    assert (r.verdict, r.result) == (V_OK, C.RESULT_OK) and r.inspected_on == "2026-11-28"
    assert "Datum der Anschaffung" in r.open_for_person and any("Funktionsfähigkeit" in x for x in r.open_for_person)


def test_section8_hard_defect_is_discard():
    r = full_record("step")
    r.items["RUNGS_DAMAGE"] = Check(DEFECT, "rung missing", 0.9, list(PHOTO))
    assert apply(r, TODAY).result == C.RESULT_DISCARD


def test_section8_soft_defect_is_repair():
    r = full_record("step")
    r.items["FEET_WEAR_DAMAGE"] = Check(DEFECT, "worn", 0.9, list(PHOTO))
    assert apply(r, TODAY).result == C.RESULT_REPAIR


def test_section8_hard_wins_over_soft():
    r = full_record("step")
    r.items["FEET_WEAR_DAMAGE"] = Check(DEFECT, "worn", 0.9, list(PHOTO))
    r.items["RAILS_DEFORMATION"] = Check(DEFECT, "bent", 0.9, list(PHOTO))
    assert apply(r, TODAY).result == C.RESULT_DISCARD


def test_section8_overdue_is_discard():
    r = full_record("step")
    r.sticker.next_month, r.sticker.next_year = 8, 2026
    assert apply(r, TODAY).result == C.RESULT_DISCARD


def test_section8_empty_grid_follows_the_rule_switch():
    r = full_record("step")
    r.sticker.grid_empty = True
    assert apply(r, TODAY).result is None and r.verdict == V_CHECK
    assert apply(r, TODAY, Rules(empty_grid_is_not_ok=True)).result == C.RESULT_DISCARD


def test_section8_setup_only_ticks_nothing_and_says_what_to_do():
    r = full_record("leaning")
    r.angle = Angle(value_deg=84.0, sigma_deg=1.0)
    apply(r, TODAY)
    assert r.verdict == V_NOT_OK and r.result is None
    assert r.remarks[0].startswith(C.SETUP_TEXT) and "Anstellwinkel 84.0°" in " ".join(r.remarks)
    r = full_record("step", base_height_m=0.144)
    apply(r, TODAY)
    assert r.verdict == V_NOT_OK and r.result is None and "Fußpunkt 14 cm über Boden" in r.remarks


def test_section8_please_check_ticks_nothing():
    r = full_record("step")
    r.sticker = Sticker()
    apply(r, TODAY)
    assert r.verdict == V_CHECK and r.result is None and r.remarks[0].startswith(C.PLEASE_CHECK_TEXT)


def test_section8_function_is_total():
    for verdict in (V_OK, V_CHECK, V_NOT_OK, None):
        for causes in (set(), {C.CAUSE_SETUP}, {C.CAUSE_SOFT_DEFECT, C.CAUSE_SETUP}, {c for c, _ in C.SECTION8}):
            result = C.section8_result(verdict, causes)
            assert result in (None, *C.RESULTS)
            assert (result == C.RESULT_OK) == (verdict == V_OK)


# ------------------------------------------------------------------ backwards compatibility
def test_older_records_still_load_and_decide_the_same():
    records = load_records("examples/records.json")
    assert records and all(not r.items for r in records)
    for r in records:
        before = decide(r, TODAY)
        again = LadderRecord.from_dict(json.loads(r.to_json()))
        assert decide(again, TODAY) == before


def test_new_fields_round_trip():
    r = apply(full_record("step", inventory_number="NB-1", location="Halle 3", length_m=1.9), TODAY)
    again = LadderRecord.from_dict(json.loads(r.to_json()))
    assert again.items["RAILS_DAMAGE"].source == "vlm" and again.result == r.result and again.location == "Halle 3"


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
    assert not res["errors"]
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["ladder_NB_7.json", "ladder_NB_7_2.json", "protocol.html", "records.json"]
    assert len(load_records(str(tmp_path / "records.json"))) == 2
    assert "8. Kontrollergebnis" in (tmp_path / "protocol.html").read_text(encoding="utf-8")

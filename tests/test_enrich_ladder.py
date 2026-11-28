import pytest

from ssp.items import normalise
from ssp.record import DEFECT, NOT_ASSESSED, OK, UNCERTAIN, Check, LadderRecord, Sticker
from tools.enrich_ladder import fill_record


def test_visual_report_fills_missing_fields_keeps_plaque_and_requires_review():
    original_label = Sticker(found=True, readable=True, next_month=8, next_year=2027)
    record = LadderRecord("L-1", material="steel", sticker=original_label, position_map=(1.0, 2.0))
    report = {
        "classification": {
            "ladder_type": {"value": "STEPLADDER", "confidence": 0.9},
            "material": {"value": "ALUMINIUM", "confidence": 0.9},
            "tread_type": {"value": "STEPS", "confidence": 0.4},
        },
        "items": [
            {"id": "RAILS_DAMAGE", "finding": "DEFECT", "confidence": 0.9, "photo": "model-name.jpg",
             "remark": "Cracked left rail"},
            {"id": "RUNGS_DAMAGE", "finding": "OK", "confidence": 0.9},
            {"id": "FEET_WEAR_DAMAGE", "finding": "UNCLEAR", "confidence": 0.3, "requested_view": "Show rear feet"},
            {"id": "SPREADER_FUNCTION", "finding": "OK", "confidence": 0.9},
            {"id": "RAILS_NO_PATCH", "finding": "DEFECT", "confidence": 0.9},
        ],
    }
    fill_record(record, report, "crop.jpg")
    normalise(record)
    assert record.ladder_type == "step"
    assert record.material == "steel"
    assert record.tread_type is None
    assert record.sticker is original_label
    assert record.position_map == (1.0, 2.0)
    assert record.items["RAILS_DAMAGE"] == Check(DEFECT, "Cracked left rail", 0.9, ["crop.jpg"], "vlm")
    assert record.items["RUNGS_DAMAGE"].status == OK                # one look is enough (ssp.patrol.MIN_OK_LOOKS = 1)
    assert record.items["FEET_WEAR_DAMAGE"].note == "Show rear feet"
    assert record.items["SPREADER_FUNCTION"].status == NOT_ASSESSED
    assert record.items["RAILS_NO_PATCH"].status == DEFECT


def test_visual_profile_and_findings_preserve_defects_and_prior_conflicts():
    defect = Check(DEFECT, "Frayed spreader", 0.95, ["old.jpg"], "vlm")
    record = LadderRecord("L-2", items={"SPREADER_DAMAGE": defect, "RAILS_DAMAGE": Check(OK)})
    report = {
        "classification": {"ladder_type": {"value": "LEANING_LADDER", "confidence": 0.99}},
        "items": [
            {"id": "SPREADER_DAMAGE", "finding": "OK", "confidence": 0.99},
            {"id": "RAILS_DAMAGE", "finding": "DEFECT", "confidence": 0.9},
        ],
    }
    fill_record(record, report, "crop.jpg")
    normalise(record)
    assert record.ladder_type == "unknown"
    assert record.items["SPREADER_DAMAGE"] == defect
    assert record.items["RAILS_DAMAGE"].status == DEFECT
    assert "conflicts with earlier OK" in record.items["RAILS_DAMAGE"].note


def test_duplicate_findings_are_rejected_before_merging():
    record = LadderRecord("L-3")
    entry = {"id": "FEET_COMPLETE", "finding": "OK", "confidence": 0.9}
    with pytest.raises(ValueError, match="Duplicate visual finding"):
        fill_record(record, {"classification": {}, "items": [entry, entry]}, "crop.jpg")
    assert not record.items
    assert not record.photos

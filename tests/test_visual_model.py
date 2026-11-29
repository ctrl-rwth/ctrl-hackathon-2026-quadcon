"""The visual model's merging of independent answers: never OK unless every run agrees."""
import pytest
from PIL import Image

from ssp import visual_model as vm


def answer(findings: dict, ladder_type="STEPLADDER", hinged=True, conf=0.9, spreader="TAUT"):
    """One model answer: every visual item OK unless given in findings."""
    items = []
    for item_id in sorted(vm.VISUAL_ITEMS):
        finding = findings.get(item_id, "OK")
        items.append({"id": item_id, "finding": finding, "confidence": conf,
                      "remark": "Holm links gerissen" if finding == "DEFECT" else None,
                      "requested_view": "näher" if finding == "UNCLEAR" else None})
    return {
        "description": "test",
        "structure": {"two_legs_hinged_at_top": hinged, "spreader_state": spreader},
        "classification": {"ladder_type": {"value": ladder_type, "confidence": 0.9},
                           "material": {"value": "ALUMINIUM", "confidence": 0.95},
                           "tread_type": {"value": None, "confidence": 0.2},
                           "has_wheels": {"value": False, "confidence": 0.9},
                           "has_accessories": {"value": None, "confidence": 0.3}},
        "items": items,
    }


def by_id(result):
    return {i["id"]: i for i in result["items"]}


BIG = (1200, 2400)


def test_all_runs_ok_gives_ok_with_lowest_confidence():
    runs = [answer({}, conf=0.95), answer({}, conf=0.85), answer({}, conf=0.9)]
    items = by_id(vm.merge_runs(runs, 3, BIG))
    assert items["RAILS_DAMAGE"] == {"id": "RAILS_DAMAGE", "finding": "OK", "confidence": 0.85}


def test_majority_defect_is_defect_single_defect_is_suspected_never_ok():
    two = [answer({"RAILS_DAMAGE": "DEFECT"}), answer({"RAILS_DAMAGE": "DEFECT"}), answer({})]
    assert by_id(vm.merge_runs(two, 3, BIG))["RAILS_DAMAGE"]["finding"] == "DEFECT"
    assert "2/3" in by_id(vm.merge_runs(two, 3, BIG))["RAILS_DAMAGE"]["remark"]
    one = [answer({"RAILS_DAMAGE": "DEFECT"}), answer({}), answer({})]
    item = by_id(vm.merge_runs(one, 3, BIG))["RAILS_DAMAGE"]
    # a defect with its confidence scaled by 1/3: below the protocol's 0.80, so "Mangel vermutet"
    assert item["finding"] == "DEFECT" and item["confidence"] < 0.8
    assert "nur 1/3" in item["remark"]


def test_disagreement_or_missing_run_is_unclear():
    mixed = [answer({"FEET_COMPLETE": "UNCLEAR"}), answer({}), answer({})]
    assert by_id(vm.merge_runs(mixed, 3, BIG))["FEET_COMPLETE"]["finding"] == "UNCLEAR"
    # Only 2 of 3 runs answered: nothing may become OK.
    partial = vm.merge_runs([answer({}), answer({})], 3, BIG)
    assert {i["finding"] for i in partial["items"]} == {"UNCLEAR"}
    assert partial["classification"] == {}


def test_item_left_out_by_a_run_is_unclear():
    a = answer({})
    a["items"] = [i for i in a["items"] if i["id"] != "RUNGS_DAMAGE"]
    assert by_id(vm.merge_runs([a, answer({}), answer({})], 3, BIG))["RUNGS_DAMAGE"]["finding"] == "UNCLEAR"


def test_small_crop_never_gives_ok_for_detail_items_but_keeps_defects():
    runs = [answer({"RUNGS_DAMAGE": "DEFECT"})] * 3
    items = by_id(vm.merge_runs(runs, 3, (217, 421)))
    assert items["RAILS_WEAR"]["finding"] == "UNCLEAR"
    assert "421 px" in items["RAILS_WEAR"]["requested_view"]
    assert items["RUNGS_DAMAGE"]["finding"] == "DEFECT"
    assert items["RAILS_DEFORMATION"]["finding"] == "OK"        # overall shape is visible when small


def test_type_kept_only_when_runs_and_structure_agree():
    agree = vm.merge_runs([answer({})] * 3, 3, BIG)["classification"]
    assert agree["ladder_type"] == {"value": "STEPLADDER", "confidence": 0.9}
    assert agree["material"]["value"] == "ALUMINIUM"
    assert "tread_type" not in agree                     # null value is not a value
    assert agree["has_wheels"]["value"] is False
    # The real failure: a collapsed stepladder called a leaning ladder although it has two legs.
    contradiction = vm.merge_runs([answer({}, ladder_type="LEANING_LADDER", hinged=True)] * 3, 3, BIG)
    assert "ladder_type" not in contradiction["classification"]
    unknown = vm.merge_runs([answer({}, hinged=None)] * 3, 3, BIG)
    assert "ladder_type" not in unknown["classification"]
    disputed = vm.merge_runs([answer({}), answer({}), answer({}, ladder_type="PLATFORM_LADDER")], 3, BIG)
    assert "ladder_type" not in disputed["classification"]


def test_schema_is_strict_and_lists_every_visual_item():
    schema = vm.response_schema()

    def check(node):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
            for child in node["properties"].values():
                check(child)
        if node.get("type") == "array":
            check(node["items"])
    check(schema)
    assert set(schema["properties"]["items"]["items"]["properties"]["id"]["enum"]) == vm.VISUAL_ITEMS
    assert "SPREADER_FUNCTION" not in vm.VISUAL_ITEMS               # robot cannot test function


def test_sections_follow_the_longer_side():
    assert vm.sections(Image.new("RGB", (217, 421))) == []
    tall = vm.sections(Image.new("RGB", (600, 2000)))
    assert [s.size for s in tall] == [(600, 800)] * 3
    lying = vm.sections(Image.new("RGB", (2000, 600)))
    assert [s.size for s in lying] == [(800, 600)] * 3
    content = vm.build_content(Image.new("RGB", (600, 2000)))
    assert sum(1 for c in content if c["type"] == "input_image") == 4


def test_analyze_asks_independently_and_sums_usage():
    calls = []

    def fake(content):
        calls.append(content)
        return answer({}), {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15,
                            "input_tokens_details": {"cached_tokens": 2}}
    result, usage = vm.analyze_ladder(Image.new("RGB", (900, 1800)), runs=3, ask=fake)
    assert len(calls) == 3
    assert usage == {"input_tokens": 30, "output_tokens": 15, "total_tokens": 45,
                     "input_tokens_details": {"cached_tokens": 6}}
    assert by_id(result)["RAILS_DAMAGE"]["finding"] == "OK"


def test_failed_run_blocks_ok_and_all_failed_raises():
    state = {"n": 0}

    def flaky(content):
        state["n"] += 1
        if state["n"] == 2:
            raise ValueError("Visual model request failed (HTTP 500)")
        return answer({}), None
    result, _ = vm.analyze_ladder(Image.new("RGB", (900, 1800)), runs=3, ask=flaky)
    assert {i["finding"] for i in result["items"]} == {"UNCLEAR"}
    assert result["errors"] == ["Visual model request failed (HTTP 500)"]

    def broken(content):
        raise ValueError("down")
    with pytest.raises(ValueError, match="down"):
        vm.analyze_ladder(Image.new("RGB", (900, 1800)), runs=2, ask=broken)

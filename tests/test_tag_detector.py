"""The "do not use" tag (Judy's YOLO model): detector wrapper, ladder JSON, Java verdict.

The model itself is replaced by fixed boxes except in the last test, which loads the real
weights if ultralytics is installed. The Java tests need `gradle -p protocol jar` once.
"""
import datetime as dt
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from ssp import java_protocol, tag_detector
from ssp.record import LadderRecord
from tools import inspect_ladder as IL

ROOT = Path(__file__).resolve().parents[1]
WHEN = dt.datetime(2026, 11, 28, 10).astimezone()


def test_python_skip_threshold_equals_the_java_rule():
    java = (ROOT / "protocol/src/main/java/quadcon/protocol/rules/TagRules.java").read_text(encoding="utf-8")
    value = float(re.search(r"TAG_MIN_CONFIDENCE = ([0-9.]+);", java).group(1))
    assert tag_detector.SKIP_INSPECTION_CONFIDENCE == value


def test_check_reports_the_strongest_box_and_saves_evidence(tmp_path):
    crop = Image.new("RGB", (100, 200), "white")
    boxes = [((10, 10, 40, 60), 0.83), ((50, 50, 90, 90), 0.2)]
    found = tag_detector.check(crop, tmp_path / "tag.jpg", detector=lambda image: boxes)
    assert found["confidence"] == 0.83 and len(found["boxes"]) == 2
    with Image.open(found["photo"]) as drawn:
        assert drawn.getpixel((10, 30)) != (255, 255, 255)      # the box is drawn
    none = tag_detector.check(crop, tmp_path / "none.jpg", detector=lambda image: [])
    assert none["confidence"] == 0.0 and Path(none["photo"]).is_file()
    assert tag_detector.tagged(0.6) and not tag_detector.tagged(0.59) and not tag_detector.tagged(None)


def test_tag_block_takes_the_strongest_photo():
    assert IL.tag_block([]) is None
    block = IL.tag_block([{"confidence": 0.1, "photo": "a.jpg"}, {"confidence": 0.7, "photo": "b.jpg"}])
    assert block == {"confidence": 0.7, "photo": "b.jpg"}


def _verdict(tmp_path, doc):
    ladders = tmp_path / "ladders"
    ladders.mkdir()
    (ladders / "001_x.json").write_text(json.dumps(doc), encoding="utf-8")
    proc = IL.run_java(ladders, tmp_path, WHEN.date(), "Test", pdf=False, telegram=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))["ladders"][0]


def _label_doc(tmp_path):
    example = json.loads((ROOT / "protocol/examples/01_stepladder_ok.json").read_text(encoding="utf-8"))
    photo = tmp_path / "label.jpg"
    Image.new("RGB", (40, 40)).save(photo)
    return {"schema_version": 1, "label": dict(example["label"], photo=str(photo))}


def test_tagged_ladder_is_not_ok_without_any_visual_look(tmp_path):
    photo = tmp_path / "tag_front.jpg"
    Image.new("RGB", (40, 40)).save(photo)
    doc = IL.ladder_json(_label_doc(tmp_path), [], WHEN, tag={"confidence": 0.83, "photo": str(photo)},
                         overview=str(photo))
    assert "items" not in doc and doc["photo_overview"] == str(photo)
    result = _verdict(tmp_path, doc)
    assert result["verdict"] == "NOT_OK" and result["out_of_service"] is True
    assert [r["item"] for r in result["reasons"]] == ["OUT_OF_SERVICE_TAG"]
    assert result["open_items"] == []


def test_maybe_a_tag_is_never_ok(tmp_path):
    photo = tmp_path / "tag_front.jpg"
    Image.new("RGB", (40, 40)).save(photo)
    doc = IL.ladder_json(_label_doc(tmp_path), [], WHEN, tag={"confidence": 0.42, "photo": str(photo)})
    result = _verdict(tmp_path, doc)
    assert result["verdict"] == "PLEASE_CHECK" and result["out_of_service"] is False
    assert "OUT_OF_SERVICE_TAG" in {r["item"] for r in result["open_items"]}


def test_record_fields_reach_the_ladder_json(tmp_path):
    rec = LadderRecord("L1", out_of_service_tag_confidence=0.912345, out_of_service_tag_photo="f1_tag1.jpg")
    (tmp_path / "f1_tag1.jpg").write_bytes(b"x")
    doc = java_protocol.to_ladder_json(rec, WHEN, photo_dir=tmp_path)
    assert doc["out_of_service_tag"] == {"confidence": 0.912, "photo": str(tmp_path / "f1_tag1.jpg")}
    assert "out_of_service_tag" not in java_protocol.to_ladder_json(LadderRecord("L2"), WHEN)
    again = LadderRecord.from_dict(json.loads(rec.to_json()))
    assert again.out_of_service_tag_confidence == 0.912345


def test_patrol_skips_the_visual_model_for_a_tagged_ladder(tmp_path):
    from tools import patrol_vision as PV
    rec, c = LadderRecord("L1"), PV.Choice("L1", "f1.jpg")
    crop = Image.new("RGB", (60, 120))
    check = lambda image, path: tag_detector.check(image, path, detector=lambda i: [((1, 1, 20, 20), 0.9)])
    assert PV.look_for_tag(rec, crop, tmp_path, "f1_tag1.jpg", c, check) is True
    assert rec.out_of_service_tag_confidence == 0.9 and rec.out_of_service_tag_photo == "f1_tag1.jpg"
    assert (tmp_path / "f1_tag1.jpg").is_file()

    def broken(image, path):
        raise OSError("weights missing")
    rec2, c2 = LadderRecord("L2"), PV.Choice("L2", "f2.jpg")
    assert PV.look_for_tag(rec2, crop, tmp_path, "f2_tag.jpg", c2, broken) is False
    assert rec2.out_of_service_tag_confidence is None and "tag model failed" in c2.outcome


def test_real_weights_have_the_tag_class():
    pytest.importorskip("ultralytics")
    if not tag_detector.MODEL_PATH.is_file():
        pytest.skip("DinoVLM/models/best.pt not checked out")
    blank = Image.new("RGB", (320, 640), "grey")
    assert tag_detector.detect(blank) == []                      # nothing on a plain grey image

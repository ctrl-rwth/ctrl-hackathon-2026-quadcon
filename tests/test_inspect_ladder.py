"""tools/inspect_ladder.py: label block + visual looks -> one ladder JSON -> Java verdict.

Runs the real Java protocol (needs `gradle -p protocol jar` once); the models are replaced by
fixed answers, so no API key is needed.
"""
import datetime as dt
import json
from pathlib import Path

from PIL import Image

from ssp import visual_model as vm
from tools import inspect_ladder as IL

ROOT = Path(__file__).resolve().parents[1]
TODAY = dt.date(2026, 11, 28)


def label_doc(tmp_path):
    """The label block of the OK example, as the Java label command would write it."""
    example = json.loads((ROOT / "protocol/examples/01_stepladder_ok.json").read_text(encoding="utf-8"))
    photo = tmp_path / "label.jpg"
    Image.new("RGB", (40, 40)).save(photo)
    label = dict(example["label"], photo=str(photo))
    return {"schema_version": 1, "inspected_at": "2026-11-28T10:00:00+01:00", "label": label}


def look(tmp_path, name, findings, ladder_type="STEPLADDER"):
    crop = tmp_path / f"{name}.jpg"
    Image.new("RGB", (40, 40)).save(crop)
    items = [{"id": i, "finding": findings.get(i, "OK"), "confidence": 0.9,
              "remark": "Spreizgurt hängt durch" if findings.get(i) == "DEFECT" else None}
             for i in sorted(vm.VISUAL_ITEMS)]
    return {"crop": str(crop), "inspection": {
        "classification": {"ladder_type": {"value": ladder_type, "confidence": 0.9},
                           "has_wheels": {"value": False, "confidence": 0.9}},
        "items": items}}


def verdict(tmp_path, doc):
    ladders = tmp_path / "ladders"
    ladders.mkdir()
    (ladders / "001_x.json").write_text(json.dumps(doc), encoding="utf-8")
    proc = IL.run_java(ladders, tmp_path, TODAY, "Test", pdf=False, telegram=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))["ladders"][0]


def test_label_and_visual_end_in_one_ladder_json(tmp_path):
    doc = IL.ladder_json(label_doc(tmp_path), [look(tmp_path, "a", {})], dt.datetime(2026, 11, 28, 10).astimezone())
    assert doc["label"]["ladder_id"] == "LE100001"
    assert doc["detection"] == {"ladder_type": "STEPLADDER", "ladder_type_confidence": 0.9, "has_wheels": False}
    assert {i["id"] for i in doc["items"]} == vm.VISUAL_ITEMS
    assert all(i["photo"].endswith("a.jpg") for i in doc["items"])


def test_defect_seen_in_one_photo_makes_the_ladder_not_ok(tmp_path):
    looks = [look(tmp_path, "front", {}), look(tmp_path, "side", {"SPREADER_COMPLETE": "DEFECT"})]
    doc = IL.ladder_json(label_doc(tmp_path), looks, dt.datetime(2026, 11, 28, 10).astimezone())
    result = verdict(tmp_path, doc)
    assert result["verdict"] == "NOT_OK"
    assert any("Spreizgurt" in r["text"] for r in result["reasons"])


def test_visual_type_alone_cannot_drop_the_spreader_check(tmp_path):
    # No label, the model calls a stepladder a leaning ladder: the spreader must stay open.
    doc = IL.ladder_json(None, [look(tmp_path, "a", {}, ladder_type="LEANING_LADDER")],
                         dt.datetime(2026, 11, 28, 10).astimezone())
    result = verdict(tmp_path, doc)
    assert result["verdict"] != "OK"
    # Not dropped as "does not apply": open (STRENG) or a hint (PRAXIS, the default since 29 Nov).
    listed = {r["item"] for r in result["open_items"] + result["hints"]}
    assert "SPREADER_COMPLETE" in listed


def test_photos_disagreeing_on_type_give_no_type(tmp_path):
    looks = [look(tmp_path, "a", {}), look(tmp_path, "b", {}, ladder_type="LEANING_LADDER")]
    assert "ladder_type" not in IL.detection_block(looks)


def test_inspect_photo_uses_the_most_confident_ladder_and_notes_it(tmp_path):
    photo = tmp_path / "p.jpg"
    Image.new("RGB", (100, 200)).save(photo)
    boxes = [([0, 0, 50, 100], 0.4), ([10, 10, 90, 190], 0.8)]
    seen = {}

    def analyze(crop):
        seen["size"] = crop.size
        return {"classification": {}, "items": []}, None
    trace = IL.inspect_photo(photo, tmp_path / "crops", analyze=analyze, detector=lambda image: boxes)
    assert "2 Leitern" in trace["note"]
    assert trace["detection"]["confidence"] == 0.8
    assert seen["size"][1] > 150
    none = IL.inspect_photo(photo, tmp_path / "crops", analyze=analyze, detector=lambda image: [])
    assert none["note"].startswith("Keine Leiter")
    assert Path(none["crop"]).name == "visual_p_2.jpg"

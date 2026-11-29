"""The bridge to the Java protocol (ssp/java_protocol.py).

The first group checks the translation LadderRecord -> ladder JSON without Java. The second runs
the real Java program (needs `gradle -p protocol jar` once); these tests show that the patrol's
records get the verdicts of the one rule set."""
import datetime as dt
import json

import pytest

from ssp import checklist as C
from ssp import items, java_protocol as J
from ssp.record import DEFECT, NOT_ASSESSED, OK, UNCERTAIN, Angle, Check, LadderRecord, Sticker

TODAY = dt.date(2026, 11, 28)
WHEN = dt.datetime(2026, 11, 28, 10, 0, tzinfo=dt.timezone.utc)


@pytest.fixture
def photos(tmp_path):
    d = tmp_path / "photos"
    d.mkdir()
    for name in ("over.jpg", "label.jpg", "item.jpg"):
        (d / name).write_bytes(b"jpeg")
    return d


def record(ladder_type="leaning", **kw) -> LadderRecord:
    r = LadderRecord("LE734255", inventory_number="LE734255", ladder_type=ladder_type, material="aluminium",
                     tread_type="rungs", has_wheels=False, has_accessories=False, base_height_m=0.0,
                     photos=["over.jpg"],
                     sticker=Sticker(found=True, readable=True, next_month=5, next_year=2027, grid_empty=False,
                                     confidence=0.95, evidence=["label.jpg"]))
    r.angle = Angle(value_deg=70.0, sigma_deg=1.0, evidence=["over.jpg"])
    for it in C.ITEMS:
        r.items[it.id] = Check(OK, confidence=0.9, evidence=["item.jpg"], source="vlm")
    for k, v in kw.items():
        setattr(r, k, v)
    return items.normalise(r)


# ---------------------------------------------------------------- translation (no Java needed)
def test_record_becomes_ladder_json(photos):
    d = J.to_ladder_json(record(), WHEN, photos)
    assert d["schema_version"] == 1 and d["inspected_at"] == "2026-11-28T10:00:00+00:00"
    assert d["photo_overview"] == str((photos / "over.jpg").resolve())
    assert d["label"]["ladder_id"] == "LE734255" and d["label"]["next_inspection_month"] == 5
    assert d["label"]["photo"].endswith("label.jpg")
    assert d["detection"] == {"ladder_type": "LEANING_LADDER", "ladder_type_confidence": J.FUSED_CONFIDENCE,
                              "material": "ALUMINIUM", "material_confidence": J.FUSED_CONFIDENCE,
                              "tread_type": "RUNGS", "tread_type_confidence": J.FUSED_CONFIDENCE,
                              "has_wheels": False, "has_accessories": False}
    assert d["placement"]["angle_deg"] == 70.0 and d["placement"]["on_pallet"] is False
    ids = {i["id"] for i in d["items"]}
    assert "RAILS_DEFORMATION" in ids
    assert "SPREADER_COMPLETE" not in ids                       # not applicable: the protocol decides that itself
    assert not ids & C.ROBOT_CANNOT                             # not assessed: never sent as OK


def test_statuses_and_unknowns():
    r = record()
    r.items["RAILS_DAMAGE"] = Check(DEFECT, "crack", 0.9, ["nope.jpg"], "vlm")
    r.items["RAILS_WEAR"] = Check(UNCERTAIN, "blurred", 0.5, [], "vlm")
    r.items["RUNGS_WEAR"] = Check(NOT_ASSESSED)
    r.sticker = Sticker()                                       # label never seen
    r.base_height_m = None
    r.angle = Angle()
    d = J.to_ladder_json(r, WHEN, None, notes=["seen only twice: may not be a ladder"])
    by_id = {i["id"]: i for i in d["items"]}
    assert by_id["RAILS_DAMAGE"]["finding"] == "DEFECT" and by_id["RAILS_DAMAGE"]["remark"] == "crack"
    assert "photo" not in by_id["RAILS_DAMAGE"]                 # missing file: no photo, so never OK
    assert by_id["RAILS_WEAR"]["finding"] == "UNCLEAR"
    assert "RUNGS_WEAR" not in by_id
    assert "label" not in d and "placement" not in d
    assert d["perception_notes"] == ["seen only twice: may not be a ladder"]


def test_pallet_dirty_label_and_ambiguous_month(photos):
    r = record(base_height_m=0.14)
    r.sticker = Sticker(found=True, readable=True, dirty=True, confidence=0.9, month_candidates=[3, 4])
    d = J.to_ladder_json(r, WHEN, photos)
    assert d["placement"]["on_pallet"] is True
    assert d["label"]["readable"] is False
    assert d["label"]["next_inspection_month_candidates"] == [3, 4]


def test_types_and_materials_map_both_ways():
    assert set(J.TYPE_TO_JAVA) == set(C.LADDER_TYPES)
    assert set(J.MATERIAL_TO_JAVA) == set(C.MATERIALS)
    for k, v in J.TYPE_TO_JAVA.items():
        assert J.JAVA_TO_TYPE[v] == k


def test_java_label_becomes_label_reading():
    label = {"present": True, "readable": True, "confidence": 0.78, "ladder_id": "LE734255",
             "ladder_id_barcode": None, "manufacturer": "Layher", "ladder_type": "STEPLADDER",
             "material": None, "rungs": 10, "length_m": 2.5, "article_number": "1043.010",
             "inspection_grid_empty": False, "next_inspection_year": 2026, "next_inspection_month": None,
             "next_inspection_month_candidates": [3, 4]}
    r = J.label_json_to_reading(label, "/tmp/l.jpg")
    assert r.inventory_number == "LE734255" and r.ladder_type == "step" and r.rung_count == 10
    assert r.sticker.month_candidates == [3, 4] and r.sticker.next_month is None and r.sticker.confidence == 0.78
    assert r.note == ""                                         # a note would become a doubt
    label["ladder_id_barcode"] = "LE999999"
    assert J.label_json_to_reading(label, "/tmp/l.jpg").inventory_number == "LE999999"   # barcode wins


def test_missing_jar_is_a_clear_error(monkeypatch, tmp_path):
    monkeypatch.setattr(J, "JAR", tmp_path / "missing.jar")
    with pytest.raises(J.JavaProtocolError, match="gradle -p protocol jar"):
        J.find_jar()


# ---------------------------------------------------------------- the real Java program
def run(records, tmp_path, photos, **kw):
    return J.run_protocol(records, tmp_path / "out", TODAY, location="Halle 3", photo_dir=photos, **kw)


def test_verdicts_come_from_java(tmp_path, photos):
    overdue = record()
    overdue.sticker.next_month, overdue.sticker.next_year = 3, 2026
    pallet = record(base_height_m=0.14)
    steep = record()
    steep.angle = Angle(value_deg=82.0, sigma_deg=1.0, evidence=["over.jpg"])
    doubt = record()
    clean = record()
    recs = [overdue, pallet, steep, doubt, clean]
    res = run(recs, tmp_path, photos, notes=[[], [], [], ["seen only twice: may not be a ladder"], []])
    assert res["exit"] == 0, res["errors"]
    assert [r.verdict for r in recs[:4]] == ["NOT_OK", "NOT_OK", "NOT_OK", "PLEASE_CHECK"]
    assert "überfällig" in overdue.reasons[0]
    assert "Palette" in pallet.reasons[0]
    assert "zu steil" in steep.reasons[0]
    assert any("may not be a ladder" in x for x in doubt.remarks)
    assert overdue.result == "discard" and overdue.inspected_on == "2026-11-28"
    # Every assessable item fine, label valid, angle fine: still not OK, because the items a camera
    # cannot judge (fittings, lubrication of a ladder with fittings) stay open. Open team question.
    assert clean.verdict in ("OK", "PLEASE_CHECK")
    assert len(list((tmp_path / "out" / "pdf").glob("*.pdf"))) == 5
    results = json.loads((tmp_path / "out" / "results.json").read_text())["ladders"]
    assert [r["input_file"] for r in results] == [f"{i:03d}_LE734255.json" for i in range(1, 6)]


def test_no_ladder_is_a_valid_result_with_an_empty_protocol(tmp_path, photos):
    res = run([], tmp_path, photos)
    assert res["exit"] == 0 and res["errors"] == []
    assert json.loads((tmp_path / "out" / "results.json").read_text())["ladders"] == []
    assert len((tmp_path / "out" / "protocol.csv").read_text(encoding="utf-8").splitlines()) == 1     # the header only
    assert not list((tmp_path / "out" / "ladders").iterdir())
    # The patrol's own files are written around it: an empty records.json.
    from ssp import outputs
    result = outputs.write_all([], tmp_path / "all", TODAY, site="Halle 3")
    assert result["errors"] == [] and json.loads((tmp_path / "all" / "records.json").read_text()) == []


def test_a_patrol_that_found_no_ladder_ends_with_an_empty_protocol_not_an_error(tmp_path):
    from ssp.patrol import Patrol, decide_and_write
    patrol = Patrol(detector=None, out_dir=tmp_path)                 # nothing was observed: no track, no record
    records, result = decide_and_write(patrol, TODAY, "Halle 3")
    assert records == [] and result["exit"] == 0 and result["errors"] == []
    assert json.loads((tmp_path / "records.json").read_text()) == []
    assert json.loads((tmp_path / "results.json").read_text())["ladders"] == []
    assert (tmp_path / "protocol.csv").is_file()


def test_unsafe_truth_is_never_ok(tmp_path):
    """A perfectly observed defect, overdue label or pallet never gives OK."""
    bad = [record(), record(), record(base_height_m=0.2)]
    bad[0].items["RAILS_DAMAGE"] = Check(DEFECT, "crack", 1.0, ["truth"])
    bad[1].sticker = Sticker(found=True, readable=True, grid_empty=True, confidence=1.0)
    assert "OK" not in J.verdicts(bad, tmp_path, TODAY)


def test_telegram_without_credentials_keeps_the_protocol(tmp_path, photos, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    r = record()
    res = run([r], tmp_path, photos, telegram=True)
    assert res["exit"] == 3 and r.verdict is not None
    assert (tmp_path / "out" / "protocol.csv").is_file()
    assert any("TELEGRAM_BOT_TOKEN" in e for e in res["errors"])


def test_the_course_id_is_taken_from_the_transcription_only_when_it_is_the_only_one():
    from ssp.java_protocol import course_id
    assert course_id("Layher L3 | Stufen Treppenstehleiter | 1062.008") == "L3"
    assert course_id("Plattformtritt L 4 | Alu-Tritt") == "L4"
    assert course_id("HACA L6 | ... | L2") is None            # two ids: none is used
    assert course_id("LE534306 | 1-teilig | Layher") is None   # a serial number is not the box
    assert course_id(None) is None and course_id("") is None


def test_what_the_reader_wrote_down_from_a_label_it_calls_unreadable_does_not_reach_the_form():
    """Bag all_20261128_214907, 29 Nov: readable false, confidence 0.45, manufacturer "Munk" on a HACA label."""
    label = {"present": True, "readable": False, "confidence": 0.45, "manufacturer": "Munk", "ladder_type": "STEPLADDER",
             "rungs": 8, "inspection_grid_empty": True, "ladder_id": "X1"}
    r = J.label_json_to_reading(label, "/tmp/l.jpg")
    assert r.sticker.found is True and r.sticker.readable is False and r.sticker.confidence == 0.45
    assert (r.manufacturer, r.ladder_type, r.rung_count, r.inventory_number, r.sticker.grid_empty) == (None, None, None, None, None)
    assert J.label_json_to_reading({**label, "ladder_id_barcode": "LE999999"}, "/tmp/l.jpg").inventory_number == "LE999999"
    readable = J.label_json_to_reading({**label, "readable": True}, "/tmp/l.jpg")
    assert readable.manufacturer == "Munk" and readable.rung_count == 8 and readable.sticker.grid_empty is True


def test_an_id_the_reader_is_not_sure_of_is_not_written_into_the_form():
    """tour4_paul_model, 29 Nov: "LE454354" with the reader's confidence 0.70, for a sticker that says LE534306."""
    label = {"present": True, "readable": True, "confidence": 0.75, "ladder_id": "LE454354", "ladder_id_confidence": 0.7, "manufacturer": "Layher"}
    r = J.label_json_to_reading(label, "/tmp/l.jpg")
    assert r.inventory_number is None and r.manufacturer == "Layher"
    assert J.label_json_to_reading({**label, "ladder_id_confidence": 0.9}, "/tmp/l.jpg").inventory_number == "LE454354"
    assert J.label_json_to_reading({**label, "ladder_id_confidence": None}, "/tmp/l.jpg").inventory_number == "LE454354"     # no confidence given: taken
    assert J.label_json_to_reading({**label, "ladder_id_barcode": "LE534306"}, "/tmp/l.jpg").inventory_number == "LE534306"   # a barcode is not a guess


def test_the_readers_confidence_in_its_own_id_is_not_put_on_the_course_id():
    """tour4_paul_model, 29 Nov: record id "L3" (the course box), reader id "LE454354" at 0.70 -> the form was UNIDENTIFIED-1."""
    import datetime as dt
    from ssp.record import LadderRecord, Sticker
    rec = LadderRecord(ladder_id="L3", inventory_number="L3", sticker=Sticker(found=True, readable=True, confidence=0.75))
    when = dt.datetime(2026, 11, 29, 6, 0)
    doc = J.to_ladder_json(rec, when, label_extra={"readable": True, "ladder_id": "LE454354", "ladder_id_confidence": 0.7, "tread_type": "STEPS"})
    assert doc["label"]["ladder_id"] == "L3" and "ladder_id_confidence" not in doc["label"] and doc["label"]["tread_type"] == "STEPS"
    same = J.to_ladder_json(rec, when, label_extra={"readable": True, "ladder_id": "L3", "ladder_id_confidence": 0.7})
    assert same["label"]["ladder_id_confidence"] == 0.7           # the reader's own id: its confidence goes with it

"""The OpenAI request cap and the visual model step of the bag patrol. No network: nothing is sent."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from ssp import openai_budget, visual_model
from ssp.record import OK, LadderRecord
from ssp.tracker import Sighting, Track

cv2 = pytest.importorskip("cv2")
pytest.importorskip("PIL")
from tools import patrol_vision  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_count():
    openai_budget.reset()
    yield
    openai_budget.reset()


def _photo(folder, name, sharp: bool, size=(480, 640)):
    rng = np.random.default_rng(1)
    image = (rng.integers(0, 2, (size[0] // 8, size[1] // 8)) * 255).astype(np.uint8)
    image = cv2.resize(image, (size[1], size[0]), interpolation=cv2.INTER_NEAREST)
    if not sharp:
        image = cv2.GaussianBlur(image, (0, 0), 6)
    cv2.imwrite(str(folder / f"{name}.jpg"), cv2.cvtColor(image, cv2.COLOR_GRAY2BGR))


def _sighting(name, box, range_m=2.0):
    return Sighting(name, 0.0, box, 0.8, (1.0, 1.0), range_m)


def _patrol(tmp_path, tracks):
    photos = tmp_path / "photos"
    photos.mkdir(exist_ok=True)
    return SimpleNamespace(photo_dir=photos, out=tmp_path, tracks=lambda: tracks)


def test_the_cap_counts_every_request_and_refuses_the_one_too_many():
    for k in range(openai_budget.OPENAI_REQUEST_CAP):
        openai_budget.spend(1, f"request {k}")
    assert openai_budget.remaining() == 0
    with pytest.raises(openai_budget.CapReached, match="not sent"):
        openai_budget.spend(1, "one more")
    assert openai_budget.spent() == openai_budget.OPENAI_REQUEST_CAP          # the refused one is not counted
    openai_budget.reset()
    with pytest.raises(openai_budget.CapReached):                               # all or nothing
        openai_budget.spend(openai_budget.OPENAI_REQUEST_CAP + 1, "a label read that does not fit")
    assert openai_budget.spent() == 0


def test_the_visual_model_sends_nothing_at_the_cap(monkeypatch):
    pytest.importorskip("openai")
    from PIL import Image
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-key")
    openai_budget.spend(openai_budget.OPENAI_REQUEST_CAP, "used up")
    with pytest.raises(openai_budget.CapReached):
        visual_model.analyze_ladder(Image.new("RGB", (32, 32)))


def test_the_photo_chosen_is_the_sharpest_of_the_close_ups(tmp_path):
    _photo(tmp_path, "far_sharp", True)
    _photo(tmp_path, "near_blurred", False)
    _photo(tmp_path, "near_sharp", True)
    _photo(tmp_path, "cut_sharp", True)
    track = Track(1, [_sighting("far_sharp", (300, 200, 340, 300), 5.0),
                      _sighting("near_blurred", (200, 60, 400, 440), 1.6),
                      _sighting("near_sharp", (210, 70, 400, 440), 1.7),
                      _sighting("cut_sharp", (0, 0, 400, 480), 1.0),
                      _sighting("not_saved", (200, 60, 400, 440), 1.5)])
    c = patrol_vision.best_photo(track, tmp_path, "L")
    # near_blurred has the largest whole box, near_sharp is within a tenth of its area and sharper;
    # cut_sharp is larger than both but touches the border.
    assert c.photo == "near_sharp.jpg" and c.candidates == 4 and c.range_m == 1.7
    only_cut = Track(3, [_sighting("cut_sharp", (0, 0, 400, 480), 1.0)])
    assert patrol_vision.best_photo(only_cut, tmp_path).photo == "cut_sharp.jpg"          # nothing whole: better than no photo
    assert patrol_vision.best_photo(Track(2, [_sighting("not_saved", (1, 1, 5, 5))]), tmp_path).photo is None


def test_dry_vision_says_which_photo_and_sends_nothing(tmp_path, monkeypatch):
    patrol = _patrol(tmp_path, [Track(1, [_sighting("a", (200, 60, 400, 440))]), Track(2, [_sighting("gone", (1, 1, 9, 9))])])
    _photo(patrol.photo_dir, "a", True)
    monkeypatch.setattr(visual_model, "analyze_ladder", lambda crop: pytest.fail("a dry run must not call the model"))
    records = [LadderRecord("L-1"), LadderRecord("L-2")]
    said = []
    choices = patrol_vision.run(patrol, records, send=False, say=lambda text, **_: said.append(text))
    assert [c.sent for c in choices] == [False, False] and openai_budget.spent() == 0
    assert choices[0].crop == "a_visual1.jpg" and (patrol.photo_dir / "a_visual1.jpg").is_file()
    assert "would send a_visual1.jpg" in said[0] and "no photo" in said[1]
    assert not records[0].items and not records[0].reasons                      # a dry run changes no record
    assert json.loads((tmp_path / "vision.json").read_text())["mode"] == "dry"


def test_vision_fills_items_until_the_cap_and_notes_every_ladder_it_did_not_look_at(tmp_path, monkeypatch):
    tracks = [Track(k, [_sighting(f"f{k}", (200, 60, 400, 440))]) for k in (1, 2, 3)]
    patrol = _patrol(tmp_path, tracks)
    for k in (1, 2, 3):
        _photo(patrol.photo_dir, f"f{k}", True)

    def model(crop):
        openai_budget.spend(1, "visual model")                                    # as ssp.visual_model.analyze_ladder does
        return {"classification": {}, "items": [{"id": "RAILS_DAMAGE", "finding": "OK", "confidence": 0.9}]}, {"total_tokens": 1}
    monkeypatch.setattr(visual_model, "analyze_ladder", model)
    openai_budget.spend(openai_budget.OPENAI_REQUEST_CAP - 2, "spent before")
    records = [LadderRecord(f"L-{k}") for k in (1, 2, 3)]
    choices = patrol_vision.run(patrol, records, send=True, say=lambda *a, **k: None)
    assert [c.sent for c in choices] == [True, True, False] and openai_budget.spent() == openai_budget.OPENAI_REQUEST_CAP
    assert records[0].items["RAILS_DAMAGE"].status == OK and records[0].items["RAILS_DAMAGE"].evidence == ["f1_visual1.jpg"]
    assert not records[0].reasons
    assert "RAILS_DAMAGE" not in records[2].items or records[2].items["RAILS_DAMAGE"].status != OK
    assert any("request cap" in r for r in records[2].reasons)                   # a note: at least PLEASE_CHECK

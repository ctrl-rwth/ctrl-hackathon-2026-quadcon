"""The walk-by adapter (ssp/walkby.py) with a scripted patrol and stand-ins for the team's three
programs: which two images are kept, when a ladder is closed, what is called and how often.
The Java protocol is the real one (it is local and free); without its jar these tests are skipped."""
import datetime as dt
import json
from types import SimpleNamespace

import numpy as np
import pytest

from ssp import java_protocol, walkby
from ssp.interfaces import Observation
from ssp.record import LadderRecord
from ssp.tracker import Sighting, Track

cv2 = pytest.importorskip("cv2")
pytest.importorskip("PIL")
try:
    java_protocol.find_jar()
except java_protocol.JavaProtocolError as e:      # pragma: no cover
    pytest.skip(str(e), allow_module_level=True)

TODAY = dt.date(2026, 11, 28)


def picture(seed: int, sharp: bool = True) -> np.ndarray:
    rng = np.random.default_rng(seed)
    grey = cv2.resize((rng.integers(0, 2, (45, 80)) * 255).astype(np.uint8), (640, 360), interpolation=cv2.INTER_NEAREST)
    if not sharp:
        grey = cv2.GaussianBlur(grey, (0, 0), 5)
    return cv2.cvtColor(grey, cv2.COLOR_GRAY2RGB)


class Pixelator:
    """Stands for ssp.privacy.PersonDetector: marks every image it was given."""

    def __init__(self):
        self.calls = 0

    def anonymise(self, rgb, keep=None):
        self.calls += 1
        self.kept = keep
        out = rgb.copy()
        out[:8, :8] = (255, 0, 255)
        return out, True


class ScriptedPatrol:
    """What WalkBy needs of ssp.patrol.Patrol, with sightings that are given, not detected."""

    def __init__(self, out, anonymiser=None):
        self.out, self.photo_dir, self.anonymiser, self.photos_with_people = out, out / "photos", anonymiser, 0
        self.photo_dir.mkdir(parents=True, exist_ok=True)
        self.tracker = SimpleNamespace(tracks=[])
        self.script: dict[str, list[tuple[int, Sighting]]] = {}

    def see(self, frame, track_id, position, range_m, conf=0.8, whole=True, sharp=100.0, box=(200, 40, 440, 330)):
        s = Sighting(frame, 0.0, box, conf, position, range_m)
        s.whole, s.sharpness, s.cut_sides = whole, sharp, 0 if whole else 1
        self.script.setdefault(frame, []).append((track_id, s))

    def observe(self, obs):
        out = []
        for track_id, s in self.script.get(obs.name, []):
            s.stamp = obs.stamp
            track = next((t for t in self.tracker.tracks if t.track_id == track_id), None)
            if track is None:
                track = Track(track_id)
                self.tracker.tracks.append(track)
            track.sightings.append(s)
            cv2.imwrite(str(self.photo_dir / f"{obs.name}.jpg"), cv2.cvtColor(obs.colour, cv2.COLOR_RGB2BGR))
            out.append(s)
        return out

    def tracks(self):
        return [Track(t.track_id, list(t.sightings)) for t in self.tracker.tracks if len(t.sightings) >= 2]

    def records(self, location=""):
        return [LadderRecord(f"UNIDENTIFIED-{n}", position_map=tuple(t.position)) for n, t in enumerate(self.tracks(), start=1)]


def obs(name, stamp, pose=(0.0, 0.0, 0.0), sharp=True, seed=0):
    return Observation(name, stamp, picture(seed, sharp), None, (500.0, 500.0, 320.0, 180.0), pose)


def never(*args, **kwargs):
    raise AssertionError("a paid program was called")


def walk(tmp_path, paid=False, send=False, anonymiser=True, **programs):
    patrol = ScriptedPatrol(tmp_path, Pixelator() if anonymiser else None)
    said = []
    programs.setdefault("team_detector", lambda image: [((190.0, 30.0, 450.0, 340.0), 0.7)])
    w = walkby.WalkBy(patrol, TODAY, site="hall", paid=paid, send=send, say=lambda text, **_: said.append(text), **programs)
    return patrol, w, said


def test_two_images_are_kept_and_the_ladder_is_closed_once_three_seconds_after_it_was_last_seen(tmp_path):
    patrol, w, said = walk(tmp_path, label_reader=never, visual_checker=never)
    ladder = (2.0, 0.0)
    patrol.see("f0", 1, ladder, 3.0, conf=0.95, sharp=900.0)                 # too far for the full view
    patrol.see("f1", 1, ladder, 2.0, conf=0.6, sharp=100.0)                  # 60
    patrol.see("f2", 1, ladder, 1.8, conf=0.9, sharp=200.0)                  # 180: the full view
    patrol.see("f3", 1, ladder, 1.5, conf=0.95, sharp=500.0, whole=False)    # cut off by the image: not a full view
    patrol.see("f4", 1, ladder, 2.2, conf=0.5, sharp=50.0)
    patrol.see("f5", 1, ladder, 2.3, conf=0.5, sharp=50.0)
    for k, (name, x) in enumerate([("f0", -1.0), ("f1", 0.0), ("f2", 0.2), ("f3", 0.5), ("f4", -0.2), ("f5", -0.3)]):
        w.observe(obs(name, 10.0 + 0.5 * k, pose=(x, 0.0, 0.0), seed=k))
    w.observe(obs("near_soft", 14.0, pose=(1.3, 0.0, 0.0), sharp=False))    # 0.7 m in front of it, blurred
    w.observe(obs("near_sharp", 14.5, pose=(1.4, 0.0, 0.0)))                # 0.6 m, sharp: the label close-up
    w.observe(obs("turned_away", 15.0, pose=(1.4, 0.0, 3.0)))               # near, but looking the other way
    f = w.files[1]
    assert f.full.frame == "f2" and f.label.frame == "near_sharp" and not f.closed and not w.ladders
    w.observe(obs("later", 17.4))                                            # 2.9 s after it was last in view: still open
    assert not f.closed
    w.observe(obs("still_near", 17.6))                                       # 3.1 s, but the robot is 2 m from it: the label may still come
    assert not f.closed
    w.observe(obs("gone", 17.7, pose=(-1.0, 0.0, 0.0)))                      # 3 m away and not seen for 3.2 s: finished
    assert f.closed and len(w.ladders) == 1
    entry = w.ladders[0]
    assert entry["full_view"]["photo"] == "f2_full.jpg" and entry["full_view"]["range_m"] == 1.8
    assert entry["label_close_up"]["photo"] == "near_sharp_label.jpg" and entry["label_close_up"]["range_m"] == 0.6
    # Dry run: the call that would be made is named, nothing was called, nothing was sent, the PDF is there.
    assert entry["checker"]["called"] is False and w.checker_calls == 0
    assert "label reader" in entry["checker"]["which"] and "visual checker" in entry["checker"]["which"]      # both would be asked
    assert entry["checker"]["label_reader"]["image"] == "near_sharp_label.jpg" and entry["checker"]["visual_checker"]["image"] == "f2_crop.jpg"
    assert entry["label_crop"] is None
    assert patrol.anonymiser.kept is None or patrol.anonymiser.kept == [(200, 40, 440, 330)]                  # the ladder box is never pixelated
    assert entry["telegram"].startswith("not sent") and entry["pdf"] and entry["pdf"].endswith(".pdf") and entry["verdict"] == "PLEASE_CHECK"
    assert entry["team_detector"]["boxes"] == 1 and (tmp_path / "ladder_01" / "photos" / "f2_crop.jpg").is_file()
    # Every saved image went through the pixelation first.
    saved = cv2.imread(str(tmp_path / "ladder_01" / "photos" / "f2_full.jpg"))
    assert patrol.anonymiser.calls == 2 and saved[2, 2, 0] > 200 and saved[2, 2, 1] < 60
    # Seen again later: the ladder is not reported a second time.
    patrol.see("again", 1, ladder, 1.8)
    w.observe(obs("again", 30.0))
    assert len(w.finish()) == 1 and json.loads((tmp_path / "walkby.json").read_text())["checker_calls"] == 0


def test_paid_asks_both_checkers_per_ladder_and_stops_at_the_cap(tmp_path, monkeypatch):
    calls = []

    def label_reader(photo, out_dir, locate=True):
        calls.append(("label", photo.name))
        return {"present": True, "readable": True, "next_inspection_month": 3, "next_inspection_year": 2027, "ladder_id": "L3", "confidence": 0.9}

    def visual_checker(crop):
        calls.append(("visual", crop.size))
        return {"classification": {}, "items": [{"id": "RAILS_DAMAGE", "finding": "OK", "confidence": 0.9}]}, {"total_tokens": 1}

    monkeypatch.setattr(walkby, "CHECKER_CALLS_PER_RUN", 3)
    patrol, w, _ = walk(tmp_path, paid=True, label_reader=label_reader, visual_checker=visual_checker)
    for n, x in ((1, 2.0), (2, 12.0), (3, 22.0)):                             # three ladders, 10 m apart
        for k in range(3):
            patrol.see(f"l{n}_{k}", n, (x, 0.0), 1.8)
            w.observe(obs(f"l{n}_{k}", 10.0 * n + k, pose=(x - 1.8, 0.0, 0.0)))
    w.observe(obs("close_to_1", 13.0, pose=(1.3, 0.0, 0.0)))                  # only ladder 1 gets a close-up (it is still open)
    ladders = w.finish()
    # Ladder 1: label reader AND visual checker (it used to be the label reader only). Ladder 2: no label
    # image, the visual checker. Ladder 3: the cap of 3 is reached.
    assert [e["checker"]["calls"] for e in ladders] == [2, 1, 0] and w.checker_calls == 3
    assert calls[0] == ("label", "close_to_1_label.jpg") and [c[0] for c in calls] == ["label", "visual", "visual"]
    read = ladders[0]["checker"]["label_reader"]["label"]
    assert (read["id"], read["year"], read["month"], read["readable"], read["found"], read["range_m"]) == ("L3", 2027, 3, True, True, 0.7)
    assert ladders[0]["ladder_id"] == "L3" and ladders[0]["checker"]["visual_checker"]["items_answered"] == 1
    assert "cap of 3 calls" in ladders[2]["checker"]["visual_checker"]["why"]


def test_no_image_leaves_without_pixelation_and_a_failing_checker_is_a_note_not_a_crash(tmp_path):
    with pytest.raises(ValueError, match="anonymiser"):
        walk(tmp_path, paid=True, anonymiser=False)
    with pytest.raises(ValueError, match="anonymiser"):
        walk(tmp_path, send=True, anonymiser=False)

    def broken(crop):
        raise ValueError("Visual model request failed (HTTP 500)")
    patrol, w, _ = walk(tmp_path, paid=True, visual_checker=broken, label_reader=never)
    for k in range(2):
        patrol.see(f"g{k}", 1, (2.0, 0.0), 1.8)
        w.observe(obs(f"g{k}", 10.0 + k))
    (entry,) = w.finish()
    assert entry["checker"]["called"] and "HTTP 500" in entry["checker"]["visual_checker"]["error"]
    assert entry["verdict"] == "PLEASE_CHECK" and entry["pdf"]


def test_a_track_seen_once_is_listed_and_not_reported_as_a_ladder(tmp_path):
    patrol, w, said = walk(tmp_path, label_reader=never, visual_checker=never)
    patrol.see("only", 7, (2.0, 0.0), 1.8)
    w.observe(obs("only", 10.0))
    assert w.finish() == [] and w.files[7].result["record"] is False and "seen 1 time" in said[-1]


def test_a_glimpse_does_not_finish_a_ladder(tmp_path):
    patrol, w, _ = walk(tmp_path, label_reader=never, visual_checker=never)
    patrol.see("g0", 1, (2.0, 0.0), 1.9)
    patrol.see("g1", 1, (2.0, 0.0), 1.9)
    w.observe(obs("g0", 10.0))
    w.observe(obs("g1", 10.1))
    w.observe(obs("elsewhere", 25.0))                      # 15 s without it: two sightings do not close it
    assert not w.files[1].closed and not w.ladders
    for k in range(5):                                     # the real pass
        patrol.see(f"p{k}", 1, (2.0, 0.0), 1.6, conf=0.9, sharp=300.0)
        w.observe(obs(f"p{k}", 26.0 + 0.1 * k))
    w.observe(obs("gone", 30.0, pose=(-1.0, 0.0, 0.0)))    # walked on: 3 m away
    assert w.files[1].closed and len(w.ladders) == 1 and w.ladders[0]["sightings"] == 7
    assert w.ladders[0]["full_view"]["photo"].startswith("p")       # taken from the real pass


def label_picture(tag: bool = False) -> np.ndarray:
    """A frame with an orange label (black header) on a light rail inside the ladder box, RGB."""
    bgr = np.full((360, 640, 3), 110, np.uint8)
    bgr[:, 302:348] = 200                          # the rail: a light strip from top to bottom
    bgr[12:212, 300:350] = (20, 110, 240)          # orange, BGR
    bgr[12:37, 300:350] = (10, 10, 10)             # header
    bgr[52:202:20, 306:344] = (10, 10, 10)         # print
    if tag:
        bgr[262:302, 294:356] = (20, 20, 220)      # the red side of the block, clipped around the rail: bare rail above and below it
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def test_the_label_crop_goes_to_the_reader_upright_unpixelated_and_its_fields_reach_the_form(tmp_path):
    seen = {}

    def label_reader(photo, out_dir, locate=True):
        seen.update(photo=photo.name, locate=locate, shape=cv2.imread(str(photo)).shape)
        return {"present": True, "readable": True, "confidence": 0.95, "ladder_id": "123", "ladder_type": "STEP_STOOL",
                "_label_text": "Plattformtritt L4 | Alu-Tritt mit Plattform | 123",
                "material": "ALUMINIUM", "tread_type": "STEPS", "inspection_grid_empty": False,
                "next_inspection_year": 2024, "next_inspection_month": 8, "master_data_confidence": 0.95}

    def visual_checker(crop):
        return {"classification": {}, "items": [{"id": "RAILS_DAMAGE", "finding": "OK", "confidence": 0.9}]}, {"total_tokens": 1}

    patrol, w, _ = walk(tmp_path, paid=True, label_reader=label_reader, visual_checker=visual_checker)
    for k in range(3):
        patrol.see(f"v{k}", 1, (2.0, 0.0), 1.8)
        w.observe(Observation(f"v{k}", 10.0 + k, label_picture(), None, (500.0, 500.0, 320.0, 180.0), (0.2, 0.0, 0.0)))
    (entry,) = w.finish()
    assert entry["label_crop"]["photo"] == "v0_labelcrop.jpg" and entry["label_crop"]["label_px_in_frame"][0] >= 190
    assert seen["photo"] == "v0_labelcrop.jpg" and seen["locate"] is False            # our crop, no paid locate request
    assert seen["shape"][0] > 2 * seen["shape"][1] and seen["shape"][0] >= 1280        # upright and enlarged
    assert entry["checker"]["calls"] == 2 and entry["ladder_id"] == "L4"
    sent = json.loads(next((tmp_path / "ladder_01" / "ladders").glob("*.json")).read_text())
    assert sent["label"]["ladder_type"] == "STEP_STOOL" and sent["label"]["material"] == "ALUMINIUM"   # were dropped before
    assert sent["label"]["tread_type"] == "STEPS" and sent["label"]["master_data_confidence"] == 0.95
    assert any(i["id"] == "RAILS_DAMAGE" for i in sent["items"])                       # label AND checklist in one form
    assert entry["verdict"] == "NOT_OK"                                                # Java rule: due 08/2024, today 28 Nov 2026


def test_the_do_not_use_block_takes_the_ladder_out_of_use_by_the_teams_rules(tmp_path):
    patrol, w, _ = walk(tmp_path, label_reader=never, visual_checker=never)
    for k in range(3):
        patrol.see(f"t{k}", 1, (2.0, 0.0), 1.8)
        w.observe(Observation(f"t{k}", 10.0 + k, label_picture(tag=True), None, (500.0, 500.0, 320.0, 180.0), (0.2, 0.0, 0.0)))
    (entry,) = w.finish()
    assert entry["do_not_use_block"]["found"] and (tmp_path / "ladder_01" / "photos" / entry["do_not_use_block"]["photo"]).is_file()
    sent = json.loads(next((tmp_path / "ladder_01" / "ladders").glob("*.json")).read_text())
    row = java_protocol.tag_item_id()             # Z4 with a jar built from this branch, else the fallback Z1
    (item,) = [i for i in sent["items"] if i["id"] == row]
    assert item["finding"] == "DEFECT" and "DO NOT USE" in item["remark"] and item["photo"].endswith("_tag.jpg")
    assert entry["do_not_use_block"]["row"] == row
    assert entry["verdict"] == "NOT_OK"                      # no paid call was needed: the Java rule for a hard defect
    results = json.loads((tmp_path / "ladder_01" / "results.json").read_text())["ladders"][0]
    assert any("DO NOT USE" in r["text"] for r in results["reasons"])


def test_a_block_of_the_tags_colours_on_a_person_is_not_a_tag(tmp_path):
    """Bag all_20261128_214907: a dark red pullover in the ladder's box, in front of a rail, was "a tag"."""
    class SeesAPerson(Pixelator):
        def boxes(self, rgb):
            return [(250.0, 200.0, 400.0, 360.0)]             # a person where the red block is
    patrol, w, _ = walk(tmp_path, label_reader=never, visual_checker=never)
    patrol.anonymiser = SeesAPerson()
    for k in range(3):
        patrol.see(f"t{k}", 1, (2.0, 0.0), 1.8)
        w.observe(Observation(f"t{k}", 10.0 + k, label_picture(tag=True), None, (500.0, 500.0, 320.0, 180.0), (0.2, 0.0, 0.0)))
    (entry,) = w.finish()
    assert not entry["do_not_use_block"]["found"] and entry["do_not_use_block"]["not_counted_on_a_person"]
    assert entry["verdict"] == "PLEASE_CHECK"
    sent = json.loads(next((tmp_path / "ladder_01" / "ladders").glob("*.json")).read_text())
    assert not [i for i in sent.get("items", []) if i["id"] == java_protocol.tag_item_id() and i["finding"] == "DEFECT"]
    assert "on a person" in json.dumps(sent)                  # the form says why


def test_without_the_block_nothing_is_reported_on_that_row(tmp_path):
    patrol, w, _ = walk(tmp_path, label_reader=never, visual_checker=never)
    for k in range(3):
        patrol.see(f"t{k}", 1, (2.0, 0.0), 1.8)
        w.observe(Observation(f"t{k}", 10.0 + k, label_picture(tag=False), None, (500.0, 500.0, 320.0, 180.0), (0.2, 0.0, 0.0)))
    (entry,) = w.finish()
    sent = json.loads(next((tmp_path / "ladder_01" / "ladders").glob("*.json")).read_text())
    assert not entry["do_not_use_block"]["found"]
    assert not any(i["id"] in ("RAILS_NO_PATCH", "OUT_OF_USE_TAG") for i in sent.get("items", []))
    assert entry["verdict"] == "PLEASE_CHECK"


def test_a_tag_only_the_model_sees_is_a_doubt_and_not_a_defect(tmp_path):
    """Measured: the model called an orange sleeve an out-of-use tag. Alone it must not take a ladder out of use."""
    def visual_checker(crop):
        return {"classification": {}, "items": [{"id": "RAILS_DAMAGE", "finding": "OK", "confidence": 0.9},
                                                {"id": "OUT_OF_USE_TAG", "finding": "DEFECT", "confidence": 0.93, "remark": "orange tag"}]}, None
    patrol, w, _ = walk(tmp_path, paid=True, label_reader=never, visual_checker=visual_checker)
    for k in range(3):
        patrol.see(f"t{k}", 1, (2.0, 0.0), 1.8)
        w.observe(Observation(f"t{k}", 10.0 + k, label_picture(tag=False), None, (500.0, 500.0, 320.0, 180.0), (5.0, 0.0, 0.0)))
    (entry,) = w.finish()
    sent = json.loads(next((tmp_path / "ladder_01" / "ladders").glob("*.json")).read_text())
    assert not any(i["id"] in ("RAILS_NO_PATCH", "OUT_OF_USE_TAG") and i["finding"] == "DEFECT" for i in sent["items"])
    assert any("out-of-use tag" in n for n in sent["perception_notes"]) and entry["verdict"] == "PLEASE_CHECK"


def test_when_colour_and_model_agree_the_models_words_are_on_the_form(tmp_path):
    def visual_checker(crop):
        return {"classification": {}, "items": [{"id": "RAILS_DAMAGE", "finding": "OK", "confidence": 0.9},
                                                {"id": "OUT_OF_USE_TAG", "finding": "DEFECT", "confidence": 0.95, "remark": "DO NOT USE"}]}, None
    patrol, w, _ = walk(tmp_path, paid=True, label_reader=never, visual_checker=visual_checker)
    for k in range(3):
        patrol.see(f"t{k}", 1, (2.0, 0.0), 1.8)
        w.observe(Observation(f"t{k}", 10.0 + k, label_picture(tag=True), None, (500.0, 500.0, 320.0, 180.0), (5.0, 0.0, 0.0)))
    (entry,) = w.finish()
    sent = json.loads(next((tmp_path / "ladder_01" / "ladders").glob("*.json")).read_text())
    (item,) = [i for i in sent["items"] if i["id"] == java_protocol.tag_item_id() and i["finding"] == "DEFECT"]
    assert 'Bildmodell: "DO NOT USE"' in item["remark"] and entry["verdict"] == "NOT_OK"


def test_pixelation_leaves_the_ladder_box_sharp():
    from ssp.privacy import blur_regions
    rgb = picture(3)
    person, ladder = (100.0, 50.0, 300.0, 300.0), (200.0, 40.0, 440.0, 330.0)
    out = blur_regions(rgb, [person], keep=[ladder])
    assert (out[140:290, 205:300] == rgb[140:290, 205:300]).all()      # person inside the ladder's box, below the head: untouched
    assert (out[60:110, 205:300] != rgb[60:110, 205:300]).any()        # head and shoulders: pixelated even inside the box
    assert (out[100:250, 110:190] != rgb[100:250, 110:190]).any()      # the person outside the ladder: pixelated
    assert (blur_regions(rgb, [], keep=[ladder]) == rgb).all()         # nobody there: nothing touched


def test_the_label_crop_with_the_most_detail_at_the_readers_size_goes_to_the_reader():
    f = walkby.LadderFile(1)
    blank = np.zeros((10, 4, 3), np.uint8)
    f.crops = [walkby.Kept("longest_but_smeared", blank, 410.0, 0.6, sharpness=83.0), walkby.Kept("sharp", blank, 355.0, 0.6, sharpness=390.0),
               walkby.Kept("small", blank, 150.0, 2.0, sharpness=60.0)]
    assert f.crop.frame == "sharp"
    assert walkby.LadderFile(2).crop is None


def test_a_label_seen_from_close_goes_to_the_ladder_that_stands_in_that_direction(tmp_path):
    """Standing in front of the label the detector has no box and the ladder is further than 1 m from the
    robot's reference point: the crop used to be given to nobody."""
    patrol, w, _ = walk(tmp_path, label_reader=never, visual_checker=never)
    blank = picture(1)
    for k in range(3):
        patrol.see(f"far{k}", 1, (3.0, 0.0), 2.0)
        w.observe(Observation(f"far{k}", 10.0 + k, blank, None, (500.0, 500.0, 320.0, 180.0), (1.0, 0.0, 0.0)))
    w.observe(Observation("close", 13.0, label_picture(), None, (500.0, 500.0, 320.0, 180.0), (1.6, 0.0, 0.0)))   # 1.4 m from its position, no box
    w.observe(Observation("away", 13.5, label_picture(), None, (500.0, 500.0, 320.0, 180.0), (1.6, 0.0, 1.6)))    # looking 90 degrees away: not this ladder
    f = w.files[1]
    assert [k.frame for k in f.crops] == ["close"] and f.crop.label_px[0] >= 190
    (entry,) = w.finish()
    assert entry["label_crop"]["photo"] == "close_labelcrop.jpg" and entry["label_crop"]["range_m"] == 1.4


def test_a_ladder_whose_tracks_were_merged_after_its_report_is_not_reported_again(tmp_path):
    """The first report is filed under one track; later the tracker joins that track into another
    one, whose number is different. It is still the same ladder."""
    patrol, w, said = walk(tmp_path, label_reader=never, visual_checker=never)
    for k in range(6):
        patrol.see(f"a{k}", 2, (2.0, 0.0), 1.8)
        w.observe(obs(f"a{k}", 10.0 + 0.1 * k))
    w.observe(obs("left", 20.0, pose=(-3.0, 0.0, 0.0)))                      # reported as ladder 1, under track 2
    assert len(w.ladders) == 1 and w.reported[2] == 1
    for k in range(8):
        patrol.see(f"b{k}", 1, (2.3, 0.4), 1.8)                              # a second track of the same ladder, the larger one
        w.observe(obs(f"b{k}", 30.0 + 0.1 * k))
    joined = Track(1, patrol.tracker.tracks[1].sightings + patrol.tracker.tracks[0].sightings)
    joined.merged_from = [2]
    patrol.tracks = lambda: [joined]                                         # what ssp.tracker.merge_two_sided hands back
    patrol.records = lambda location="": [LadderRecord("UNIDENTIFIED-1", position_map=(2.3, 0.4))]
    assert w.finish() == w.ladders and len(w.ladders) == 1
    assert "the same ladder as number 1" in w.files[1].result["why"]


def test_a_label_seen_before_its_ladder_was_ever_boxed_is_given_to_it_afterwards(tmp_path):
    """On tour3 the robot looked at labels of 350 to 381 px before the detector had boxed that ladder."""
    patrol, w, _ = walk(tmp_path, label_reader=never, visual_checker=never)
    w.observe(Observation("label_first", 5.0, label_picture(), None, (500.0, 500.0, 320.0, 180.0), (1.6, 0.0, 0.0)))   # no ladder known yet
    assert len(w.orphans) == 1 and not w.files
    blank = picture(1)
    for k in range(3):
        patrol.see(f"box{k}", 1, (3.0, 0.0), 2.0)                       # then the ladder is boxed, 1.4 m ahead of where the label was seen
        w.observe(Observation(f"box{k}", 10.0 + k, blank, None, (500.0, 500.0, 320.0, 180.0), (1.0, 0.0, 0.0)))
    (entry,) = w.finish()
    assert entry["label_crop"]["photo"] == "label_first_labelcrop.jpg" and entry["label_crop"]["range_m"] == 1.4 and not w.orphans
    # A label seen in another direction stays without an owner.
    patrol2, w2, _ = walk(tmp_path / "b", label_reader=never, visual_checker=never)
    w2.observe(Observation("elsewhere", 5.0, label_picture(), None, (500.0, 500.0, 320.0, 180.0), (1.6, 0.0, 1.6)))
    for k in range(3):
        patrol2.see(f"box{k}", 1, (3.0, 0.0), 2.0)
        w2.observe(Observation(f"box{k}", 10.0 + k, blank, None, (500.0, 500.0, 320.0, 180.0), (1.0, 0.0, 0.0)))
    (entry2,) = w2.finish()
    assert entry2["label_crop"] is None and len(w2.orphans) == 1


def test_for_a_recorded_tour_a_ladder_is_finished_only_at_the_end_and_gets_the_label_seen_later(tmp_path):
    """tour3: seen from 2.65 m, reported when the robot turned away, its label in view from 0.5 m 20 s later."""
    patrol = ScriptedPatrol(tmp_path, Pixelator())
    w = walkby.WalkBy(patrol, TODAY, site="hall", say=lambda *a, **k: None, label_reader=never, visual_checker=never,
                      team_detector=lambda image: [((190.0, 30.0, 450.0, 340.0), 0.7)], report_at_end=True)
    for k in range(6):
        patrol.see(f"far{k}", 1, (4.0, 0.0), 2.7)
        w.observe(obs(f"far{k}", 10.0 + 0.3 * k, pose=(1.3, 0.0, 0.0), seed=k))
    w.observe(obs("away", 30.0, pose=(0.0, 0.0, 3.0)))                           # long after, far away, looking elsewhere
    assert not w.ladders                                                          # a live walk would have reported it here
    w.observe(Observation("label_later", 50.0, label_picture(), None, (500.0, 500.0, 320.0, 180.0), (3.4, 0.0, 0.0)))   # 0.6 m in front of it
    (entry,) = w.finish()
    assert entry["label_crop"]["photo"] == "label_later_labelcrop.jpg"

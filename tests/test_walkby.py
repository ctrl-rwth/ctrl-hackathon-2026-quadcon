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

    def anonymise(self, rgb):
        self.calls += 1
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
    w.observe(obs("gone", 17.6))                                             # 3.1 s
    assert f.closed and len(w.ladders) == 1
    entry = w.ladders[0]
    assert entry["full_view"]["photo"] == "f2_full.jpg" and entry["full_view"]["range_m"] == 1.8
    assert entry["label_close_up"]["photo"] == "near_sharp_label.jpg" and entry["label_close_up"]["range_m"] == 0.6
    # Dry run: the call that would be made is named, nothing was called, nothing was sent, the PDF is there.
    assert entry["checker"]["called"] is False and "label reader" in entry["checker"]["which"] and w.checker_calls == 0
    assert entry["telegram"].startswith("not sent") and entry["pdf"] and entry["pdf"].endswith(".pdf") and entry["verdict"] == "PLEASE_CHECK"
    assert entry["team_detector"]["boxes"] == 1 and (tmp_path / "ladder_01" / "photos" / "f2_crop.jpg").is_file()
    # Every saved image went through the pixelation first.
    saved = cv2.imread(str(tmp_path / "ladder_01" / "photos" / "f2_full.jpg"))
    assert patrol.anonymiser.calls == 2 and saved[2, 2, 0] > 200 and saved[2, 2, 1] < 60
    # Seen again later: the ladder is not reported a second time.
    patrol.see("again", 1, ladder, 1.8)
    w.observe(obs("again", 30.0))
    assert len(w.finish()) == 1 and json.loads((tmp_path / "walkby.json").read_text())["checker_calls"] == 0


def test_paid_is_one_checker_call_per_ladder_and_stops_at_the_cap(tmp_path, monkeypatch):
    calls = []

    def label_reader(photo, out_dir):
        calls.append(("label", photo.name))
        return {"present": True, "readable": True, "next_inspection_month": 3, "next_inspection_year": 2027, "ladder_id": "L3", "confidence": 0.9}

    def visual_checker(crop):
        calls.append(("visual", crop.size))
        return {"classification": {}, "items": [{"id": "RAILS_DAMAGE", "finding": "OK", "confidence": 0.9}]}, {"total_tokens": 1}

    monkeypatch.setattr(walkby, "CHECKER_CALLS_PER_RUN", 2)
    patrol, w, _ = walk(tmp_path, paid=True, label_reader=label_reader, visual_checker=visual_checker)
    for n, x in ((1, 2.0), (2, 12.0), (3, 22.0)):                             # three ladders, 10 m apart
        for k in range(3):
            patrol.see(f"l{n}_{k}", n, (x, 0.0), 1.8)
            w.observe(obs(f"l{n}_{k}", 10.0 * n + k, pose=(x - 1.8, 0.0, 0.0)))
    w.observe(obs("close_to_1", 13.0, pose=(1.3, 0.0, 0.0)))                  # only ladder 1 gets a close-up (it is still open)
    ladders = w.finish()
    assert [e["checker"]["called"] for e in ladders] == [True, True, False] and w.checker_calls == 2
    assert calls[0] == ("label", "close_to_1_label.jpg") and calls[1][0] == "visual" and len(calls) == 2
    assert ladders[0]["checker"]["label"] == {"id": "L3", "year": 2027, "month": 3, "readable": True, "found": True, "range_m": 0.7}
    assert ladders[0]["ladder_id"] == "L3"
    assert "cap of 2 calls" in ladders[2]["checker"]["why"]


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
    assert entry["checker"]["called"] and "HTTP 500" in entry["checker"]["error"] and entry["verdict"] == "PLEASE_CHECK" and entry["pdf"]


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
    w.observe(obs("gone", 30.0))
    assert w.files[1].closed and len(w.ladders) == 1 and w.ladders[0]["sightings"] == 7
    assert w.ladders[0]["full_view"]["photo"].startswith("p")       # taken from the real pass

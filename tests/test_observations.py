"""Site observations, privacy blurring and the notifier, without any model or network."""
import datetime as dt
import json

import numpy as np
import pytest

from ssp import notify, observations as O
from ssp.privacy import blur_regions
from ssp.record import LadderRecord, Sticker

FRAMES = ["000010", "000020", "000030"]
TODAY = dt.date(2026, 11, 28)


def answer(items=None, urgent=None, person=False):
    full = {i.id: {"id": i.id, "status": "not_seen", "note": "", "frame": None, "confidence": 0.9} for i in O.ITEMS}
    for k, v in (items or {}).items():
        full[k].update(v)
    return json.dumps({"items": list(full.values()), "urgent": urgent or [], "person_present": person})


def test_every_camera_item_comes_from_the_checklist_and_the_rest_is_left_to_a_person():
    assert len(O.ITEMS) == 10 and len({i.id for i in O.ITEMS}) == 10
    assert all(i.german and i.question for i in O.ITEMS)
    assert len(O.PERSON_ITEMS) >= 12
    p = O.prompt(3)
    assert all(i.id in p for i in O.ITEMS) and all(k in p for k in O.URGENT_KINDS)
    assert "Do not describe anyone" in p and "Do not guess" in p


def test_parse_keeps_good_answers_and_never_upgrades_bad_ones():
    text = answer({"EXTINGUISHER_PRESENT": {"status": "ok", "frame": 1, "note": "red extinguisher on the wall"},
                   "ESCAPE_ROUTES_FREE": {"status": "ok", "frame": None},            # ok without evidence
                   "FIRE_DOORS": {"status": "fine", "frame": 0},                     # not a status we know
                   "FIRST_AID_KIT": {"status": "problem", "frame": 9}})              # frame does not exist
    r = O.parse_answer("Here you go:\n" + text, FRAMES)
    by = {a.item_id: a for a in r.answers}
    assert by["EXTINGUISHER_PRESENT"].status == "ok" and by["EXTINGUISHER_PRESENT"].frame == "000020"
    assert by["ESCAPE_ROUTES_FREE"].status == "uncertain"
    assert by["FIRE_DOORS"].status == "uncertain"
    assert by["FIRST_AID_KIT"].status == "uncertain"
    assert len(r.answers) == len(O.ITEMS) and len(r.problems) == 3


@pytest.mark.parametrize("text", ["", "I cannot help with that.", "{not json", '{"items": "nope"}', '{"items": [1, 2, {"id": "X"}]}'])
def test_unreadable_model_answers_give_uncertain_for_everything(text):
    r = O.parse_answer(text, FRAMES)
    assert len(r.answers) == len(O.ITEMS) and all(a.status == "uncertain" for a in r.answers)
    assert all(o.outcome == O.CHECK for o in O.summarise([r]).outcomes)


def test_duplicate_answers_cancel_out():
    data = json.loads(answer({"FIRST_AID_KIT": {"status": "ok", "frame": 0}}))
    data["items"].append({"id": "FIRST_AID_KIT", "status": "ok", "frame": 0, "confidence": 0.9})
    by = {a.item_id: a for a in O.parse_answer(json.dumps(data), FRAMES).answers}
    assert by["FIRST_AID_KIT"].status == "uncertain"


def batch(**items):
    return O.parse_answer(answer(items), FRAMES)


def outcome(batches, item_id):
    return next(o for o in O.summarise(batches).outcomes if o.item.id == item_id)


def test_summary_rules():
    ok = {"status": "ok", "frame": 0, "confidence": 0.9}
    weak_ok = {"status": "ok", "frame": 0, "confidence": 0.5}
    problem = {"status": "problem", "frame": 1, "confidence": 0.9, "note": "pallet in front of the exit"}
    weak_problem = {"status": "problem", "frame": 1, "confidence": 0.4}
    unsure = {"status": "uncertain", "frame": 2, "confidence": 0.5}
    # Never seen: please check, never fine.
    assert outcome([batch()], "EXTINGUISHER_PRESENT").outcome == O.CHECK
    # A present-once item is settled by one confident sighting, even if other batches did not see it.
    assert outcome([batch(), batch(EXTINGUISHER_PRESENT=ok), batch(EXTINGUISHER_PRESENT=unsure)], "EXTINGUISHER_PRESENT").outcome == O.FINE
    assert outcome([batch(EXTINGUISHER_PRESENT=weak_ok)], "EXTINGUISHER_PRESENT").outcome == O.CHECK
    # A condition (routes free) is fine only if nobody was unsure; one problem anywhere is a problem.
    assert outcome([batch(ESCAPE_ROUTES_FREE=ok), batch(ESCAPE_ROUTES_FREE=ok)], "ESCAPE_ROUTES_FREE").outcome == O.FINE
    assert outcome([batch(ESCAPE_ROUTES_FREE=ok), batch(ESCAPE_ROUTES_FREE=unsure)], "ESCAPE_ROUTES_FREE").outcome == O.CHECK
    o = outcome([batch(ESCAPE_ROUTES_FREE=ok), batch(ESCAPE_ROUTES_FREE=problem), batch(ESCAPE_ROUTES_FREE=problem)], "ESCAPE_ROUTES_FREE")
    assert o.outcome == O.PROBLEM and o.evidence == ["000020", "000020"] and "pallet" in o.note
    # Seen as a problem once among many batches: not decided by one answer, and never fine.
    once = outcome([batch(ESCAPE_ROUTES_FREE=ok), batch(ESCAPE_ROUTES_FREE=problem), batch(ESCAPE_ROUTES_FREE=ok)], "ESCAPE_ROUTES_FREE")
    assert once.outcome == O.CHECK and "reported once" in once.note and once.evidence == ["000020"]
    # A problem the model is not sure about is not reported as a problem, and not as fine either.
    assert outcome([batch(ESCAPE_ROUTES_FREE=ok), batch(ESCAPE_ROUTES_FREE=weak_problem)], "ESCAPE_ROUTES_FREE").outcome == O.CHECK


def test_urgent_needs_high_confidence_and_a_known_kind():
    sure = {"kind": "flames_or_smoke", "note": "smoke from a bin", "frame": 2, "confidence": 0.95}
    unsure = {"kind": "person_on_floor", "note": "maybe", "frame": 1, "confidence": 0.6}
    other = {"kind": "loud_noise", "note": "?", "frame": 1, "confidence": 0.99}
    r = O.parse_answer(answer(urgent=[sure, unsure, other], person=True), FRAMES)
    assert [u.kind for u in r.urgent] == ["flames_or_smoke", "person_on_floor"] and r.person_present
    s = O.summarise([r])
    assert [u.kind for u in s.urgent] == ["flames_or_smoke"] and s.urgent[0].frame == "000030" and s.person_seen


def test_observe_batch_calls_the_model_once_with_the_frames():
    calls = []

    def ask(prompt, paths):
        calls.append((prompt, paths))
        return answer({"GAS_BOTTLES": {"status": "problem", "frame": 0, "note": "two bottles lying on the floor"}})
    r = O.observe_batch(["a.jpg", "b.jpg", "c.jpg"], FRAMES, ask)
    assert len(calls) == 1 and calls[0][1] == ["a.jpg", "b.jpg", "c.jpg"] and "3 photos" in calls[0][0]
    assert outcome([r, r], "GAS_BOTTLES").outcome == O.PROBLEM


def test_extinguisher_sticker_uses_the_ladder_rule():
    valid = Sticker(found=True, readable=True, next_month=5, next_year=2027, confidence=0.9)
    overdue = Sticker(found=True, readable=True, next_month=8, next_year=2026, confidence=0.9)
    assert O.extinguisher_inspection(valid, TODAY, "p.jpg").status == "ok"
    a = O.extinguisher_inspection(overdue, TODAY, "p.jpg")
    assert a.status == "problem" and "overdue" in a.note and a.frame == "p.jpg"
    for unclear in (Sticker(), Sticker(found=True, readable=False), Sticker(found=True, dirty=True),
                    Sticker(found=True, readable=True, next_month=5, next_year=2027, confidence=0.3)):
        assert O.extinguisher_inspection(unclear, TODAY, "p.jpg").status == "uncertain"


# ------------------------------------------------------------------ privacy
def test_blurring_destroys_detail_inside_the_box_only():
    rng = np.random.default_rng(0)
    img = rng.integers(0, 255, (200, 300, 3), dtype=np.uint8)
    out = blur_regions(img, [(100, 50, 180, 150)], grow=0.0, block_px=20)
    assert np.array_equal(out[:50], img[:50]) and np.array_equal(out[:, :100], img[:, :100])
    inside = out[50:150, 100:180]
    assert len(np.unique(inside.reshape(-1, 3), axis=0)) <= 5 * 4          # blocks of one colour
    assert inside.std() < 0.2 * img[50:150, 100:180].std()
    assert blur_regions(img, []) is not img and np.array_equal(blur_regions(img, []), img)
    assert blur_regions(img, [(500, 500, 600, 600)]).shape == img.shape      # a box outside the image is ignored


# ------------------------------------------------------------------ notifier
class FakeSender:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, text, photo=None):
        if self.fail:
            raise RuntimeError("network down")
        self.sent.append((text, photo))


def ladder(ladder_id, verdict, reasons=()):
    return LadderRecord(ladder_id, verdict=verdict, reasons=list(reasons), photos=["000012.jpg"], position_map=(3.0, 4.0))


def test_notifier_is_off_without_the_flag_or_without_a_sender():
    fake = FakeSender()
    off = notify.Notifier(fake, enabled=False)
    assert not off.active and not off.ladder(ladder("A", "NOT_OK")) and not off.finish() and fake.sent == []
    assert not notify.Notifier(None, enabled=True).active


def test_notifier_sends_not_ok_now_and_the_rest_once_at_the_end(tmp_path):
    fake = FakeSender()
    n = notify.Notifier(fake, enabled=True, photo_dir=tmp_path)
    assert n.ladder(ladder("A", "NOT_OK", ["inspection overdue"])) is True
    assert n.ladder(ladder("A", "NOT_OK", ["inspection overdue"])) is False       # the same ladder again: nothing
    assert n.ladder(ladder("B", "PLEASE_CHECK")) is False and n.ladder(ladder("C", "OK")) is False
    assert n.urgent("flames_or_smoke", "smoke from a bin", "000030.jpg") is True
    assert n.urgent("flames_or_smoke", "smoke from a bin", "000031.jpg") is False  # one message per object
    n.routine("ESCAPE_ROUTES_FREE", "Please check: escape route at the east door")
    assert len(fake.sent) == 2 and "NOT OK: ladder A" in fake.sent[0][0] and fake.sent[0][1] == tmp_path / "000012.jpg"
    assert n.finish() is True and n.finish() is False
    summary = fake.sent[-1][0]
    assert "PLEASE_CHECK: ladder B" in summary and "OK: ladder C" in summary and "escape route" in summary
    assert "ladder A" not in summary and n.count == 3


def test_a_failed_message_does_not_raise():
    n = notify.Notifier(FakeSender(fail=True), enabled=True)
    assert n.ladder(ladder("A", "NOT_OK")) is False and n.failures == ["network down"]


def test_environment_switch_and_no_token_in_repr(monkeypatch):
    monkeypatch.delenv("SSP_NOTIFY", raising=False)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:secret")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    assert not notify.from_environment(".").active                       # token alone does not switch it on
    monkeypatch.setenv("SSP_NOTIFY", "1")
    n = notify.from_environment(".")
    assert n.active and "secret" not in repr(n.sender)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    assert not notify.from_environment(".").active                       # flag alone does not either

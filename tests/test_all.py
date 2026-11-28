import datetime as dt
import json

import numpy as np
import pytest

from ssp import geometry as G
from ssp.decide import V_CHECK, V_NOT_OK, V_OK, Rules, decide
from ssp.label_reader import parse_answer, read_label_twice
from ssp.protocol import render
from ssp.record import LEANING, STEP, Angle, Check, LadderRecord, Sticker, load_records

TODAY = dt.date(2026, 11, 28)


def good_leaning() -> LadderRecord:
    r = LadderRecord("L", ladder_type=LEANING, base_height_m=0.0)
    r.sticker = Sticker(found=True, readable=True, next_month=3, next_year=2027, grid_empty=False, dirty=False, confidence=0.9)
    for k in ("rails", "rungs", "feet", "marking"):
        r.criteria[k] = Check("ok", confidence=0.9)
    r.angle = Angle(value_deg=70.0, sigma_deg=1.0, n_points=300)
    return r


# ---------------------------------------------------------------- decide
def test_everything_fine_is_ok():
    assert decide(good_leaning(), TODAY) == (V_OK, [])


def test_empty_record_is_please_check_never_ok():
    v, reasons = decide(LadderRecord("L"), TODAY)
    assert v == V_CHECK and reasons


def test_inspection_this_month_is_still_valid():
    r = good_leaning(); r.sticker.next_month, r.sticker.next_year = 11, 2026
    assert decide(r, TODAY)[0] == V_OK


def test_overdue_is_not_ok():
    r = good_leaning(); r.sticker.next_month, r.sticker.next_year = 10, 2026
    assert decide(r, TODAY)[0] == V_NOT_OK


@pytest.mark.parametrize("change", [
    lambda s: setattr(s, "dirty", True),
    lambda s: setattr(s, "readable", False),
    lambda s: setattr(s, "grid_empty", True),
    lambda s: setattr(s, "confidence", 0.4),
    lambda s: setattr(s, "found", False),
    lambda s: setattr(s, "next_month", None),
])
def test_any_sticker_doubt_blocks_ok(change):
    r = good_leaning(); change(r.sticker)
    assert decide(r, TODAY)[0] == V_CHECK


def test_empty_grid_policy_switch():
    r = good_leaning(); r.sticker.grid_empty = True
    assert decide(r, TODAY, Rules(empty_grid_is_not_ok=True))[0] == V_NOT_OK


@pytest.mark.parametrize("angle,expected", [(70, V_OK), (50, V_NOT_OK), (85, V_NOT_OK), (66, V_CHECK), (74.5, V_CHECK), (63, V_CHECK), (77, V_CHECK)])
def test_angle_bands(angle, expected):
    r = good_leaning(); r.angle.value_deg = angle
    assert decide(r, TODAY)[0] == expected


def test_large_sigma_turns_ok_into_check():
    r = good_leaning(); r.angle.sigma_deg = 4.0      # 70 ± (3 + 4) no longer clears the band
    assert decide(r, TODAY)[0] == V_CHECK


def test_on_pallet_is_not_ok_and_unknown_base_is_check():
    r = good_leaning(); r.base_height_m = 0.14
    assert decide(r, TODAY)[0] == V_NOT_OK
    r.base_height_m = None
    assert decide(r, TODAY)[0] == V_CHECK


def test_step_ladder_needs_spreader_but_not_angle():
    r = good_leaning(); r.ladder_type = STEP; r.angle = Angle()
    assert decide(r, TODAY)[0] == V_CHECK                       # spreader not assessed
    r.criteria["spreader"] = Check("ok", confidence=0.9)
    assert decide(r, TODAY)[0] == V_OK
    r.criteria["spreader"] = Check("defect", note="strap slack", confidence=0.9)
    assert decide(r, TODAY)[0] == V_NOT_OK


def test_low_confidence_defect_is_check_not_ok_and_not_not_ok():
    r = good_leaning(); r.criteria["rails"] = Check("defect", confidence=0.3)
    assert decide(r, TODAY)[0] == V_CHECK


def test_unassessable_items_do_not_block_ok():
    r = good_leaning()
    assert r.criteria["fittings"].status == "not_assessed" and decide(r, TODAY)[0] == V_OK


# ---------------------------------------------------------------- geometry
def synthetic_ladder(angle_deg, length=2.5, width=0.4, n=600, noise=0.01, seed=1):
    """Two rails leaning in the y-z plane (z up, y towards the wall), plus wall points behind."""
    rng = np.random.default_rng(seed)
    a = np.radians(angle_deg)
    s = rng.uniform(0, length, n)
    x = rng.choice([-width / 2, width / 2], n) + rng.normal(0, 0.01, n)
    pts = np.column_stack((x, s * np.cos(a), s * np.sin(a))) + rng.normal(0, noise, (n, 3))
    wall = np.column_stack((rng.uniform(-1, 1, 150), np.full(150, length * np.cos(a) + 0.3), rng.uniform(0, 2.5, 150)))
    return np.vstack((pts, wall))


@pytest.mark.parametrize("angle", [55, 65, 70, 75, 82])
def test_angle_recovered_within_one_degree(angle):
    g = G.measure_ladder(synthetic_ladder(angle), np.array([0, 0, 1.0]))
    assert g.valid, g.why_invalid
    assert abs(g.angle_deg - angle) < 1.0


def test_angle_is_frame_independent():
    pts = synthetic_ladder(70)
    th = np.radians(25)
    R = np.array([[1, 0, 0], [0, np.cos(th), -np.sin(th)], [0, np.sin(th), np.cos(th)]])   # tilted sensor
    g = G.measure_ladder(pts @ R.T, R @ np.array([0, 0, 1.0]))
    assert abs(g.angle_deg - 70) < 1.0


def test_short_visible_piece_is_rejected():
    g = G.measure_ladder(synthetic_ladder(70, length=0.45, n=300), np.array([0, 0, 1.0]))
    assert not g.valid


def test_wrong_gravity_shifts_angle_one_to_one():
    pts = synthetic_ladder(70)
    th = np.radians(3)                       # 3 degrees gravity error in the lean plane
    g_bad = np.array([0, np.sin(th), np.cos(th)])
    assert abs(abs(G.measure_ladder(pts, g_bad).angle_deg - 70) - 3) < 1.0


def test_backproject_and_base_height():
    depth = np.full((480, 640), 2.0); mask = np.zeros((480, 640), bool); mask[240, 320] = mask[240, 420] = True
    p = G.backproject(depth, mask, 400, 400, 320, 240)
    assert np.allclose(p[0], [0, 0, 2]) and np.allclose(p[1], [0.5, 0, 2])
    rng = np.random.default_rng(0)
    floor = np.column_stack((rng.uniform(-2, 2, 500), rng.uniform(0, 4, 500), rng.normal(0, 0.005, 500)))
    n, d, _ = G.fit_plane_ransac(floor)
    feet = np.column_stack((rng.uniform(-0.2, 0.2, 80), rng.uniform(1, 1.1, 80), rng.uniform(0.14, 0.30, 80)))
    h = G.height_above_plane(feet, n, d, up=np.array([0, 0, 1.0]))
    assert 0.12 < h < 0.17


# ---------------------------------------------------------------- label reader
GOOD = json.dumps({"label_visible": True, "label_dirty_or_damaged": False, "inspection_sticker_visible": True,
                   "next_inspection_month": 3, "next_inspection_year": 2027, "month_grid_visible": True,
                   "month_grid_has_marks": True, "inventory_number": "Nr. 1", "confidence": 0.9, "what_i_see": "x"})


def test_parse_good_answer_even_with_surrounding_text():
    s, extra = parse_answer("Sure! ```json\n" + GOOD + "\n```")
    assert (s.found, s.readable, s.next_month, s.next_year, s.grid_empty) == (True, True, 3, 2027, False)
    assert extra["inventory_number"] == "Nr. 1"


@pytest.mark.parametrize("text", ["I cannot see a label.", "{not json", json.dumps({"label_visible": False}),
                                  json.dumps({"label_visible": True, "inspection_sticker_visible": True, "next_inspection_month": 13, "next_inspection_year": "2027"})])
def test_bad_answers_never_produce_a_date(text):
    s, _ = parse_answer(text)
    assert not s.readable and decide(_with(s), TODAY)[0] != V_OK


def _with(sticker):
    r = good_leaning(); r.sticker = sticker; return r


def test_two_photos_must_agree():
    other = GOOD.replace('"next_inspection_month": 3', '"next_inspection_month": 8')
    answers = iter([GOOD, other])
    s = read_label_twice("a.jpg", "b.jpg", lambda prompt, imgs: next(answers))
    assert not s.readable and s.next_month is None
    answers = iter([GOOD, GOOD])
    assert read_label_twice("a.jpg", "b.jpg", lambda prompt, imgs: next(answers)).next_month == 3


# ---------------------------------------------------------------- end to end on the example file
def test_examples_roundtrip_and_render(tmp_path):
    recs = load_records("examples/records.json")
    verdicts = []
    for r in recs:
        r.verdict, r.reasons = decide(r, TODAY); verdicts.append(r.verdict)
    assert verdicts == [V_OK, V_NOT_OK, V_CHECK]
    page = render(recs)
    assert "L-002" in page and "Not OK" in page and "leaning too steep" in page
    assert LadderRecord.from_dict(json.loads(recs[0].to_json())).angle.value_deg == 70.4


# --- vlm_claude -------------------------------------------------------------

def test_make_ask_builds_request_and_returns_text(tmp_path):
    """The closure must send the images before the prompt and return only text blocks."""
    from types import SimpleNamespace
    from ssp.vlm_claude import make_ask

    img = tmp_path / "a.jpg"
    img.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    seen = {}

    class FakeMessages:
        def create(self, **kw):
            seen.update(kw)
            return SimpleNamespace(stop_reason="end_turn", content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text='{"label_visible": true}'),
            ])

    fake_client = SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages()))
    ask = make_ask(model="claude-opus-5-5", client=fake_client)
    out = ask("PROMPT", [str(img)])

    assert out == '{"label_visible": true}'
    content = seen["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/jpeg"
    assert content[-1] == {"type": "text", "text": "PROMPT"}
    assert seen["model"] == "claude-opus-5-5"


def test_make_ask_refusal_gives_empty_string(tmp_path):
    from types import SimpleNamespace
    from ssp.vlm_claude import make_ask
    from ssp.label_reader import parse_answer

    img = tmp_path / "a.jpg"
    img.write_bytes(b"x")

    class FakeMessages:
        def create(self, **kw):
            return SimpleNamespace(stop_reason="refusal", content=[])

    ask = make_ask(client=SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages())))
    sticker, extra = parse_answer(ask("P", [str(img)]))
    assert sticker.readable is False and extra == {"parse_error": True}

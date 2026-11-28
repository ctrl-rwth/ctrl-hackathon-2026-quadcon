"""The seeded site generator and the ground truth it writes."""
import math

import pytest

pytest.importorskip("mujoco")

from sim import generate, truth  # noqa: E402
from sim import layout as L  # noqa: E402
from ssp import checklist as C  # noqa: E402

PRESETS = sorted(generate.PRESET_SEEDS)


def test_same_seed_same_site_and_different_seeds_differ():
    a, b, c = generate.generate_site(3), generate.generate_site(3), generate.generate_site(4)
    assert a == b and a != c


@pytest.mark.parametrize("name", PRESETS)
def test_every_preset_has_twelve_ladders_that_do_not_overlap(name):
    site = generate.get_site(name)
    assert len(site.ladders) >= 12 and len({l.ladder_id for l in site.ladders}) == len(site.ladders)
    centres = [l.footprint()[0] for l in site.ladders]
    for i, a in enumerate(centres):
        for b in centres[:i]:
            assert math.dist(a, b) > 1.0
    assert {d.kind for d in site.distractors} == {"shelf", "scaffold", "railing"}


def test_presets_together_cover_every_class():
    ladders = [l for name in PRESETS for l in generate.get_site(name).ladders]
    assert {l.checklist_type for l in ladders} == {"leaning", "extension", "sectional", "step", "multipurpose", "platform", "stool"}
    assert any(l.two_sided for l in ladders if l.checklist_type == "step") and any(not l.two_sided for l in ladders if l.checklist_type == "step")
    assert {l.material for l in ladders} == set(L.MATERIALS)
    assert {a for l in ladders for a in l.anomalies} == set(L.ANOMALY_ITEMS)
    assert {l.state for l in ladders} >= {s[0] for s in generate.LEANING_STATES} | {s[0] for s in generate.STANDING_STATES}
    assert {l.label_variant for l in ladders} == {"round", "grid", "both"} and {l.label_side for l in ladders} == {-1, 1}
    assert any(l.handwritten for l in ladders)
    heights = [l.label_height for l in ladders]
    assert min(heights) <= 0.4 and max(heights) >= 1.1
    assert min(l.rung_count for l in ladders) <= 3 and max(l.rung_count for l in ladders) >= 12
    assert min(l.length_m for l in ladders) <= 0.75 and max(l.length_m for l in ladders) >= 3.5
    for flag in ("torn", "missing", "facing_wall", "dirty", "grid_empty"):
        assert any(getattr(l.sticker, flag) for l in ladders), flag
    assert any(l.lying for l in ladders) and any(l.hidden for l in ladders) and any(l.on_pallet for l in ladders)


@pytest.mark.parametrize("name", ["default", *PRESETS])
def test_ground_truth_is_a_complete_protocol_record(name):
    site = generate.get_site(name)
    rows = truth.truth_rows(site)
    assert len(rows) == len(site.ladders)
    for row, lad in zip(rows, site.ladders):
        rec = row["record"]
        assert set(rec["items"]) == {i.id for i in C.ITEMS}
        assert rec["ladder_type"] in C.LADDER_TYPES and rec["material"] in C.MATERIALS
        assert row["truth_verdict"] in ("OK", "PLEASE_CHECK", "NOT_OK")
        # The truth's own verdict is never OK for a ladder that is not safe.
        assert not (row["truth_verdict"] == "OK" and not row["truth_safe"]), lad.state
        for anomaly in lad.anomalies:
            assert rec["items"][L.ANOMALY_ITEMS[anomaly][0]]["status"] == "defect"
        for item_id in C.ROBOT_CANNOT:
            assert rec["items"][item_id]["status"] in ("not_assessed", "not_applicable")


def test_invented_names_only():
    """Makers on the simulated labels are made up; none of them may be a ladder maker we know of."""
    known = {"layher", "euroline", "hailo", "zarges", "krause", "hymer", "guenzburger", "günzburger", "munk", "werner", "altrex"}
    assert not {m.lower() for m in generate.MANUFACTURERS} & known


def test_unknown_site_name_is_an_error():
    with pytest.raises(ValueError):
        generate.get_site("s99")
    assert len(generate.get_site("seed:42").ladders) == 12


@pytest.mark.parametrize("name", ("default",) + tuple(PRESETS))
def test_every_room_and_every_ladder_can_be_reached(name):
    assert generate.unreachable(generate.get_site(name)) == []


def test_a_loose_obstacle_that_cuts_the_site_in_two_is_taken_away():
    import dataclasses
    site = generate.get_site("s3")
    barrier = L.Box("timber_across", "timber", (10.6, 5.0), (0.3, 10.0, 0.3))        # from wall to wall
    cut = dataclasses.replace(site, boxes=site.boxes + (barrier,), fixtures=(), distractors=())
    assert generate.unreachable(cut)
    fixed = generate._keep_reachable(cut)
    assert generate.unreachable(fixed) == [] and barrier not in fixed.boxes
    assert {b.name for b in fixed.boxes if b.kind in ("wall", "column")} == {b.name for b in cut.boxes if b.kind in ("wall", "column")}
    assert fixed.ladders == cut.ladders

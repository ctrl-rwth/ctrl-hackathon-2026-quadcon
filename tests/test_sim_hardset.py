"""The hard set (sim/hardset.py) and its scoring (tools/evaluate.py --hardset). No detector, no Java."""
import importlib.util
import json
import math
from pathlib import Path

import mujoco
import pytest

from sim import distractors as D
from sim import hardset, ladders, scene, textures, truth
from sim import layout as L

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("evaluate_tool", ROOT / "tools" / "evaluate.py")
evaluate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(evaluate)

NAMED = ("H04", "H05", "H06", "H07", "H08", "H09", "H10", "H11", "H12", "H13", "H14", "H15", "H16", "H17", "H18")


def test_all_named_sites_exist():
    assert set(NAMED) | {"REG01", "REG02", "REG03"} == set(hardset.NAMES)
    assert hardset.get("h05").title == "two_sided_stepladder_approached_front_then_side"
    with pytest.raises(ValueError):
        hardset.get("H99")


@pytest.mark.parametrize("name", NAMED)
def test_site_compiles_and_every_ladder_is_walked_up_to(name, tmp_path):
    hs = hardset.get(name)
    files = textures.write_all(hs.site, tmp_path / "tex")
    mujoco.MjModel.from_xml_string(scene.site_xml(hs.site, files))
    for lad in hs.site.ladders:
        centre = lad.footprint()[0]
        near = [p for p in hs.passes if math.dist(p.target, centre) < 1.0]
        assert near, f"{name} {lad.ladder_id}: no pass walks up to it"
        assert all(len(p.camera_poses()) >= 3 for p in near)       # a track needs 3 sightings (ssp/tracker.py)


def test_layher_dimensions_follow_the_source():
    t = hardset.layher_1043("X", 1, 3, (0, 0), 0, "x")
    assert t.checklist_type == "stool"                           # 3 steps, standing 0.25 m: a Tritt (DGUV 208-016)
    assert t.width_m == pytest.approx(0.46) and t.rail_size == (0.076, 0.030) and t.rung_count == 3
    assert t.length_m == pytest.approx(0.75 * math.sin(math.radians(L.STEP_FRONT_DEG)), abs=1e-3)
    s = hardset.layher_1043("Y", 2, 6, (0, 0), 0, "y")
    assert s.checklist_type == "step" and s.two_sided and s.standing_height_m == 0.95
    parts = [p.name for p in ladders.ladder_parts(s)]
    assert sum(n.startswith("step_") for n in parts) == 6 and sum(n.startswith("rear_step_") for n in parts) == 6
    assert "platform" not in parts                                # the top tread is the sixth step
    p = hardset.layher_1064("P", 3, 5, (0, 0), 0, "p")
    assert p.checklist_type == "platform" and p.length_m == 1.20


def test_generic_ladders_are_unchanged_by_the_new_fields():
    lad = L.default_site().ladders[4]                             # L5, a generic stepladder
    assert lad.rail_size == (L.RAIL_D, L.RAIL_W) and lad.width_m == L.STEP_WIDTH and lad.n_steps is None
    assert "platform" in [p.name for p in ladders.ladder_parts(lad)]


def test_staircase_is_a_flight_of_steps(tmp_path):
    stair = D.staircase("st", (3.0, 2.0), 0.0, steps=10)
    assert D.staircase_steps(stair.size) == 10
    assert stair.size[2] == pytest.approx(10 * D.STAIR_RISER_M)
    site = hardset.site("t", 6, 5, distractors=(stair, D.slatted_chair("c", (4.5, 4.0), 180)))
    files = textures.write_all(site, tmp_path / "tex")
    m = mujoco.MjModel.from_xml_string(scene.site_xml(site, files))
    names = [m.geom(i).name for i in range(m.ngeom)]
    assert sum(n.startswith("st/step") for n in names) == 10 and any(n.startswith("c/back") for n in names)


def test_objects_are_not_ladders_and_ladders_carry_their_footprint():
    h08 = hardset.get("H08").site
    assert not h08.ladders and truth.truth_rows(h08) == []        # no ladder: nothing to decide, no Java call
    classes = {o["class"] for o in truth.object_rows(h08)}
    assert {"column", "bigbag", "shelf", "scaffold", "slatted_chair", "exit_door", "first_aid"} <= classes
    assert all(o["is_ladder"] is False for o in truth.object_rows(h08))
    row = hardset.get("H09").site.ground_truth()[1]
    assert row["n_steps"] == 5 and row["two_sided"] and row["standing_height_m"] == 0.70


def _folder(tmp_path, records, rows, objects, name="T"):
    f = tmp_path / name
    f.mkdir(parents=True)
    (f / "records.json").write_text(json.dumps(records))
    (f / "ground_truth.json").write_text(json.dumps(rows))
    (f / "objects.json").write_text(json.dumps(objects))
    (f / "run.json").write_text(json.dumps({"site": name, "mode": "bag"}))
    return f


def _row(verdict="PLEASE_CHECK", setup="standing", angle=None):
    return {"ladder_id": "S1", "state": "two-sided", "kind": "step", "setup": setup, "truth_verdict": verdict, "truth_safe": True,
            "base_height_m": 0.0, "footprint": {"centre": [4.0, 3.5], "size": [1.2, 0.56], "yaw_deg": 0.0},
            "record": {"ladder_type": "step", "angle": {"value_deg": angle}}}


def _rec(xy, verdict="PLEASE_CHECK", angle=None, kind="unknown"):
    return {"ladder_id": "U", "position_map": xy, "ladder_type": kind, "angle": {"value_deg": angle}, "base_height_m": 0.0,
            "verdict": verdict}


def test_two_records_on_one_stepladder_are_a_duplicate_and_its_angle_is_flagged(tmp_path):
    shelf = {"name": "shelf_1", "class": "shelf", "centre": [7.0, 3.5], "size": [1.0, 0.4], "yaw_deg": 0.0}
    f = _folder(tmp_path, [_rec([4.6, 3.5], angle=69.0), _rec([3.4, 3.0]), _rec([7.0, 3.6])], [_row()], [shelf])
    r = evaluate.hardset_folder(f)
    lad = r["ladders"][0]
    assert lad["detected"] and lad["duplicates"] == 1                 # 1.3 m apart, both on the ladder's footprint
    assert r["false_by_class"] == {"shelf": 1}
    assert lad["type_result"] == "open"


def test_ok_on_a_please_check_ladder_fails_the_run(tmp_path):
    out = tmp_path / "run"
    _folder(out / "bag", [_rec([4.0, 3.5], verdict="OK")], [_row("PLEASE_CHECK")], [], name="H00")
    assert evaluate.write_hardset(out) == 1
    out2 = tmp_path / "run2"
    _folder(out2 / "bag", [_rec([4.0, 3.5], verdict="PLEASE_CHECK", angle=68.1)], [_row("PLEASE_CHECK")], [], name="H00")
    assert evaluate.write_hardset(out2) == 0
    assert "68.1 deg on a ladder that is not leaning" in (out2 / "hardset.md").read_text()
    text = evaluate.compare_hardset(out2, out)
    assert "| bag | H00 | S1 | verdict | PLEASE_CHECK | OK |" in text


def test_the_old_evaluation_counts_ok_against_a_please_check_truth_as_false_ok():
    row = {"record": {"ladder_type": "step", "material": "aluminium", "rung_count": 5, "sticker": {"found": True},
                      "angle": {"value_deg": None}, "base_height_m": 0.0, "items": {}},
           "truth_verdict": "PLEASE_CHECK", "truth_safe": True}
    rec = {"ladder_type": "step", "material": "aluminium", "rung_count": 5, "sticker": {"found": True}, "angle": {"value_deg": None},
           "base_height_m": 0.0, "items": {}, "verdict": "OK"}
    assert evaluate.compare(rec, row)["detail"]["false_ok"]


def test_every_distractor_kind_builds_and_is_not_a_ladder(tmp_path):
    hs = hardset.get("H11")
    assert {d.kind for d in hs.site.distractors} == set(hardset.H11_KINDS) | {"staircase"}
    files = textures.write_all(hs.site, tmp_path / "tex")
    m = mujoco.MjModel.from_xml_string(scene.site_xml(hs.site, files))
    names = [m.geom(i).name for i in range(m.ngeom)]
    for d in hs.site.distractors:
        assert any(n.startswith(d.name + "/") for n in names), d.kind
    rows = truth.object_rows(hs.site)
    assert {r["class"] for r in rows} >= set(hardset.H11_KINDS) and not any(r["is_ladder"] for r in rows)


def test_distractors_stand_at_the_stated_gap_beside_their_ladder():
    hs = hardset.get("H12")
    for lad, d, (kind, gap, _) in zip(hs.site.ladders, hs.site.distractors, hardset.BESIDE):
        assert d.kind == kind and 0.1 <= gap <= 0.5
        _, width = D.front_size(kind)
        across = abs(d.center[0] - lad.footprint()[0][0])            # all face south: "beside" is along x
        assert across - lad.width_m / 2 - width / 2 == pytest.approx(gap, abs=1e-6)


def test_every_set_up_fault_is_not_ok_by_the_facts():
    for lad in hardset.get("H13").site.ladders:
        verdict, why = truth.gt_verdict(lad)
        assert verdict == "NOT_OK" and why, lad.ladder_id
        assert not lad.truth_safe
    assert {l.setup_fault for l in hardset.get("H13").site.ladders} >= set(L.SETUP_FAULTS)


def test_angle_band_follows_the_tread_dguv_208_016():
    rung = hardset.guenzburger("R", 1, 10, (0, 0), 0, 72.0, "r")
    step = hardset.guenzburger("S", 2, 10, (0, 0), 0, 72.0, "s", rung_type="step")
    assert rung.tread == "rung" and rung.truth_safe and truth.gt_verdict(rung)[0] == "OK"
    assert step.tread == "step" and not step.truth_safe and truth.gt_verdict(step)[0] == "NOT_OK"
    assert truth.gt_verdict(hardset.guenzburger("T", 3, 10, (0, 0), 0, 65.0, "t", rung_type="step"))[0] == "OK"
    treads = [p for p in ladders.ladder_parts(step) if p.name.startswith("rung_")]
    assert all(2 * p.half_size[0] == pytest.approx(L.STEP_MIN_DEPTH_M) for p in treads)       # 80 mm: a step
    assert all(L.default_site().ladders[k].tread == "rung" for k in (0, 1, 2, 3))              # old sites unchanged


def test_half_open_stepladder_and_unsuitable_bases(tmp_path):
    hs = hardset.get("H13")
    half = hs.site.ladder("F5")
    full = L.Ladder(**{**half.__dict__, "half_open": False, "setup_fault": ""})
    rear = lambda lad: next(p for p in ladders.ladder_parts(lad) if p.name == "rear_rail_l")
    assert rear(half).pos[0] > rear(full).pos[0] + 0.1                    # rear feet stand closer in
    chain = [p for p in ladders.ladder_parts(half) if p.name.startswith("strap_l_")]
    assert len(chain) == 6 and all(p.shape == "capsule" for p in chain)
    assert min(p.pos[2] for p in chain) < chain[0].pos[2] - 0.05           # it sags
    assert hs.site.ladder("F2").base_height_m == L.BASE_HEIGHTS["bricks"]
    assert hs.site.ladder("F3").base_height_m == L.BASE_HEIGHTS["crate"]
    files = textures.write_all(hs.site, tmp_path / "tex")
    m = mujoco.MjModel.from_xml_string(scene.site_xml(hs.site, files))
    names = [m.geom(i).name for i in range(m.ngeom)]
    assert "base_F2/brick_l" in names and "base_F3/crate" in names
    assert hs.site.ladder("F4").top_gap_m == pytest.approx(0.10)


def test_lying_ladders_are_please_check_and_still_segmented_as_ladders(tmp_path):
    hs = hardset.get("H14")
    for lad in hs.site.ladders:
        assert lad.lying and truth.gt_verdict(lad)[0] == "PLEASE_CHECK" and not lad.truth_safe
    files = textures.write_all(hs.site, tmp_path / "tex")
    m = mujoco.MjModel.from_xml_string(scene.site_xml(hs.site, files))
    rail = m.geom("Y2/rail_l").id
    assert m.body(m.geom_bodyid[rail]).name == "ladder_Y2"           # the segmentation finds ladders by this name
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)
    z = [d.geom_xpos[m.geom(f"Y2/rail_{t}").id][2] for t in "lr"]
    assert abs(z[0] - z[1]) > 0.3                                   # on its side: one rail above the other
    fallen = hs.site.ladder("Y3")
    top = d.geom_xpos[m.geom("Y3/rail_l").id][2] * 2                 # rail centre at half its length
    assert top == pytest.approx(fallen.length_m * math.sin(math.radians(hardset.FALLEN_DEG)), abs=0.05)


@pytest.mark.parametrize("preset", scene.LIGHTING)
def test_lighting_presets_stay_within_eight_lights(preset, tmp_path):
    hs = hardset.lighting_site("HX", preset)
    files = textures.write_all(hs.site, tmp_path / "tex")
    m = mujoco.MjModel.from_xml_string(scene.site_xml(hs.site, files))
    assert m.nlight + 1 <= scene.MAX_LIGHTS                          # + the headlight
    shadows = int(m.light_castshadow.sum())
    assert shadows == (3 if preset == "normal" else 1)
    window = m.material("window").id
    assert (m.mat_emission[window] > 0.5) == (preset in ("backlight", "site"))


def test_normal_lighting_is_what_every_site_had_before(tmp_path):
    site = L.default_site()
    xml = scene.site_xml(site, textures.write_all(site, tmp_path / "tex"))
    assert 'ambient="0.42 0.42 0.42"' in xml and xml.count("<light ") == 6


def test_people_cross_between_camera_and_ladder_and_count_as_persons():
    hs = hardset.get("H18")
    assert len(hs.walkers) == len(hs.site.ladders)
    rows = hardset.walker_rows(hs.walkers)
    assert rows and all(r["class"] == "person" and not r["is_ladder"] for r in rows)
    for lad, w in zip(hs.site.ladders, hs.walkers):
        mid = ((w.route[0][0] + w.route[-1][0]) / 2, (w.route[0][1] + w.route[-1][1]) / 2)
        p = next(p for p in hs.passes if math.dist(p.target, lad.footprint()[0]) < 0.1)
        ahead = math.dist(mid, p.target)
        assert p.near < ahead + 0.5 and ahead < p.far                      # the route lies between camera and ladder


def test_a_record_on_a_person_is_counted_as_one(tmp_path):
    person = hardset.walker_rows(hardset.get("H18").walkers)[0]
    f = _folder(tmp_path, [_rec(person["centre"])], [], [person])
    assert evaluate.hardset_folder(f)["false_by_class"] == {"person": 1}


def test_mapping_drive_keeps_the_nose_off_the_walls_and_still_reaches_every_room():
    from sim import mission, nav
    site = L.default_site()
    cfg = mission.MissionConfig()
    wide, tight = nav.Grid(site, cfg.teach_inflate_m), nav.Grid(site, cfg.plan_inflate_m)
    assert cfg.teach_inflate_m >= 0.55 + 0.15                       # half the B2's length and a margin
    start = site.start_pose[:2]
    points = mission.survey_points(wide, start, cfg.survey_spacing_m)
    assert len(points) >= 15
    for room in ((14.4, 2.5), (14.4, 7.5), (11.2, 5.0)):            # both rooms and the corridor of the annex
        assert any(math.dist(p, room) < 1.6 for p in points), room
    for p in points:
        assert wide.plan(start, p) or tight.plan(start, p), p

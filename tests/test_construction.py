"""sim/construction.py: one site with every ladder kind and state, every distractor, reachable."""
import itertools
import math

import mujoco
import numpy as np

from sim import construction, generate, scene, score, textures, truth
from sim import layout as L


def _corners(fp):
    (cx, cy), (sx, sy), yaw = fp
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    return [(cx + c * dx - s * dy, cy + s * dx + c * dy) for dx in (-sx / 2, sx / 2) for dy in (-sy / 2, sy / 2)] + [(cx, cy)]


def test_the_site_has_every_ladder_kind_state_and_set_up_fault():
    site = generate.get_site("construction")
    kinds = {l.checklist_type for l in site.ladders}
    assert {"leaning", "step", "stool", "platform"} <= kinds
    assert {f for f in L.SETUP_FAULTS} <= {l.setup_fault for l in site.ladders}
    assert any(l.lying for l in site.ladders) and any(l.on_pallet for l in site.ladders) and any(l.two_sided for l in site.ladders)
    states = {l.sticker.grid_empty for l in site.ladders} | {l.sticker.dirty for l in site.ladders}
    assert True in states and any(l.spreader_loose for l in site.ladders)
    assert len({l.aruco_id for l in site.ladders}) == len(site.ladders) and max(l.aruco_id for l in site.ladders) < 50
    assert {"staircase", "brick_stack", "ibc", "cone", "mesh_fence", "scaffold"} <= {d.kind for d in site.distractors}
    assert not any(r["is_ladder"] for r in truth.object_rows(site))


def test_nothing_overlaps_and_every_ladder_can_be_walked_up_to():
    site = generate.get_site("construction")
    names = [b.name for b in (*site.boxes, *site.distractors)] + [l.ladder_id for l in site.ladders]
    fps = site.footprints()[:len(names)]
    one = lambda fp: type("S", (), {"footprints": lambda self: [fp]})()     # noqa: E731
    for (na, fa), (nb, fb) in itertools.combinations(zip(names, fps), 2):
        if any(n.startswith(w) for n in (na, nb) for w in ("room_", "side_room", "window")):
            continue
        d = min(score.distance_to_obstacles(one(fb), np.array(_corners(fa))).min(),
                score.distance_to_obstacles(one(fa), np.array(_corners(fb))).min())
        assert d > 0.0, (na, nb)
    assert not [u for u in generate.unreachable(site) if u.startswith("front")]


def test_it_compiles_with_textures_and_at_most_eight_lights(tmp_path):
    site = generate.get_site("construction")
    files = textures.write_all(site, tmp_path / "tex")
    assert {"site_floor", "concrete", "weave", "plywood"} <= set(files)
    m = mujoco.MjModel.from_xml_string(scene.site_xml(site, files))
    assert m.nlight + 1 <= scene.MAX_LIGHTS and int(m.light_castshadow.sum()) == 1
    assert len(construction.walkers()) == 2

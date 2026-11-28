"""tools/render_dataset.py: evaluation seeds are never rendered; the hard training rooms give
boxes and polygons for the same instances and leave distractors unlabelled."""
import importlib.util
import os
from pathlib import Path

import numpy as np
import pytest

from sim import generate, hardset

os.environ.setdefault("MUJOCO_GL", "cgl")
ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("render_dataset_tool", ROOT / "tools" / "render_dataset.py")
rd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rd)


def test_evaluation_seeds_are_refused_and_splits_are_disjoint():
    eval_seeds = set(generate.PRESET_SEEDS.values()) | set(hardset.EVAL_SEEDS)
    for seed in eval_seeds:
        with pytest.raises(SystemExit):
            rd.check_seeds([seed], [], [], [])
        with pytest.raises(SystemExit):
            rd.check_seeds([], [], [], [seed])
        with pytest.raises(AssertionError):
            hardset.training_site(seed)
    with pytest.raises(SystemExit):
        rd.check_seeds([10, 11], [11], [], [])
    with pytest.raises(SystemExit):
        rd.check_seeds([], [], [100], [100])
    rd.check_seeds(rd.seeds("10-29"), rd.seeds("30-33"), rd.seeds("100-119"), rd.seeds("120-123"))    # the documented defaults
    assert rd.seeds("none") == []


def test_training_rooms_hold_what_the_detector_misses():
    kinds = set()
    for seed in range(100, 110):
        site = hardset.training_site(seed)
        kinds |= {l.checklist_type for l in site.ladders} | {d.kind for d in site.distractors}
    assert {"stool", "step", "platform", "leaning", "staircase", "mesh_fence", "trestle", "pallet_on_edge", "radiator",
            "slatted_chair", "shelf", "scaffold", "railing"} <= kinds


def test_hard_room_renders_boxes_and_polygons(tmp_path):
    writer = rd.Writer(tmp_path)
    for sub in ("images", "labels", "labels_det"):
        (tmp_path / sub / "train").mkdir(parents=True)
    rd.render_hard_site(100, writer, "train", 6, np.random.default_rng(0))
    c = writer.counts["train"]
    assert c["images"] == len(list((tmp_path / "images" / "train").glob("*.jpg"))) >= 4
    for seg in (tmp_path / "labels" / "train").glob("*.txt"):
        det = tmp_path / "labels_det" / "train" / seg.name
        assert len(seg.read_text().splitlines()) == len(det.read_text().splitlines())
        for line in det.read_text().splitlines():
            vals = [float(v) for v in line.split()[1:]]
            assert len(vals) == 4 and all(0.0 <= v <= 1.0 for v in vals)
    assert c["instances"] == sum(n for k, n in c.items() if k.startswith("instance:"))

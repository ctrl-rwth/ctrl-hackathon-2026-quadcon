"""Scoring of a detector against labelled boxes (tools/eval_detector.py); no model is loaded."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location("eval_detector", Path(__file__).resolve().parent.parent / "tools" / "eval_detector.py")
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)


def det(box, conf):
    return SimpleNamespace(box=box, conf=conf)


def test_iou():
    assert E.iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert E.iou((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0
    assert E.iou((0, 0, 10, 10), (5, 0, 15, 10)) == pytest.approx(50 / 150)


def test_each_labelled_box_is_hit_once_and_the_most_confident_box_goes_first():
    truth = [(0, 0, 10, 10)]
    scored = E.match([det((0, 0, 10, 10), 0.4), det((1, 0, 10, 10), 0.9), det((50, 50, 60, 60), 0.7)], truth)
    assert scored == [(0.9, True), (0.7, False), (0.4, False)]       # the second box on the same ladder is a false box


def test_average_precision():
    assert E.average_precision([(0.9, True), (0.8, True)], 2) == pytest.approx(1.0)
    assert E.average_precision([(0.9, True)], 2) == pytest.approx(0.5)                    # half of them never found
    assert E.average_precision([(0.9, False), (0.8, True)], 1) == pytest.approx(0.5)      # a false box ranked above the hit
    assert E.average_precision([], 3) == 0.0 and E.average_precision([(0.9, False)], 0) == 0.0


def test_labels_are_read_from_the_matching_labels_folder(tmp_path):
    (tmp_path / "images" / "t").mkdir(parents=True)
    (tmp_path / "labels" / "t").mkdir(parents=True)
    (tmp_path / "labels" / "t" / "a.txt").write_text("298 0.5 0.5 0.2 0.4", encoding="utf-8")
    assert E.truth_boxes(tmp_path / "images" / "t" / "a.jpg", 100, 200) == [pytest.approx((40.0, 60.0, 60.0, 140.0))]
    assert E.truth_boxes(tmp_path / "images" / "t" / "none.jpg", 100, 200) == []

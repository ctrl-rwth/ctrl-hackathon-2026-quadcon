"""ssp/label_grid.py on a drawn label: the month comes from the position of the marked box."""
import cv2
import numpy as np
import pytest

from ssp.label_grid import read_grid, sticker_year

ORANGE = (20, 110, 240)      # BGR


def label(marked=(), width=420, pen=(170, 60, 40)) -> np.ndarray:
    """An upright label crop: orange, some lines of print, and the 2 x 6 month boxes with their numbers."""
    img = np.full((int(width * 3.2), width, 3), ORANGE, np.uint8)
    for y in range(60, int(width * 1.6), 34):
        cv2.line(img, (30, y), (width - 40, y), (10, 10, 10), 3)                       # print above the grid
    side, pitch, x0, y0 = int(0.085 * width), int(0.085 * width * 1.1), int(0.2 * width), int(width * 1.95)
    for r in range(2):
        for c in range(6):
            x, y = x0 + c * pitch, y0 + r * pitch
            cv2.rectangle(img, (x, y), (x + side - 1, y + side - 1), (10, 10, 10), 2)
            cv2.putText(img, f"{r * 6 + c + 1:02d}", (x + 6, y + side - 9), cv2.FONT_HERSHEY_SIMPLEX, side / 62.0, (10, 10, 10), 2)
            if r * 6 + c + 1 in marked:
                cv2.line(img, (x + 5, y + 5), (x + side - 6, y + side - 6), pen, 3)
                cv2.line(img, (x + side - 6, y + 5), (x + 5, y + side - 6), pen, 3)
    for y in range(int(width * 2.3), int(width * 3.0), 30):
        cv2.line(img, (30, y), (width - 60, y), (10, 10, 10), 2)                       # print below the grid
    return img


@pytest.mark.parametrize("month", [1, 6, 8, 12])
def test_the_month_is_the_position_of_the_marked_box(month):
    r = read_grid(label(marked=(month,)))
    assert r.found and r.months == [month] and r.month == month and r.empty is False and r.confidence > 0.4


def test_no_mark_is_an_empty_grid_and_two_marks_are_no_single_month():
    r = read_grid(label())
    assert r.found and r.months == [] and r.empty is True and r.month is None
    two = read_grid(label(marked=(3, 9)))
    assert two.found and two.months == [3, 9] and two.month is None and two.confidence == 0.0


def test_without_a_grid_nothing_is_guessed():
    blank = np.full((1200, 400, 3), ORANGE, np.uint8)
    r = read_grid(blank)
    assert not r.found and r.month is None and r.empty is None
    assert sticker_year(blank)[0] is None


def test_a_black_pen_is_not_seen_and_this_is_known():
    r = read_grid(label(marked=(8,), pen=(10, 10, 10)))
    assert r.found and r.months == []          # the documented failure: no pen colour, reads "empty"

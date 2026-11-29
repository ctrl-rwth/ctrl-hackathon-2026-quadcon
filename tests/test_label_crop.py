"""ssp/label_crop.py on drawn labels: found, cropped, black header on top for every mounting."""
import cv2
import numpy as np
import pytest

from ssp.label_crop import best_label, find_labels

ORANGE = (20, 110, 240)      # BGR; hue 12, saturated
GREY = (150, 150, 150)


def drawn_label(turns: int, tilt_deg: float = 0.0) -> np.ndarray:
    """A 90 x 360 px label (black header on top, one black bar near the bottom) on a grey rail."""
    lab = np.full((360, 90, 3), ORANGE, np.uint8)
    lab[:45] = (10, 10, 10)                 # header
    lab[300:312] = (10, 10, 10)             # article bar
    lab[45:300:25, 10:80] = (10, 10, 10)    # lines of print
    img = np.full((900, 900, 3), GREY, np.uint8)
    img[270:630, 405:495] = lab
    m = cv2.getRotationMatrix2D((450, 450), 90.0 * turns + tilt_deg, 1.0)
    return cv2.warpAffine(img, m, (900, 900), borderValue=GREY)


@pytest.mark.parametrize("turns", [0, 1, 2, 3])
@pytest.mark.parametrize("tilt", [0.0, 12.0])
def test_label_is_found_and_upright(turns, tilt):
    crop = best_label(drawn_label(turns, tilt))
    assert crop is not None
    h, w = crop.image.shape[:2]
    assert h > 2.5 * w                                         # portrait
    assert 330 < crop.long_px < 400 and 75 < crop.short_px < 110
    grey = cv2.cvtColor(crop.image, cv2.COLOR_BGR2GRAY)
    top, bottom = grey[: h // 6, w // 4: 3 * w // 4], grey[-h // 6:, w // 4: 3 * w // 4]
    assert (top < 60).mean() > 0.5 > (bottom < 60).mean()      # header on top


def test_small_label_is_enlarged():
    crop = best_label(drawn_label(0))
    assert crop.scale > 1.0 and crop.image.shape[0] >= 1280


def test_orange_without_black_print_is_not_a_label():
    img = np.full((900, 900, 3), GREY, np.uint8)
    img[270:630, 405:495] = ORANGE                             # a sleeve, a rail print
    assert find_labels(img) == []


def test_no_orange_no_label():
    assert best_label(np.full((400, 400, 3), GREY, np.uint8)) is None

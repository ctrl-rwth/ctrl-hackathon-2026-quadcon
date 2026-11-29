"""ssp/tag_check.py on drawn pictures: the DO NOT USE block from both sides, on a rail, and what is not one."""
import cv2
import numpy as np

from ssp import java_protocol
from ssp.tag_check import TAG_ITEM_FALLBACK, TAG_ITEM_ID, find_blocks, java_item, note_for, upright

FLOOR, RAIL, ORANGE, RED, BLACK, WHITE = (90, 90, 90), (200, 200, 200), (20, 110, 240), (20, 20, 220), (8, 8, 8), (245, 245, 245)   # BGR
LADDER = (100, 0, 300, 400)


def scene(*blocks, rail=True) -> np.ndarray:
    """A vertical rail (light strip on a darker floor) with blocks a little wider than the rail."""
    img = np.full((400, 400, 3), FLOOR, np.uint8)
    if rail:
        img[:, 185:225] = RAIL
    for (y0, y1), colour in blocks:
        img[y0:y1, 178:232] = colour
    return img


def plate() -> np.ndarray:
    """The plate's side: black with white lettering, a red rim left and right."""
    img = scene()
    img[140:230, 172:238] = RED
    img[140:230, 180:230] = BLACK
    for y in range(150, 220, 8):
        img[y:y + 4, 198:212] = WHITE
    return img


def test_the_red_side_on_a_rail_is_found():
    (t,) = find_blocks(scene(((140, 190), RED)), LADDER)
    assert t.face == "red" and t.on_rail and t.box == (178, 140, 232, 190)
    assert 80 <= t.rail_angle_deg <= 100                      # the rail runs up the picture


def test_the_plate_with_red_rim_and_lettering_is_one_block():
    (t,) = find_blocks(plate(), LADDER)
    assert t.face in ("black", "red+black") and t.on_rail and t.box[0] <= 180 and t.box[2] >= 230


def test_a_red_block_that_is_not_on_a_rail_does_not_count():
    off_rail = scene(((140, 190), RED), rail=False)           # seen between the rungs: nothing runs through it
    assert find_blocks(off_rail, LADDER) == []
    (candidate,) = find_blocks(off_rail, LADDER, require_rail=False)
    assert not candidate.on_rail


def test_what_is_not_the_block():
    assert find_blocks(scene(((100, 300), ORANGE), ((100, 125), BLACK)), LADDER) == []       # the inspection label
    assert find_blocks(scene(((140, 230), BLACK)), LADDER) == []                             # black without red and lettering
    assert find_blocks(scene(((140, 144), RED)), LADDER) == []                               # a thin red line (a cable)
    assert find_blocks(scene(((140, 190), RED)), (250, 0, 400, 400)) == []                   # red, but outside the ladder's box
    assert find_blocks(np.full((400, 400, 3), RED, np.uint8), None) == []                    # a red wall
    assert note_for([]) is None and java_item([], "x.jpg") is None


def test_the_evidence_photo_is_turned_so_that_the_rail_lies_flat():
    img = scene(((140, 190), RED))
    (t,) = find_blocks(img, LADDER)
    cut = upright(img, t)
    assert cut.shape[1] > cut.shape[0]                        # wider than high: the vertical rail now runs left to right
    red = cv2.inRange(cv2.cvtColor(cut, cv2.COLOR_BGR2HSV), (0, 140, 80), (6, 255, 255))
    ys, xs = np.nonzero(red)
    assert (xs.max() - xs.min()) < (ys.max() - ys.min()) + 30 and abs(xs.mean() - cut.shape[1] / 2) < 0.15 * cut.shape[1]   # the block is in the middle


def test_a_hit_is_a_hard_defect_on_the_row_the_jar_knows():
    blocks = find_blocks(scene(((140, 190), RED)), LADDER)
    row = java_protocol.tag_item_id()
    assert row in (TAG_ITEM_ID, TAG_ITEM_FALLBACK) and TAG_ITEM_ID == "OUT_OF_USE_TAG" and TAG_ITEM_FALLBACK == "RAILS_NO_PATCH"
    item = java_item(blocks, "000001_tag.jpg", item_id=row)
    assert item["id"] == row and item["finding"] == "DEFECT" and item["confidence"] >= 0.8
    assert "DO NOT USE" in item["remark"] and "nicht verwenden" in item["remark"] and item["photo"] == "000001_tag.jpg"
    read = java_item([], "crop.jpg", words="DO NOT USE", confidence=0.95)
    assert read["confidence"] == 0.95 and 'gelesene Schrift: "DO NOT USE"' in read["remark"]

"""ssp/tag_check.py on drawn pictures: both faces of the DO NOT USE block, and what is not one."""
import cv2
import numpy as np

from ssp.tag_check import TAG_ITEM_ID, find_blocks, java_item, note_for

GREY, ORANGE, RED, BLACK, WHITE = (150, 150, 150), (20, 110, 240), (20, 20, 220), (8, 8, 8), (245, 245, 245)   # BGR
LADDER = (100, 0, 300, 400)


def rail(*blocks) -> np.ndarray:
    img = np.full((400, 400, 3), GREY, np.uint8)
    for (y0, y1), colour in blocks:
        img[y0:y1, 180:230] = colour
    return img


def black_face() -> np.ndarray:
    """Black block 60 x 90 px with a red rim on two sides and white lettering down the middle."""
    img = rail()
    img[140:230, 170:240] = RED
    img[140:230, 176:234] = BLACK
    for y in range(150, 220, 8):
        img[y:y + 4, 198:212] = WHITE
    return img


def test_the_plain_red_face_is_found():
    (t,) = find_blocks(rail(((140, 190), RED)), LADDER)
    assert t.face == "red" and t.box == (180, 140, 230, 190)


def test_the_black_face_with_red_rim_and_lettering_is_found_once():
    (t,) = find_blocks(black_face(), LADDER)
    assert t.face == "black" and 150 <= t.box[0] <= 180 and 228 <= t.box[2] <= 245


def test_what_is_not_the_block():
    assert find_blocks(rail(((100, 300), ORANGE), ((100, 125), BLACK)), LADDER) == []          # the inspection label
    assert find_blocks(rail(((140, 230), BLACK)), LADDER) == []                                # black without rim and lettering
    assert find_blocks(rail(((140, 144), RED)), LADDER) == []                                  # a thin red line (a cable)
    assert find_blocks(rail(((140, 190), RED)), (250, 0, 400, 400)) == []                      # red, but outside the ladder's box
    assert find_blocks(np.full((400, 400, 3), RED, np.uint8), None) == []                      # a red wall
    assert note_for([]) is None and java_item([], "x.jpg") is None


def test_a_hit_is_a_hard_defect_for_the_java_rules():
    item = java_item(find_blocks(rail(((140, 190), RED)), LADDER), "000001_tag.jpg")
    assert item["id"] == TAG_ITEM_ID == "RAILS_NO_PATCH" and item["finding"] == "DEFECT" and item["confidence"] >= 0.8
    assert "DO NOT USE" in item["remark"] and "nicht verwenden" in item["remark"] and item["photo"] == "000001_tag.jpg"
    read = java_item([], "crop.jpg", words="DO NOT USE", confidence=0.95)
    assert read["confidence"] == 0.95 and 'gelesene Schrift: "DO NOT USE"' in read["remark"]

"""ssp/tag_check.py on drawn pictures: red block found, orange label and bare rail are not one."""
import numpy as np

from ssp.tag_check import find_blocks, note_for

GREY, ORANGE, RED, BLACK = (150, 150, 150), (20, 110, 240), (20, 20, 220), (10, 10, 10)   # BGR


def rail(*blocks) -> np.ndarray:
    img = np.full((400, 400, 3), GREY, np.uint8)
    for (y0, y1), colour in blocks:
        img[y0:y1, 180:230] = colour
    return img


def test_red_block_with_black_next_to_it_is_found():
    (t,) = find_blocks(rail(((100, 140), BLACK), ((140, 180), RED)), (100, 0, 300, 400))
    assert t.black_next_to_it and t.box == (180, 140, 230, 180)
    assert "DO NOT USE" in note_for([t]) and "not read" in note_for([t])


def test_plain_red_block_is_found_without_black():
    (t,) = find_blocks(rail(((140, 180), RED)), (100, 0, 300, 400))
    assert not t.black_next_to_it


def test_orange_label_and_bare_rail_are_not_a_tag():
    assert find_blocks(rail(((100, 300), ORANGE), ((100, 125), BLACK)), (100, 0, 300, 400)) == []
    assert note_for([]) is None


def test_red_outside_the_ladder_box_does_not_count():
    assert find_blocks(rail(((140, 180), RED)), (250, 0, 400, 400)) == []

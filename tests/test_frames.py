"""ros/frames.py: the fixed frames are one tree with the measured offsets (no ROS needed)."""
from ros import frames


def test_our_frames_with_the_localisers_are_one_tree_under_map():
    c = frames.FramesConfig()
    edges = [("map", c.base_frame)] + [(p, ch) for p, ch, _ in frames.static_transforms(c)]
    edges += [(c.head_frame, "head_color_frame"), ("head_color_frame", "head_color_optical_frame")]     # the camera driver's own
    assert frames.one_tree(edges, "map") == []
    xyz = {ch: v for _, ch, v in frames.static_transforms(c)}
    assert xyz["lidar_link"] == (0.34, 0.0, 0.721) and xyz["head_link"] == (0.08, -0.012, 0.05) and xyz["imu_link"] == (0.0, 0.0, 0.0)


def test_what_was_wrong_before_is_named():
    old = [("map", "base_link"), ("map", "lidar_link"), ("world", "imu_link"), ("head_link", "head_color_frame")]
    problems = frames.one_tree(old, "map")
    assert any("imu_link is not connected to map" in p for p in problems) and any("head_color_frame is not connected" in p for p in problems)
    assert any("two parents" in p for p in frames.one_tree([("base_link", "imu_link"), ("world", "imu_link"), ("map", "base_link")], "map"))


def test_footprint_and_ladder_markers():
    c = frames.FramesConfig()
    assert frames.footprint(c) == [(0.55, 0.225), (0.55, -0.225), (-0.55, -0.225), (-0.55, 0.225)]
    marks = frames.ladder_markers([{"ladder_id": "L4", "verdict": "NOT_OK", "position_map": [1.0, 2.0]},
                                   {"ladder_id": "X", "verdict": "OK"}])                                # no position: not drawn
    assert marks == [{"x": 1.0, "y": 2.0, "text": "L4  NOT_OK", "rgb": frames.VERDICT_COLOURS["NOT_OK"]}]

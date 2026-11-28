"""Bag helpers that can be tested without a bag: message arrays, transforms, the folder reader."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from ssp import bagio


def test_image_array_handles_row_padding_and_encodings():
    rgb = np.arange(2 * 3 * 3, dtype=np.uint8).reshape(2, 3, 3)
    padded = np.zeros((2, 12), np.uint8)                      # step 12 > width * 3 = 9
    padded[:, :9] = rgb.reshape(2, 9)
    msg = SimpleNamespace(encoding="rgb8", height=2, width=3, step=12, data=padded.tobytes())
    assert np.array_equal(bagio.image_array(msg), rgb)
    msg.encoding = "bgr8"
    assert np.array_equal(bagio.image_array(msg), rgb[:, :, ::-1])
    depth = np.array([[0, 1000, 65535], [5, 6, 7]], dtype="<u2")
    msg = SimpleNamespace(encoding="16UC1", height=2, width=3, step=6, data=depth.tobytes())
    out = bagio.image_array(msg)
    assert out.dtype == np.uint16 and np.array_equal(out, depth)
    with pytest.raises(ValueError):
        bagio.image_array(SimpleNamespace(encoding="yuv422", height=1, width=1, step=2, data=b"\0\0"))


def test_cloud_array_follows_the_fields_of_the_real_cloud():
    """Layout of /scan_cloud in the organisers' bag: 26 bytes per point."""
    dtype = np.dtype({"names": ["x", "y", "z", "intensity", "ring", "timestamp"],
                      "formats": ["<f4", "<f4", "<f4", "<f4", "<u2", "<f8"], "offsets": [0, 4, 8, 12, 16, 18], "itemsize": 26})
    pts = np.zeros(3, dtype)
    pts["x"], pts["ring"], pts["timestamp"] = [1.0, 2.0, 3.0], [0, 15, 31], [1795823342.9467, 1795823342.99, 1795823343.0473]
    fields = [SimpleNamespace(name=n, offset=o, datatype=d) for n, o, d in
              (("x", 0, 7), ("y", 4, 7), ("z", 8, 7), ("intensity", 12, 7), ("ring", 16, 4), ("timestamp", 18, 8))]
    msg = SimpleNamespace(fields=fields, point_step=26, width=3, height=1, data=pts.tobytes())
    out = bagio.cloud_array(msg)
    assert list(out["ring"]) == [0, 15, 31] and out["timestamp"][2] - out["timestamp"][0] == pytest.approx(0.1006, abs=1e-4)


def test_quaternion_and_transform_chain():
    R = bagio.quat_to_matrix(0.0, 0.0, np.sin(np.pi / 4), np.cos(np.pi / 4))     # 90 deg about z
    assert np.allclose(R @ [1, 0, 0], [0, 1, 0])
    A = np.eye(4); A[:3, :3] = R; A[:3, 3] = [1, 0, 0]          # frame b in frame a
    B = np.eye(4); B[:3, 3] = [0, 2, 0]                         # frame c in frame b
    tree = {("a", "b"): A, ("b", "c"): B}
    assert np.allclose(bagio.chain(tree, "c", "a") @ [0, 0, 0, 1], [-1, 0, 0, 1])     # origin of c seen from a
    assert np.allclose(bagio.chain(tree, "a", "c") @ bagio.chain(tree, "c", "a"), np.eye(4))
    assert bagio.chain(tree, "a", "elsewhere") is None


def test_depth_to_colour_extrinsic_of_the_bag_is_what_the_config_registers():
    cfg = bagio.load_config("config/bag.yaml")
    assert set(cfg["custom_types"]) == {"realsense2_camera_msgs/msg/Extrinsics", "realsense2_camera_msgs/msg/Metadata"}
    assert cfg["depth_scale_m"] == 0.001 and cfg["topics"]["cloud"].startswith("/")


def test_dataset_reads_the_extracted_layout_and_registers_depth(tmp_path):
    cv2 = pytest.importorskip("cv2")
    from ssp.dataset import Dataset
    for sub in ("colour", "depth", "cloud"):
        (tmp_path / sub).mkdir()
    cv2.imwrite(str(tmp_path / "colour" / "000003.png"), np.full((72, 128, 3), 90, np.uint8))
    cv2.imwrite(str(tmp_path / "depth" / "000003.png"), np.full((48, 85, 1), 2000, np.uint16))
    cloud = np.zeros(5, dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("intensity", "<f4"), ("ring", "<u2"), ("t", "<f4")])
    np.save(tmp_path / "cloud" / "000001.npy", cloud)
    (tmp_path / "frames.csv").write_text("colour,stamp,t_rel,depth,depth_dt,cloud,cloud_dt\n000003,10.5,0.5,000003,+0.0,000001,+0.01\n")
    T = np.eye(4); T[0, 3] = -0.0591
    meta = {"colour": {"width": 128, "height": 72, "fx": 64.4, "fy": 64.3, "cx": 64.0, "cy": 36.0, "d": [0, 0, 0, 0, 0]},
            "depth": {"width": 85, "height": 48, "fx": 43.1, "fy": 43.1, "cx": 42.6, "cy": 24.1},
            "depth_scale_m": 0.001, "depth_aligned_to_colour": False, "T_colour_depth": T.tolist()}
    (tmp_path / "meta.json").write_text(json.dumps(meta))
    data = Dataset(tmp_path)
    ref = data.frame(3)
    assert len(data) == 1 and ref.cloud == "000001" and data.colour(ref).shape == (72, 128, 3)
    assert data.depth(ref).shape == (48, 85) and data.depth(ref)[0, 0] == pytest.approx(2.0)
    reg = data.depth_in_colour(ref)
    assert reg.shape == (72, 128) and np.allclose(reg[20:50, 20:100], 2.0, atol=1e-4)
    assert len(data.cloud(ref)) == 5

"""ros/snap.py: a camera message becomes a picture file that OpenCV reads back unchanged (needs rclpy to import)."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

snap = pytest.importorskip("ros.snap", reason="rclpy is not installed here")


def message(rgb: np.ndarray, encoding: str, pad: int = 0):
    """A stand-in for sensor_msgs/Image: rows of `step` bytes, `pad` unused bytes at the end of each."""
    order = {"rgb8": [0, 1, 2], "bgr8": [2, 1, 0]}[encoding]
    rows = np.concatenate([rgb[:, :, order].reshape(rgb.shape[0], -1), np.zeros((rgb.shape[0], pad), np.uint8)], axis=1)
    return SimpleNamespace(encoding=encoding, height=rgb.shape[0], width=rgb.shape[1], step=rows.shape[1], data=rows.tobytes())


@pytest.mark.parametrize("encoding,pad", [("rgb8", 0), ("bgr8", 0), ("rgb8", 5)])
def test_a_frame_is_written_as_ppm_and_read_back(tmp_path, encoding, pad):
    rgb = np.random.default_rng(1).integers(0, 255, (12, 20, 3), dtype=np.uint8)
    out = snap.to_rgb(message(rgb, encoding, pad))
    assert (out == rgb).all()
    snap.write_ppm(tmp_path / "f.ppm", out)
    assert (cv2.cvtColor(cv2.imread(str(tmp_path / "f.ppm")), cv2.COLOR_BGR2RGB) == rgb).all()


def test_an_unknown_encoding_is_not_guessed():
    assert snap.to_rgb(SimpleNamespace(encoding="yuv422", height=2, width=2, step=4, data=bytes(8))) is None

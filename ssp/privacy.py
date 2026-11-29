"""People in evidence frames: found, counted as "someone is present", and pixelated.

Nothing here identifies anyone. There is no face recognition, no description and no tracking
of a person from frame to frame; a frame that is kept as evidence for something else has the
regions with people made unrecognisable before it is written to disk.
"""
from __future__ import annotations

import numpy as np

PERSON_CLASSES = ("person", "man", "woman", "boy", "girl", "human face", "human head", "human body")


def blur_regions(rgb: np.ndarray, boxes: list[tuple[float, float, float, float]], grow: float = 0.08,
                 block_px: int = 24, keep: list[tuple[float, float, float, float]] | None = None) -> np.ndarray:
    """Copy of the image with every box replaced by coarse blocks (pixelation survives JPEG
    compression and cannot be sharpened back, unlike a light blur).

    keep: boxes that are never pixelated (ladder boxes, label crops). A person box that overlaps
    a ladder used to blur a patch of the rail, and with it the label. The price: a person seen
    between the rungs, inside the ladder's box, stays visible. Evidence photos therefore still
    need a look before they leave the team."""
    out = rgb.copy()
    h, w = rgb.shape[:2]
    for x0, y0, x1, y1 in boxes:
        gx, gy = grow * (x1 - x0), grow * (y1 - y0)
        a, b = int(max(0, x0 - gx)), int(max(0, y0 - gy))
        c, d = int(min(w, x1 + gx)), int(min(h, y1 + gy))
        if c <= a or d <= b:
            continue
        region = out[b:d, a:c]
        rh, rw = region.shape[:2]
        ys = np.arange(rh) // block_px
        xs = np.arange(rw) // block_px
        coarse = np.zeros((ys.max() + 1, xs.max() + 1, region.shape[2]), np.float64)
        count = np.zeros((ys.max() + 1, xs.max() + 1, 1), np.float64)
        np.add.at(coarse, (ys[:, None], xs[None, :]), region)
        np.add.at(count, (ys[:, None], xs[None, :]), 1.0)
        out[b:d, a:c] = (coarse / count)[ys[:, None], xs[None, :]].astype(rgb.dtype)
    for x0, y0, x1, y1 in keep or []:
        a, b, c, d = int(max(0, x0)), int(max(0, y0)), int(min(w, x1)), int(min(h, y1))
        if c > a and d > b:
            out[b:d, a:c] = rgb[b:d, a:c]
    return out


class PersonDetector:
    """Boxes of people. Default: YOLOv8m trained on COCO, at 1280 px.

    Measured on 61 frames of the organisers' bag (every 6th): the COCO model at 640 px found a
    person in 43 frames, the Open Images model (the one that finds the ladders) in 37, and in
    none that the COCO model missed. A person standing behind a ladder, seen between the rungs,
    was found only at 1280 px. Fails when: a person is mostly hidden, far away or cut by the
    image border. A missed person is not blurred, so evidence photos still need a look before
    they leave the team. conf is low on purpose: blurring too much costs little. CONFIRM"""

    def __init__(self, weights: str = "yolov8m.pt", imgsz: int = 1280, conf: float = 0.15):
        from ultralytics import YOLO
        self.model = YOLO(weights)
        self.classes = [i for i, n in self.model.names.items() if n.lower() in PERSON_CLASSES]
        self.imgsz, self.conf = imgsz, conf

    def boxes(self, rgb: np.ndarray) -> list[tuple[float, float, float, float]]:
        result = self.model.predict(rgb[:, :, ::-1], conf=self.conf, imgsz=self.imgsz, classes=self.classes, verbose=False)[0]
        return [tuple(float(v) for v in b.xyxy[0].tolist()) for b in result.boxes]

    def anonymise(self, rgb: np.ndarray, keep: list[tuple[float, float, float, float]] | None = None) -> tuple[np.ndarray, bool]:
        """(image with people blurred, was anyone in it). keep: boxes left sharp (see blur_regions)."""
        boxes = self.boxes(rgb)
        # A person box that reaches into a kept box: that part of the person stays visible.
        self.last_person_in_kept_box = any(min(p[2], k[2]) > max(p[0], k[0]) and min(p[3], k[3]) > max(p[1], k[1])
                                           for p in boxes for k in keep or [])
        return (blur_regions(rgb, boxes, keep=keep), True) if boxes else (rgb, False)

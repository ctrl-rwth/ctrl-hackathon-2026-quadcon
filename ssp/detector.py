"""Ladder detector: colour image -> boxes. One class behind a two-line interface so that the
weights can be swapped (pretrained Open Images model now, a fine-tuned or segmentation model later).

Ultralytics code and weights are AGPL-3.0; it is imported only when a detector is created."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Detection:
    box: tuple[float, float, float, float]      # x0, y0, x1, y1 in pixels of the colour image
    conf: float


class YoloLadderDetector:
    """YOLOv8 pretrained on Open Images V7, class "Ladder".

    imgsz 640: on the organisers' bag 640 found the near and the far ladders more often than 1280
    (BAG_REPORT.md). conf 0.15: a missed ladder costs more than a false box; a track needs
    several sightings before it counts."""

    def __init__(self, weights: str = "yolov8m-oiv7.pt", imgsz: int = 640, conf: float = 0.15):
        from ultralytics import YOLO
        self.model = YOLO(weights)
        hits = [i for i, n in self.model.names.items() if n.lower() == "ladder"]
        if not hits:
            raise ValueError(f"{weights} has no 'Ladder' class")
        self.cls, self.imgsz, self.conf = hits[0], imgsz, conf

    def detect(self, rgb: np.ndarray) -> list[Detection]:
        result = self.model.predict(rgb[:, :, ::-1], conf=self.conf, imgsz=self.imgsz, classes=[self.cls], verbose=False)[0]
        return [Detection(tuple(float(v) for v in b.xyxy[0].tolist()), float(b.conf)) for b in result.boxes]

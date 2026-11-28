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


# ------------------------------------------------------------------ Grounding DINO (Judy's model)
DINO_PROMPT = "ladder . staircase ."     # "staircase" is there to take the stairs away from "ladder"
DINO_DROP = "staircase"                  # boxes whose label holds this word are not ladders
DINO_THRESHOLD = 0.5                     # box score. CONFIRM (main.py uses 0.25 with the prompt "a ladder.")
DINO_TEXT_THRESHOLD = 0.25               # how well a word must match to be part of the label (main.py's value)
DINO_NMS_IOU = 0.5                       # two boxes that overlap more are one object. CONFIRM
# The model often gives one box both words ("ladder staircase"). False: such a box is a staircase
# and is dropped, the rule as it was asked for. On the bag ladderWithSticker (83 frames) that drops
# every confident box: 63 boxes are labelled "ladder staircase" (38 of them >= 0.5), and no box
# labelled "ladder" alone scores above 0.33. True keeps the mixed boxes as ladders. CONFIRM
DINO_MIXED_IS_LADDER = False


def iou(a, b) -> float:
    """Overlap of two boxes: area of the intersection over area of the union, 0..1."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def keep_ladders(boxes, scores, labels, nms_iou: float = DINO_NMS_IOU, drop: str = DINO_DROP,
                 mixed_is_ladder: bool = DINO_MIXED_IS_LADDER) -> list[Detection]:
    """Boxes of an open-vocabulary detector -> ladders.

    1. Non-maximum suppression over all boxes, whatever their label: going from the highest
       score down, a box is kept unless it overlaps a kept one by more than nms_iou.
    2. Of the kept boxes, those labelled `drop` are thrown away; one labelled with both words
       ("ladder staircase") too, unless mixed_is_ladder.
    In that order a thing the model calls "staircase" with more confidence than "ladder" is not
    a ladder. Fails when: a ladder leans against a staircase and the two boxes overlap by more
    than nms_iou (the ladder is lost if the staircase scores higher), or two ladders stand so
    close behind each other that their boxes merge into one."""
    order = sorted(range(len(boxes)), key=lambda i: -float(scores[i]))
    kept: list[int] = []
    for i in order:
        if all(iou(boxes[i], boxes[j]) <= nms_iou for j in kept):
            kept.append(i)
    def is_ladder(label: str) -> bool:
        return drop not in label or (mixed_is_ladder and "ladder" in label)
    return [Detection(tuple(float(v) for v in boxes[i]), float(scores[i])) for i in kept if is_ladder(str(labels[i]).lower())]


class DinoLadderDetector:
    """Grounding DINO (IDEA-Research/grounding-dino-tiny, the model of ssp/visual_model.py and
    main.py) asked for "ladder . staircase ."; see keep_ladders for what is done with the boxes.

    The model is loaded once here; ssp.visual_model.detect_ladders loads it for every image.
    Needs torch and transformers (requirements-vision.txt); weights come from the Hugging Face
    cache or are downloaded on first use. Not measured against the YOLO detector yet."""

    def __init__(self, prompt: str = DINO_PROMPT, threshold: float = DINO_THRESHOLD, nms_iou: float = DINO_NMS_IOU,
                 mixed_is_ladder: bool = DINO_MIXED_IS_LADDER):
        import torch
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

        from .visual_model import MODEL_ID
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.processor = AutoProcessor.from_pretrained(MODEL_ID)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(MODEL_ID).to(self.device).eval()
        self.prompt, self.threshold, self.nms_iou, self.mixed_is_ladder = prompt, threshold, nms_iou, mixed_is_ladder
        self.name = (f"{MODEL_ID} \"{prompt}\" threshold {threshold} NMS {nms_iou}, "
                     f"boxes labelled with both words {'kept' if mixed_is_ladder else 'dropped'} ({self.device})")

    def detect(self, rgb: np.ndarray) -> list[Detection]:
        from PIL import Image
        inputs = self.processor(images=Image.fromarray(rgb), text=self.prompt, return_tensors="pt").to(self.device)
        with self.torch.inference_mode():
            outputs = self.model(**inputs)
        result = self.processor.post_process_grounded_object_detection(
            outputs, inputs.input_ids, threshold=self.threshold, text_threshold=DINO_TEXT_THRESHOLD,
            target_sizes=[rgb.shape[:2]])[0]
        labels = result.get("text_labels") or result["labels"]
        return keep_ladders(result["boxes"].tolist(), result["scores"].tolist(), labels, self.nms_iou,
                            mixed_is_ladder=self.mixed_is_ladder)

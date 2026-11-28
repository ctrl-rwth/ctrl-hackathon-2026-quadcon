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
# Two passes, one word each. Asked for both words at once ("ladder . staircase .") the model
# spreads a box's score over the two words and most ladders fall below the threshold: 3 of 11
# ladder frames found (the table in commit de05030; tools/dino_table.py measures this version). Asked for "ladder ." alone
# it finds them, and the staircase is asked about separately, only to veto.
# Measured on 24 judged frames (tools/dino_table.py, 28 Nov, 1280 x 720, GPU): 7 of 11 ladder
# frames found, 0 of 3 staircase frames with a ladder box, 0 false boxes in the 10 other frames;
# 0.37 s for a frame with one pass, 0.74 s with two. The 4 misses: one frame has no candidate at
# 0.5, and in three the veto drops a real ladder, because "staircase ." alone scores a ladder
# almost like "ladder ." does (0.921 against 0.907, 0.754 against 0.743, 0.877 against 0.856).
# The kept ladders have staircase scores of 0.53 to 0.87 too; the one real staircase that became
# a candidate has 0.885 against 0.629. So "higher" is too weak a test; a gap would separate
# these frames, but with one staircase candidate that is not enough to set one. CONFIRM
DINO_PROMPT = "ladder ."                 # pass A: the candidates
DINO_OTHER_PROMPT = "staircase ."        # pass B: what a candidate may be instead
DINO_THRESHOLD = 0.5                     # score a candidate needs. CONFIRM (main.py: 0.25, prompt "a ladder.")
DINO_NMS_IOU = 0.5                       # two candidates that overlap more are one object. CONFIRM
DINO_MATCH_IOU = 0.5                     # a staircase box that overlaps a candidate at least this much is about the same thing. CONFIRM
# Staircase boxes below this are not looked at. Any value up to DINO_THRESHOLD decides the same
# (a candidate has at least that score, and only a higher staircase score drops it); it is
# lower so that the log shows weak staircase scores too.
DINO_OTHER_FLOOR = 0.25


def iou(a, b) -> float:
    """Overlap of two boxes: area of the intersection over area of the union, 0..1."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def merge_boxes(boxes, scores, nms_iou: float = DINO_NMS_IOU) -> list[int]:
    """Non-maximum suppression: going down from the highest score, a box is kept unless it
    overlaps a kept one by more than nms_iou. Returns the indices of the kept boxes."""
    kept: list[int] = []
    for i in sorted(range(len(boxes)), key=lambda i: -float(scores[i])):
        if all(iou(boxes[i], boxes[j]) <= nms_iou for j in kept):
            kept.append(i)
    return kept


def keep_ladders(boxes, scores, other_boxes=(), other_scores=(), nms_iou: float = DINO_NMS_IOU,
                 match_iou: float = DINO_MATCH_IOU) -> tuple[list[Detection], list[dict]]:
    """Candidate boxes of the "ladder" pass and the boxes of the "staircase" pass -> the
    ladders, and what became of every candidate.

    1. The candidates are merged (merge_boxes).
    2. For each one left, its staircase score is the best score of the staircase boxes that
       overlap it by at least match_iou (0 if there is none). It is dropped if that score is
       higher than its ladder score: the model is surer of "staircase" for the same thing.
    Fails when: a staircase is boxed differently in the two passes (the whole flight once, a few
    steps the other time), so that the overlap stays below match_iou and nothing vetoes; when a
    ladder stands right in front of a staircase and their boxes overlap that much (the ladder
    is lost if the staircase scores higher); and for anything else the model calls a ladder
    (shelves, railings, scaffolding): only staircases are asked about."""
    kept = set(merge_boxes(boxes, scores, nms_iou))
    found, rows = [], []
    for i in range(len(boxes)):
        other = max((float(s) for b, s in zip(other_boxes, other_scores) if iou(boxes[i], b) >= match_iou), default=0.0)
        fate = "merged into a better box" if i not in kept else ("staircase" if other > float(scores[i]) else "ladder")
        rows.append({"box": tuple(round(float(v), 1) for v in boxes[i]), "ladder": round(float(scores[i]), 3),
                     "staircase": round(other, 3), "fate": fate})
        if fate == "ladder":
            found.append(Detection(tuple(float(v) for v in boxes[i]), float(scores[i])))
    return sorted(found, key=lambda d: -d.conf), rows


class DinoLadderDetector:
    """Grounding DINO (IDEA-Research/grounding-dino-tiny, the model of ssp/visual_model.py and
    main.py): asked for "ladder ." on every frame, and for "staircase ." on the frames where
    that gave a candidate. See keep_ladders. A frame with a candidate costs two passes.

    A box's score for a prompt is the sigmoid of the model's logits, the largest over the
    prompt's word tokens. Every candidate is written with both scores to `log` (CSV) if given.

    The model is loaded once here; ssp.visual_model.detect_ladders loads it for every image.
    Needs torch and transformers (requirements-vision.txt); weights come from the Hugging Face
    cache or are downloaded on first use."""

    def __init__(self, threshold: float = DINO_THRESHOLD, nms_iou: float = DINO_NMS_IOU, match_iou: float = DINO_MATCH_IOU, log=None):
        import torch
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

        from .visual_model import MODEL_ID
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.processor = AutoProcessor.from_pretrained(MODEL_ID)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(MODEL_ID).to(self.device).eval()
        self.threshold, self.nms_iou, self.match_iou = threshold, nms_iou, match_iou
        self.calls = self.passes = 0
        self.last: list[dict] = []                        # the candidates of the last frame, as logged
        self.log = log
        if log is not None:
            with open(log, "w", encoding="utf-8") as f:
                f.write("call,x0,y0,x1,y1,ladder,staircase,fate\n")
        self.name = (f"{MODEL_ID} \"{DINO_PROMPT}\" threshold {threshold} NMS {nms_iou}, "
                     f"dropped if \"{DINO_OTHER_PROMPT}\" scores higher on the same box ({self.device})")

    def boxes(self, rgb: np.ndarray, prompt: str, threshold: float) -> tuple[list, list[float]]:
        """One pass: the boxes (pixels) whose score for the prompt reaches the threshold, and the scores."""
        from PIL import Image
        self.passes += 1
        inputs = self.processor(images=Image.fromarray(rgb), text=prompt, return_tensors="pt").to(self.device)
        special = set(self.processor.tokenizer.all_special_ids) | {self.processor.tokenizer.convert_tokens_to_ids(".")}
        words = [i for i, t in enumerate(inputs.input_ids[0].tolist()) if t not in special]
        with self.torch.inference_mode():
            outputs = self.model(**inputs)
        scores = outputs.logits[0].sigmoid()[:, words].max(dim=1).values        # one per box: the best of the word's tokens
        keep = scores >= threshold
        h, w = rgb.shape[:2]
        cx, cy, bw, bh = outputs.pred_boxes[0][keep].unbind(-1)                 # centre and size, as fractions of the image
        boxes = self.torch.stack([(cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h], dim=-1)
        return boxes.tolist(), scores[keep].tolist()

    def detect(self, rgb: np.ndarray) -> list[Detection]:
        self.calls += 1
        boxes, scores = self.boxes(rgb, DINO_PROMPT, self.threshold)
        other_boxes, other_scores = self.boxes(rgb, DINO_OTHER_PROMPT, DINO_OTHER_FLOOR) if boxes else ([], [])
        found, self.last = keep_ladders(boxes, scores, other_boxes, other_scores, self.nms_iou, self.match_iou)
        if self.log is not None and self.last:
            with open(self.log, "a", encoding="utf-8") as f:
                for r in self.last:
                    f.write(f"{self.calls},{','.join(str(v) for v in r['box'])},{r['ladder']},{r['staircase']},{r['fate']}\n")
        return found

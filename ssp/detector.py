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
DINO_LADDER, DINO_OTHER = "ladder", "staircase"
DINO_THRESHOLD = 0.5                     # the better of a box's two scores must reach this. CONFIRM (main.py: 0.25, prompt "a ladder.")
DINO_NMS_IOU = 0.5                       # two boxes that overlap more are one object. CONFIRM
# A box is a ladder only if its "ladder" score is this much above its "staircase" score.
# 0 = "more ladder than staircase"; larger asks for a clearer difference. CONFIRM
DINO_MARGIN = 0.05


def iou(a, b) -> float:
    """Overlap of two boxes: area of the intersection over area of the union, 0..1."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def word_tokens(tokens: list[str], words: tuple[str, ...]) -> dict[str, list[int]]:
    """Where each word of the prompt sits among the tokens the model sees.

    The prompt "ladder . staircase ." is cut into word pieces, e.g. [CLS] ladder . stair ##case . [SEP]:
    a word can be several tokens, and the model gives every box one score per token. The words
    are the runs of tokens between the full stops, in the prompt's order."""
    groups, run = [], []
    for i, t in enumerate(tokens):
        if t in ("[CLS]", "[SEP]", "[PAD]"):
            continue
        if t == ".":
            if run:
                groups.append(run)
            run = []
        else:
            run.append(i)
    if run:
        groups.append(run)
    if len(groups) != len(words):
        raise ValueError(f"prompt has {len(groups)} words between full stops, expected {len(words)}: {tokens}")
    return dict(zip(words, groups))


def keep_ladders(boxes, ladder, other, margin: float = DINO_MARGIN, nms_iou: float = DINO_NMS_IOU) -> tuple[list[Detection], list[dict]]:
    """Boxes of the open-vocabulary detector, each with a "ladder" score and a "staircase" score
    (the largest score over the word's tokens, 0..1) -> the ladders, and what became of every box.

    1. Non-maximum suppression over all boxes: going down from the highest score (the better of
       the two), a box is kept unless it overlaps a kept one by more than nms_iou.
    2. A kept box is a ladder only if ladder - staircase >= margin. Its confidence is the ladder score.
    Fails when: a ladder stands in front of a staircase and their boxes overlap by more than
    nms_iou (the ladder is lost if the staircase's box scores higher); when the model gives a
    ladder both words about equally (lost below the margin); and the margin is a difference of
    two scores of one model, so it has to be measured again if the model or the prompt changes."""
    order = sorted(range(len(boxes)), key=lambda i: -max(float(ladder[i]), float(other[i])))
    kept: list[int] = []
    fate = {}
    for i in order:
        over = next((j for j in kept if iou(boxes[i], boxes[j]) > nms_iou), None)
        if over is None:
            kept.append(i)
            fate[i] = "ladder" if float(ladder[i]) - float(other[i]) >= margin else "not a ladder: ladder - staircase below the margin"
        else:
            fate[i] = "merged into a better box"
    rows = [{"box": tuple(round(float(v), 1) for v in boxes[i]), "ladder": round(float(ladder[i]), 3),
             "staircase": round(float(other[i]), 3), "fate": fate[i]} for i in range(len(boxes))]
    return [Detection(tuple(float(v) for v in boxes[i]), float(ladder[i])) for i in kept if fate[i] == "ladder"], rows


class DinoLadderDetector:
    """Grounding DINO (IDEA-Research/grounding-dino-tiny, the model of ssp/visual_model.py and
    main.py) asked for "ladder . staircase .".

    The model's own labels are not used: it joins every word whose score passes a text threshold,
    and on our frames it calls most ladders "ladder staircase". Instead the two words' scores are
    read per box (sigmoid of the model's logits, the largest over the word's tokens) and compared:
    see keep_ladders. Every box with both scores is written to `log` (CSV) if given.

    The model is loaded once here; ssp.visual_model.detect_ladders loads it for every image.
    Needs torch and transformers (requirements-vision.txt); weights come from the Hugging Face
    cache or are downloaded on first use."""

    def __init__(self, prompt: str = DINO_PROMPT, threshold: float = DINO_THRESHOLD, nms_iou: float = DINO_NMS_IOU,
                 margin: float = DINO_MARGIN, log=None):
        import torch
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

        from .visual_model import MODEL_ID
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.processor = AutoProcessor.from_pretrained(MODEL_ID)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(MODEL_ID).to(self.device).eval()
        self.prompt, self.threshold, self.nms_iou, self.margin = prompt, threshold, nms_iou, margin
        self.tokens: dict[str, list[int]] | None = None
        self.calls = 0
        self.log = log
        if log is not None:
            with open(log, "w", encoding="utf-8") as f:
                f.write("call,x0,y0,x1,y1,ladder,staircase,fate\n")
        self.name = f"{MODEL_ID} \"{prompt}\" threshold {threshold} NMS {nms_iou} margin {margin} ({self.device})"

    def candidates(self, rgb: np.ndarray, threshold: float | None = None) -> tuple[list, list[float], list[float]]:
        """Every box whose better score reaches the threshold: boxes (pixels), ladder scores, staircase scores."""
        from PIL import Image
        threshold = self.threshold if threshold is None else threshold
        inputs = self.processor(images=Image.fromarray(rgb), text=self.prompt, return_tensors="pt").to(self.device)
        if self.tokens is None:
            self.tokens = word_tokens(self.processor.tokenizer.convert_ids_to_tokens(inputs.input_ids[0].tolist()), (DINO_LADDER, DINO_OTHER))
        with self.torch.inference_mode():
            outputs = self.model(**inputs)
        scores = outputs.logits[0].sigmoid()                                   # one row per box, one column per token
        ladder = scores[:, self.tokens[DINO_LADDER]].max(dim=1).values
        other = scores[:, self.tokens[DINO_OTHER]].max(dim=1).values
        keep = self.torch.maximum(ladder, other) >= threshold
        h, w = rgb.shape[:2]
        cx, cy, bw, bh = outputs.pred_boxes[0][keep].unbind(-1)                # centre and size, as fractions of the image
        boxes = self.torch.stack([(cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h], dim=-1)
        return boxes.tolist(), ladder[keep].tolist(), other[keep].tolist()

    def detect(self, rgb: np.ndarray) -> list[Detection]:
        self.calls += 1
        found, rows = keep_ladders(*self.candidates(rgb), margin=self.margin, nms_iou=self.nms_iou)
        if self.log is not None and rows:
            with open(self.log, "a", encoding="utf-8") as f:
                for r in rows:
                    f.write(f"{self.calls},{','.join(str(v) for v in r['box'])},{r['ladder']},{r['staircase']},{r['fate']}\n")
        return found

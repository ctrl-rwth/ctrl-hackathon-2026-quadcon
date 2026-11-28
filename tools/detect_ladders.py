#!/usr/bin/env python3
"""Find ladders in images with an Ultralytics model pretrained on Open Images V7.

    python tools/detect_ladders.py <image_dir_or_file> out/detections [--weights yolov8m-oiv7.pt] [--conf 0.15]

Why Open Images V7: COCO has no ladder class, OIV7 (600 classes) does, and
Ultralytics publishes YOLOv8 weights trained on it (yolov8{n,s,m,l,x}-oiv7.pt,
downloaded on first use). No training needed to get a first detector.

What this does not do: it does not tell the ladder's type or state. It gives a
box; the label close-up, the angle and the verdict are other modules' jobs.

Output: one JSON with every box (class, confidence, xyxy in pixels) per image,
plus annotated copies of the images so a person can check quickly.

Licence note for the README: Ultralytics weights and code are AGPL-3.0.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ultralytics import YOLO

EXT = {".jpg", ".jpeg", ".png", ".webp"}


def ladder_class_id(model: YOLO) -> int:
    names = model.names  # {id: name}
    hits = [i for i, n in names.items() if n.lower() == "ladder"]
    if not hits:
        raise SystemExit(f"model has no 'Ladder' class; it has {len(names)} classes")
    return hits[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("out_dir")
    ap.add_argument("--weights", default="yolov8m-oiv7.pt")
    ap.add_argument("--conf", type=float, default=0.15,
                    help="low on purpose: a missed ladder costs more than a false box, which the tracker can drop")
    ap.add_argument("--imgsz", type=int, default=1280)
    ap.add_argument("--all-classes", action="store_true", help="keep every OIV7 class, not only Ladder")
    ap.add_argument("--batch", type=int, default=8, help="images per forward pass")
    ap.add_argument("--no-images", action="store_true", help="write only detections.json, no annotated copies")
    args = ap.parse_args()

    model = YOLO(args.weights)
    ladder = ladder_class_id(model)
    src = Path(args.source)
    images = [src] if src.is_file() else sorted(p for p in src.iterdir() if p.suffix.lower() in EXT)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    results = {}
    # A list of paths is run as ONE batch by Ultralytics; a folder of several hundred frames
    # does not fit on the GPU that way. So: small chunks.
    for start in range(0, len(images), args.batch):
        chunk = [str(p) for p in images[start:start + args.batch]]
        for r in model.predict(chunk, conf=args.conf, imgsz=args.imgsz,
                               classes=None if args.all_classes else [ladder], verbose=False):
            name = Path(r.path).name
            boxes = []
            for b in r.boxes:
                boxes.append({"cls": model.names[int(b.cls)], "conf": round(float(b.conf), 3),
                              "xyxy": [round(float(v)) for v in b.xyxy[0].tolist()]})
            results[name] = {"image_hw": list(r.orig_shape), "boxes": boxes}
            if not args.no_images:
                r.save(str(out / name))
            best = max((b["conf"] for b in boxes), default=0.0)
            print(f"{name:14s} ladders={len(boxes)} best_conf={best:.2f}")

    (out / "detections.json").write_text(json.dumps(results, indent=2))
    print(f"\n{len(results)} images -> {out}/detections.json (+ annotated images)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

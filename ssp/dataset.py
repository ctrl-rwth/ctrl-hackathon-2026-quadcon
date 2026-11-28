"""Read a folder written by tools/extract_frames.py (a real bag) or by the simulator.

Both have the same layout, so everything after this point does not know which one it is:

    colour/000123.png  depth/000123.png  cloud/000045.npy  frames.csv  clouds.csv  imu.csv  meta.json
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .registration import register_depth


def _k(info: dict) -> tuple[float, float, float, float]:
    return info["fx"], info["fy"], info["cx"], info["cy"]


@dataclass
class FrameRef:
    colour: str            # frame number as text, e.g. "000123"
    stamp: float
    depth: str
    cloud: str | None
    note: str = ""


class Dataset:
    def __init__(self, folder: str | Path):
        self.root = Path(folder)
        self.meta = json.loads((self.root / "meta.json").read_text(encoding="utf-8"))
        self.colour_k = _k(self.meta["colour"])
        self.depth_k = _k(self.meta["depth"])
        self.colour_size = (self.meta["colour"]["width"], self.meta["colour"]["height"])
        self.colour_distortion = self.meta["colour"].get("d") or []
        self.aligned = bool(self.meta.get("depth_aligned_to_colour"))
        T = self.meta.get("T_colour_depth")
        self.T_colour_depth = np.array(T, float) if T is not None else np.eye(4)
        with open(self.root / "frames.csv", encoding="utf-8") as f:
            self.frames = [FrameRef(r["colour"], float(r["stamp"]), r.get("depth") or r["colour"], r.get("cloud") or None,
                                    r.get("note", "")) for r in csv.DictReader(f)]
        self._by_name = {f.colour: f for f in self.frames}

    def __len__(self) -> int:
        return len(self.frames)

    def frame(self, name: str | int) -> FrameRef:
        return self._by_name[f"{int(name):06d}"]

    def colour_path(self, ref: FrameRef) -> Path:
        return self.root / "colour" / f"{ref.colour}.png"

    def colour(self, ref: FrameRef) -> np.ndarray:
        """Colour image as RGB (H, W, 3) uint8."""
        import cv2
        img = cv2.imread(str(self.colour_path(ref)), cv2.IMREAD_COLOR)
        if img is None:
            raise FileNotFoundError(self.colour_path(ref))
        return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)

    def depth(self, ref: FrameRef) -> np.ndarray:
        """Depth in metres in the depth sensor's own pixel grid, 0 = no depth."""
        import cv2
        raw = cv2.imread(str(self.root / "depth" / f"{ref.depth}.png"), cv2.IMREAD_UNCHANGED)
        if raw is None:
            raise FileNotFoundError(self.root / "depth" / f"{ref.depth}.png")
        return raw.astype(np.float32) * float(self.meta.get("depth_scale_m", 0.001))

    def depth_in_colour(self, ref: FrameRef) -> np.ndarray:
        """Depth in metres in the colour image's pixel grid (registered unless it already is)."""
        d = self.depth(ref)
        if self.aligned and d.shape[::-1] == tuple(self.colour_size):
            return d
        return register_depth(d, self.depth_k, self.colour_k, self.colour_size, self.T_colour_depth, self.colour_distortion)

    def cloud(self, ref: FrameRef) -> np.ndarray | None:
        if not ref.cloud:
            return None
        path = self.root / "cloud" / f"{ref.cloud}.npy"
        return np.load(path) if path.is_file() else None

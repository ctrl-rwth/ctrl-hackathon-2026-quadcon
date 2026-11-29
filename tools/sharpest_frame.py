#!/usr/bin/env python3
"""The sharpest picture of a folder, copied to a JPEG: for the frames of ros/snap.py.

    python tools/sharpest_frame.py <folder with frame_*.ppm> <out.jpg>

Sharpness = variance of the Laplacian of the grey picture (larger = sharper; noise counts as
detail, a moving camera counts against). Prints the chosen file and the range of the values.
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2


def main() -> int:
    folder, out = Path(sys.argv[1]), Path(sys.argv[2])
    scored = []
    for f in sorted(folder.glob("frame_*.ppm")) + sorted(folder.glob("*.png")) + sorted(folder.glob("*.jpg")):
        img = cv2.imread(str(f))
        if img is not None:
            scored.append((float(cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()), f, img))
    if not scored:
        print(f"no picture in {folder}", file=sys.stderr)
        return 1
    best = max(scored, key=lambda s: s[0])
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), best[2], [cv2.IMWRITE_JPEG_QUALITY, 95])
    print(f"{len(scored)} frames, sharpness {min(s[0] for s in scored):.0f} .. {best[0]:.0f}; kept {best[1].name} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

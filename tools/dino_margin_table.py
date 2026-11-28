#!/usr/bin/env python3
"""Which margin between the "ladder" and the "staircase" score makes Grounding DINO find the
ladders and leave the building's staircase alone (ssp/detector.py, keep_ladders).

    python tools/dino_margin_table.py <frames folder> --out out/dino_margin

The frames are 24 pictures from three recordings (every 90th frame of conferenceRoomNew,
ladderWithSticker and stairs). What is in them was judged by eye (Ogi, 28 Nov 2026), per frame,
not per box. So "found" means: at least one box in the frame was kept as a ladder. Whether that
box lies on the ladder is not checked; look at dino_boxes.json for the boxes.

The model runs once per frame with a low threshold; the table is then computed from the stored
boxes, so thresholds and margins can be compared without running it again."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp import detector as D  # noqa: E402

LADDER = {"conferenceRoomNew_000000", "conferenceRoomNew_000180", "conferenceRoomNew_000450", "conferenceRoomNew_000540",
          "conferenceRoomNew_000630", "conferenceRoomNew_000720", "conferenceRoomNew_000810",
          "ladderWithSticker_000003", "ladderWithSticker_000183", "ladderWithSticker_000363", "ladderWithSticker_000453"}
STAIRCASE = {"stairs_000270", "stairs_000360", "stairs_000450"}          # the building's staircase: not a ladder
STORE_ABOVE = 0.2                                                        # boxes kept for the table


def table(frames: dict[str, list[dict]], thresholds, margins) -> list[dict]:
    rows = []
    for threshold in thresholds:
        for margin in margins:
            row = {"threshold": threshold, "margin": margin, "found": [], "missed": [], "staircase_frames": [], "other_false_boxes": 0,
                   "other_false_frames": [], "ladder_boxes_in_ladder_frames": 0}
            for name, boxes in sorted(frames.items()):
                use = [b for b in boxes if max(b["ladder"], b["staircase"]) >= threshold]
                found, _ = D.keep_ladders([b["box"] for b in use], [b["ladder"] for b in use], [b["staircase"] for b in use], margin=margin)
                if name in LADDER:
                    row["found" if found else "missed"].append(name)
                    row["ladder_boxes_in_ladder_frames"] += len(found)
                elif name in STAIRCASE:
                    if found:
                        row["staircase_frames"].append(name)
                elif found:
                    row["other_false_boxes"] += len(found)
                    row["other_false_frames"].append(name)
            rows.append(row)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("frames")
    ap.add_argument("--out", required=True)
    ap.add_argument("--margins", type=float, nargs="+", default=[0.0, 0.05, 0.1])
    ap.add_argument("--thresholds", type=float, nargs="+", default=[D.DINO_THRESHOLD])
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    store = out / "dino_boxes.json"
    if store.is_file() and store.stat().st_size:            # an empty file is what a crash leaves behind
        frames = json.loads(store.read_text(encoding="utf-8"))
    else:
        import cv2
        det = D.DinoLadderDetector()
        frames, t0 = {}, time.perf_counter()
        for path in sorted(Path(a.frames).glob("*.png")):
            rgb = cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)
            boxes, ladder, other = det.candidates(rgb, threshold=STORE_ABOVE)
            frames[path.stem] = [{"box": [round(v, 1) for v in b], "ladder": round(l, 3), "staircase": round(s, 3)} for b, l, s in zip(boxes, ladder, other)]
        print(f"{len(frames)} frames in {time.perf_counter() - t0:.1f} s, tokens {det.tokens}", flush=True)
        with open(store, "w", encoding="utf-8") as f:           # on disk before anything else happens
            json.dump(frames, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
    unknown = (LADDER | STAIRCASE) - set(frames)
    if unknown:
        print(f"frames named in the ground truth but not in the folder: {sorted(unknown)}")
        return 1
    rows = table(frames, a.thresholds, a.margins)
    others = len(frames) - len(LADDER) - len(STAIRCASE)
    lines = [f"| threshold | margin | ladder frames found /{len(LADDER)} | staircase frames with a ladder box /{len(STAIRCASE)} | false boxes in the {others} other frames | ladder boxes in the ladder frames |",
             "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['threshold']} | {r['margin']} | {len(r['found'])} | {len(r['staircase_frames'])} | {r['other_false_boxes']} | {r['ladder_boxes_in_ladder_frames']} |")
    for r in rows:
        if r["missed"] or r["staircase_frames"] or r["other_false_frames"]:
            lines.append(f"\nthreshold {r['threshold']} margin {r['margin']}: missed {r['missed'] or '-'}; staircase taken for a ladder in {r['staircase_frames'] or '-'}; "
                         f"false boxes in {r['other_false_frames'] or '-'}")
    text = "\n".join(lines)
    (out / "margin_table.md").write_text(text + "\n", encoding="utf-8")
    (out / "margin_table.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Run the label reader with a real VLM over a folder of photos and record the results.

    python tools/read_labels.py context/01-official/organisers-repo/site-safety-patrol/nesseler-data/photos out/label_readings.json

Writes one entry per photo: the parsed Sticker, the extra fields, the raw model
text and the elapsed time. The raw text is kept on purpose: when the parser and
the model disagree we need to see what the model actually said.

Reruns skip photos that already have a result in the output file (cheap to
iterate on the prompt: delete the entries you want to redo).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ssp.label_reader import PROMPT, parse_answer  # noqa: E402
from ssp.vlm_claude import DEFAULT_MODEL, make_ask  # noqa: E402

EXT = {".jpg", ".jpeg", ".png", ".webp"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("photo_dir")
    ap.add_argument("out_json")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--only", nargs="*", help="file names to run (default: all)")
    args = ap.parse_args()

    photos = sorted(p for p in Path(args.photo_dir).iterdir() if p.suffix.lower() in EXT)
    if args.only:
        photos = [p for p in photos if p.name in set(args.only)]
    out = Path(args.out_json)
    results: dict[str, dict] = json.loads(out.read_text()) if out.exists() else {}

    ask = make_ask(model=args.model, effort=args.effort)
    for p in photos:
        if p.name in results:
            continue
        t0 = time.time()
        raw = ask(PROMPT, [str(p)])
        sticker, extra = parse_answer(raw, evidence=[p.name])
        results[p.name] = {
            "model": args.model, "effort": args.effort, "seconds": round(time.time() - t0, 1),
            "sticker": asdict(sticker), "extra": extra, "raw": raw,
        }
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, indent=2, ensure_ascii=False))
        s = sticker
        date = f"{s.next_month:02d}/{s.next_year}" if s.next_month and s.next_year else "-"
        print(f"{p.name:14s} found={s.found!s:5s} readable={s.readable!s:5s} next={date:8s} "
              f"grid_empty={s.grid_empty!s:5s} dirty={s.dirty!s:5s} conf={s.confidence} "
              f"{args.model} {time.time() - t0:.0f}s")
    print(f"\n{len(results)} readings in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

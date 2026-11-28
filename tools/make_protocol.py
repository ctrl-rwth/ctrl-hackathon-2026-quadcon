#!/usr/bin/env python3
"""records.json -> verdicts -> protocol.html

    python tools/make_protocol.py examples/records.json out/protocol.html [--date 2026-11-28]

Applies the decision rules to every record, writes the records back next to the
HTML (records_decided.json) and renders the protocol.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ssp.decide import apply  # noqa: E402
from ssp.protocol import render  # noqa: E402
from ssp.record import load_records, save_records  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("records")
    ap.add_argument("out_html")
    ap.add_argument("--date", help="inspection date YYYY-MM-DD (default: today)")
    ap.add_argument("--site", default="Test course")
    ap.add_argument("--photo-dir", default="photos")
    a = ap.parse_args()

    today = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    records = [apply(r, today) for r in load_records(a.records)]
    out = Path(a.out_html)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(records, site=a.site, photo_dir=a.photo_dir), encoding="utf-8")
    save_records(records, str(out.with_name("records_decided.json")))
    for r in records:
        print(f"{r.ladder_id:8} {r.verdict:13} {'; '.join(r.reasons)}")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

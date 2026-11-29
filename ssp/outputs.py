"""Everything a patrol hands over. The decision and the protocol come from the Java program
(protocol/, via ssp/java_protocol.py); this module only writes the patrol's own files around it.

    <out>/records.json            all ladders (the patrol's records, with the Java verdict)
    <out>/ladder_<id>.json        one record per ladder
    <out>/ladders/NNN_<id>.json   the same ladders in the Java protocol's input format
    <out>/protocol.csv            Java: the protocol of record
    <out>/results.json            Java: verdict per ladder
    <out>/pdf/NN_<id>.pdf         Java: nesseler's form, filled
    (Telegram)                    Java, with telegram=True: text, PDF and photos per ladder
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from . import items, java_protocol
from .record import LadderRecord, save_records


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name) or "ladder"


def write_all(records: list[LadderRecord], out_dir: str | Path, today: dt.date, site: str = "Test course",
              photo_dir: str = "photos", pdf: bool = True, telegram: bool = False,
              notes: list[list[str]] | None = None, label_extras: list[dict | None] | None = None,
              extra_items: list[list[dict] | None] | None = None) -> dict:
    """Normalise the records, let the Java protocol decide and write, then write the records.

    notes: per record, the perception's doubts (each one makes the ladder at least PLEASE_CHECK).
    label_extras: per record, the Java reader's "label" block (see java_protocol.LABEL_PASS_THROUGH).
    extra_items: per record, further observations for the Java rules (see java_protocol.to_ladder_json).
    Raises java_protocol.JavaProtocolError if the Java program cannot run (nothing is decided then)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for r in records:
        if r.items:
            items.normalise(r)
    result = java_protocol.run_protocol(records, out, today, location=site, photo_dir=out / photo_dir,
                                        pdf=pdf, telegram=telegram, notes=notes, label_extras=label_extras,
                                        extra_items=extra_items)
    save_records(records, str(out / "records.json"))
    seen: dict[str, int] = {}
    for r in records:
        stem = _safe(r.ladder_id)
        seen[stem] = seen.get(stem, 0) + 1
        if seen[stem] > 1:                       # two records with the same id: keep both, never merge
            stem = f"{stem}_{seen[stem]}"
        (out / f"ladder_{stem}.json").write_text(r.to_json(), encoding="utf-8")
    result["records"] = out / "records.json"
    return result

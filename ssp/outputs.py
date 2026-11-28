"""Everything a patrol hands over, written from decided records.

    <out>/records.json            all ladders
    <out>/ladder_<id>.json        one file per ladder
    <out>/pdf/ladder_<id>.pdf     nesseler's form, filled, plus an appendix page
    <out>/protocol.html           one overview page for all ladders
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from . import items, pdf_form, protocol
from .decide import Rules, apply
from .record import LadderRecord, save_records


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name) or "ladder"


def write_all(records: list[LadderRecord], out_dir: str | Path, today: dt.date, site: str = "Test course",
              photo_dir: str = "photos", rules: Rules = Rules(), pdf: bool = True, decide: bool = True,
              observations=None) -> dict[str, Path]:
    """Normalise, decide and write every output. `photo_dir` is relative to `out_dir`.

    A failure on one ladder's PDF is reported in the returned dict under "errors" and does not
    stop the others: the JSON and the HTML are always written."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for r in records:
        if not decide:                           # already decided: write what is there
            continue
        if r.items:
            items.normalise(r)
        apply(r, today, rules)
    save_records(records, str(out / "records.json"))
    seen: dict[str, int] = {}
    for r in records:
        stem = _safe(r.ladder_id)
        seen[stem] = seen.get(stem, 0) + 1
        if seen[stem] > 1:                       # two records with the same id: keep both, never merge
            stem = f"{stem}_{seen[stem]}"
        (out / f"ladder_{stem}.json").write_text(r.to_json(), encoding="utf-8")
        if pdf:
            try:
                pdf_form.fill(r, out / "pdf" / f"ladder_{stem}.pdf", photo_dir=out / photo_dir)
            except Exception as e:               # noqa: BLE001 - one bad record must not lose the rest
                errors.append(f"{r.ladder_id}: PDF not written ({type(e).__name__}: {e})")
    (out / "protocol.html").write_text(
        protocol.render(records, site=site, photo_dir=photo_dir, now=dt.datetime.combine(today, dt.time(12, 0)),
                        observations=observations),
        encoding="utf-8")
    return {"records": out / "records.json", "html": out / "protocol.html", "pdf_dir": out / "pdf", "errors": errors}

"""LadderRecords -> one self-contained HTML protocol in the structure of nesseler's checklist."""
from __future__ import annotations

import datetime as dt
import html

from . import checklist as C
from .decide import V_CHECK, V_NOT_OK, V_OK
from .record import CRITERIA, DEFECT, NOT_APPLICABLE, NOT_ASSESSED, OK, UNCERTAIN, LadderRecord

_CSS = """
:root{--bg:#f3f4f1;--card:#fff;--ink:#1d2320;--muted:#5b655f;--line:#d6dad4;--ok:#1b7745;--oks:#e0f1e6;
--chk:#8f5400;--chks:#faedd3;--bad:#ad2a20;--bads:#fae3e0;--na:#5b655f;--nas:#e9ece8}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,Segoe UI,Helvetica,Arial,sans-serif}
main{max-width:1000px;margin:0 auto;padding:24px 16px 60px}h1{font-size:26px;margin:0 0 4px}h2{font-size:20px;margin:0}
.meta{color:var(--muted);margin:0 0 18px}.sum{display:flex;gap:10px;flex-wrap:wrap;margin:0 0 22px}
.pill{display:inline-block;padding:3px 10px;border-radius:4px;font-weight:600;border:1px solid currentColor}
.OK{color:var(--ok);background:var(--oks)}.PLEASE_CHECK{color:var(--chk);background:var(--chks)}.NOT_OK{color:var(--bad);background:var(--bads)}
.card{background:var(--card);border:1px solid var(--line);margin:0 0 20px;padding:16px 18px}
.head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:10px}
table{border-collapse:collapse;width:100%;margin:10px 0}th,td{text-align:left;vertical-align:top;padding:6px 8px;border-bottom:1px solid var(--line)}
th{font-weight:600;color:var(--muted);white-space:nowrap}.s{font-weight:600;white-space:nowrap}
.s-ok{color:var(--ok)}.s-defect{color:var(--bad)}.s-uncertain{color:var(--chk)}.s-not_assessed{color:var(--na)}
.s-not_applicable{color:var(--na);font-weight:400}.grp td{background:var(--nas);font-weight:600}.small{color:var(--muted);font-size:13px}
.photos{display:flex;gap:8px;flex-wrap:wrap}.photos img{height:150px;border:1px solid var(--line)}
ul{margin:6px 0 0;padding-left:20px}.de{color:var(--muted)}
"""

_STATUS_TEXT = {OK: "OK", DEFECT: "Defect", UNCERTAIN: "Uncertain", NOT_ASSESSED: "Not assessed by robot",
                NOT_APPLICABLE: "Not applicable"}
_VERDICT_TEXT = {V_OK: "OK to use", V_CHECK: "Please check", V_NOT_OK: "Not OK"}


def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def _imgs(names: list[str], photo_dir: str) -> str:
    if not names:
        return ""
    return '<div class="photos">' + "".join(
        f'<a href="{_e(photo_dir)}/{_e(n)}"><img src="{_e(photo_dir)}/{_e(n)}" alt="{_e(n)}"></a>' for n in names) + "</div>"


def _sticker_text(r: LadderRecord) -> str:
    s = r.sticker
    if s.found is None:
        return "Label not seen"
    if s.found is False:
        return "No sticker found"
    if s.dirty:
        return "Label dirty"
    if s.grid_empty:
        return "Inspection grid empty"
    if s.next_month and s.next_year:
        return f"Next inspection {s.next_month:02d}/{s.next_year}"
    return "Not readable"


def _card(r: LadderRecord, photo_dir: str) -> str:
    v = r.verdict or V_CHECK
    rows = []
    if r.items:                                   # full checklist: one row per sub-item
        for group, (number, heading) in C.GROUPS.items():
            rows.append(f'<tr class="grp"><td colspan="3">{number}. {_e(heading)}</td></tr>')
            for item in (i for i in C.ITEMS if i.group == group):
                c = r.items.get(item.id)
                if c is None:
                    continue
                conf = f' <span class="small">{c.confidence:.2f} · {_e(c.source)}</span>' if c.confidence is not None else ""
                rows.append(f'<tr><td>{item.number} {_e(item.german)}<br><span class="de">{_e(item.english)}</span></td>'
                            f'<td class="s s-{c.status}">{_STATUS_TEXT[c.status]}{conf}</td>'
                            f'<td>{_e(c.note)}{_imgs(c.evidence[:1], photo_dir)}</td></tr>')
    else:
        for key, (de, en) in CRITERIA.items():
            c = r.criteria[key]
            rows.append(f'<tr><td>{_e(en)}<br><span class="de">{_e(de)}</span></td>'
                        f'<td class="s s-{c.status}">{_STATUS_TEXT[c.status]}</td><td>{_e(c.note)}{_imgs(c.evidence, photo_dir)}</td></tr>')
    result = C.RESULTS.get(r.result, "— (no box ticked)")
    remarks = "".join(f"<li>{_e(x)}</li>" for x in r.remarks)
    person = "".join(f"<li>{_e(x)}</li>" for x in r.open_for_person)
    extra = ""
    if r.items or r.remarks:
        extra = (f'<strong>8. Kontrollergebnis</strong>: {_e(result)}'
                 + (f'<ul>{remarks}</ul>' if remarks else "")
                 + (f'<strong>To be completed by a person</strong><ul class="small">{person}</ul>' if person else ""))
    ladder_type = C.LADDER_TYPES.get(r.ladder_type, r.ladder_type)
    length = "—" if r.length_m is None else f"{r.length_m:.2f} m"
    angle = "—"
    if r.angle.value_deg is not None:
        sig = f" ± {r.angle.sigma_deg:.1f}°" if r.angle.sigma_deg is not None else ""
        angle = f"{r.angle.value_deg:.1f}°{sig} ({r.angle.n_points} points, {_e(r.angle.view) or 'view n/a'})"
    base = "—" if r.base_height_m is None else f"{r.base_height_m * 100:.0f} cm above the floor"
    pos = "—" if r.position_map is None else f"x {r.position_map[0]:.2f} m, y {r.position_map[1]:.2f} m"
    reasons = "".join(f"<li>{_e(x)}</li>" for x in r.reasons) or "<li>All required items observed and passed.</li>"
    return f"""<section class="card" id="{_e(r.ladder_id)}">
<div class="head"><h2>{_e(r.ladder_id)}</h2><span class="pill {v}">{_VERDICT_TEXT[v]}</span></div>
<table>
<tr><th>Inventory number</th><td>{_e(r.inventory_number) or '—'}</td><th>Type</th><td>{_e(ladder_type)}</td></tr>
<tr><th>Material</th><td>{_e(C.MATERIALS.get(r.material, r.material)) or '—'}</td><th>Rungs/steps</th><td>{_e(r.rung_count) or '—'}</td></tr>
<tr><th>Manufacturer</th><td>{_e(r.manufacturer) or '—'}</td><th>Article/type no.</th><td>{_e(r.article_number) or '—'}</td></tr>
<tr><th>Length</th><td>{length}</td><th>Position</th><td>{pos}</td></tr>
<tr><th>Inspection sticker</th><td>{_e(_sticker_text(r))}{_imgs(r.sticker.evidence, photo_dir)}</td><th>Seen</th><td>{_e(r.last_seen) or '—'}</td></tr>
<tr><th>Leaning angle</th><td>{angle}{_imgs(r.angle.evidence, photo_dir)}</td><th>Base</th><td>{base}</td></tr>
</table>
<table><tr><th>Criterion</th><th>Result</th><th>Remark and evidence</th></tr>{''.join(rows)}</table>
<strong>Why this result</strong><ul>{reasons}</ul>
{extra}
{_imgs(r.photos, photo_dir)}
</section>"""


_OUTCOME_CLASS = {"fine": "OK", "problem": "NOT_OK", "please_check": "PLEASE_CHECK"}
_OUTCOME_TEXT = {"fine": "Fine", "problem": "Problem", "please_check": "Please check"}


def _observations_section(obs, photo_dir: str) -> str:
    """Fire-safety observations, kept apart from the ladder protocol."""
    if obs is None:
        return ""
    rows = "".join(
        f'<tr><td>{_e(o.item.german)}<br><span class="de">{_e(o.item.question)}</span></td>'
        f'<td><span class="pill {_OUTCOME_CLASS[o.outcome]}">{_OUTCOME_TEXT[o.outcome]}</span></td>'
        f'<td>{_e(o.note)}{_imgs([e for e in o.evidence if e][:1], photo_dir)}</td></tr>' for o in obs.outcomes)
    urgent = "".join(f'<li><strong>{_e(u.kind)}</strong>: {_e(u.note)} ({u.confidence:.2f}){_imgs([u.frame], photo_dir)}</li>' for u in obs.urgent)
    person = "".join(f"<li>{_e(x)}</li>" for x in obs.open_for_person)
    return f"""<section class="card" id="site-observations">
<div class="head"><h2>Site observations (first aid and fire protection)</h2></div>
<p class="small">From nesseler's checklist "Erste Hilfe und Brandschutz": only the items a camera can observe.
"Please check" means not seen or not sure; it never means fine. People are not identified: {'a person was in view on this patrol' if obs.person_seen else 'no person was reported in view'}.</p>
{f'<p><strong class="s-defect">Urgent</strong></p><ul>{urgent}</ul>' if urgent else ''}
<table><tr><th>Checklist item</th><th>Result</th><th>Note and evidence</th></tr>{rows}</table>
<strong>To be completed by a person</strong><ul class="small">{person}</ul>
</section>"""


def render(records: list[LadderRecord], site: str = "Test course", photo_dir: str = "photos",
           now: dt.datetime | None = None, observations=None) -> str:
    now = now or dt.datetime.now()
    counts = {v: sum(1 for r in records if (r.verdict or V_CHECK) == v) for v in (V_OK, V_CHECK, V_NOT_OK)}
    summary = "".join(f'<span class="pill {v}">{_VERDICT_TEXT[v]}: {n}</span>' for v, n in counts.items())
    cards = "".join(_card(r, photo_dir) for r in records)
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Ladder inspection protocol</title>
<style>{_CSS}</style></head><body><main>
<h1>Ladder inspection protocol</h1>
<p class="meta">{_e(site)} · generated {now:%d.%m.%Y %H:%M} · {len(records)} ladders · structure follows the checklist for ladders and steps (BGI 694 template).
"OK" refers to the items the robot can observe; items marked "Not assessed by robot" still need a person.</p>
<div class="sum">{summary}</div>{cards}{_observations_section(observations, photo_dir)}</main></body></html>"""

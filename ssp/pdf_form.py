"""Fill nesseler's original checklist PDF for one ladder.

The template has no usable form fields (pypdf finds no AcroForm; the pages only carry orphan
checkbox widgets), so the values are drawn onto the original pages at measured positions and
the widgets are removed so that they cannot cover a mark. An appendix page carries what does
not fit into the form's cells: remarks, measurements, what a person still has to do, photos.

Positions: text baselines measured from the TOP of each page, in points. They were measured by
Paul Gerber for the team's Java protocol (Team-QuadCon, `quadcon.protocol.output.FormLayout`)
and re-measured here with pypdf; tests/test_protocol_pdf.py checks them against the template.

Column "1. Prüfung" of the item rows:
    tick   + "i.O."      seen by the robot and fine
    cross  + "Mangel"    defect
    "?"    + "unklar"    looked at it, could not tell
    "offen"              not assessed by the robot: a person has to look
    "entfällt"           does not exist on this kind of ladder
"""
from __future__ import annotations

import datetime as dt
import io
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from . import checklist as C
from .record import DEFECT, NOT_APPLICABLE, NOT_ASSESSED, OK, UNCERTAIN, LadderRecord

TEMPLATE = (Path(__file__).resolve().parent.parent / "context" / "01-official" / "organisers-repo" /
            "site-safety-patrol" / "nesseler-data" / "kontrollblatt_checkliste_leitern_tritte.pdf")

# --- measured layout --------------------------------------------------------------------------
P1_VALUE_X = 270.0
P1_ROWS = {"inventory_number": 385.5, "location": 400.0, "rung_count": 530.7, "length": 545.3,
           "manufacturer": 559.8, "article_number": 574.3, "purchase_date": 588.8,
           "retirement_date": 603.3, "inspector_name": 617.7}
P1_NEXT_INSPECTION = (356.0, 646.9)
P1_MARK_LEFT_X, P1_MARK_RIGHT_X = 352.5, 459.5        # centre of the small cell right of each name
P1_TYPE_MARKS = {"leaning": (P1_MARK_LEFT_X, 414.5), "multipurpose": (P1_MARK_RIGHT_X, 414.5),
                 "extension": (P1_MARK_LEFT_X, 429.1), "platform": (P1_MARK_RIGHT_X, 429.1),
                 "rope": (P1_MARK_LEFT_X, 443.6), "sectional": (P1_MARK_RIGHT_X, 443.6),
                 "step": (P1_MARK_LEFT_X, 458.1), "stool": (P1_MARK_RIGHT_X, 458.1),
                 "other": (P1_MARK_LEFT_X, 472.6)}
P1_MATERIAL_MARKS = {"aluminium": (P1_MARK_LEFT_X, 487.1), "steel": (P1_MARK_RIGHT_X, 487.1),
                     "plastic": (P1_MARK_LEFT_X, 501.7), "stainless": (P1_MARK_RIGHT_X, 501.7),
                     "wood": (P1_MARK_LEFT_X, 516.2)}
P1_BANNER_Y = 720.0

COL1_X = 369.0                                           # left edge of the text in column "1. Prüfung"
ROW_CENTRE = 3.65                                        # baseline -> vertical centre of the row
ITEM_ROWS = {   # item id -> (page index, baseline)
    "RAILS_DEFORMATION": (1, 141.4), "RAILS_DAMAGE": (1, 155.9), "RAILS_SHARP_EDGES": (1, 170.4),
    "RAILS_WEAR": (1, 184.9), "RAILS_WOOD_PROTECTION": (1, 199.5),
    "RUNGS_DEFORMATION": (1, 228.5), "RUNGS_DAMAGE": (1, 243.1), "RUNGS_SHARP_EDGES": (1, 257.6),
    "RUNGS_RAIL_JOINT": (1, 279.2), "RUNGS_WEAR": (1, 301.1),
    "SPREADER_COMPLETE": (1, 330.2), "SPREADER_FUNCTION": (1, 344.7), "SPREADER_DAMAGE": (1, 359.2),
    "FITTINGS_DAMAGE_CORROSION": (1, 388.3), "FITTINGS_COMPLETE": (1, 402.8), "FITTINGS_FUNCTION": (1, 417.3),
    "FITTINGS_WEAR": (1, 431.9), "FITTINGS_LUBRICATION": (1, 446.4),
    "FEET_COMPLETE": (1, 475.4), "FEET_WEAR_DAMAGE": (1, 489.9), "FEET_FUNCTION": (1, 504.5),
    "ACCESSORIES_COMPLETE": (2, 198.7), "MARKING_INSTRUCTIONS": (2, 227.8),
}
P3_RESULT_ROWS = {C.RESULT_OK: 256.9, C.RESULT_REPAIR: 271.4, C.RESULT_DISCARD: 285.9}
P3_REMARKS_Y, P3_NEXT_INSPECTION_Y, P3_DATE_Y = 300.4, 315.0, 329.5
BANNER_Y = {1: 40.0, 2: 100.0}                          # pages 2 and 3, above the logo

GREEN, RED, AMBER, GREY, INK = (0.10, 0.45, 0.25), (0.68, 0.14, 0.10), (0.60, 0.36, 0.0), (0.38, 0.40, 0.38), (0.1, 0.1, 0.1)
_STATUS = {OK: ("tick", "i.O.", GREEN), DEFECT: ("cross", "Mangel", RED), UNCERTAIN: ("?", "unklar", AMBER),
           NOT_ASSESSED: ("", "offen", GREY), NOT_APPLICABLE: ("", "entfällt", GREY)}
_VERDICT_DE = {"OK": "i. O. (kein Mangel erkannt)", "PLEASE_CHECK": "BITTE PRÜFEN", "NOT_OK": "NICHT i. O."}
_VERDICT_COLOUR = {"OK": GREEN, "PLEASE_CHECK": AMBER, "NOT_OK": RED}
DISCLAIMER = ("Automatisch ausgefüllt durch Roboter-Sichtprüfung. Ersetzt nicht die Prüfung durch eine "
              "befähigte Person.")


class _Page:
    """A transparent overlay for one template page, addressed in top-down coordinates."""

    def __init__(self, width: float, height: float):
        self.h = height
        self.buf = io.BytesIO()
        self.c = canvas.Canvas(self.buf, pagesize=(width, height))

    def text(self, x: float, y_top: float, s: str, size: float = 9, colour=INK, bold: bool = False) -> None:
        self.c.setFillColorRGB(*colour)
        self.c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        self.c.drawString(x, self.h - y_top, s)

    def _stroke(self, colour, width: float) -> None:
        self.c.setStrokeColorRGB(*colour)
        self.c.setLineWidth(width)
        self.c.setLineCap(1)

    def tick(self, cx: float, y_top: float, colour=GREEN, s: float = 4.0) -> None:
        cy = self.h - y_top + ROW_CENTRE
        self._stroke(colour, 1.5)
        self.c.line(cx - s, cy, cx - s * 0.25, cy - s * 0.8)
        self.c.line(cx - s * 0.25, cy - s * 0.8, cx + s, cy + s * 0.9)

    def cross(self, cx: float, y_top: float, colour=INK, s: float = 3.4) -> None:
        cy = self.h - y_top + ROW_CENTRE
        self._stroke(colour, 1.5)
        self.c.line(cx - s, cy - s, cx + s, cy + s)
        self.c.line(cx - s, cy + s, cx + s, cy - s)

    def pdf_page(self):
        self.c.save()
        self.buf.seek(0)
        return PdfReader(self.buf).pages[0]


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return str(v)


def _fit(s: str, limit: int) -> str:
    return s if len(s) <= limit else s[:limit - 1] + "…"


def _page1(p: _Page, rec: LadderRecord) -> None:
    length = ""
    if rec.length_m is not None:
        length = f"{_fmt(rec.length_m)} m"
    if rec.shortened_to_m is not None:
        length += f" / gekürzt auf {_fmt(rec.shortened_to_m)} m"
    values = {"inventory_number": rec.inventory_number, "location": rec.location, "rung_count": rec.rung_count,
              "length": length, "manufacturer": rec.manufacturer, "article_number": rec.article_number,
              "purchase_date": rec.purchase_date, "retirement_date": rec.retirement_date,
              "inspector_name": rec.inspector_name}
    for key, y in P1_ROWS.items():
        v = _fmt(values[key])
        if v:
            p.text(P1_VALUE_X, y, _fit(v, 58), 9)
        elif key in C.PERSON_FIELDS:
            p.text(P1_VALUE_X, y, "von Person auszufüllen", 7.5, GREY)
        else:
            p.text(P1_VALUE_X, y, "nicht erfasst", 7.5, GREY)
    if rec.ladder_type in P1_TYPE_MARKS:
        p.cross(*P1_TYPE_MARKS[rec.ladder_type])
    if rec.material in P1_MATERIAL_MARKS:
        p.cross(*P1_MATERIAL_MARKS[rec.material])
    s = rec.sticker
    if s.next_month and s.next_year and s.readable:
        p.text(*P1_NEXT_INSPECTION, f"gelesen: {s.next_month:02d}/{s.next_year}", 9)
    p.text(104.4, P1_BANNER_Y, f"Leiter {rec.inventory_number or rec.ladder_id}   Ergebnis: "
           f"{_VERDICT_DE.get(rec.verdict or 'PLEASE_CHECK')}", 11, _VERDICT_COLOUR.get(rec.verdict or "PLEASE_CHECK"), True)
    p.text(104.4, P1_BANNER_Y + 14, DISCLAIMER, 7.5, GREY)


def _status_cell(p: _Page, y: float, status: str, confidence=None) -> None:
    mark, word, colour = _STATUS[status]
    x = COL1_X
    if mark == "tick":
        p.tick(x + 5, y, colour)
        x += 13
    elif mark == "cross":
        p.cross(x + 5, y, colour)
        x += 13
    elif mark:
        p.text(x + 2, y, mark, 9, colour, True)
        x += 13
    conf = f" {confidence:.2f}".replace(".", ",") if confidence is not None and status in (OK, DEFECT, UNCERTAIN) else ""
    p.text(x, y, word + conf, 7.5, colour, bold=status == DEFECT)


def _items(p: _Page, page_index: int, rec: LadderRecord) -> None:
    for item_id, (pi, y) in ITEM_ROWS.items():
        if pi != page_index:
            continue
        chk = rec.items.get(item_id)
        if chk is None:                              # older, group-level record: show the group's status
            chk = rec.criteria.get(C.ITEM_BY_ID[item_id].group)
        _status_cell(p, y, chk.status if chk else NOT_ASSESSED, chk.confidence if chk else None)
    verdict = rec.verdict or "PLEASE_CHECK"
    p.text(117.3, BANNER_Y[page_index], f"Leiter {rec.inventory_number or rec.ladder_id}   Ergebnis: {_VERDICT_DE[verdict]}",
           10, _VERDICT_COLOUR[verdict], True)


def _section8(p: _Page, rec: LadderRecord) -> None:
    if rec.result in P3_RESULT_ROWS:
        y = P3_RESULT_ROWS[rec.result]
        if rec.result == C.RESULT_OK:
            p.tick(COL1_X + 5, y, GREEN)
        else:
            p.cross(COL1_X + 5, y, RED)
    if rec.remarks:                                  # the cell is too small for the text itself
        verdict = rec.verdict or "PLEASE_CHECK"
        head = {"OK": "", "PLEASE_CHECK": "Bitte prüfen,", "NOT_OK": "Mangel," if rec.result else "Aufstellung,"}[verdict]
        p.text(COL1_X, P3_REMARKS_Y, f"{head} s. S. 4".strip(), 7, _VERDICT_COLOUR[verdict], bold=verdict != "OK")
    s = rec.sticker
    if s.next_month and s.next_year and s.readable:
        p.text(COL1_X, P3_NEXT_INSPECTION_Y, f"{s.next_month:02d}/{s.next_year}", 9)
    if rec.inspected_on:
        try:
            p.text(COL1_X, P3_DATE_Y, dt.date.fromisoformat(rec.inspected_on).strftime("%d.%m.%Y"), 9)
        except ValueError:
            p.text(COL1_X, P3_DATE_Y, rec.inspected_on, 9)


def _wrap(c: canvas.Canvas, text: str, font: str, size: float, width: float) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if c.stringWidth(trial, font, size) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


def _appendix(rec: LadderRecord, photo_dir: Path | None):
    """Landscape page: remarks, measurements, open points, photos."""
    w, h = 841.68, 595.2
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(w, h))
    verdict = rec.verdict or "PLEASE_CHECK"
    y = h - 50
    c.setFont("Helvetica-Bold", 13)
    c.setFillColorRGB(*INK)
    c.drawString(50, y, f"Anhang zu Leiter {rec.inventory_number or rec.ladder_id}")
    c.setFillColorRGB(*_VERDICT_COLOUR[verdict])
    c.drawString(430, y, f"Ergebnis: {_VERDICT_DE[verdict]}")
    y -= 22

    def block(title: str, lines: list[str], colour=INK) -> None:
        nonlocal y
        if not lines:
            return
        c.setFont("Helvetica-Bold", 9.5)
        c.setFillColorRGB(*INK)
        c.drawString(50, y, title)
        y -= 13
        c.setFillColorRGB(*colour)
        for line in lines:
            for part in _wrap(c, "• " + line, "Helvetica", 8.5, 370):
                c.setFont("Helvetica", 8.5)
                c.drawString(56, y, part)
                y -= 11
        y -= 6

    block("Bemerkungen (Abschnitt 8)", rec.remarks, _VERDICT_COLOUR[verdict])
    facts = [f"Aufstiegsart: {C.LADDER_TYPES.get(rec.ladder_type, 'nicht erkannt')}",
             f"Werkstoff: {C.MATERIALS.get(rec.material, 'nicht erkannt')}"]
    if rec.position_map:
        facts.append(f"Position in der Karte: x {rec.position_map[0]:.1f} m, y {rec.position_map[1]:.1f} m")
    block("Vom Roboter erfasst", facts)
    defects = []
    for item in C.ITEMS:
        chk = rec.items.get(item.id)
        if chk and chk.status in (DEFECT, UNCERTAIN):
            word = "Mangel" if chk.status == DEFECT else "unklar"
            defects.append(f"{item.number} {C.GROUPS[item.group][1]} – {item.german}: {word}"
                           + (f" ({chk.note})" if chk.note else ""))
    block("Auffällige Prüfpunkte", defects, RED)
    block("Von einer Person zu ergänzen bzw. zu prüfen", rec.open_for_person, GREY)
    c.setFont("Helvetica", 7.5)
    c.setFillColorRGB(*GREY)
    c.drawString(50, 30, DISCLAIMER)

    photos = list(dict.fromkeys([*rec.photos, *rec.sticker.evidence, *rec.angle.evidence]))[:4]
    px, py, cell_w, cell_h = 450, h - 80, 170, 215
    for k, name in enumerate(photos):
        path = (photo_dir / name) if photo_dir else Path(name)
        if not path.is_file():
            continue
        try:
            img = ImageReader(str(path))
            iw, ih = img.getSize()
            s = min(cell_w / iw, (cell_h - 14) / ih)
            x0 = px + (k % 2) * (cell_w + 12)
            y0 = py - (k // 2) * (cell_h + 10) - ih * s
            c.drawImage(img, x0, y0, iw * s, ih * s)
            c.setFont("Helvetica", 7)
            c.setFillColorRGB(*GREY)
            c.drawString(x0, y0 - 9, _fit(name, 40))
        except Exception:                       # a broken photo must not lose the protocol
            continue
    c.save()
    buf.seek(0)
    return PdfReader(buf).pages[0]


def fill(rec: LadderRecord, out_path: str | Path, photo_dir: str | Path | None = None,
         template: str | Path = TEMPLATE) -> Path:
    """Write the filled form for one ladder: the three original pages plus one appendix page."""
    reader = PdfReader(str(template))
    writer = PdfWriter()
    for index, source in enumerate(reader.pages):
        page = writer.add_page(source)          # pypdf merges only into pages that belong to a writer
        if "/Annots" in page:
            del page["/Annots"]                 # orphan checkbox widgets would cover our marks
        overlay = _Page(float(page.mediabox.width), float(page.mediabox.height))
        if index == 0:
            _page1(overlay, rec)
        else:
            _items(overlay, index, rec)
            if index == 2:
                _section8(overlay, rec)
        page.merge_page(overlay.pdf_page())
    writer.add_page(_appendix(rec, Path(photo_dir) if photo_dir else None))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        writer.write(f)
    return out_path

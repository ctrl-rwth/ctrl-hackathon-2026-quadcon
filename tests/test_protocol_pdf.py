"""The filled PDF: positions are checked against the template's own text, content against the record."""
import datetime as dt

import pytest

pypdf = pytest.importorskip("pypdf")
pytest.importorskip("reportlab")

from ssp import checklist as C  # noqa: E402
from ssp import pdf_form  # noqa: E402
from ssp.decide import apply  # noqa: E402
from ssp.record import Check, LadderRecord  # noqa: E402
from tests.test_checklist import TODAY, full_record  # noqa: E402

pytestmark = pytest.mark.skipif(not pdf_form.TEMPLATE.is_file(), reason="checklist template not in the repo")


def _lines(page):
    """(baseline from the top, x, text) for every text run on a template page."""
    out, height = [], float(page.mediabox.height)

    def visit(text, cm, tm, font, size):
        if text.strip():
            out.append((height - tm[5], tm[4], text.strip()))
    page.extract_text(visitor_text=visit)
    return out


@pytest.fixture(scope="module")
def template():
    return pypdf.PdfReader(str(pdf_form.TEMPLATE))


@pytest.mark.parametrize("item", C.ITEMS, ids=lambda i: i.id)
def test_every_item_row_sits_on_its_line_of_the_form(template, item):
    page_index, y = pdf_form.ITEM_ROWS[item.id]
    near = [t for (ty, tx, t) in _lines(template.pages[page_index]) if abs(ty - y) < 8.0 and tx < 200]
    assert any(item.german[:12] in t or t[:12] in item.german for t in near), (item.id, near)


def test_header_and_result_rows_sit_on_their_lines(template):
    p1, p3 = _lines(template.pages[0]), _lines(template.pages[2])

    def text_at(lines, y):
        return " ".join(t for (ty, tx, t) in lines if abs(ty - y) < 1.0)
    assert "Inventar" in text_at(p1, pdf_form.P1_ROWS["inventory_number"])
    assert "Standort" in text_at(p1, pdf_form.P1_ROWS["location"])
    assert "Anzahl" in text_at(p1, pdf_form.P1_ROWS["rung_count"])
    assert "Hersteller" in text_at(p1, pdf_form.P1_ROWS["manufacturer"])
    assert "Artikel" in text_at(p1, pdf_form.P1_ROWS["article_number"])
    assert "Anschaffung" in text_at(p1, pdf_form.P1_ROWS["purchase_date"])
    assert "Aussonderung" in text_at(p1, pdf_form.P1_ROWS["retirement_date"])
    assert "Nächste Prüfung" in text_at(p1, pdf_form.P1_NEXT_INSPECTION[1])
    for key, german in C.LADDER_TYPES.items():
        assert german[:6] in text_at(p1, pdf_form.P1_TYPE_MARKS[key][1]), key
    for key, german in C.MATERIALS.items():
        assert german in text_at(p1, pdf_form.P1_MATERIAL_MARKS[key][1]), key
    assert "Leiter i. O." in text_at(p3, pdf_form.P3_RESULT_ROWS[C.RESULT_OK])
    assert "Reparatur" in text_at(p3, pdf_form.P3_RESULT_ROWS[C.RESULT_REPAIR])
    assert "aussondern" in text_at(p3, pdf_form.P3_RESULT_ROWS[C.RESULT_DISCARD])
    assert "Bemerkungen" in text_at(p3, pdf_form.P3_REMARKS_Y)
    assert "Monat/Jahr" in text_at(p3, pdf_form.P3_NEXT_INSPECTION_Y)
    assert "überprüft" in text_at(p3, pdf_form.P3_DATE_Y)


def test_filled_form_has_the_original_pages_plus_an_appendix(tmp_path):
    r = full_record("step", inventory_number="NB-0417", manufacturer="Alpenstieg", rung_count=7, length_m=1.9)
    r.items["SPREADER_COMPLETE"] = Check("defect", "Gurt lose", 0.88, ["p.jpg"], "vlm")
    apply(r, TODAY)
    out = pdf_form.fill(r, tmp_path / "x.pdf")
    reader = pypdf.PdfReader(str(out))
    assert len(reader.pages) == 4
    assert all("/Annots" not in p for p in reader.pages)
    text = [p.extract_text() for p in reader.pages]
    assert "NB-0417" in text[0] and "Alpenstieg" in text[0] and "von Person auszufüllen" in text[0]
    assert "Kontrollblatt" in text[0]                         # the original page is still there
    assert text[1].count("i.O.") >= 10 and "Mangel" in text[1] and "entfällt" in text[1] and "offen" in text[1]
    assert dt.date(2026, 11, 28).strftime("%d.%m.%Y") in text[2] and "05/2027" in text[2]
    assert "Gurt lose" in text[3] and "Funktionsfähigkeit" in text[3]


def test_an_empty_record_still_gives_a_form(tmp_path):
    r = apply(LadderRecord("X"), TODAY)
    reader = pypdf.PdfReader(str(pdf_form.fill(r, tmp_path / "x.pdf")))
    assert "BITTE PRÜFEN" in reader.pages[0].extract_text()
    assert "i.O." not in reader.pages[1].extract_text()

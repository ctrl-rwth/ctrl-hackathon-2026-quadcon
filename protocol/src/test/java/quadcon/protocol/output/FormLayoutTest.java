package quadcon.protocol.output;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.io.InputStream;
import java.util.List;
import org.apache.pdfbox.Loader;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;

/** Guards the hard-coded coordinates: the template must show the expected text at each row. */
class FormLayoutTest {

    private static PDDocument template;
    private static List<PdfText.Glyph> page1;
    private static List<PdfText.Glyph> page2;
    private static List<PdfText.Glyph> page3;

    @BeforeAll
    static void load() throws IOException {
        try (InputStream in = FormLayoutTest.class.getResourceAsStream("/templates/kontrollblatt_leitern.pdf")) {
            template = Loader.loadPDF(in.readAllBytes());
        }
        page1 = PdfText.glyphs(template, 0);
        page2 = PdfText.glyphs(template, 1);
        page3 = PdfText.glyphs(template, 2);
    }

    private static String rowText(List<PdfText.Glyph> page, float y, float tolerance) {
        return PdfText.at(page, 110, 360, y, tolerance);
    }

    @Test
    void templateHasThreePagesWithExpectedSizes() {
        assertEquals(3, template.getNumberOfPages());
        assertEquals(FormLayout.PAGE1_HEIGHT, template.getPage(0).getMediaBox().getHeight(), 0.1);
        assertEquals(FormLayout.TABLE_PAGE_HEIGHT, template.getPage(1).getMediaBox().getHeight(), 0.1);
        assertEquals(FormLayout.TABLE_PAGE_HEIGHT, template.getPage(2).getMediaBox().getHeight(), 0.1);
    }

    @Test
    void everyFormItemHasARow() {
        for (CheckItem item : CheckItem.values()) {
            assertEquals(item.section().onForm(), FormLayout.ROWS.containsKey(item), item.name());
        }
    }

    @Test
    void itemRowsMatchTemplateText() {
        for (var e : FormLayout.ROWS.entrySet()) {
            CheckItem item = e.getKey();
            FormLayout.Row row = e.getValue();
            List<PdfText.Glyph> page = row.page() == 1 ? page2 : page3;
            // the two-line row 2.4 has its anchor between the lines; its first line is at 272.0
            boolean twoLine = item == CheckItem.RUNGS_RAIL_JOINT;
            if (twoLine) {
                assertTrue(row.y() > 272.0f && row.y() < 286.5f, "2.4 anchor between its two lines");
            }
            String text = rowText(page, twoLine ? 272.0f : row.y(), 0.6f);
            String firstWord = item.label().split(" ")[0];
            assertTrue(text.contains(firstWord), item + ": expected '" + firstWord + "' in '" + text + "'");
        }
    }

    @Test
    void columnHeaderIsWhereWeWrite() {
        String header = PdfText.at(page2, 360, 420, 112.3f, 0.6f);
        assertTrue(header.startsWith("1. Prüfung"), header);
        assertTrue(FormLayout.COL1_TEXT_X > 364 && FormLayout.confX(2) < 438);
    }

    /** The box marks must sit inside the template's widget boxes of column 1 on each page. */
    @Test
    void boxCentersMatchTemplateWidgets() throws IOException {
        for (int pageIndex = 1; pageIndex <= 2; pageIndex++) {
            float cx = FormLayout.boxCenterX(pageIndex);
            boolean inside = false;
            for (var a : template.getPage(pageIndex).getAnnotations()) {
                var r = a.getRectangle();
                if (r.getLowerLeftX() < 420 && r.getLowerLeftX() > 380) {
                    float center = r.getLowerLeftX() + r.getWidth() / 2;
                    assertEquals(center, cx, 0.6, "page " + (pageIndex + 1));
                    // conf text starts right of the box
                    assertTrue(FormLayout.confX(pageIndex) > r.getUpperRightX(), "page " + (pageIndex + 1));
                    inside = true;
                    break;
                }
            }
            assertTrue(inside, "no column-1 widget found on page " + (pageIndex + 1));
        }
    }

    @Test
    void section8RowsMatch() {
        assertTrue(rowText(page3, FormLayout.P3_RESULT_OK_Y, 0.6f).startsWith("Leiter i. O."));
        assertTrue(rowText(page3, FormLayout.P3_RESULT_REPAIR_Y, 0.6f).startsWith("Reparatur"));
        assertTrue(rowText(page3, FormLayout.P3_RESULT_DISCARD_Y, 0.6f).startsWith("Leiter sofort aussondern"));
        assertTrue(rowText(page3, FormLayout.P3_REMARKS_Y, 0.6f).startsWith("Bemerkungen"));
        assertTrue(rowText(page3, FormLayout.P3_DATE_Y, 0.6f).startsWith("Leiter überprüft Datum"));
        assertTrue(rowText(page3, FormLayout.P3_NEXT_INSPECTION_Y, 0.6f).startsWith("Nächste Prüfung"));
        assertTrue(rowText(page3, FormLayout.P3_MARKING_HEADING_Y, 0.6f).startsWith("7. Kennzeichnung"));
    }

    @Test
    void page1RowsMatch() {
        assertTrue(PdfText.at(page1, 100, 265, FormLayout.P1_INVENTORY_Y, 0.6f).startsWith("Inventar"));
        assertTrue(PdfText.at(page1, 100, 265, FormLayout.P1_RUNGS_Y, 0.6f).startsWith("Anzahl der Sprossen"));
        assertTrue(PdfText.at(page1, 100, 265, FormLayout.P1_MANUFACTURER_Y, 0.6f).startsWith("Hersteller"));
        assertTrue(PdfText.at(page1, 100, 265, FormLayout.P1_PURCHASE_Y, 0.6f).startsWith("Datum der Anschaffung"));
        assertTrue(PdfText.at(page1, 100, 265, FormLayout.P1_RETIREMENT_Y, 0.6f).startsWith("Datum der Aussonderung"));
        assertTrue(PdfText.at(page1, 100, 265, FormLayout.P1_NEXT_INSPECTION_Y, 0.6f).startsWith("Nächste Prüfung"));
    }

    @Test
    void circlesAreInTheRowOfTheirLabel() {
        for (LadderType t : LadderType.values()) {
            var c = FormLayout.circle(t);
            float labelX0 = c.x() < 400 ? 265 : 360;
            String text = PdfText.at(page1, labelX0, labelX0 + 80, c.y(), 1.0f).strip();
            String expected = t == LadderType.PLATFORM_LADDER ? "Podestleitern" : t.german();
            assertTrue(text.startsWith(expected), t + ": '" + text + "'");
        }
        for (Material m : Material.values()) {
            var c = FormLayout.circle(m);
            float labelX0 = c.x() < 400 ? 265 : 360;
            String text = PdfText.at(page1, labelX0, labelX0 + 80, c.y(), 1.0f).strip();
            assertTrue(text.startsWith(m.german()), m + ": '" + text + "'");
        }
    }
}

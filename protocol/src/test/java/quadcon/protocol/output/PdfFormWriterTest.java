package quadcon.protocol.output;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import javax.imageio.ImageIO;
import org.apache.pdfbox.Loader;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.pdmodel.font.PDType1Font;
import org.apache.pdfbox.pdmodel.font.Standard14Fonts;
import org.apache.pdfbox.text.PDFTextStripper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.rules.LadderResult;

class PdfFormWriterTest {

    @TempDir
    Path dir;

    private Path realImage() throws IOException {
        Path p = dir.resolve("photo.png");
        BufferedImage img = new BufferedImage(64, 48, BufferedImage.TYPE_INT_RGB);
        ImageIO.write(img, "png", p.toFile());
        return p;
    }

    private PDDocument writeAndLoad(LadderResult r) throws IOException {
        Path pdf = new PdfFormWriter("Testparcours Halle 3").write(r, dir.resolve("out"), 1);
        assertTrue(Files.size(pdf) > 0);
        return Loader.loadPDF(pdf.toFile());
    }

    private static String column1(List<PdfText.Glyph> page, CheckItem item) {
        float y = FormLayout.ROWS.get(item).y();
        return PdfText.at(page, 364, 392, y, 0.8f);
    }

    @Test
    void notOkLadderMarksColumnAndSection8() throws IOException {
        try (PDDocument doc = writeAndLoad(OutputTestData.result(Verdict.NOT_OK, realImage()))) {
            assertTrue(doc.getNumberOfPages() >= 4);
            var p2 = PdfText.glyphs(doc, 1);
            assertEquals("Mangel", column1(p2, CheckItem.SPREADER_FUNCTION));
            assertEquals("i.O.", column1(p2, CheckItem.RAILS_DEFORMATION));
            assertEquals("entfällt", column1(p2, CheckItem.RAILS_WOOD_PROTECTION));
            assertEquals("entfällt", column1(p2, CheckItem.FEET_FUNCTION));
            var p3 = PdfText.glyphs(doc, 2);
            assertEquals("i.O.", column1(p3, CheckItem.MARKING_INSTRUCTIONS));
            assertEquals("28.11.2026", PdfText.at(p3, 364, 440, FormLayout.P3_DATE_Y, 0.8f));

            String all = new PDFTextStripper().getText(doc);
            assertTrue(all.contains("NICHT OK"), all);
            assertTrue(all.contains("Spreizgurt lose"), all);
        }
    }

    /** True if any pixel in the region (PDF points, top-left origin) matches the colour test. */
    private static boolean anyPixel(BufferedImage img, float scale, float x0, float y0, float x1, float y1,
                                    java.util.function.IntPredicate rgb) {
        for (int y = (int) (y0 * scale); y <= (int) (y1 * scale); y++) {
            for (int x = (int) (x0 * scale); x <= (int) (x1 * scale); x++) {
                if (rgb.test(img.getRGB(x, y))) {
                    return true;
                }
            }
        }
        return false;
    }

    private static boolean red(int rgb) {
        int r = (rgb >> 16) & 0xFF, g = (rgb >> 8) & 0xFF, b = rgb & 0xFF;
        return r > 150 && g < 80 && b < 80;
    }

    private static boolean green(int rgb) {
        int r = (rgb >> 16) & 0xFF, g = (rgb >> 8) & 0xFF, b = rgb & 0xFF;
        return g > 90 && r < 60 && b < 60;
    }

    private static boolean blue(int rgb) {
        int r = (rgb >> 16) & 0xFF, g = (rgb >> 8) & 0xFF, b = rgb & 0xFF;
        return b > 90 && r < 60 && g < 100;
    }

    /** Regression: orphan form widgets in the template used to cover everything we drew. */
    @Test
    void marksAreVisibleWhenRendered() throws IOException {
        float s = 3f;
        try (PDDocument doc = writeAndLoad(OutputTestData.result(Verdict.NOT_OK, realImage()))) {
            for (int p = 0; p < 3; p++) {
                assertTrue(doc.getPage(p).getAnnotations().isEmpty(), "annotations left on page " + (p + 1));
            }
            var renderer = new org.apache.pdfbox.rendering.PDFRenderer(doc);

            BufferedImage p2 = renderer.renderImage(1, s);
            float cx = FormLayout.boxCenterX(1);
            // fulfilled item: cross in the box (paper convention)
            float okY = FormLayout.ROWS.get(CheckItem.RAILS_DEFORMATION).y() - FormLayout.ROW_CENTER_OFFSET;
            assertTrue(anyPixel(p2, s, cx - 1, okY - 1, cx + 1, okY + 1, PdfFormWriterTest::blue),
                    "cross in box 1.1");
            // defect: no cross in the box, red word left of it
            float defectY = FormLayout.ROWS.get(CheckItem.SPREADER_FUNCTION).y() - FormLayout.ROW_CENTER_OFFSET;
            assertTrue(!anyPixel(p2, s, cx - 3, defectY - 3, cx + 3, defectY + 3,
                    rgb -> blue(rgb) || red(rgb)), "box 3.2 must stay empty");
            assertTrue(anyPixel(p2, s, FormLayout.COL1_TEXT_X, defectY - 2, FormLayout.COL1_TEXT_X + 20, defectY + 3,
                    PdfFormWriterTest::red), "red 'Mangel' left of box 3.2");
            // not applicable: no cross
            float naY = FormLayout.ROWS.get(CheckItem.RAILS_WOOD_PROTECTION).y() - FormLayout.ROW_CENTER_OFFSET;
            assertTrue(!anyPixel(p2, s, cx - 3, naY - 3, cx + 3, naY + 3, PdfFormWriterTest::blue), "box 1.5 empty");
            // grey heading rows stay empty
            float headingY = 126.9f - FormLayout.ROW_CENTER_OFFSET; // "1. Holme"
            assertTrue(!anyPixel(p2, s, FormLayout.COL1_TEXT_X, headingY - 3, 438, headingY + 3,
                    rgb -> blue(rgb) || red(rgb) || green(rgb)), "grey heading row 1. Holme must stay empty");

            BufferedImage p1 = renderer.renderImage(0, s);
            assertTrue(anyPixel(p1, s, FormLayout.P1_VALUE_X, FormLayout.P1_INVENTORY_Y - 7,
                    FormLayout.P1_VALUE_X + 40, FormLayout.P1_INVENTORY_Y, PdfFormWriterTest::blue), "ladder ID on page 1");
            var stepCircle = FormLayout.circle(quadcon.protocol.model.LadderType.STEPLADDER);
            float cy = stepCircle.y() - FormLayout.ROW_CENTER_OFFSET;
            assertTrue(anyPixel(p1, s, stepCircle.x() - 3, cy - 3, stepCircle.x() + 3, cy + 3,
                    PdfFormWriterTest::blue), "cross in Stehleiter circle");

            BufferedImage p3 = renderer.renderImage(2, s);
            float cx3 = FormLayout.boxCenterX(2);
            float discardY = FormLayout.P3_RESULT_DISCARD_Y - FormLayout.ROW_CENTER_OFFSET;
            assertTrue(anyPixel(p3, s, cx3 - 1, discardY - 1, cx3 + 1, discardY + 1, PdfFormWriterTest::blue),
                    "cross at 'sofort aussondern'");
            float okResultY = FormLayout.P3_RESULT_OK_Y - FormLayout.ROW_CENTER_OFFSET;
            assertTrue(!anyPixel(p3, s, cx3 - 3, okResultY - 3, cx3 + 3, okResultY + 3, PdfFormWriterTest::blue),
                    "no cross at 'Leiter i. O.'");
            float remarksY = FormLayout.P3_REMARKS_Y - FormLayout.ROW_CENTER_OFFSET;
            assertTrue(anyPixel(p3, s, cx3 - 1, remarksY - 1, cx3 + 1, remarksY + 1, PdfFormWriterTest::blue),
                    "cross at 'Bemerkungen'");
        }
    }

    @Test
    void page1HasMasterData() throws IOException {
        try (PDDocument doc = writeAndLoad(OutputTestData.result(Verdict.OK))) {
            var p1 = PdfText.glyphs(doc, 0);
            assertEquals("LE734255", PdfText.at(p1, 265, 500, FormLayout.P1_INVENTORY_Y, 0.8f));
            assertEquals("Testparcours Halle 3", PdfText.at(p1, 265, 500, FormLayout.P1_LOCATION_Y, 0.8f));
            assertEquals("Layher", PdfText.at(p1, 265, 500, FormLayout.P1_MANUFACTURER_Y, 0.8f));
            assertEquals("1043.010", PdfText.at(p1, 265, 500, FormLayout.P1_ARTICLE_Y, 0.8f));
            assertEquals("10 Stufen", PdfText.at(p1, 265, 500, FormLayout.P1_RUNGS_Y, 0.8f));
            assertEquals("2,50 m", PdfText.at(p1, 265, 500, FormLayout.P1_LENGTH_Y, 0.8f));
            assertTrue(PdfText.at(p1, 350, 500, FormLayout.P1_NEXT_INSPECTION_Y, 0.8f).endsWith("04/2027"));
            assertEquals("04/2027", PdfText.at(p1, 180, 265, FormLayout.P1_NEXT_INSPECTION_Y, 0.8f));
            assertEquals("nicht erfasst", PdfText.at(p1, 265, 500, FormLayout.P1_PURCHASE_Y, 0.8f));
            assertEquals("nicht erfasst", PdfText.at(p1, 265, 500, FormLayout.P1_RETIREMENT_Y, 0.8f));

            var p3 = PdfText.glyphs(doc, 2);
            assertEquals("i.O.", PdfText.at(p3, 364, 392, FormLayout.P3_MARKING_HEADING_Y, 0.8f));
            assertEquals("04/2027", PdfText.at(p3, 364, 440, FormLayout.P3_NEXT_INSPECTION_Y, 0.8f));
            assertEquals("keine", PdfText.at(p3, 405, 440, FormLayout.P3_REMARKS_Y, 0.8f));
        }
    }

    @Test
    void notOkNeedsInspectionNow() throws IOException {
        try (PDDocument doc = writeAndLoad(OutputTestData.result(Verdict.NOT_OK))) {
            var p3 = PdfText.glyphs(doc, 2);
            assertEquals("sofort", PdfText.at(p3, 364, 440, FormLayout.P3_NEXT_INSPECTION_Y, 0.8f));
            assertEquals("nicht OK", PdfText.at(p3, 364, 392, FormLayout.P3_RESULT_DISCARD_Y, 0.8f));
            assertEquals("s. Anhang", PdfText.at(p3, 405, 440, FormLayout.P3_REMARKS_Y, 0.8f));
            var p1 = PdfText.glyphs(doc, 0);
            assertEquals("sofort", PdfText.at(p1, 180, 265, FormLayout.P1_NEXT_INSPECTION_Y, 0.8f));
        }
    }

    @Test
    void taggedLadderIsMarkedOutOfService() throws IOException {
        try (PDDocument doc = writeAndLoad(OutputTestData.tagged(realImage()))) {
            String all = new PDFTextStripper().getText(doc).replace("\n", " ");
            assertTrue(all.contains("NICHT OK"), all);
            assertTrue(all.contains("„Nicht benutzen“-Schild gekennzeichnet"), all);
            assertTrue(all.contains("A1"), all);
        }
    }

    @Test
    void pleaseCheckShowsOpenItems() throws IOException {
        try (PDDocument doc = writeAndLoad(OutputTestData.result(Verdict.PLEASE_CHECK))) {
            var p2 = PdfText.glyphs(doc, 1);
            assertEquals("offen", column1(p2, CheckItem.FITTINGS_LUBRICATION));
            var p3 = PdfText.glyphs(doc, 2);
            assertEquals("prüfen", PdfText.at(p3, 364, 392, FormLayout.P3_REMARKS_Y, 0.8f));
            String all = new PDFTextStripper().getText(doc);
            assertTrue(all.contains("BITTE PRÜFEN"));
            assertTrue(all.contains("=Formel-Test"));
        }
    }

    @Test
    void photosAreEmbedded() throws IOException {
        try (PDDocument doc = writeAndLoad(OutputTestData.result(Verdict.NOT_OK, realImage()))) {
            boolean found = false;
            for (int i = 3; i < doc.getNumberOfPages(); i++) {
                for (var name : doc.getPage(i).getResources().getXObjectNames()) {
                    found = true;
                }
            }
            assertTrue(found, "no image on appendix pages");
        }
    }

    @Test
    void brokenOrMissingPhotoDoesNotFail() throws IOException {
        Path junk = dir.resolve("junk.jpg");
        Files.write(junk, new byte[] {1, 2, 3});
        try (PDDocument doc = writeAndLoad(OutputTestData.result(Verdict.NOT_OK, junk))) {
            assertTrue(new PDFTextStripper().getText(doc).contains("Foto nicht lesbar"));
        }
        try (PDDocument doc = writeAndLoad(OutputTestData.result(Verdict.NOT_OK, dir.resolve("missing.jpg")))) {
            assertTrue(new PDFTextStripper().getText(doc).contains("Foto nicht lesbar"));
        }
    }

    @Test
    void unsupportedCharactersAreReplaced() {
        var font = new PDType1Font(Standard14Fonts.FontName.HELVETICA);
        assertEquals("65,0° ± 2,0° (2s)", PdfFormWriter.safe(font, "65,0° ± 2,0° (2σ)"));
        assertEquals("Prüfung ?", PdfFormWriter.safe(font, "Prüfung 😀"));
        assertEquals("a b", PdfFormWriter.safe(font, "a\nb"));
        assertEquals("", PdfFormWriter.safe(font, null));
    }

    @Test
    void wrapRespectsWidth() throws IOException {
        var font = new PDType1Font(Standard14Fonts.FontName.HELVETICA);
        var lines = PdfFormWriter.wrap(font, 9, "eins zwei drei vier fünf sechs sieben acht neun zehn", 60);
        assertTrue(lines.size() > 1);
        for (String l : lines) {
            assertTrue(font.getStringWidth(l) / 1000 * 9 <= 60 || !l.contains(" "), l);
        }
    }

    @Test
    void fileNamesAreSafeAndUnique() {
        assertEquals("01_LE734255.pdf", PdfFormWriter.fileName(1, "LE734255"));
        assertEquals("02_A_B_2.pdf", PdfFormWriter.fileName(2, "A/B#2"));
    }

    @org.junit.jupiter.api.Test
    void labelFieldSaysWhyThereIsNoDate() {
        var ok = OutputTestData.result(quadcon.protocol.model.Verdict.OK);
        org.junit.jupiter.api.Assertions.assertEquals("04/2027", PdfFormWriter.labelText(ok, true));
        org.junit.jupiter.api.Assertions.assertEquals("nicht lesbar", PdfFormWriter.labelText(ok, false));
    }
}

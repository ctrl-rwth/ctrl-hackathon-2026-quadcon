package quadcon.protocol.output;

import java.awt.Color;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.apache.pdfbox.Loader;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.pdmodel.PDPage;
import org.apache.pdfbox.pdmodel.PDPageContentStream;
import org.apache.pdfbox.pdmodel.PDPageContentStream.AppendMode;
import org.apache.pdfbox.pdmodel.common.PDRectangle;
import org.apache.pdfbox.pdmodel.font.PDFont;
import org.apache.pdfbox.pdmodel.font.PDType1Font;
import org.apache.pdfbox.pdmodel.font.Standard14Fonts;
import org.apache.pdfbox.pdmodel.graphics.form.PDFormXObject;
import org.apache.pdfbox.pdmodel.graphics.image.PDImageXObject;
import org.apache.pdfbox.pdmodel.interactive.annotation.PDAnnotation;
import org.apache.pdfbox.pdmodel.interactive.annotation.PDAppearanceStream;
import org.apache.pdfbox.util.Matrix;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.rules.Fmt;
import quadcon.protocol.rules.ItemResult;
import quadcon.protocol.rules.LadderResult;

/**
 * Fills the original nesseler form (column "1. Prüfung") and appends pages with details and photos.
 * One PDF per ladder.
 */
public final class PdfFormWriter {

    private static final String TEMPLATE = "/templates/kontrollblatt_leitern.pdf";
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("dd.MM.yyyy");
    private static final int MAX_PHOTOS = 6;

    private static final Color GREEN = new Color(0, 128, 0);
    private static final Color RED = new Color(200, 0, 0);
    private static final Color ORANGE = new Color(220, 110, 0);
    private static final Color GREY = new Color(110, 110, 110);
    private static final Color INK = new Color(0, 40, 130);

    private final byte[] template;
    private final String location;
    private final PDFont regular = new PDType1Font(Standard14Fonts.FontName.HELVETICA);
    private final PDFont bold = new PDType1Font(Standard14Fonts.FontName.HELVETICA_BOLD);

    /** @param location text for "Standort/Abteilung", may be null */
    public PdfFormWriter(String location) throws IOException {
        try (InputStream in = PdfFormWriter.class.getResourceAsStream(TEMPLATE)) {
            if (in == null) {
                throw new IOException("Formularvorlage fehlt im Programm: " + TEMPLATE);
            }
            this.template = in.readAllBytes();
        }
        this.location = location;
    }

    /** File name for a ladder: index keeps names unique even if two IDs sanitise to the same text. */
    public static String fileName(int index, String ladderId) {
        return String.format("%02d_%s.pdf", index, ladderId.replaceAll("[^A-Za-z0-9._-]", "_"));
    }

    /** Writes the PDF atomically and returns its path. */
    public Path write(LadderResult r, Path outDir, int index) throws IOException {
        Files.createDirectories(outDir);
        Path out = outDir.resolve(fileName(index, r.ladderId()));
        Path tmp = Files.createTempFile(outDir, ".ladder-", ".pdf.tmp");
        try (PDDocument doc = Loader.loadPDF(template)) {
            for (int p = 0; p < doc.getNumberOfPages(); p++) {
                flattenAnnotations(doc, doc.getPage(p));
            }
            fillPage1(doc, r);
            fillTables(doc, r);
            appendDetails(doc, r);
            doc.save(tmp.toFile());
            try {
                Files.move(tmp, out, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(tmp, out, StandardCopyOption.REPLACE_EXISTING);
            }
        } finally {
            Files.deleteIfExists(tmp);
        }
        return out;
    }

    /**
     * The template contains orphan form widgets (boxes, circles) without an AcroForm. Viewers draw
     * annotations ON TOP of the page content, so their white background would hide everything we
     * write. We draw their appearance into the page content and remove them; the page looks the same.
     */
    static void flattenAnnotations(PDDocument doc, PDPage page) throws IOException {
        List<PDAnnotation> annotations = page.getAnnotations();
        if (annotations.isEmpty()) {
            return;
        }
        try (PDPageContentStream cs = new PDPageContentStream(doc, page, AppendMode.APPEND, true, true)) {
            for (PDAnnotation a : annotations) {
                PDAppearanceStream ap = a.getNormalAppearanceStream();
                PDRectangle rect = a.getRectangle();
                if (ap == null || rect == null || a.isHidden() || a.isNoView()) {
                    continue;
                }
                PDRectangle bbox = ap.getBBox();
                if (bbox == null || bbox.getWidth() == 0 || bbox.getHeight() == 0) {
                    continue;
                }
                // Map the appearance bounding box onto the annotation rectangle (PDF 32000 12.5.5).
                Matrix apMatrix = ap.getMatrix();
                var transformed = bbox.transform(apMatrix).getBounds2D();
                float sx = rect.getWidth() / (float) transformed.getWidth();
                float sy = rect.getHeight() / (float) transformed.getHeight();
                cs.saveGraphicsState();
                cs.transform(Matrix.getTranslateInstance(rect.getLowerLeftX(), rect.getLowerLeftY()));
                cs.transform(Matrix.getScaleInstance(sx, sy));
                cs.transform(Matrix.getTranslateInstance((float) -transformed.getX(), (float) -transformed.getY()));
                cs.drawForm(new PDFormXObject(ap.getCOSObject()));
                cs.restoreGraphicsState();
            }
        }
        page.setAnnotations(new ArrayList<>());
    }

    // ---------------------------------------------------------------- page 1

    /** "Siehe Prüfplakette": the date, or why there is none. */
    static String labelText(LadderResult r, boolean labelTrusted) {
        if (labelTrusted && r.nextInspection() != null) {
            return r.nextInspection();
        }
        if (labelTrusted && r.label() != null && Boolean.TRUE.equals(r.label().gridEmpty())) {
            return "Raster leer";
        }
        if (r.label() == null || r.label().present() == null) {
            return "nicht erfasst";
        }
        return "nicht lesbar";
    }

    private void fillPage1(PDDocument doc, LadderResult r) throws IOException {
        PDPage page = doc.getPage(0);
        float h = FormLayout.PAGE1_HEIGHT;
        boolean labelTrusted = status(r, CheckItem.LABEL_PRESENT) == Status.OK;
        try (PDPageContentStream cs = new PDPageContentStream(doc, page, AppendMode.APPEND, true, true)) {
            text(cs, bold, 8, INK, FormLayout.P1_VALUE_X, h - FormLayout.P1_INVENTORY_Y, r.ladderId());
            if (location != null && !location.isBlank()) {
                text(cs, regular, 8, INK, FormLayout.P1_VALUE_X, h - FormLayout.P1_LOCATION_Y, location);
            } else {
                text(cs, regular, 6.5f, GREY, FormLayout.P1_VALUE_X, h - FormLayout.P1_LOCATION_Y, "nicht angegeben");
            }
            // Every field gets an entry: a value, or why there is none (the form is handed on as is).
            if (r.profile().type() != null) {
                var c = FormLayout.circle(r.profile().type());
                cross(cs, INK, c.x(), h - c.y() + FormLayout.ROW_CENTER_OFFSET, 3.2f);
            } else {
                text(cs, regular, 6.5f, GREY, FormLayout.P1_UNKNOWN_X, h - FormLayout.P1_TYPE_UNKNOWN_Y,
                        "Typ nicht sicher erkannt");
            }
            if (r.profile().material() != null) {
                var c = FormLayout.circle(r.profile().material());
                cross(cs, INK, c.x(), h - c.y() + FormLayout.ROW_CENTER_OFFSET, 3.2f);
            } else {
                text(cs, regular, 6.5f, GREY, FormLayout.P1_UNKNOWN_X, h - FormLayout.P1_MATERIAL_UNKNOWN_Y,
                        "Werkstoff nicht sicher erkannt");
            }
            var l = r.labelDataTrusted() ? r.label() : null;
            String missing = r.label() == null ? "nicht erfasst (keine Prüfplakette gelesen)" : "nicht erkannt";
            // read from the label only (every reading agreed, no catalog entry): say so
            String src = l != null && "label".equals(l.masterDataSource()) ? "  (lt. Plakette)" : "";
            String rungs = l == null || l.rungs() == null ? null
                    : l.rungs() + (r.profile().tread() == null ? "" : " " + r.profile().tread().german()) + src;
            value(cs, h - FormLayout.P1_RUNGS_Y, rungs, missing);
            value(cs, h - FormLayout.P1_LENGTH_Y,
                    l == null || l.lengthM() == null ? null : Fmt.num(l.lengthM()) + " m" + src, missing);
            value(cs, h - FormLayout.P1_MANUFACTURER_Y, l == null || l.manufacturer() == null ? null : l.manufacturer() + src, missing);
            value(cs, h - FormLayout.P1_ARTICLE_Y, l == null || l.articleNumber() == null ? null : l.articleNumber() + src, missing);
            String next = labelText(r, labelTrusted);
            text(cs, bold, 8, INK, FormLayout.P1_NEXT_INSPECTION_X, h - FormLayout.P1_NEXT_INSPECTION_Y, next);
            text(cs, bold, 8, INK, FormLayout.P1_NEXT_INSPECTION_LEFT_X, h - FormLayout.P1_NEXT_INSPECTION_Y,
                    nextInspectionAfterScreening(r));
            value(cs, h - FormLayout.P1_PURCHASE_Y, purchaseDate(r.label()), "nicht erfasst");
            text(cs, regular, 6.5f, GREY, FormLayout.P1_VALUE_X, h - FormLayout.P1_RETIREMENT_Y, "nicht erfasst");
            text(cs, regular, 6.5f, GREY, FormLayout.P1_VALUE_X, h - FormLayout.P1_INSPECTOR_Y,
                    "nicht eingetragen (Roboter-Screening)");
            banner(cs, r, 104f, h - FormLayout.P1_BANNER_Y, 345f);
        }
    }

    /** "15.03.2023  (lt. Plakette)" from the label's YYYY-MM-DD, or null. */
    static String purchaseDate(quadcon.protocol.input.LabelData l) {
        if (l == null || l.purchaseDate() == null) {
            return null;
        }
        try {
            return DATE.format(LocalDate.parse(l.purchaseDate().strip())) + "  (lt. Plakette)";
        } catch (java.time.format.DateTimeParseException e) {
            return null;                       // not a full date: better nothing than a guess
        }
    }

    /** A page-1 value, or a grey note why it is missing. */
    private void value(PDPageContentStream cs, float y, String v, String missing) throws IOException {
        if (v != null && !v.isBlank()) {
            text(cs, regular, 8, INK, FormLayout.P1_VALUE_X, y, v);
        } else {
            text(cs, regular, 6.5f, GREY, FormLayout.P1_VALUE_X, y, missing);
        }
    }

    // ---------------------------------------------------------------- pages 2-3

    private void fillTables(PDDocument doc, LadderResult r) throws IOException {
        float h = FormLayout.TABLE_PAGE_HEIGHT;
        try (PDPageContentStream p2 = new PDPageContentStream(doc, doc.getPage(1), AppendMode.APPEND, true, true);
             PDPageContentStream p3 = new PDPageContentStream(doc, doc.getPage(2), AppendMode.APPEND, true, true)) {
            for (ItemResult i : r.items()) {
                FormLayout.Row row = FormLayout.ROWS.get(i.item());
                if (row == null) {
                    continue; // Z*, S*: in the appendix
                }
                PDPageContentStream cs = row.page() == 1 ? p2 : p3;
                float base = h - row.y();
                // Paper convention: a cross in the box means "checked and fulfilled".
                // Defect, open or not applicable: no cross, the coloured word says why.
                text(cs, regular, 5.5f, color(i.status()), FormLayout.COL1_TEXT_X, base, Texts.statusShort(i.status()));
                if (i.status() == Status.OK) {
                    cross(cs, INK, FormLayout.boxCenterX(row.page()), base + FormLayout.ROW_CENTER_OFFSET, 3.5f);
                }
                if (i.confidence() != null) {
                    text(cs, regular, 5f, GREY, FormLayout.confX(row.page()), base, Fmt.conf(i.confidence()));
                }
            }

            // "7. Kennzeichnung" heading row is white on the form: same result as 7.1
            float box3 = FormLayout.boxCenterX(2);
            Status marking = status(r, CheckItem.MARKING_INSTRUCTIONS);
            float headingBase = h - FormLayout.P3_MARKING_HEADING_Y;
            text(p3, regular, 5.5f, color(marking), FormLayout.COL1_TEXT_X, headingBase, Texts.statusShort(marking));
            if (marking == Status.OK) {
                cross(p3, INK, box3, headingBase + FormLayout.ROW_CENTER_OFFSET, 3.5f);
            }

            // section 8: cross the matching result; the grey heading row stays empty
            switch (r.verdict()) {
                case OK -> cross(p3, INK, box3, h - FormLayout.P3_RESULT_OK_Y + FormLayout.ROW_CENTER_OFFSET, 3.5f);
                case NOT_OK -> {
                    cross(p3, INK, box3, h - FormLayout.P3_RESULT_DISCARD_Y + FormLayout.ROW_CENTER_OFFSET, 3.5f);
                    text(p3, bold, 5.5f, RED, FormLayout.COL1_TEXT_X, h - FormLayout.P3_RESULT_DISCARD_Y, "nicht OK");
                }
                case PLEASE_CHECK -> text(p3, bold, 5.5f, ORANGE, FormLayout.COL1_TEXT_X,
                        h - FormLayout.P3_REMARKS_Y, "prüfen");
            }
            boolean hasRemarks = !Texts.findings(r).isEmpty();
            float remarksBase = h - FormLayout.P3_REMARKS_Y;
            if (hasRemarks) {
                cross(p3, INK, box3, remarksBase + FormLayout.ROW_CENTER_OFFSET, 3.5f);
            }
            text(p3, regular, 5f, GREY, FormLayout.confX(2), remarksBase, hasRemarks ? "s. Anhang" : "keine");
            text(p3, regular, 6.5f, INK, FormLayout.COL1_TEXT_X + 2, h - FormLayout.P3_NEXT_INSPECTION_Y,
                    nextInspectionAfterScreening(r));
            LocalDate date = r.inspectedAt() == null ? r.referenceDate() : r.inspectedAt().toLocalDate();
            text(p3, regular, 6.5f, INK, FormLayout.COL1_TEXT_X + 2, h - FormLayout.P3_DATE_Y, DATE.format(date));
            banner(p3, r, 117f, h - FormLayout.P3_BANNER_Y, 589f);
        }
    }

    // ---------------------------------------------------------------- appendix

    private void appendDetails(PDDocument doc, LadderResult r) throws IOException {
        Flow f = new Flow(doc);
        f.line(bold, 14, Color.BLACK, "Anhang zum Kontrollblatt: Leiter " + r.ladderId());
        f.gap(6);
        f.verdictBox(r.verdict());
        f.gap(4);
        if (r.verdict() == Verdict.OK && !r.hints().isEmpty()) {
            f.paragraph(bold, 9, INK, "Sichtprüfung ohne erkennbaren Mangel. " + r.hints().size()
                    + " Punkte waren auf den Fotos nicht einsehbar (siehe Hinweise); sie sind kein Grund gegen OK.");
            f.gap(4);
        }
        if (r.outOfService()) {
            f.paragraph(bold, 9, RED, "Leiter ist bereits mit einem „Nicht benutzen“-Schild gekennzeichnet "
                    + "(Prüfpunkt A1). Sie ist außer Betrieb; die Schadensprüfung (1–7, Z1, Z2) entfällt.");
            f.gap(4);
        }
        f.paragraph(regular, 8, GREY, Texts.DISCLAIMER);
        f.gap(8);

        f.heading("Stammdaten");
        var l = r.label();
        f.keyValue("Leiter-ID", r.ladderId());
        f.keyValue("Eingabedatei", r.sourceFile() == null ? "" : r.sourceFile().getFileName().toString());
        f.keyValue("Geprüft am", r.inspectedAt() == null ? "unbekannt" : r.inspectedAt().toString());
        f.keyValue("Leitertyp", Texts.german(r.profile().type()));
        f.keyValue("Werkstoff", Texts.german(r.profile().material()));
        f.keyValue("Stufen/Sprossen", Texts.german(r.profile().tread()));
        f.keyValue("Kaufdatum", purchaseDate(l) == null ? "nicht erfasst" : purchaseDate(l));
        f.keyValue("Hersteller", l == null || l.manufacturer() == null ? "nicht erkannt" : l.manufacturer());
        f.keyValue("Artikel-/Typ-Nummer", l == null || l.articleNumber() == null ? "nicht erkannt" : l.articleNumber());
        f.keyValue("Nächste Prüfung (Plakette)", r.nextInspection() == null ? "nicht lesbar" : r.nextInspection());

        f.heading("Mängel (führen zu NICHT OK)");
        if (r.reasons().isEmpty()) {
            f.bullet(GREY, "keine");
        }
        for (ItemResult i : r.reasons()) {
            f.bullet(RED, Texts.describe(i));
        }

        f.heading("Sammelliste (bitte vor Ort prüfen)");
        if (r.openItems().isEmpty() && r.issues().isEmpty()) {
            f.bullet(GREY, "keine");
        }
        for (ItemResult i : r.openItems()) {
            f.bullet(ORANGE, Texts.describe(i));
        }
        for (String issue : r.issues()) {
            f.bullet(ORANGE, "Hinweis: " + issue);
        }

        if (!r.hints().isEmpty()) {
            f.heading("Hinweise: nicht einsehbar, kein Grund gegen OK (Stufe Praxis)");
            for (ItemResult i : r.hints()) {
                f.bullet(GREY, Texts.describe(i));
            }
        }

        if (!r.personItems().isEmpty()) {
            f.heading("Durch befähigte Person zu prüfen (per Kamera nicht prüfbar)");
            for (ItemResult i : r.personItems()) {
                f.bullet(GREY, i.item().number() + " " + i.item().section().label() + ": " + i.item().label());
            }
        }

        f.heading("Prüfpunkte außerhalb des Formulars");
        for (ItemResult i : r.items()) {
            if (!i.item().section().onForm()) {
                f.bullet(color(i.status()),
                        Texts.statusShort(i.status()).toUpperCase(java.util.Locale.ROOT) + "  " + Texts.describe(i));
            }
        }

        photos(f, doc, r);
        f.close();
    }

    private void photos(Flow f, PDDocument doc, LadderResult r) throws IOException {
        Map<Path, List<String>> captions = new LinkedHashMap<>();
        for (Path p : r.evidencePhotos()) {
            captions.put(p, new ArrayList<>());
        }
        if (r.overviewPhoto() != null) {
            captions.get(r.overviewPhoto()).add("Übersicht");
        }
        for (ItemResult i : r.reasons()) {
            if (i.photo() != null) {
                captions.get(i.photo()).add(i.item().number());
            }
        }
        for (ItemResult i : r.openItems()) {
            if (i.photo() != null) {
                captions.get(i.photo()).add(i.item().number());
            }
        }
        if (captions.isEmpty()) {
            return;
        }
        f.heading("Fotos");
        int n = 0;
        for (var e : captions.entrySet()) {
            if (n++ >= MAX_PHOTOS) {
                f.bullet(GREY, (captions.size() - MAX_PHOTOS) + " weitere Fotos nicht eingebettet");
                break;
            }
            String caption = String.join(", ", e.getValue()) + ": " + e.getKey().getFileName();
            PDImageXObject img;
            try {
                img = PDImageXObject.createFromFileByContent(e.getKey().toFile(), doc);
            } catch (IOException | IllegalArgumentException ex) {
                f.bullet(GREY, "Foto nicht lesbar: " + e.getKey().getFileName());
                continue;
            }
            f.image(img, caption);
        }
    }

    // ---------------------------------------------------------------- drawing helpers

    private void banner(PDPageContentStream cs, LadderResult r, float x, float y, float width) throws IOException {
        Color c = verdictColor(r.verdict());
        cs.setNonStrokingColor(c);
        cs.addRect(x, y - 4, width, 14);
        cs.fill();
        LocalDate date = r.inspectedAt() == null ? r.referenceDate() : r.inspectedAt().toLocalDate();
        text(cs, bold, 8, Color.WHITE, x + 4, y,
                "1. Prüfung = Roboter-Screening " + DATE.format(date) + ":  "
                        + Texts.verdictShort(r.verdict()) + "  (Details im Anhang)");
    }

    /**
     * "Nächste Prüfung" after this screening: the label date only if the ladder is OK.
     * Otherwise a competent person has to inspect it now.
     */
    static String nextInspectionAfterScreening(LadderResult r) {
        if (r.verdict() == Verdict.OK && r.nextInspection() != null) {
            return r.nextInspection();
        }
        return "sofort";
    }

    private static void cross(PDPageContentStream cs, Color c, float cx, float cy, float r) throws IOException {
        cs.setStrokingColor(c);
        cs.setLineWidth(1.3f);
        cs.moveTo(cx - r, cy - r);
        cs.lineTo(cx + r, cy + r);
        cs.moveTo(cx - r, cy + r);
        cs.lineTo(cx + r, cy - r);
        cs.stroke();
    }

    private void text(PDPageContentStream cs, PDFont font, float size, Color color, float x, float y, String s)
            throws IOException {
        cs.beginText();
        cs.setFont(font, size);
        cs.setNonStrokingColor(color);
        cs.newLineAtOffset(x, y);
        cs.showText(safe(font, s));
        cs.endText();
    }

    private static Status status(LadderResult r, CheckItem item) {
        for (ItemResult i : r.items()) {
            if (i.item() == item) {
                return i.status();
            }
        }
        return Status.NOT_CHECKED;
    }

    private static Color color(Status s) {
        return switch (s) {
            case OK -> GREEN;
            case DEFECT -> RED;
            case NOT_CHECKED -> ORANGE;
            case NOT_APPLICABLE -> GREY;
        };
    }

    private static Color verdictColor(Verdict v) {
        return switch (v) {
            case OK -> GREEN;
            case NOT_OK -> RED;
            case PLEASE_CHECK -> ORANGE;
        };
    }

    /** Replaces characters the standard PDF font cannot show, instead of failing. */
    static String safe(PDFont font, String s) {
        if (s == null) {
            return "";
        }
        String t = s.replace("σ", "s").replace("→", "->").replace("≥", ">=").replace("≤", "<=")
                .replaceAll("[\\p{Cntrl}]", " ");
        StringBuilder sb = new StringBuilder();
        t.codePoints().forEach(cp -> {
            String ch = new String(Character.toChars(cp));
            try {
                font.encode(ch);
                sb.append(ch);
            } catch (IOException | IllegalArgumentException e) {
                sb.append('?');
            }
        });
        return sb.toString();
    }

    static List<String> wrap(PDFont font, float size, String text, float width) throws IOException {
        List<String> lines = new ArrayList<>();
        StringBuilder line = new StringBuilder();
        for (String word : safe(font, text).split(" ")) {
            String candidate = line.length() == 0 ? word : line + " " + word;
            if (font.getStringWidth(candidate) / 1000 * size <= width || line.length() == 0) {
                line.setLength(0);
                line.append(candidate);
            } else {
                lines.add(line.toString());
                line.setLength(0);
                line.append(word);
            }
        }
        if (line.length() > 0) {
            lines.add(line.toString());
        }
        return lines;
    }

    /** Simple top-to-bottom text flow over A4 pages. */
    private final class Flow {
        private static final float MARGIN = 50f;
        private final PDDocument doc;
        private final float width = PDRectangle.A4.getWidth() - 2 * MARGIN;
        private PDPageContentStream cs;
        private float y;
        private float imageX = MARGIN;
        private float imageRowBottom;

        Flow(PDDocument doc) throws IOException {
            this.doc = doc;
            newPage();
        }

        private void newPage() throws IOException {
            if (cs != null) {
                cs.close();
            }
            PDPage page = new PDPage(PDRectangle.A4);
            doc.addPage(page);
            cs = new PDPageContentStream(doc, page);
            y = PDRectangle.A4.getHeight() - MARGIN;
            imageX = MARGIN;
        }

        private void need(float h) throws IOException {
            if (y - h < MARGIN) {
                newPage();
            }
        }

        void gap(float h) {
            y -= h;
        }

        void line(PDFont font, float size, Color c, String s) throws IOException {
            flushImages();
            need(size + 3);
            y -= size + 3;
            text(cs, font, size, c, MARGIN, y, s);
        }

        void paragraph(PDFont font, float size, Color c, String s) throws IOException {
            for (String l : wrap(font, size, s, width)) {
                line(font, size, c, l);
            }
        }

        void heading(String s) throws IOException {
            flushImages();
            gap(8);
            need(40);
            line(bold, 11, Color.BLACK, s);
            gap(2);
        }

        void keyValue(String key, String value) throws IOException {
            need(12);
            y -= 12;
            text(cs, regular, 9, GREY, MARGIN, y, key);
            text(cs, regular, 9, Color.BLACK, MARGIN + 150, y, value == null ? "" : value);
        }

        void bullet(Color c, String s) throws IOException {
            flushImages();
            List<String> lines = wrap(regular, 9, s, width - 12);
            for (int i = 0; i < lines.size(); i++) {
                need(12);
                y -= 12;
                if (i == 0) {
                    cs.setNonStrokingColor(c);
                    cs.addRect(MARGIN + 1, y + 2, 5, 5);
                    cs.fill();
                }
                text(cs, regular, 9, Color.BLACK, MARGIN + 12, y, lines.get(i));
            }
        }

        void verdictBox(Verdict v) throws IOException {
            need(30);
            y -= 26;
            cs.setNonStrokingColor(verdictColor(v));
            cs.addRect(MARGIN, y - 6, width, 26);
            cs.fill();
            text(cs, bold, 14, Color.WHITE, MARGIN + 8, y + 2,
                    Texts.verdictShort(v) + ":  " + Texts.verdict(v));
            y -= 8;
        }

        /** Two images per row, max 240 x 220 pt each, caption below. */
        void image(PDImageXObject img, String caption) throws IOException {
            float maxW = (width - 15) / 2;
            float maxH = 220f;
            float scale = Math.min(maxW / img.getWidth(), maxH / img.getHeight());
            float w = img.getWidth() * scale;
            float h = img.getHeight() * scale;
            if (imageX == MARGIN) {
                need(maxH + 20);
                imageRowBottom = y - maxH - 4;
            }
            cs.drawImage(img, imageX, imageRowBottom + (maxH - h), w, h);
            List<String> lines = wrap(regular, 7, caption, maxW);
            float cy = imageRowBottom - 8;
            for (String l : lines.subList(0, Math.min(2, lines.size()))) {
                text(cs, regular, 7, GREY, imageX, cy, l);
                cy -= 8;
            }
            if (imageX == MARGIN) {
                imageX = MARGIN + maxW + 15;
            } else {
                flushImages();
            }
        }

        /** Ends the current image row (if any) and moves the cursor below it, including captions. */
        private void flushImages() {
            imageX = MARGIN;
            if (imageRowBottom != 0) {
                y = imageRowBottom - 24;
                imageRowBottom = 0;
            }
        }

        void close() throws IOException {
            cs.close();
        }
    }
}

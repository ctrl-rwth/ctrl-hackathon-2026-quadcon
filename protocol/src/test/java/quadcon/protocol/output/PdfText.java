package quadcon.protocol.output;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.text.PDFTextStripper;
import org.apache.pdfbox.text.TextPosition;

/** Test helper: every character of a page with its position (top-left origin, baseline y). */
final class PdfText {

    record Glyph(float x, float y, String text) {
    }

    private PdfText() {
    }

    static List<Glyph> glyphs(PDDocument doc, int pageIndex) throws IOException {
        List<Glyph> out = new ArrayList<>();
        PDFTextStripper s = new PDFTextStripper() {
            @Override
            protected void processTextPosition(TextPosition t) {
                out.add(new Glyph(t.getXDirAdj(), t.getYDirAdj(), t.getUnicode()));
            }
        };
        s.setStartPage(pageIndex + 1);
        s.setEndPage(pageIndex + 1);
        s.getText(doc);
        return out;
    }

    /** Text of all glyphs with x in [x0, x1] and baseline within +/- tolerance of y, in x order. */
    static String at(List<Glyph> glyphs, float x0, float x1, float y, float tolerance) {
        StringBuilder sb = new StringBuilder();
        glyphs.stream()
                .filter(g -> g.x() >= x0 && g.x() <= x1 && Math.abs(g.y() - y) <= tolerance)
                .sorted((a, b) -> Float.compare(a.x(), b.x()))
                .forEach(g -> sb.append(g.text()));
        return sb.toString();
    }
}

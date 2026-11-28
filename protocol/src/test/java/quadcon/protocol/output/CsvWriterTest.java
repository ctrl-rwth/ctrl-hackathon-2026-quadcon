package quadcon.protocol.output;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.rules.LadderResult;

class CsvWriterTest {

    @TempDir
    Path dir;

    private final CsvWriter writer = new CsvWriter();

    @Test
    void escaping() {
        assertEquals("", CsvWriter.cell(null));
        assertEquals("abc", CsvWriter.cell("abc"));
        assertEquals("\"a;b\"", CsvWriter.cell("a;b"));
        assertEquals("\"say \"\"hi\"\"\"", CsvWriter.cell("say \"hi\""));
        assertEquals("\"a\nb\"", CsvWriter.cell("a\nb"));
        assertEquals("Prüfung überfällig", CsvWriter.cell("Prüfung überfällig"));
    }

    @Test
    void formulaInjectionIsNeutralised() {
        assertEquals("\"'=HYPERLINK(\"\"x\"\")\"", CsvWriter.cell("=HYPERLINK(\"x\")"));
        assertEquals("'+1", CsvWriter.cell("+1"));
        assertEquals("'-1", CsvWriter.cell("-1"));
        assertEquals("'@SUM(A1)", CsvWriter.cell("@SUM(A1)"));
        assertEquals("\"'=1;2\"", CsvWriter.cell("=1;2"));
    }

    @Test
    void structureOfOutput() {
        LadderResult r = OutputTestData.result(Verdict.NOT_OK);
        String csv = writer.toCsv(List.of(r));
        assertTrue(csv.startsWith("﻿ladder_id;inspected_at;"));
        String[] lines = csv.substring(1).split("\r\n");
        // header + items + issues + result row
        assertEquals(1 + CheckItem.values().length + r.issues().size() + 1, lines.length);
        for (String line : lines) {
            assertEquals(CsvWriter.HEADER.size() - 1, countSeparators(line), line);
        }
        assertTrue(lines[lines.length - 1].startsWith("LE734255;"));
        assertTrue(lines[lines.length - 1].contains(";K8;Kontrollergebnis;Leiter sofort aussondern"));
        assertTrue(lines[lines.length - 1].endsWith(";NOT_OK"));
    }

    @Test
    void numbersUseDecimalComma() {
        String csv = writer.toCsv(List.of(OutputTestData.result(Verdict.OK)));
        assertTrue(csv.contains(";0,95;"), csv);
    }

    @Test
    void writesFileWithBomAndUtf8() throws IOException {
        Path out = dir.resolve("sub/protocol.csv");
        writer.write(List.of(OutputTestData.result(Verdict.PLEASE_CHECK)), out);
        byte[] bytes = Files.readAllBytes(out);
        assertEquals((byte) 0xEF, bytes[0]);
        assertEquals((byte) 0xBB, bytes[1]);
        assertEquals((byte) 0xBF, bytes[2]);
        String text = new String(bytes, StandardCharsets.UTF_8);
        assertTrue(text.contains("Leiter-/Trittfüße/Rollen"));
        try (var files = Files.list(out.getParent())) {
            assertEquals(1, files.count(), "no temp files left behind");
        }
    }

    @Test
    void emptyRunGivesHeaderOnly() {
        assertEquals("﻿" + String.join(";", CsvWriter.HEADER) + "\r\n", writer.toCsv(List.of()));
    }

    /** Counts separators outside quotes. */
    private static int countSeparators(String line) {
        int n = 0;
        boolean quoted = false;
        for (char c : line.toCharArray()) {
            if (c == '"') {
                quoted = !quoted;
            } else if (c == ';' && !quoted) {
                n++;
            }
        }
        return n;
    }
}

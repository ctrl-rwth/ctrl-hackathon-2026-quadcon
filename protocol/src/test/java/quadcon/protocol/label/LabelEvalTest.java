package quadcon.protocol.label;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class LabelEvalTest {

    @TempDir
    Path dir;

    private Path truth() throws IOException {
        return Files.writeString(dir.resolve("truth.json"), """
                {"reference_date": "2026-11-28", "photos": {
                  "a.jpg": {"rungs": 18, "article_number": "1042.018", "ladder_id": ["LE1", null],
                            "inspection": ["EMPTY"]},
                  "b.jpg": {"inspection": ["UNKNOWN"], "manufacturer": "euroline"},
                  "c.jpg": {"inspection": ["OVERDUE"]}
                }}
                """);
    }

    private void ladder(String name, String label) throws IOException {
        Files.createDirectories(dir.resolve("json"));
        Files.write(dir.resolve("json/p.png"), new byte[] {1});
        Files.writeString(dir.resolve("json/" + name + ".json"),
                "{\"schema_version\": 1, \"label\": {\"photo\": \"p.png\", " + label + "}}");
    }

    @Test
    void countsOutcomesAndDangerousErrors() throws IOException {
        ladder("a", "\"present\": true, \"readable\": true, \"confidence\": 0.9, \"rungs\": 19, "
                + "\"article_number\": \"1042.018\", \"inspection_grid_empty\": true");
        // b: label invented a valid date where nothing is legible -> dangerous
        ladder("b", "\"present\": true, \"readable\": true, \"confidence\": 0.9, \"manufacturer\": \"euroline\", "
                + "\"inspection_grid_empty\": false, \"next_inspection_year\": 2027, \"next_inspection_month\": 5");
        // c: missing file -> UNKNOWN instead of OVERDUE (safe, but wrong)

        LabelEval.Report r = LabelEval.evaluate(truth(), dir.resolve("json"), 0.8);
        assertEquals(0, r.correct("rungs"));
        assertEquals(1, r.correct("article_number"));
        assertEquals(1, r.correct("ladder_id"), "null allowed");
        assertEquals(1, r.correct("inspection")); // only a
        assertEquals(3, r.total("inspection"));
        assertEquals(1, r.correct("manufacturer"));
        assertEquals(1, r.dangerous());
        assertTrue(r.lines().stream().anyMatch(l -> l.contains("GEFÄHRLICH")));
    }

    @Test
    void badArgumentsGiveMessageNotCrash() {
        var out = new java.io.PrintStream(new java.io.ByteArrayOutputStream());
        var errBytes = new java.io.ByteArrayOutputStream();
        var err = new java.io.PrintStream(errBytes, true, java.nio.charset.StandardCharsets.UTF_8);
        assertEquals(1, LabelEval.run(new String[] {"--min-confidence", "abc"}, out, err));
        assertEquals(1, LabelEval.run(new String[] {"--min-confidence"}, out, err));
        assertEquals(1, LabelEval.run(new String[] {"--bogus"}, out, err));
        assertEquals(1, LabelEval.run(new String[] {"--truth", "x"}, out, err));
        String messages = errBytes.toString(java.nio.charset.StandardCharsets.UTF_8);
        assertTrue(messages.contains("erwartet eine Zahl"), messages);
        assertTrue(messages.contains("braucht einen Wert"), messages);
    }

    @Test
    void outcomeCategories() {
        var exp = com.google.gson.JsonParser.parseString("\"X1\"");
        assertEquals(LabelEval.Outcome.RICHTIG, LabelEval.compare("ladder_id", exp, "x 1"));
        assertEquals(LabelEval.Outcome.FALSCH, LabelEval.compare("ladder_id", exp, "X2"));
        assertEquals(LabelEval.Outcome.FEHLT, LabelEval.compare("ladder_id", exp, null));
        assertEquals(LabelEval.Outcome.ERFUNDEN,
                LabelEval.compare("ladder_id", com.google.gson.JsonParser.parseString("null"), "X1"));
        assertEquals(LabelEval.Outcome.RICHTIG,
                LabelEval.compare("length_m", com.google.gson.JsonParser.parseString("2.5"), "2.50"));
    }
}

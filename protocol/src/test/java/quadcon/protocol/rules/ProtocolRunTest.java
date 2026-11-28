package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import quadcon.protocol.model.Verdict;

class ProtocolRunTest {

    @TempDir
    Path dir;

    private Path file(String name, String barcode) throws IOException {
        String id = barcode == null ? "null" : "\"" + barcode + "\"";
        return Files.writeString(dir.resolve(name), """
                {"schema_version": 1,
                 "label": {"present": true, "readable": true, "confidence": 0.9, "ladder_id_barcode": %s}}
                """.formatted(id));
    }

    @Test
    void everyFileGivesOneResultInFileOrder() throws IOException {
        List<Path> files = List.of(file("b.json", "LE2"), file("a.json", "LE1"), file("c.json", "LE3"));
        List<LadderResult> results = new ProtocolRun(TestData.CONFIG).run(files);
        assertEquals(List.of("LE1", "LE2", "LE3"), results.stream().map(LadderResult::ladderId).toList());
    }

    @Test
    void unidentifiedAreNumberedAndNeverOk() throws IOException {
        List<Path> files = List.of(file("1.json", null), file("2.json", "LE5"), file("3.json", null));
        List<LadderResult> r = new ProtocolRun(TestData.CONFIG).run(files);
        assertEquals("UNIDENTIFIED-1", r.get(0).ladderId());
        assertEquals("LE5", r.get(1).ladderId());
        assertEquals("UNIDENTIFIED-2", r.get(2).ladderId());
        assertEquals(Verdict.PLEASE_CHECK, r.get(0).verdict());
        assertTrue(r.get(0).issues().stream().anyMatch(i -> i.contains("keine eindeutige Leiter-ID")));
    }

    @Test
    void duplicateIdsAreKeptSeparateAndFlagged() throws IOException {
        List<Path> files = List.of(file("1.json", "LE7"), file("2.json", "LE7"), file("3.json", "LE7"));
        List<LadderResult> r = new ProtocolRun(TestData.CONFIG).run(files);
        assertEquals(List.of("LE7", "LE7#2", "LE7#3"), r.stream().map(LadderResult::ladderId).toList());
        for (LadderResult x : r) {
            assertTrue(x.issues().stream().anyMatch(i -> i.contains("kommt in 3 Dateien vor")), x.issues().toString());
            assertTrue(x.verdict() != Verdict.OK);
        }
    }

    @Test
    void brokenFileStillGivesAResult() throws IOException {
        Path broken = Files.writeString(dir.resolve("x.json"), "{ nope");
        List<LadderResult> r = new ProtocolRun(TestData.CONFIG).run(List.of(broken));
        assertEquals(1, r.size());
        assertEquals(Verdict.PLEASE_CHECK, r.get(0).verdict());
    }
}

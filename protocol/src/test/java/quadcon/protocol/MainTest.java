package quadcon.protocol;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** End-to-end: runs the CLI on protocol/examples like the robot pipeline would. */
class MainTest {

    private static final Path EXAMPLES = Path.of("examples");

    @TempDir
    Path out;

    private final ByteArrayOutputStream stdout = new ByteArrayOutputStream();
    private final ByteArrayOutputStream stderr = new ByteArrayOutputStream();

    private int run(Map<String, String> env, String... args) {
        return Main.run(args, env,
                new PrintStream(stdout, true, StandardCharsets.UTF_8),
                new PrintStream(stderr, true, StandardCharsets.UTF_8));
    }

    /** ladder_id -> verdict, read from the K8 rows of the CSV. */
    private Map<String, String> verdicts(Path csv) throws IOException {
        Map<String, String> v = new LinkedHashMap<>();
        for (String line : Files.readString(csv, StandardCharsets.UTF_8).split("\r\n")) {
            if (line.contains(";K8;")) {
                String[] cells = line.split(";");
                v.put(cells[0], cells[cells.length - 1]);
            }
        }
        return v;
    }

    @Test
    void everyCourseStateGetsTheExpectedVerdict() throws IOException {
        int code = run(Map.of(), "--input", EXAMPLES.toString(), "--output", out.toString(),
                "--today", "2026-11-28", "--location", "Testparcours");
        assertEquals(Main.EXIT_OK, code, stderr.toString(StandardCharsets.UTF_8));

        Map<String, String> v = verdicts(out.resolve("protocol.csv"));
        assertEquals(Map.of(
                "LE100001", "OK",            // 01 checked, everything fine
                "LE100002", "NOT_OK",        // 02 overdue
                "LE100003", "NOT_OK",        // 03 empty inspection grid
                "UNIDENTIFIED-1", "PLEASE_CHECK", // 04 dirty label, no ID
                "LE100005", "NOT_OK",        // 05 loose spreader
                "LE100006", "NOT_OK",        // 06 too steep
                "LE100007", "NOT_OK",        // 07 too flat
                "LE100008", "NOT_OK",        // 08 on a pallet
                "UNIDENTIFIED-2", "PLEASE_CHECK" // 09 broken JSON
        ), v);

        try (var pdfs = Files.list(out.resolve("pdf"))) {
            List<String> names = pdfs.map(p -> p.getFileName().toString()).sorted().toList();
            assertEquals(9, names.size(), names.toString());
            assertEquals("01_LE100001.pdf", names.get(0));
            assertEquals("09_UNIDENTIFIED-2.pdf", names.get(8));
        }
        String console = stdout.toString(StandardCharsets.UTF_8);
        assertTrue(console.contains("9 Leitern: 1 OK, 6 NICHT OK, 2 BITTE PRÜFEN"), console);
    }

    @Test
    void noPdfOption() throws IOException {
        int code = run(Map.of(), "--input", EXAMPLES.resolve("01_stepladder_ok.json").toString(),
                "--output", out.toString(), "--today", "2026-11-28", "--no-pdf");
        assertEquals(Main.EXIT_OK, code);
        assertTrue(Files.exists(out.resolve("protocol.csv")));
        assertTrue(Files.notExists(out.resolve("pdf")));
    }

    @Test
    void telegramWithoutEnvironmentKeepsProtocolAndReturns3() {
        int code = run(Map.of(), "--input", EXAMPLES.resolve("01_stepladder_ok.json").toString(),
                "--output", out.toString(), "--today", "2026-11-28", "--no-pdf", "--telegram");
        assertEquals(Main.EXIT_TELEGRAM, code);
        assertTrue(Files.exists(out.resolve("protocol.csv")));
        assertTrue(stderr.toString(StandardCharsets.UTF_8).contains("TELEGRAM_BOT_TOKEN ist nicht gesetzt"));
    }

    @Test
    void usageErrors() {
        assertEquals(Main.EXIT_FATAL, run(Map.of()));
        assertEquals(Main.EXIT_FATAL, run(Map.of(), "--input"));
        assertEquals(Main.EXIT_FATAL, run(Map.of(), "--input", "x", "--output", "y", "--bogus"));
        assertEquals(Main.EXIT_FATAL, run(Map.of(), "--input", "x", "--output", "y", "--today", "28.11.2026"));
        assertEquals(Main.EXIT_FATAL, run(Map.of(), "--input", "x", "--output", "y", "--min-confidence", "0"));
        assertEquals(Main.EXIT_FATAL, run(Map.of(), "--input", "x", "--output", "y", "--min-confidence", "abc"));
        assertEquals(Main.EXIT_OK, run(Map.of(), "--help"));
    }

    @Test
    void missingOrEmptyInput() throws IOException {
        assertEquals(Main.EXIT_FATAL, run(Map.of(), "--input", out.resolve("nope").toString(), "--output", out.toString()));
        Path empty = Files.createDirectory(out.resolve("empty"));
        assertEquals(Main.EXIT_FATAL, run(Map.of(), "--input", empty.toString(), "--output", out.toString()));
        assertTrue(stderr.toString(StandardCharsets.UTF_8).contains("keine .json-Dateien"));
    }
}

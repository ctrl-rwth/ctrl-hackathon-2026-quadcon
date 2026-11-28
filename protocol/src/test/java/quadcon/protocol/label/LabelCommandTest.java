package quadcon.protocol.label;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class LabelCommandTest {

    @TempDir
    Path dir;

    private final ByteArrayOutputStream stdout = new ByteArrayOutputStream();
    private final ByteArrayOutputStream stderr = new ByteArrayOutputStream();

    /** Never writes learned models into the working directory. */
    private int run(Map<String, String> env, LabelTestData.FakeClient client, String... args) {
        String[] all = java.util.Arrays.copyOf(args, args.length + 2);
        all[args.length] = "--learned";
        all[args.length + 1] = dir.resolve("learned.json").toString();
        return runRaw(env, client, args.length == 0 || args[0].equals("--help") ? args : all);
    }

    private int runRaw(Map<String, String> env, LabelTestData.FakeClient client, String... args) {
        return LabelCommand.run(args, env,
                new PrintStream(stdout, true, StandardCharsets.UTF_8),
                new PrintStream(stderr, true, StandardCharsets.UTF_8),
                key -> {
                    assertEquals("sk-test", key);
                    return client;
                });
    }

    private Path photos(int n) throws IOException {
        Path p = Files.createDirectories(dir.resolve("photos"));
        for (int i = 1; i <= n; i++) {
            LabelTestData.writePng(LabelTestData.labelImage("LE" + i, null), p.resolve("ladder_" + i + ".png"));
        }
        return p;
    }

    @Test
    void writesOneJsonPerPhoto() throws IOException {
        var client = new LabelTestData.FakeClient();
        for (int i = 0; i < 4; i++) {
            client.add(LabelTestData.response(LabelTestData.answer()));
        }
        int code = run(Map.of("OPENAI_API_KEY", "sk-test"), client,
                "--photos", photos(2).toString(), "--output", dir.resolve("out").toString(), "--no-locate", "--runs", "2");
        assertEquals(0, code, stderr.toString(StandardCharsets.UTF_8));
        assertTrue(Files.exists(dir.resolve("out/ladder_1.json")));
        assertTrue(Files.exists(dir.resolve("out/ladder_2.json")));
        assertEquals(4, client.requests.size());
        assertTrue(stdout.toString(StandardCharsets.UTF_8).contains("Tokens: 4800 Eingabe, 600 Ausgabe"));
    }

    @Test
    void locateIsOnByDefault() throws IOException {
        var client = new LabelTestData.FakeClient()
                .add(LabelTestData.response(LabelTestData.regions(new double[] {0.1, 0.1, 0.5, 0.3}, null)))
                .add(LabelTestData.response(LabelTestData.answer()))
                .add(LabelTestData.response(LabelTestData.answer()));
        int code = run(Map.of("OPENAI_API_KEY", "sk-test"), client,
                "--photos", photos(1).toString(), "--output", dir.resolve("out").toString(), "--runs", "2");
        assertEquals(0, code, stderr.toString(StandardCharsets.UTF_8));
        assertEquals(3, client.requests.size());
        assertTrue(client.requests.get(0).contains("label_regions"));
    }

    @Test
    void missingKeyIsFatal() throws IOException {
        int code = run(Map.of(), new LabelTestData.FakeClient(),
                "--photos", photos(1).toString(), "--output", dir.resolve("out").toString());
        assertEquals(1, code);
        assertTrue(stderr.toString(StandardCharsets.UTF_8).contains("OPENAI_API_KEY"));
    }

    @Test
    void noVlmNeedsNoKey() throws IOException {
        int code = run(Map.of(), new LabelTestData.FakeClient(),
                "--photos", photos(1).toString(), "--output", dir.resolve("out").toString(), "--no-vlm");
        assertEquals(0, code, stderr.toString(StandardCharsets.UTF_8));
        String json = Files.readString(dir.resolve("out/ladder_1.json"));
        assertTrue(json.contains("\"ladder_id_barcode\": \"LE1\""), json);
    }

    @Test
    void costGuardStopsLargeRuns() throws IOException {
        var client = new LabelTestData.FakeClient();
        int code = run(Map.of("OPENAI_API_KEY", "sk-test"), client,
                "--photos", photos(3).toString(), "--output", dir.resolve("out").toString(), "--max-photos", "2");
        assertEquals(1, code);
        assertTrue(client.requests.isEmpty(), "no API call when the guard triggers");
    }

    @Test
    void failedApiCallsGiveExit2ButStillWriteJson() throws IOException {
        var client = new LabelTestData.FakeClient().add(new IOException("down")).add(new IOException("down"));
        int code = run(Map.of("OPENAI_API_KEY", "sk-test"), client,
                "--photos", photos(1).toString(), "--output", dir.resolve("out").toString(), "--no-locate", "--runs", "2");
        assertEquals(2, code);
        assertTrue(Files.exists(dir.resolve("out/ladder_1.json")));
    }

    @Test
    void defaultsAreThreeRunsWithGpt55() throws IOException {
        var client = new LabelTestData.FakeClient();
        for (int i = 0; i < 3; i++) {
            client.add(LabelTestData.response(LabelTestData.answer()));
        }
        int code = run(Map.of("OPENAI_API_KEY", "sk-test"), client,
                "--photos", photos(1).toString(), "--output", dir.resolve("out").toString(), "--no-locate");
        assertEquals(0, code, stderr.toString(StandardCharsets.UTF_8));
        assertEquals(3, client.requests.size());
        assertTrue(client.requests.get(0).contains("\"model\":\"gpt-5.5\""), client.requests.get(0));
        String out = stdout.toString(StandardCharsets.UTF_8);
        assertTrue(out.contains("Katalog: VERIFIED Layher 1043.010"), out);
    }

    @Test
    void unknownModelIsLearnedIntoTheGivenFile() throws IOException {
        var client = new LabelTestData.FakeClient();
        for (int i = 0; i < 3; i++) {
            var a = LabelTestData.answer();
            a.addProperty("manufacturer", "Hymer");
            a.addProperty("article_number", "6007");
            client.add(LabelTestData.response(a));
        }
        int code = run(Map.of("OPENAI_API_KEY", "sk-test"), client,
                "--photos", photos(1).toString(), "--output", dir.resolve("out").toString(), "--no-locate");
        assertEquals(0, code, stderr.toString(StandardCharsets.UTF_8));
        String learned = Files.readString(dir.resolve("learned.json"));
        assertTrue(learned.contains("\"article_number\": \"6007\""), learned);
        assertTrue(learned.contains("LEARNED"), learned);
        assertTrue(stdout.toString(StandardCharsets.UTF_8).contains("neu gelernt"));
    }

    @Test
    void noLearnWritesNothing() throws IOException {
        var client = new LabelTestData.FakeClient();
        for (int i = 0; i < 3; i++) {
            var a = LabelTestData.answer();
            a.addProperty("manufacturer", "Hymer");
            a.addProperty("article_number", "6007");
            client.add(LabelTestData.response(a));
        }
        int code = run(Map.of("OPENAI_API_KEY", "sk-test"), client,
                "--photos", photos(1).toString(), "--output", dir.resolve("out").toString(), "--no-locate", "--no-learn");
        assertEquals(0, code, stderr.toString(StandardCharsets.UTF_8));
        assertTrue(Files.notExists(dir.resolve("learned.json")));
    }

    @Test
    void badOptions() {
        var c = new LabelTestData.FakeClient();
        assertEquals(1, run(Map.of(), c));
        assertEquals(1, run(Map.of(), c, "--photos", "x", "--output", "y", "--runs", "5"));
        assertEquals(1, run(Map.of(), c, "--photos", "x", "--output", "y", "--bogus"));
        assertEquals(0, run(Map.of(), c, "--help"));
    }
}

package quadcon.protocol.output;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.LocalDate;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.rules.LadderResult;

class TelegramNotifierTest {

    private static final LocalDate DATE = LocalDate.of(2026, 11, 28);

    @TempDir
    Path dir;

    /** Records every request; answers from a queue (default 200). */
    private static final class FakeSender implements TelegramNotifier.Sender {
        final List<String> methods = new ArrayList<>();
        final List<String> bodies = new ArrayList<>();
        final Deque<Object> answers = new ArrayDeque<>();

        @Override
        public TelegramNotifier.Response post(String method, String contentType, byte[] body) throws IOException {
            assertTrue(contentType.startsWith("multipart/form-data; boundary="));
            methods.add(method);
            bodies.add(new String(body, StandardCharsets.UTF_8));
            Object a = answers.poll();
            if (a instanceof IOException e) {
                throw e;
            }
            if (a instanceof TelegramNotifier.Response r) {
                return r;
            }
            return new TelegramNotifier.Response(200, "{\"ok\":true}");
        }
    }

    private FakeSender sender;
    private final List<Duration> sleeps = new ArrayList<>();
    private TelegramNotifier notifier;
    private Path photo;
    private Path pdf;

    @BeforeEach
    void setUp() throws IOException {
        sender = new FakeSender();
        notifier = new TelegramNotifier(sender, "4711", sleeps::add);
        photo = Files.write(dir.resolve("p.jpg"), new byte[] {1, 2, 3});
        pdf = Files.write(dir.resolve("01_LE734255.pdf"), new byte[] {4});
    }

    private List<String> notifyOne(Verdict v) {
        return notifier.notify(List.of(OutputTestData.result(v, photo)), List.of(pdf), DATE);
    }

    @Test
    void okLadderGetsVerdictPdfPhotoAndSummary() {
        List<String> errors = notifyOne(Verdict.OK);
        assertTrue(errors.isEmpty(), errors.toString());
        assertEquals(List.of("sendDocument", "sendPhoto", "sendMessage"), sender.methods);
        String first = sender.bodies.get(0);
        assertTrue(first.contains("✅ OK – Leiter LE734255"), first);
        assertTrue(first.contains("Kein Mangel erkannt"), first);
        assertTrue(first.contains("application/pdf"), first);
        assertTrue(first.contains("name=\"chat_id\"\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n4711"));
        assertTrue(sender.bodies.get(2).contains("1 OK"));
    }

    @Test
    void csvIsNeverSent() {
        notifyOne(Verdict.NOT_OK);
        for (String body : sender.bodies) {
            assertFalse(body.contains("text/csv"), "CSV is internal");
        }
    }

    @Test
    void notOkLadderGetsPdfPhotosAndSummary() {
        List<String> errors = notifyOne(Verdict.NOT_OK);
        assertTrue(errors.isEmpty(), errors.toString());
        // all photos are the same file here -> one photo
        assertEquals(List.of("sendDocument", "sendPhoto", "sendMessage"), sender.methods);
        String first = sender.bodies.get(0);
        assertTrue(first.contains("NICHT OK – Leiter LE734255"), first);
        assertTrue(first.contains("Spreizgurt lose"), first);
        assertTrue(sender.bodies.get(1).contains("image/jpeg"));
    }

    @Test
    void photoLimitsPerVerdict() {
        assertEquals(1, TelegramNotifier.maxPhotos(Verdict.OK));
        assertEquals(2, TelegramNotifier.maxPhotos(Verdict.PLEASE_CHECK));
        assertEquals(3, TelegramNotifier.maxPhotos(Verdict.NOT_OK));
    }

    @Test
    void missingPdfFallsBackToMessage() {
        List<Path> pdfs = new ArrayList<>();
        pdfs.add(null);
        notifier.notify(List.of(OutputTestData.result(Verdict.PLEASE_CHECK, photo)), pdfs, DATE);
        assertEquals("sendMessage", sender.methods.get(0));
        assertTrue(sender.bodies.get(0).contains("PDF konnte nicht erstellt werden"));
    }

    @Test
    void retriesOnRateLimitWithRetryAfter() {
        sender.answers.add(new TelegramNotifier.Response(429, "{\"ok\":false,\"parameters\":{\"retry_after\":5}}"));
        List<String> errors = notifyOne(Verdict.OK);
        assertTrue(errors.isEmpty(), errors.toString());
        assertEquals(List.of("sendDocument", "sendDocument", "sendPhoto", "sendMessage"), sender.methods);
        assertEquals(List.of(Duration.ofSeconds(5)), sleeps);
    }

    @Test
    void persistentServerErrorIsReportedNotThrown() {
        sender.answers.add(new TelegramNotifier.Response(502, "bad gateway"));
        sender.answers.add(new TelegramNotifier.Response(502, "bad gateway"));
        List<String> errors = notifyOne(Verdict.OK);
        assertEquals(1, errors.size());
        assertTrue(errors.get(0).contains("502"));
        assertEquals("sendMessage", sender.methods.get(sender.methods.size() - 1), "summary still sent");
    }

    @Test
    void clientErrorIsNotRetried() {
        sender.answers.add(new TelegramNotifier.Response(400, "{\"description\":\"chat not found\"}"));
        List<String> errors = notifyOne(Verdict.OK);
        assertEquals(List.of("sendDocument", "sendPhoto", "sendMessage"), sender.methods);
        assertTrue(errors.get(0).contains("chat not found"));
    }

    @Test
    void networkErrorIsRetriedThenReported() {
        sender.answers.add(new IOException("ConnectException"));
        sender.answers.add(new IOException("ConnectException"));
        List<String> errors = notifyOne(Verdict.OK);
        assertEquals(List.of("sendDocument", "sendDocument", "sendPhoto", "sendMessage"), sender.methods);
        assertTrue(errors.get(0).contains("Netzwerkfehler"));
    }

    @Test
    void missingPhotoIsReported() {
        List<String> errors = notifier.notify(
                List.of(OutputTestData.result(Verdict.NOT_OK, dir.resolve("gone.jpg"))), List.of(pdf), DATE);
        assertTrue(errors.stream().anyMatch(e -> e.contains("gone.jpg")), errors.toString());
        assertEquals("sendMessage", sender.methods.get(sender.methods.size() - 1));
    }

    @Test
    void environment() {
        List<String> problems = new ArrayList<>();
        assertNull(TelegramNotifier.fromEnvironment(Map.of(), problems));
        assertEquals(2, problems.size());
        problems.clear();
        assertNotNull(TelegramNotifier.fromEnvironment(
                Map.of("TELEGRAM_BOT_TOKEN", "123:abc", "TELEGRAM_CHAT_ID", "42"), problems));
        assertTrue(problems.isEmpty());
    }

    @Test
    void invalidTokenDoesNotLeak() {
        var s = new TelegramNotifier.HttpSender("12 3:SECRET with spaces");
        try {
            s.post("sendMessage", "text/plain", new byte[0]);
        } catch (IOException e) {
            assertFalse(e.getMessage().contains("SECRET"), e.getMessage());
            return;
        }
        throw new AssertionError("expected IOException");
    }

    @Test
    void textsAreTruncated() {
        assertEquals("abc", TelegramNotifier.truncate("abc", 5));
        assertEquals("abcd…", TelegramNotifier.truncate("abcdefgh", 5));
        assertTrue(TelegramNotifier.ladderCaption(OutputTestData.result(Verdict.NOT_OK)).length()
                <= TelegramNotifier.MAX_CAPTION);
    }

    @Test
    void summaryCountsVerdicts() {
        String s = TelegramNotifier.summary(List.of(OutputTestData.result(Verdict.OK),
                OutputTestData.result(Verdict.NOT_OK), OutputTestData.result(Verdict.PLEASE_CHECK)), DATE);
        assertTrue(s.contains("28.11.2026: 3 Leitern"), s);
        assertTrue(s.contains("1 OK"), s);
        assertTrue(s.contains("1 NICHT OK"), s);
        assertTrue(s.contains("1 BITTE PRÜFEN"), s);
        assertTrue(s.contains("(3.2 Funktionsfähigkeit)"), s);
    }
}

package quadcon.protocol.output;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Deque;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import javax.imageio.ImageIO;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.rules.LadderResult;

class TelegramNotifierTest {

    private static final LocalDate DATE = LocalDate.of(2026, 11, 28);
    private static final OffsetDateTime NOW = OffsetDateTime.of(2026, 11, 28, 14, 32, 0, 0, ZoneOffset.ofHours(1));

    @TempDir
    Path dir;

    /** Records every request; answers from a queue (default 200). */
    private static final class FakeSender implements TelegramNotifier.Sender {
        final List<String> methods = Collections.synchronizedList(new ArrayList<>());
        final List<String> bodies = Collections.synchronizedList(new ArrayList<>());
        final Deque<Object> answers = new ArrayDeque<>();

        @Override
        public TelegramNotifier.Response post(String method, String contentType, byte[] body) throws IOException {
            assertTrue(contentType.startsWith("multipart/form-data; boundary="));
            methods.add(method);
            bodies.add(new String(body, StandardCharsets.ISO_8859_1));
            Object a;
            synchronized (answers) {
                a = answers.poll();
            }
            if (a instanceof IOException e) {
                throw e;
            }
            if (a instanceof TelegramNotifier.Response r) {
                return r;
            }
            return new TelegramNotifier.Response(200, "{\"ok\":true}");
        }

        String text(int i) {
            return new String(bodies.get(i).getBytes(StandardCharsets.ISO_8859_1), StandardCharsets.UTF_8);
        }
    }

    private FakeSender sender;
    private final List<Duration> sleeps = new ArrayList<>();
    private final List<String> log = Collections.synchronizedList(new ArrayList<>());
    private TelegramNotifier notifier;
    private Path photo;
    private Path pdf;

    @BeforeEach
    void setUp() throws IOException {
        sender = new FakeSender();
        notifier = new TelegramNotifier(sender, "4711", sleeps::add, log::add);
        photo = dir.resolve("p.jpg");
        ImageIO.write(new BufferedImage(40, 30, BufferedImage.TYPE_INT_RGB), "jpg", photo.toFile());
        pdf = Files.write(dir.resolve("01_LE734255.pdf"), "%PDF-1.4 test".getBytes(StandardCharsets.US_ASCII));
    }

    @AfterEach
    void tearDown() {
        notifier.close();
    }

    private List<String> sendOne(Verdict v) {
        notifier.notifyLadder(OutputTestData.result(v, photo), pdf, "Halle 2");
        return notifier.errors();
    }

    @Test
    void orderIsTextThenPdfThenPhotos() {
        List<String> errors = sendOne(Verdict.NOT_OK);
        assertTrue(errors.isEmpty(), errors.toString());
        // all photos of the test result are the same file -> one photo
        assertEquals(List.of("sendMessage", "sendDocument", "sendPhoto"), sender.methods);
        assertTrue(sender.text(0).contains("name=\"parse_mode\"\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\nHTML"));
        assertTrue(sender.text(0).contains("name=\"chat_id\"\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n4711"));
        assertTrue(sender.text(1).contains("application/pdf"));
        assertTrue(sender.text(1).contains("Prüfprotokoll Leiter <b>LE734255</b>"));
        assertTrue(sender.text(2).contains("image/jpeg"));
    }

    @Test
    void notOkMessageHasTheAgreedFormat() {
        String m = TelegramNotifier.message(OutputTestData.result(Verdict.NOT_OK, photo), "Halle 2", NOW);
        assertTrue(m.startsWith("Pleasant Day Boss"), m);
        assertTrue(m.contains("❌ <b>Leiterprüfung: NOT OK</b>\nLeiter: LE734255\nOrt: Halle 2\nZeitpunkt: 28.11.2026, 10:00"), m);
        assertTrue(m.contains("<b>Festgestellte Mängel:</b>\n• 3.2 Spreizsicherung: Funktionsfähigkeit – Spreizgurt lose; nicht gespannt"), m);
        assertTrue(m.contains("Die Leiter sollte bis zur Freigabe nicht benutzt werden.\nPrüfprotokoll (PDF) und Fotos folgen."), m);
        assertFalse(m.contains("Bitte manuell prüfen"), m);
    }

    @Test
    void taggedLadderSaysAlreadyOutOfService() {
        String m = TelegramNotifier.message(OutputTestData.tagged(photo), "Halle 2", NOW);
        assertTrue(m.contains("🚫 <b>Leiterprüfung: NOT OK – bereits gesperrt</b>\nLeiter: LE734255"), m);
        assertTrue(m.contains("<b>„Nicht benutzen“-Schild</b> gekennzeichnet (Konfidenz 0,83)."), m);
        assertTrue(m.contains("<b>nicht weiter auf Schäden geprüft</b>"), m);
        assertFalse(m.contains("Außerdem festgestellt"), "the tag is not repeated as another defect: " + m);
        assertFalse(m.contains("Bitte manuell prüfen"), m);
        String s = TelegramNotifier.summary(List.of(OutputTestData.tagged(photo), OutputTestData.result(Verdict.OK)), DATE);
        assertTrue(s.contains("❌ 1 NOT OK   (davon 🚫 1 bereits gesperrt)"), s);
        assertTrue(s.contains("🚫 LE734255 (A1 Keine Sperrkennzeichnung"), s);
    }

    @Test
    void pleaseCheckListsUnsurePointsAndAsksForManualCheck() {
        String m = TelegramNotifier.message(OutputTestData.result(Verdict.PLEASE_CHECK, photo), null, NOW);
        assertTrue(m.contains("⚠️ <b>Leiterprüfung: PLEASE CHECK</b>"), m);
        assertTrue(m.contains("Ort: nicht angegeben"), m);
        assertTrue(m.contains("<b>Unsichere Punkte:</b>\n• 4.5"), m);
        assertTrue(m.contains("per Kamera kaum beurteilbar"), m);
        assertTrue(m.contains("<b>Bitte manuell prüfen.</b>"), m);
        assertFalse(m.contains("nicht benutzt werden"), m);
    }

    @Test
    void okIsAShortConfirmation() {
        String m = TelegramNotifier.message(OutputTestData.result(Verdict.OK, photo), "Halle 3", NOW);
        assertTrue(m.contains("✅ <b>Leiterprüfung: OK</b>"), m);
        assertTrue(m.contains("Keine Mängel festgestellt."), m);
        assertFalse(m.contains("nicht benutzt werden"), m);
        assertFalse(m.contains("manuell"), m);
    }

    @Test
    void dynamicTextIsHtmlEscaped() {
        assertEquals("a &lt;b&gt; &amp; c", TelegramNotifier.html("a <b> & c"));
        String m = TelegramNotifier.message(OutputTestData.result(Verdict.NOT_OK, photo), "Halle <2> & Co", NOW);
        assertTrue(m.contains("Ort: Halle &lt;2&gt; &amp; Co"), m);
        assertFalse(m.contains("<2>"), m);
    }

    @Test
    void missingInspectionTimeUsesNow() {
        LadderResult r = OutputTestData.result(Verdict.OK, photo);
        LadderResult noTime = new LadderResult(r.ladderId(), r.sourceFile(), null, r.referenceDate(), r.profile(),
                r.label(), r.nextInspection(), r.overviewPhoto(), r.items(), r.verdict(), r.reasons(), r.openItems(),
                r.issues(), r.labelDataTrusted());
        assertTrue(TelegramNotifier.message(noTime, "x", NOW).contains("Zeitpunkt: 28.11.2026, 14:32"));
    }

    @Test
    void sendingDoesNotBlockTheCaller() throws Exception {
        CountDownLatch release = new CountDownLatch(1);
        TelegramNotifier.Sender slow = (method, type, body) -> {
            try {
                release.await(10, TimeUnit.SECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
            return new TelegramNotifier.Response(200, "{}");
        };
        try (TelegramNotifier n = new TelegramNotifier(slow, "1", d -> { }, s -> { })) {
            long t0 = System.nanoTime();
            CompletableFuture<Void> f = n.notifyLadderAsync(OutputTestData.result(Verdict.OK, photo), pdf, "Halle 2");
            assertTrue(System.nanoTime() - t0 < TimeUnit.MILLISECONDS.toNanos(500), "returns at once");
            assertFalse(f.isDone());
            release.countDown();
            assertTrue(n.awaitSent(Duration.ofSeconds(10)));
            assertTrue(f.isDone());
            assertTrue(n.errors().isEmpty());
        }
    }

    @Test
    void laddersStayInOrderWhenSentAsync() {
        notifier.notifyLadderAsync(OutputTestData.result(Verdict.NOT_OK, photo), pdf, "A");
        notifier.notifyLadderAsync(OutputTestData.result(Verdict.OK, photo), pdf, "B");
        assertTrue(notifier.awaitSent(Duration.ofSeconds(10)));
        assertEquals(List.of("sendMessage", "sendDocument", "sendPhoto", "sendMessage", "sendDocument", "sendPhoto"),
                sender.methods);
        assertTrue(sender.text(0).contains("NOT OK"));
        assertTrue(sender.text(3).contains("Leiterprüfung: OK"));
    }

    @Test
    void csvIsNeverSent() {
        sendOne(Verdict.NOT_OK);
        for (String body : sender.bodies) {
            assertFalse(body.contains("text/csv"), "CSV is internal");
        }
    }

    @Test
    void photoLimitsPerVerdict() {
        assertEquals(1, TelegramNotifier.maxPhotos(Verdict.OK));
        assertEquals(2, TelegramNotifier.maxPhotos(Verdict.PLEASE_CHECK));
        assertEquals(3, TelegramNotifier.maxPhotos(Verdict.NOT_OK));
    }

    @Test
    void missingPdfIsAnnouncedInsteadOfSent() {
        notifier.notifyLadder(OutputTestData.result(Verdict.PLEASE_CHECK, photo), null, "Halle 2");
        assertEquals(List.of("sendMessage", "sendMessage", "sendPhoto"), sender.methods);
        assertTrue(sender.text(1).contains("liegt kein Prüfprotokoll (PDF) vor"));
    }

    @Test
    void largePhotosAreShrunk() throws IOException {
        BufferedImage huge = new BufferedImage(6000, 4500, BufferedImage.TYPE_INT_RGB); // 10500 > 10000
        Path p = dir.resolve("huge.png");
        ImageIO.write(huge, "png", p.toFile());
        TelegramNotifier.Photo t = TelegramNotifier.photoForTelegram(Files.readAllBytes(p), "huge.png");
        assertEquals("image/jpeg", t.type());
        assertEquals("huge.jpg", t.name());
        BufferedImage back = ImageIO.read(new ByteArrayInputStream(t.data()));
        assertEquals(TelegramNotifier.SHRINK_LONG_SIDE, Math.max(back.getWidth(), back.getHeight()));

        TelegramNotifier.Photo small = TelegramNotifier.photoForTelegram(Files.readAllBytes(photo), "p.jpg");
        assertEquals(Files.size(photo), small.data().length, "small photos are sent unchanged");
    }

    @Test
    void retriesOnRateLimitWithRetryAfter() {
        sender.answers.add(new TelegramNotifier.Response(429, "{\"ok\":false,\"parameters\":{\"retry_after\":5}}"));
        List<String> errors = sendOne(Verdict.OK);
        assertTrue(errors.isEmpty(), errors.toString());
        assertEquals(List.of("sendMessage", "sendMessage", "sendDocument", "sendPhoto"), sender.methods);
        assertEquals(List.of(Duration.ofSeconds(5)), sleeps);
    }

    @Test
    void persistentServerErrorIsLoggedNotThrown() {
        sender.answers.add(new TelegramNotifier.Response(502, "bad gateway"));
        sender.answers.add(new TelegramNotifier.Response(502, "bad gateway"));
        List<String> errors = sendOne(Verdict.OK);
        assertEquals(1, errors.size());
        assertTrue(errors.get(0).contains("502"));
        assertEquals(errors, log, "every error is logged");
        assertEquals("sendPhoto", sender.methods.get(sender.methods.size() - 1), "PDF and photo still sent");
    }

    @Test
    void clientErrorIsNotRetried() {
        sender.answers.add(new TelegramNotifier.Response(400, "{\"description\":\"can't parse entities\"}"));
        List<String> errors = sendOne(Verdict.OK);
        assertEquals(List.of("sendMessage", "sendDocument", "sendPhoto"), sender.methods);
        assertTrue(errors.get(0).contains("can't parse entities"));
    }

    @Test
    void networkErrorIsRetriedThenLogged() {
        sender.answers.add(new IOException("ConnectException"));
        sender.answers.add(new IOException("ConnectException"));
        List<String> errors = sendOne(Verdict.OK);
        assertEquals(List.of("sendMessage", "sendMessage", "sendDocument", "sendPhoto"), sender.methods);
        assertTrue(errors.get(0).contains("Netzwerkfehler"));
    }

    @Test
    void missingPhotoIsLogged() {
        notifier.notifyLadder(OutputTestData.result(Verdict.NOT_OK, dir.resolve("gone.jpg")), pdf, "x");
        assertTrue(notifier.errors().stream().anyMatch(e -> e.contains("gone.jpg")), notifier.errors().toString());
        assertEquals(List.of("sendMessage", "sendDocument"), sender.methods);
    }

    @Test
    void environment() {
        List<String> problems = new ArrayList<>();
        assertNull(TelegramNotifier.fromEnvironment(Map.of(), problems, s -> { }));
        assertEquals(2, problems.size());
        problems.clear();
        TelegramNotifier n = TelegramNotifier.fromEnvironment(
                Map.of("TELEGRAM_BOT_TOKEN", "123:abc", "TELEGRAM_CHAT_ID", "42"), problems, s -> { });
        assertNotNull(n);
        n.close();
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
    void longTextsAreCutAtLineBoundaries() {
        List<String> lines = new ArrayList<>();
        for (int i = 0; i < 400; i++) {
            lines.add("• Punkt " + i + " &amp; <b>fett</b>");
        }
        String s = TelegramNotifier.joinWithin(lines, TelegramNotifier.MAX_MESSAGE);
        assertTrue(s.length() <= TelegramNotifier.MAX_MESSAGE);
        assertTrue(s.endsWith("(gekürzt, siehe PDF)"), s.substring(s.length() - 40));
        for (String l : s.split("\n")) {
            assertEquals(l.split("<b>", -1).length, l.split("</b>", -1).length, "tags stay balanced: " + l);
        }
    }

    @Test
    void summaryCountsVerdicts() {
        String s = TelegramNotifier.summary(List.of(OutputTestData.result(Verdict.OK),
                OutputTestData.result(Verdict.NOT_OK), OutputTestData.result(Verdict.PLEASE_CHECK)), DATE);
        assertTrue(s.contains("28.11.2026: 3 Leitern"), s);
        assertTrue(s.contains("✅ 1 OK"), s);
        assertTrue(s.contains("❌ 1 NOT OK"), s);
        assertTrue(s.contains("⚠️ 1 PLEASE CHECK"), s);
        assertTrue(s.contains("(3.2 Funktionsfähigkeit)"), s);
    }

    @Test
    void controlRoomExtrasMarkSimulationLinkAndSilence() {
        notifier.notifyLadder(OutputTestData.result(Verdict.OK, photo), pdf, "Halle 2",
                new TelegramNotifier.Extras(true, "http://leitstand.local/ladders/LE734255", true));
        String text = sender.text(0);
        assertTrue(text.contains("<b>[SIMULATION]</b>"), text);
        assertTrue(text.contains("<a href=\"http://leitstand.local/ladders/LE734255\">Im Leitstand ansehen</a>"), text);
        assertTrue(text.contains("name=\"disable_notification\"\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\ntrue"), "OK is silent");

        sender.bodies.clear();
        notifier.notifyLadder(OutputTestData.result(Verdict.NOT_OK, photo), pdf, "Halle 2",
                new TelegramNotifier.Extras(false, null, true));
        assertFalse(sender.text(0).contains("disable_notification"), "NOT OK always with sound");
        assertFalse(sender.text(0).contains("[SIMULATION]"));
    }
}

package quadcon.protocol.output;

import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;
import java.util.regex.Pattern;
import javax.imageio.ImageIO;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.rules.Fmt;
import quadcon.protocol.rules.ItemResult;
import quadcon.protocol.rules.LadderResult;

/**
 * Sends the result of every finished ladder inspection to the boss via the Telegram Bot API
 * (HTTPS, java.net.http only, no extra library), in this order:
 * <ol>
 *   <li>a text message with the short report (parse_mode=HTML),</li>
 *   <li>the inspection PDF as document,</li>
 *   <li>the photos of the ladder, one by one (shrunk if too large).</li>
 * </ol>
 *
 * <p>Sending never blocks the caller: {@link #notifyLadderAsync} returns at once and the work runs on
 * one background thread, so messages of one ladder stay in order and ladders follow each other.
 * Errors (no network, HTTP status != 200) are logged and collected, never thrown. The bot token
 * and chat ID come from the environment (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID) and are never
 * written to messages, logs or exceptions.
 */
public final class TelegramNotifier implements AutoCloseable {

    /** Abstraction over HTTP so tests can run without network. */
    public interface Sender {
        /** @return HTTP status and response body */
        Response post(String method, String contentType, byte[] body) throws IOException;
    }

    public record Response(int status, String body) {
    }

    /** Abstraction over Thread.sleep for retry waits. */
    public interface Sleeper {
        void sleep(Duration d) throws InterruptedException;
    }

    static final int MAX_CAPTION = 1024;
    static final int MAX_MESSAGE = 4096;
    /** Telegram limits: photos up to 10 MB and width + height up to 10000 px, documents up to 50 MB. */
    static final long MAX_PHOTO_BYTES = 10L * 1024 * 1024;
    static final int MAX_PHOTO_SIDE_SUM = 10_000;
    static final long MAX_DOCUMENT_BYTES = 50L * 1024 * 1024;
    /** Shrunk photos get at most this many pixels on the long side (plenty for a phone). */
    static final int SHRINK_LONG_SIDE = 2560;
    /** Unsure items listed in the message; the PDF has all of them. */
    static final int MAX_LISTED = 12;

    static final String GREETING = "Pleasant Day Boss 👋";
    static final ZoneId ZONE = ZoneId.of("Europe/Berlin");
    private static final DateTimeFormatter WHEN = DateTimeFormatter.ofPattern("dd.MM.yyyy, HH:mm");
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("dd.MM.yyyy");
    private static final Pattern RETRY_AFTER = Pattern.compile("\"retry_after\"\\s*:\\s*(\\d+)");

    private final Sender sender;
    private final String chatId;
    private final Sleeper sleeper;
    private final Consumer<String> log;
    private final ExecutorService executor;
    private final List<String> errors = Collections.synchronizedList(new ArrayList<>());
    private CompletableFuture<Void> last = CompletableFuture.completedFuture(null);
    /** Set per ladder on the sending thread: OK results of the control room arrive without sound. */
    private volatile boolean silent;

    /**
     * @param log receives every error as one line (e.g. stderr); called on the background thread
     */
    public TelegramNotifier(Sender sender, String chatId, Sleeper sleeper, Consumer<String> log) {
        this.sender = sender;
        this.chatId = chatId;
        this.sleeper = sleeper;
        this.log = log == null ? s -> { } : log;
        this.executor = Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "telegram-notifier");
            t.setDaemon(true); // never keeps the robot process alive on its own
            return t;
        });
    }

    /** Real notifier from environment variables, or null with a reason in {@code problems}. */
    public static TelegramNotifier fromEnvironment(Map<String, String> env, List<String> problems, Consumer<String> log) {
        String token = env.get("TELEGRAM_BOT_TOKEN");
        String chat = env.get("TELEGRAM_CHAT_ID");
        if (token == null || token.isBlank()) {
            problems.add("TELEGRAM_BOT_TOKEN ist nicht gesetzt");
        }
        if (chat == null || chat.isBlank()) {
            problems.add("TELEGRAM_CHAT_ID ist nicht gesetzt");
        }
        if (!problems.isEmpty()) {
            return null;
        }
        return new TelegramNotifier(new HttpSender(token.strip()), chat.strip(), d -> Thread.sleep(d.toMillis()), log);
    }

    // ------------------------------------------------------------------ public API

    /**
     * Queues the three messages for one finished ladder and returns immediately.
     *
     * @param result   final result of the ladder
     * @param pdf      filled inspection PDF, or null if it could not be created
     * @param location "Ort" (Standort/Abteilung), or null
     * @return completes when this ladder is sent (or failed); never completes exceptionally
     */
    public synchronized CompletableFuture<Void> notifyLadderAsync(LadderResult result, Path pdf, String location) {
        return notifyLadderAsync(result, pdf, location, Extras.NONE);
    }

    /**
     * Options of the web control room.
     *
     * @param simulated  every message starts with "[SIMULATION]" (simulated data is never sent as real)
     * @param link       URL of the ladder in the control room, or null
     * @param silentOk   an OK result arrives without sound (disable_notification); NOT OK always with sound
     */
    public record Extras(boolean simulated, String link, boolean silentOk) {
        public static final Extras NONE = new Extras(false, null, false);
    }

    /** As {@link #notifyLadderAsync(LadderResult, Path, String)}, with the control room's options. */
    public synchronized CompletableFuture<Void> notifyLadderAsync(LadderResult result, Path pdf, String location,
                                                                  Extras extras) {
        Extras x = extras == null ? Extras.NONE : extras;
        CompletableFuture<Void> f = CompletableFuture.runAsync(() -> notifyLadder(result, pdf, location, x), executor)
                .exceptionally(e -> {
                    error("Leiter " + result.ladderId() + ": unerwarteter Fehler (" + e.getClass().getSimpleName() + ")");
                    return null;
                });
        last = f;
        return f;
    }

    /** Queues a short overview of a whole run (after the single ladders). */
    public synchronized CompletableFuture<Void> notifySummaryAsync(List<LadderResult> results, LocalDate date) {
        CompletableFuture<Void> f = CompletableFuture.runAsync(() -> sendMessage(summary(results, date), "Übersicht"), executor)
                .exceptionally(e -> null);
        last = f;
        return f;
    }

    /**
     * Waits until everything queued so far is sent, at most {@code timeout}. For a command line run
     * that must not exit before the messages are out. @return true if all was sent in time
     */
    public boolean awaitSent(Duration timeout) {
        CompletableFuture<Void> l;
        synchronized (this) {
            l = last;
        }
        try {
            l.get(timeout.toMillis(), TimeUnit.MILLISECONDS);
            return true;
        } catch (java.util.concurrent.TimeoutException e) {
            error("Senden nach " + timeout.toSeconds() + " s noch nicht fertig, abgebrochen");
            return false;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return false;
        } catch (java.util.concurrent.ExecutionException e) {
            return false;
        }
    }

    /** Errors so far (copy). */
    public List<String> errors() {
        synchronized (errors) {
            return List.copyOf(errors);
        }
    }

    @Override
    public void close() {
        executor.shutdownNow();
    }

    // ------------------------------------------------------------------ one ladder

    /** Synchronous: text, PDF, photos. Never throws. */
    void notifyLadder(LadderResult r, Path pdf, String location) {
        notifyLadder(r, pdf, location, Extras.NONE);
    }

    void notifyLadder(LadderResult r, Path pdf, String location, Extras x) {
        String what = "Leiter " + r.ladderId();
        silent = x.silentOk() && r.verdict() == Verdict.OK;
        String text = message(r, location, OffsetDateTime.now(ZONE));
        if (x.link() != null && !x.link().isBlank()) {
            text = text + "\n\n<a href=\"" + html(x.link()) + "\">Im Leitstand ansehen</a>";
        }
        if (x.simulated()) {
            text = "<b>[SIMULATION]</b> Keine echten Messdaten.\n\n" + text;
        }
        sendMessage(text, what + " Text");
        if (pdf != null) {
            sendDocument(pdf, "📄 Prüfprotokoll Leiter <b>" + html(r.ladderId()) + "</b>");
        } else {
            sendMessage("⚠️ Für Leiter <b>" + html(r.ladderId())
                    + "</b> liegt kein Prüfprotokoll (PDF) vor.", what + " PDF-Hinweis");
        }
        List<Path> photos = r.evidencePhotos();
        int n = Math.min(maxPhotos(r.verdict()), photos.size());
        for (int i = 0; i < n; i++) {
            sendPhoto(photos.get(i), photoCaption(r, photos.get(i), i + 1, n));
        }
    }

    /** Overview photo always; plus defect photos for NOT_OK and open-item photos for PLEASE_CHECK. */
    static int maxPhotos(Verdict v) {
        return switch (v) {
            case OK -> 1;
            case PLEASE_CHECK -> 2;
            case NOT_OK -> 3;
        };
    }

    // ------------------------------------------------------------------ texts (HTML)

    /**
     * The text message to the boss, e.g.
     * <pre>
     * Pleasant Day Boss 👋
     *
     * ❌ Leiterprüfung: NOT OK
     * Leiter: L-017
     * Ort: Halle 2
     * Zeitpunkt: 28.11.2026, 14:32
     *
     * Festgestellte Mängel:
     * • 3.2 Spreizsicherung: Funktionsfähigkeit – beschädigt
     *
     * Die Leiter sollte bis zur Freigabe nicht benutzt werden.
     * Prüfprotokoll (PDF) und Fotos folgen.
     * </pre>
     *
     * @param now used if the ladder JSON has no inspection time
     */
    static String message(LadderResult r, String location, OffsetDateTime now) {
        List<String> lines = new ArrayList<>();
        lines.add(GREETING);
        lines.add("");
        lines.add(r.outOfService() ? "🚫 <b>Leiterprüfung: NOT OK – bereits gesperrt</b>" : switch (r.verdict()) {
            case OK -> "✅ <b>Leiterprüfung: OK</b>";
            case PLEASE_CHECK -> "⚠️ <b>Leiterprüfung: PLEASE CHECK</b>";
            case NOT_OK -> "❌ <b>Leiterprüfung: NOT OK</b>";
        });
        lines.add("Leiter: " + html(r.ladderId()));
        lines.add("Ort: " + html(location == null || location.isBlank() ? "nicht angegeben" : location.strip()));
        OffsetDateTime when = r.inspectedAt() != null ? r.inspectedAt() : now;
        lines.add("Zeitpunkt: " + WHEN.format(when.atZoneSameInstant(ZONE)));
        lines.add("");

        List<String> defects = new ArrayList<>();
        r.reasons().forEach(i -> defects.add(item(i)));
        r.openItems().stream().filter(i -> i.status() == Status.DEFECT).forEach(i -> defects.add(item(i)));
        List<String> unsure = new ArrayList<>();
        r.openItems().stream().filter(i -> i.status() != Status.DEFECT).forEach(i -> unsure.add(item(i)));
        r.issues().forEach(issue -> unsure.add(html(issue)));

        if (r.outOfService()) {
            outOfService(lines, r, defects, unsure);
            lines.add("");
            lines.add("<i>" + html(Texts.DISCLAIMER) + "</i>");
            return joinWithin(lines, MAX_MESSAGE);
        }
        switch (r.verdict()) {
            case OK -> {
                lines.add("Keine Mängel festgestellt.");
                lines.add("");
                lines.add("Prüfprotokoll (PDF) und Fotos folgen.");
            }
            case NOT_OK -> {
                lines.add("<b>Festgestellte Mängel:</b>");
                bullets(lines, defects);
                if (!unsure.isEmpty()) {
                    lines.add("");
                    lines.add("Außerdem " + unsure.size() + (unsure.size() == 1 ? " Punkt" : " Punkte")
                            + " nicht sicher geprüft (siehe PDF).");
                }
                lines.add("");
                lines.add("Die Leiter sollte bis zur Freigabe nicht benutzt werden.");
                lines.add("Prüfprotokoll (PDF) und Fotos folgen.");
            }
            case PLEASE_CHECK -> {
                if (!defects.isEmpty()) {
                    lines.add("<b>Festgestellte Mängel:</b>");
                    bullets(lines, defects);
                    lines.add("");
                }
                lines.add("<b>Unsichere Punkte:</b>");
                bullets(lines, unsure);
                lines.add("");
                lines.add("<b>Bitte manuell prüfen.</b>");
                lines.add("Prüfprotokoll (PDF) und Fotos folgen.");
            }
        }
        lines.add("");
        lines.add("<i>" + html(Texts.DISCLAIMER) + "</i>");
        return joinWithin(lines, MAX_MESSAGE);
    }

    /** Ladder already tagged "do not use": say so first; other defects only if there are any. */
    private static void outOfService(List<String> lines, LadderResult r, List<String> defects, List<String> unsure) {
        ItemResult tag = r.tag();
        String conf = tag == null || tag.confidence() == null ? "" : " (Konfidenz " + Fmt.conf(tag.confidence()) + ")";
        lines.add("Die Leiter ist bereits mit einem <b>„Nicht benutzen“-Schild</b> gekennzeichnet" + html(conf) + ".");
        lines.add("Sie ist außer Betrieb, deshalb wurde sie <b>nicht weiter auf Schäden geprüft</b>.");
        List<String> others = new ArrayList<>(defects);
        if (tag != null) {
            others.remove(item(tag));
        }
        if (!others.isEmpty()) {
            lines.add("");
            lines.add("<b>Außerdem festgestellt:</b>");
            bullets(lines, others);
        }
        if (!unsure.isEmpty()) {
            lines.add("");
            lines.add("<b>Hinweise:</b>");
            bullets(lines, unsure);
        }
        lines.add("");
        lines.add("Die Leiter bleibt gesperrt, bis eine befähigte Person sie freigibt.");
        lines.add("Prüfprotokoll (PDF) und Fotos folgen.");
    }

    private static void bullets(List<String> lines, List<String> items) {
        int shown = Math.min(items.size(), MAX_LISTED);
        for (int i = 0; i < shown; i++) {
            lines.add("• " + items.get(i));
        }
        if (items.size() > shown) {
            lines.add("• … und " + (items.size() - shown) + " weitere (siehe PDF)");
        }
        if (items.isEmpty()) {
            lines.add("• (siehe PDF)");
        }
    }

    /** "3.2 Spreizsicherung: Funktionsfähigkeit – Spreizgurt lose", HTML-escaped. */
    private static String item(ItemResult i) {
        StringBuilder sb = new StringBuilder();
        sb.append(i.item().number()).append(' ').append(i.item().section().label()).append(": ").append(i.item().label());
        if (i.remark() != null && !i.remark().isBlank()) {
            sb.append(" – ").append(i.remark().strip());
        }
        return html(sb.toString());
    }

    private static String photoCaption(LadderResult r, Path photo, int index, int count) {
        List<String> what = new ArrayList<>();
        if (photo.equals(r.overviewPhoto())) {
            what.add("Übersicht");
        }
        for (ItemResult i : r.reasons()) {
            if (photo.equals(i.photo())) {
                what.add(i.item().number() + " " + i.item().label());
            }
        }
        for (ItemResult i : r.openItems()) {
            if (photo.equals(i.photo())) {
                what.add(i.item().number() + " " + i.item().label());
            }
        }
        if (r.label() != null && photo.equals(r.label().photo())) {
            what.add("Prüfplakette");
        }
        String text = "📷 Leiter <b>" + html(r.ladderId()) + "</b> (" + index + "/" + count + ")"
                + (what.isEmpty() ? "" : ": " + html(String.join(", ", what)));
        return joinWithin(List.of(text), MAX_CAPTION);
    }

    static String summary(List<LadderResult> results, LocalDate date) {
        long ok = results.stream().filter(r -> r.verdict() == Verdict.OK).count();
        long notOk = results.stream().filter(r -> r.verdict() == Verdict.NOT_OK).count();
        long check = results.stream().filter(r -> r.verdict() == Verdict.PLEASE_CHECK).count();
        List<String> lines = new ArrayList<>();
        lines.add("📋 <b>Leiter-Screening " + DATE.format(date) + ": " + results.size()
                + (results.size() == 1 ? " Leiter" : " Leitern") + "</b>");
        long tagged = results.stream().filter(LadderResult::outOfService).count();
        lines.add("✅ " + ok + " OK   ⚠️ " + check + " PLEASE CHECK   ❌ " + notOk + " NOT OK"
                + (tagged == 0 ? "" : "   (davon 🚫 " + tagged + " bereits gesperrt)"));
        lines.add("");
        for (LadderResult r : results) {
            String icon = r.outOfService() ? "🚫" : switch (r.verdict()) {
                case OK -> "✅";
                case NOT_OK -> "❌";
                case PLEASE_CHECK -> "⚠️";
            };
            String reason = r.reasons().isEmpty() ? ""
                    : " (" + r.reasons().get(0).item().number() + " " + r.reasons().get(0).item().label() + ")";
            lines.add(icon + " " + html(r.ladderId() + reason));
        }
        return joinWithin(lines, MAX_MESSAGE);
    }

    /** Escapes the three characters that have a meaning in Telegram's HTML mode. */
    static String html(String s) {
        if (s == null) {
            return "";
        }
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;");
    }

    /**
     * Joins lines and keeps the text within the limit by dropping whole lines at the end (never
     * cutting inside an HTML entity or tag, which would make Telegram reject the message).
     */
    static String joinWithin(List<String> lines, int max) {
        String all = String.join("\n", lines);
        if (all.length() <= max) {
            return all;
        }
        String marker = "\n… (gekürzt, siehe PDF)";
        StringBuilder sb = new StringBuilder();
        for (String l : lines) {
            if (sb.length() + l.length() + 1 + marker.length() > max) {
                break;
            }
            if (sb.length() > 0) {
                sb.append('\n');
            }
            sb.append(l);
        }
        if (sb.length() == 0) {
            // a single over-long line: cut before any '&' entity or tag start near the end
            String l = lines.get(0);
            int cut = max - 1;
            int amp = l.lastIndexOf('&', cut);
            int lt = l.lastIndexOf('<', cut);
            int safe = Math.max(amp, lt) > cut - 10 ? Math.max(amp, lt) : cut;
            return l.substring(0, safe) + "…";
        }
        return sb + marker;
    }

    // ------------------------------------------------------------------ sending

    private void sendMessage(String html, String what) {
        Multipart m = new Multipart();
        m.field("chat_id", chatId);
        m.field("text", html);
        m.field("parse_mode", "HTML");
        if (silent) {
            m.field("disable_notification", "true");
        }
        post("sendMessage", m, what);
    }

    private void sendDocument(Path pdf, String captionHtml) {
        String name = pdf.getFileName().toString();
        byte[] data;
        try {
            if (Files.size(pdf) > MAX_DOCUMENT_BYTES) {
                error(name + ": PDF größer als 50 MB, nicht gesendet");
                return;
            }
            data = Files.readAllBytes(pdf);
        } catch (IOException e) {
            error(name + ": PDF nicht lesbar");
            return;
        }
        Multipart m = new Multipart();
        m.field("chat_id", chatId);
        m.field("caption", captionHtml);
        m.field("parse_mode", "HTML");
        if (silent) {
            m.field("disable_notification", "true");
        }
        m.file("document", name, "application/pdf", data);
        post("sendDocument", m, name);
    }

    private void sendPhoto(Path photo, String captionHtml) {
        String name = photo.getFileName().toString();
        Photo p;
        try {
            p = photoForTelegram(Files.readAllBytes(photo), name);
        } catch (IOException e) {
            error(name + ": Foto nicht lesbar");
            return;
        }
        if (p == null) {
            error(name + ": Foto lässt sich nicht unter 10 MB verkleinern, nicht gesendet");
            return;
        }
        Multipart m = new Multipart();
        m.field("chat_id", chatId);
        m.field("caption", captionHtml);
        m.field("parse_mode", "HTML");
        if (silent) {
            m.field("disable_notification", "true");
        }
        m.file("photo", p.name(), p.type(), p.data());
        post("sendPhoto", m, name);
    }

    /** Photo bytes ready to send. */
    record Photo(byte[] data, String type, String name) {
    }

    /**
     * Original bytes if Telegram accepts them (JPEG/PNG, at most 10 MB, width + height at most 10000);
     * otherwise re-encoded as JPEG with at most {@link #SHRINK_LONG_SIDE} px on the long side.
     * @return null if even the shrunk photo is too large
     * @throws IOException if the bytes are no readable image
     */
    static Photo photoForTelegram(byte[] raw, String name) throws IOException {
        BufferedImage img = ImageIO.read(new ByteArrayInputStream(raw));
        if (img == null) {
            throw new IOException("kein Bild");
        }
        String lower = name.toLowerCase(java.util.Locale.ROOT);
        boolean png = lower.endsWith(".png");
        boolean jpeg = lower.endsWith(".jpg") || lower.endsWith(".jpeg");
        boolean fits = raw.length <= MAX_PHOTO_BYTES && img.getWidth() + img.getHeight() <= MAX_PHOTO_SIDE_SUM;
        if (fits && (png || jpeg)) {
            return new Photo(raw, png ? "image/png" : "image/jpeg", name);
        }
        String jpgName = name.replaceFirst("\\.[^.]+$", "") + ".jpg";
        for (int side = SHRINK_LONG_SIDE; side >= 640; side /= 2) {
            byte[] jpg = shrink(img, side);
            if (jpg.length <= MAX_PHOTO_BYTES) {
                return new Photo(jpg, "image/jpeg", jpgName);
            }
        }
        return null;
    }

    private static byte[] shrink(BufferedImage img, int longSide) throws IOException {
        double f = Math.min(1.0, (double) longSide / Math.max(img.getWidth(), img.getHeight()));
        int w = Math.max(1, (int) Math.round(img.getWidth() * f));
        int h = Math.max(1, (int) Math.round(img.getHeight() * f));
        BufferedImage out = new BufferedImage(w, h, BufferedImage.TYPE_INT_RGB); // JPEG has no alpha
        Graphics2D g = out.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BILINEAR);
        g.setColor(java.awt.Color.WHITE);
        g.fillRect(0, 0, w, h);
        g.drawImage(img, 0, 0, w, h, null);
        g.dispose();
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        ImageIO.write(out, "jpg", bos);
        return bos.toByteArray();
    }

    /** One retry on network errors, 429 and 5xx. Never throws. */
    private void post(String method, Multipart m, String what) {
        byte[] body = m.build();
        for (int attempt = 1; attempt <= 2; attempt++) {
            try {
                Response r = sender.post(method, m.contentType(), body);
                if (r.status() == 200) {
                    return;
                }
                boolean retry = r.status() == 429 || r.status() >= 500;
                if (!retry || attempt == 2) {
                    error(what + ": Telegram antwortet " + r.status() + " " + shortBody(r.body()));
                    return;
                }
                sleeper.sleep(Duration.ofSeconds(retryAfter(r.body())));
            } catch (IOException e) {
                if (attempt == 2) {
                    error(what + ": Netzwerkfehler (" + e.getMessage() + ")");
                    return;
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                error(what + ": abgebrochen");
                return;
            }
        }
    }

    private void error(String message) {
        errors.add(message);
        try {
            log.accept(message);
        } catch (RuntimeException ignored) {
            // logging must never stop sending
        }
    }

    private static long retryAfter(String body) {
        var m = RETRY_AFTER.matcher(body == null ? "" : body);
        if (m.find()) {
            return Math.min(30, Long.parseLong(m.group(1)));
        }
        return 2;
    }

    private static String shortBody(String body) {
        if (body == null) {
            return "";
        }
        String s = body.replaceAll("\\s+", " ");
        return s.length() <= 200 ? s : s.substring(0, 199) + "…";
    }

    /** multipart/form-data body. */
    static final class Multipart {
        private final String boundary = "----quadcon" + UUID.randomUUID().toString().replace("-", "");
        private final ByteArrayOutputStream out = new ByteArrayOutputStream();

        void field(String name, String value) {
            write("--" + boundary + "\r\n");
            write("Content-Disposition: form-data; name=\"" + name + "\"\r\n");
            write("Content-Type: text/plain; charset=UTF-8\r\n\r\n");
            write(value);
            write("\r\n");
        }

        void file(String name, String fileName, String type, byte[] data) {
            String safeName = fileName.replaceAll("[^A-Za-z0-9._-]", "_");
            write("--" + boundary + "\r\n");
            write("Content-Disposition: form-data; name=\"" + name + "\"; filename=\"" + safeName + "\"\r\n");
            write("Content-Type: " + type + "\r\n\r\n");
            out.writeBytes(data);
            write("\r\n");
        }

        byte[] build() {
            ByteArrayOutputStream copy = new ByteArrayOutputStream();
            copy.writeBytes(out.toByteArray());
            copy.writeBytes(("--" + boundary + "--\r\n").getBytes(StandardCharsets.UTF_8));
            return copy.toByteArray();
        }

        String contentType() {
            return "multipart/form-data; boundary=" + boundary;
        }

        private void write(String s) {
            out.writeBytes(s.getBytes(StandardCharsets.UTF_8));
        }
    }

    /** Real HTTPS sender. The token lives only here and is never part of an error message. */
    static final class HttpSender implements Sender {
        private final String token;
        private final HttpClient client = HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(10))
                .build();

        HttpSender(String token) {
            this.token = token;
        }

        @Override
        public Response post(String method, String contentType, byte[] body) throws IOException {
            HttpRequest req;
            try {
                req = HttpRequest.newBuilder(URI.create("https://api.telegram.org/bot" + token + "/" + method))
                        .timeout(Duration.ofSeconds(60))
                        .header("Content-Type", contentType)
                        .POST(HttpRequest.BodyPublishers.ofByteArray(body))
                        .build();
            } catch (IllegalArgumentException e) {
                // message would contain the URL with the token
                throw new IOException("ungültiger Bot-Token");
            }
            try {
                HttpResponse<String> res = client.send(req, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
                return new Response(res.statusCode(), res.body());
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IOException("unterbrochen");
            } catch (IOException e) {
                // Exception messages of HttpClient may contain the URL (with token): drop them.
                throw new IOException(e.getClass().getSimpleName());
            }
        }
    }
}

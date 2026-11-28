package quadcon.protocol.output;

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
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.regex.Pattern;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.rules.ItemResult;
import quadcon.protocol.rules.LadderResult;

/**
 * Sends results to a Telegram chat via the Bot API (plain HTTPS, no extra library).
 *
 * <p>Telegram is only a notification. The protocol files are written before this runs, so a failure
 * here never loses data. Errors are collected and returned, never thrown. The bot token is never
 * written to messages, logs or exceptions.
 */
public final class TelegramNotifier {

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
    static final long MAX_PHOTO_BYTES = 10L * 1024 * 1024;
    static final long MAX_DOCUMENT_BYTES = 50L * 1024 * 1024;
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("dd.MM.yyyy");
    private static final Pattern RETRY_AFTER = Pattern.compile("\"retry_after\"\\s*:\\s*(\\d+)");

    private final Sender sender;
    private final String chatId;
    private final Sleeper sleeper;
    private final List<String> errors = new ArrayList<>();

    public TelegramNotifier(Sender sender, String chatId, Sleeper sleeper) {
        this.sender = sender;
        this.chatId = chatId;
        this.sleeper = sleeper;
    }

    /** Real notifier from environment variables, or null with a reason in {@code problems}. */
    public static TelegramNotifier fromEnvironment(Map<String, String> env, List<String> problems) {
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
        return new TelegramNotifier(new HttpSender(token.strip()), chat.strip(), d -> Thread.sleep(d.toMillis()));
    }

    /**
     * For every ladder: verdict + filled PDF + photos (overview first, then photos of defects/open items).
     * Then a text summary. The CSV is internal and is not sent.
     *
     * @param pdfs PDF per ladder (same order as results), entries may be null if a PDF failed
     * @return errors; empty if everything was sent
     */
    public List<String> notify(List<LadderResult> results, List<Path> pdfs, LocalDate date) {
        for (int i = 0; i < results.size(); i++) {
            LadderResult r = results.get(i);
            Path pdf = i < pdfs.size() ? pdfs.get(i) : null;
            String caption = ladderCaption(r);
            if (pdf != null) {
                sendFile("sendDocument", "document", pdf, "application/pdf", caption, MAX_DOCUMENT_BYTES);
            } else {
                sendMessage(caption + "\n(PDF konnte nicht erstellt werden)");
            }
            List<Path> photos = r.evidencePhotos();
            for (int p = 0; p < Math.min(maxPhotos(r.verdict()), photos.size()); p++) {
                sendFile("sendPhoto", "photo", photos.get(p), contentType(photos.get(p)),
                        photoCaption(r, photos.get(p)), MAX_PHOTO_BYTES);
            }
        }
        sendMessage(summary(results, date));
        return List.copyOf(errors);
    }

    /** Overview photo always; plus defect photos for NOT_OK and one open-item photo for PLEASE_CHECK. */
    static int maxPhotos(Verdict v) {
        return switch (v) {
            case OK -> 1;
            case PLEASE_CHECK -> 2;
            case NOT_OK -> 3;
        };
    }

    // ------------------------------------------------------------------ texts

    static String ladderCaption(LadderResult r) {
        StringBuilder sb = new StringBuilder();
        String head = switch (r.verdict()) {
            case OK -> "✅ OK";
            case NOT_OK -> "🚫 NICHT OK";
            case PLEASE_CHECK -> "⚠️ BITTE PRÜFEN";
        };
        sb.append(head).append(" – Leiter ").append(r.ladderId()).append('\n');
        sb.append(Texts.german(r.profile().type()));
        if (r.label() != null && r.label().manufacturer() != null) {
            sb.append(", ").append(r.label().manufacturer());
        }
        sb.append('\n');
        List<String> findings = Texts.findings(r);
        if (findings.isEmpty()) {
            sb.append("Kein Mangel erkannt.\n");
        }
        for (String line : findings) {
            sb.append("• ").append(line).append('\n');
        }
        return truncate(sb.toString().strip(), MAX_CAPTION);
    }

    private static String photoCaption(LadderResult r, Path photo) {
        List<String> numbers = new ArrayList<>();
        if (photo.equals(r.overviewPhoto())) {
            numbers.add("Übersicht");
        }
        for (ItemResult i : r.reasons()) {
            if (photo.equals(i.photo())) {
                numbers.add(i.item().number() + " " + i.item().label());
            }
        }
        for (ItemResult i : r.openItems()) {
            if (photo.equals(i.photo())) {
                numbers.add(i.item().number() + " " + i.item().label());
            }
        }
        return truncate("Leiter " + r.ladderId() + ": " + String.join(", ", numbers), MAX_CAPTION);
    }

    static String summary(List<LadderResult> results, LocalDate date) {
        long ok = results.stream().filter(r -> r.verdict() == Verdict.OK).count();
        long notOk = results.stream().filter(r -> r.verdict() == Verdict.NOT_OK).count();
        long check = results.stream().filter(r -> r.verdict() == Verdict.PLEASE_CHECK).count();
        StringBuilder sb = new StringBuilder();
        sb.append("📋 Leiter-Screening ").append(DATE.format(date)).append(": ")
                .append(results.size()).append(results.size() == 1 ? " Leiter" : " Leitern").append('\n')
                .append("✅ ").append(ok).append(" OK   🚫 ").append(notOk).append(" NICHT OK   ⚠️ ")
                .append(check).append(" BITTE PRÜFEN\n\n");
        for (LadderResult r : results) {
            String icon = switch (r.verdict()) {
                case OK -> "✅";
                case NOT_OK -> "🚫";
                case PLEASE_CHECK -> "⚠️";
            };
            sb.append(icon).append(' ').append(r.ladderId()).append(": ").append(Texts.verdictShort(r.verdict()));
            if (!r.reasons().isEmpty()) {
                ItemResult first = r.reasons().get(0);
                sb.append(" (").append(first.item().number()).append(' ').append(first.item().label()).append(')');
            }
            sb.append('\n');
        }
        sb.append('\n').append(Texts.DISCLAIMER);
        return truncate(sb.toString(), MAX_MESSAGE);
    }

    static String truncate(String s, int max) {
        if (s.length() <= max) {
            return s;
        }
        return s.substring(0, max - 1) + "…";
    }

    private static String contentType(Path p) {
        String n = p.getFileName().toString().toLowerCase(java.util.Locale.ROOT);
        if (n.endsWith(".png")) {
            return "image/png";
        }
        return "image/jpeg";
    }

    // ------------------------------------------------------------------ sending

    private void sendMessage(String text) {
        Multipart m = new Multipart();
        m.field("chat_id", chatId);
        m.field("text", truncate(text, MAX_MESSAGE));
        post("sendMessage", m, "Nachricht");
    }

    private void sendFile(String method, String field, Path file, String type, String caption, long maxBytes) {
        String name = file.getFileName().toString();
        byte[] data;
        try {
            if (Files.size(file) > maxBytes) {
                errors.add(name + ": Datei zu groß für Telegram");
                return;
            }
            data = Files.readAllBytes(file);
        } catch (IOException e) {
            errors.add(name + ": Datei nicht lesbar");
            return;
        }
        Multipart m = new Multipart();
        m.field("chat_id", chatId);
        m.field("caption", truncate(caption, MAX_CAPTION));
        m.file(field, name, type, data);
        post(method, m, name);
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
                    errors.add(what + ": Telegram antwortet " + r.status() + " " + shortBody(r.body()));
                    return;
                }
                sleeper.sleep(Duration.ofSeconds(retryAfter(r.body())));
            } catch (IOException e) {
                if (attempt == 2) {
                    errors.add(what + ": Netzwerkfehler (" + e.getClass().getSimpleName() + ")");
                    return;
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                errors.add(what + ": abgebrochen");
                return;
            }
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
        return truncate(body.replaceAll("\\s+", " "), 200);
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
                throw new IOException("interrupted");
            } catch (IOException e) {
                // Exception messages of HttpClient may contain the URL (with token): drop them.
                throw new IOException(e.getClass().getSimpleName());
            }
        }
    }
}

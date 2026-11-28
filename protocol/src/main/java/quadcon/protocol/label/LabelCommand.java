package quadcon.protocol.label;

import com.google.gson.GsonBuilder;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.Clock;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.Function;
import java.util.stream.Stream;
import quadcon.protocol.catalog.CatalogMatcher;
import quadcon.protocol.catalog.LadderCatalog;

/**
 * {@code java -jar ladder-protocol.jar label --photos DIR|FILE --output DIR [options]}
 *
 * <p>One label photo per ladder in, one ladder JSON per photo out (same base name).
 * Exit codes: 0 ok, 1 fatal, 2 at least one photo had VLM/barcode errors (JSON still written).
 */
public final class LabelCommand {

    public static final String DEFAULT_MODEL = "gpt-5.5";
    static final int DEFAULT_RUNS = 3;
    static final String DEFAULT_LEARNED = "learned_ladders.json";
    static final int DEFAULT_MAX_PHOTOS = 30;

    static final String USAGE = """
            Aufruf: java -jar ladder-protocol.jar label --photos ORDNER_ODER_DATEI --output ORDNER [Optionen]
              --photos DIR|FILE     Fotos der Prüfplaketten (.jpg/.jpeg/.png), ein Foto pro Leiter
              --output DIR          Zielordner für die Leiter-JSON-Dateien
              --model NAME          OpenAI-Modell (Standard: gpt-5.5)
              --runs N              unabhängige VLM-Abfragen pro Foto, 1-3 (Standard: 3)
              --no-vlm              nur Barcodes lesen, keine API-Kosten
              --no-locate           ohne Lokalisierung (statt Ausschnitten: Bildhälften)
              --max-photos N        Kostenschutz (Standard: 30)
              --learned FILE        Datei für automatisch gelernte Leitermodelle
                                    (Standard: learned_ladders.json im aktuellen Ordner)
              --no-learn            nichts Neues lernen (Katalog nur lesen)
              --no-catalog          ohne Abgleich mit dem Leiterkatalog
            OPENAI_API_KEY muss gesetzt sein (außer mit --no-vlm).""";

    private LabelCommand() {
    }

    /** @param clientFactory API key -> client; replaced in tests */
    public static int run(String[] args, Map<String, String> env, PrintStream out, PrintStream err,
                          Function<String, VlmClient> clientFactory) {
        Path photos = null;
        Path output = null;
        String model = DEFAULT_MODEL;
        int runs = DEFAULT_RUNS;
        Path learned = Path.of(DEFAULT_LEARNED);
        boolean learn = true;
        boolean useCatalog = true;
        int maxPhotos = DEFAULT_MAX_PHOTOS;
        boolean useVlm = true;
        boolean locate = true;
        try {
            for (int i = 0; i < args.length; i++) {
                switch (args[i]) {
                    case "--photos" -> photos = Path.of(value(args, ++i));
                    case "--output" -> output = Path.of(value(args, ++i));
                    case "--model" -> model = value(args, ++i);
                    case "--runs" -> runs = intValue(value(args, ++i), 1, 3, "--runs");
                    case "--max-photos" -> maxPhotos = intValue(value(args, ++i), 1, 10_000, "--max-photos");
                    case "--no-vlm" -> useVlm = false;
                    case "--no-locate" -> locate = false;
                    case "--learned" -> learned = Path.of(value(args, ++i));
                    case "--no-learn" -> learn = false;
                    case "--no-catalog" -> useCatalog = false;
                    case "--help", "-h" -> {
                        out.println(USAGE);
                        return 0;
                    }
                    default -> throw new IllegalArgumentException("unbekannte Option " + args[i]);
                }
            }
            if (photos == null || output == null) {
                throw new IllegalArgumentException("--photos und --output sind Pflicht");
            }
        } catch (IllegalArgumentException e) {
            err.println("Fehler: " + e.getMessage());
            err.println(USAGE);
            return 1;
        }

        List<Path> files;
        try {
            files = photoFiles(photos);
        } catch (IOException e) {
            err.println("Fehler: Fotos nicht lesbar: " + photos);
            return 1;
        }
        if (files.isEmpty()) {
            err.println("Fehler: keine Fotos (.jpg/.jpeg/.png) in " + photos);
            return 1;
        }
        if (files.size() > maxPhotos) {
            err.println("Fehler: " + files.size() + " Fotos, Kostenschutz erlaubt " + maxPhotos
                    + " (mit --max-photos erhöhen)");
            return 1;
        }

        LabelVlm vlm = null;
        if (useVlm) {
            String key = env.get("OPENAI_API_KEY");
            if (key == null || key.isBlank()) {
                err.println("Fehler: OPENAI_API_KEY ist nicht gesetzt (oder --no-vlm verwenden)");
                return 1;
            }
            vlm = new LabelVlm(clientFactory.apply(key.strip()), model);
        }

        CatalogMatcher matcher = null;
        if (useCatalog) {
            try {
                LadderCatalog catalog = LadderCatalog.load(learn ? learned : null);
                matcher = new CatalogMatcher(catalog);
                out.printf("Leiterkatalog: %d geprüfte Modelle, %d gelernte%s%n", catalog.verifiedSize(),
                        catalog.learnedSize(), learn ? " (" + learned.toAbsolutePath() + ")" : ", Lernen aus");
            } catch (IOException | RuntimeException e) {
                err.println("Fehler: Leiterkatalog nicht lesbar: " + e.getMessage());
                return 1;
            }
        }
        LabelReader reader = new LabelReader(new BarcodeScanner(), vlm, runs, Clock.systemDefaultZone(), locate, matcher);
        var gson = new GsonBuilder().setPrettyPrinting().serializeNulls().disableHtmlEscaping().create();
        int exit = 0;
        long inTokens = 0;
        long outTokens = 0;
        try {
            Files.createDirectories(output);
        } catch (IOException e) {
            err.println("Fehler: Ausgabeordner nicht anlegbar: " + output);
            return 1;
        }
        for (Path photo : files) {
            LabelReader.Result r = reader.read(photo);
            inTokens += r.inputTokens();
            outTokens += r.outputTokens();
            String base = photo.getFileName().toString().replaceFirst("\\.[^.]+$", "");
            Path json = output.resolve(base + ".json");
            try {
                writeAtomic(json, gson.toJson(r.ladderJson()));
            } catch (IOException e) {
                err.println("Fehler: " + json + " nicht schreibbar");
                return 1;
            }
            var label = r.ladderJson().getAsJsonObject("label");
            out.printf("%-24s ID=%-12s Barcode=%-12s Art.=%-10s nächste Prüfung=%s/%s  Konfidenz=%s%n",
                    photo.getFileName(), show(label, "ladder_id"), show(label, "ladder_id_barcode"),
                    show(label, "article_number"), show(label, "next_inspection_month"),
                    show(label, "next_inspection_year"), show(label, "confidence"));
            var cat = r.ladderJson().getAsJsonObject("label_reading").get("catalog");
            if (cat != null && cat.isJsonObject()) {
                var c = cat.getAsJsonObject();
                out.printf("%-24s Katalog: %s%s%s, gelernt: %s%n", "", show(c, "match"),
                        c.get("entry").isJsonNull() ? "" : " " + c.get("entry").getAsString(),
                        c.getAsJsonArray("contradictions").isEmpty() ? "" : ", WIDERSPRUCH " + c.getAsJsonArray("contradictions"),
                        show(c, "learned"));
            }
            for (String e : r.errors()) {
                err.println("  " + photo.getFileName() + ": " + e);
            }
            if (!r.errors().isEmpty()) {
                exit = 2;
            }
        }
        out.printf("%n%d Fotos, Tokens: %d Eingabe, %d Ausgabe (Modell %s)%n",
                files.size(), inTokens, outTokens, useVlm ? model : "-");
        out.println("JSON: " + output.toAbsolutePath());
        return exit;
    }

    private static String show(com.google.gson.JsonObject o, String key) {
        var e = o.get(key);
        return e == null || e.isJsonNull() ? "-" : e.getAsString();
    }

    private static List<Path> photoFiles(Path p) throws IOException {
        if (Files.isRegularFile(p)) {
            return List.of(p);
        }
        if (!Files.isDirectory(p)) {
            throw new IOException("not found");
        }
        try (Stream<Path> s = Files.list(p)) {
            return s.filter(Files::isRegularFile)
                    .filter(f -> {
                        String n = f.getFileName().toString().toLowerCase(Locale.ROOT);
                        return !n.startsWith(".") && (n.endsWith(".jpg") || n.endsWith(".jpeg") || n.endsWith(".png"));
                    })
                    .sorted()
                    .toList();
        }
    }

    private static void writeAtomic(Path target, String text) throws IOException {
        Path tmp = Files.createTempFile(target.toAbsolutePath().getParent(), ".label-", ".json.tmp");
        try {
            Files.writeString(tmp, text, StandardCharsets.UTF_8);
            try {
                Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING);
            }
        } finally {
            Files.deleteIfExists(tmp);
        }
    }

    private static String value(String[] args, int i) {
        if (i >= args.length || args[i].startsWith("--")) {
            throw new IllegalArgumentException(args[i - 1] + " braucht einen Wert");
        }
        return args[i];
    }

    private static int intValue(String v, int min, int max, String option) {
        try {
            int n = Integer.parseInt(v);
            if (n < min || n > max) {
                throw new NumberFormatException();
            }
            return n;
        } catch (NumberFormatException e) {
            throw new IllegalArgumentException(option + " erwartet eine Zahl von " + min + " bis " + max);
        }
    }
}

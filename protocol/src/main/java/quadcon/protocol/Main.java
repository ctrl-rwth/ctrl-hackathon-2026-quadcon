package quadcon.protocol;

import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.stream.Stream;
import quadcon.protocol.label.LabelCommand;
import quadcon.protocol.label.OpenAiHttpClient;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.output.CsvWriter;
import quadcon.protocol.output.PdfFormWriter;
import quadcon.protocol.output.ResultsWriter;
import quadcon.protocol.output.TelegramNotifier;
import quadcon.protocol.output.Texts;
import quadcon.protocol.rules.Config;
import quadcon.protocol.rules.LadderResult;
import quadcon.protocol.rules.ProtocolRun;

/**
 * Command line entry point.
 *
 * <pre>
 * java -jar ladder-protocol.jar --input DIR_OR_FILE --output DIR
 *      [--today YYYY-MM-DD] [--min-confidence 0.8] [--location TEXT] [--no-pdf] [--telegram] [--allow-empty]
 * </pre>
 *
 * Exit codes: 0 ok, 1 fatal error (nothing or no CSV written), 2 at least one PDF failed,
 * 3 Telegram failed. With 2 and 3 the CSV is complete.
 */
public final class Main {

    static final int EXIT_OK = 0;
    static final int EXIT_FATAL = 1;
    static final int EXIT_PDF = 2;
    static final int EXIT_TELEGRAM = 3;
    /** Longest wait for Telegram at the end of a run (many photos over a slow mobile network). */
    static final java.time.Duration TELEGRAM_TIMEOUT = java.time.Duration.ofMinutes(5);

    private Main() {
    }

    public static void main(String[] args) {
        System.exit(run(args, System.getenv(),
                new PrintStream(System.out, true, StandardCharsets.UTF_8),
                new PrintStream(System.err, true, StandardCharsets.UTF_8)));
    }

    static int run(String[] args, Map<String, String> env, PrintStream out, PrintStream err) {
        if (args.length > 0 && args[0].equals("label")) {
            return LabelCommand.run(java.util.Arrays.copyOfRange(args, 1, args.length), env, out, err,
                    OpenAiHttpClient::new);
        }
        if (args.length > 0 && args[0].equals("eval")) {
            return quadcon.protocol.label.LabelEval.run(java.util.Arrays.copyOfRange(args, 1, args.length), out, err);
        }
        Options o;
        try {
            o = Options.parse(args);
        } catch (IllegalArgumentException e) {
            err.println("Fehler: " + e.getMessage());
            err.println(Options.USAGE);
            return EXIT_FATAL;
        }
        if (o.help) {
            out.println(Options.USAGE);
            return EXIT_OK;
        }

        List<Path> files;
        try {
            files = inputFiles(o.input);
        } catch (IOException e) {
            err.println("Fehler: Eingabe nicht lesbar: " + o.input);
            return EXIT_FATAL;
        }
        if (files.isEmpty() && !o.allowEmpty) {
            err.println("Fehler: keine .json-Dateien in " + o.input);
            return EXIT_FATAL;
        }
        if (files.isEmpty()) {
            // A patrol that found no ladder is a valid result: the protocol is written, with no rows.
            out.println("Keine Leitern in " + o.input + ": leeres Protokoll.");
        }

        Config config = new Config(o.minConfidence, Config.DEFAULT_MAX_YEARS_AHEAD, o.today, o.stufe);
        List<LadderResult> results = new ProtocolRun(config).run(files);

        // 1. CSV first: this is the protocol of record.
        Path csv = o.output.resolve("protocol.csv");
        try {
            new CsvWriter().write(results, csv);
        } catch (IOException e) {
            err.println("Fehler: CSV konnte nicht geschrieben werden: " + e.getMessage());
            return EXIT_FATAL;
        }
        out.println("CSV: " + csv.toAbsolutePath());

        int exit = EXIT_OK;

        // Telegram: prepared here, but nothing is sent before every file of the run is written (below).
        TelegramNotifier notifier = null;
        boolean telegramFailed = false;
        if (o.telegram) {
            List<String> problems = new ArrayList<>();
            notifier = TelegramNotifier.fromEnvironment(env, problems, e -> err.println("Telegram: " + e));
            if (notifier == null) {
                problems.forEach(p -> err.println("Telegram: " + p));
                telegramFailed = true;
            }
        }

        // 2. One PDF per ladder. A failure for one ladder does not stop the others.
        PdfFormWriter writer = null;
        if (o.pdf) {
            try {
                writer = new PdfFormWriter(o.location);
            } catch (IOException e) {
                err.println("Fehler: " + e.getMessage());
                exit = EXIT_PDF;
            }
        }
        List<Path> pdfs = new ArrayList<>();
        for (int i = 0; i < results.size(); i++) {
            LadderResult result = results.get(i);
            Path pdf = null;
            if (writer != null) {
                try {
                    pdf = writer.write(result, o.output.resolve("pdf"), i + 1);
                } catch (IOException | RuntimeException e) {
                    err.println("Fehler: PDF für " + result.ladderId() + " fehlgeschlagen: " + e);
                    exit = EXIT_PDF;
                }
            }
            pdfs.add(pdf);
        }
        if (o.pdf) {
            out.println("PDF: " + o.output.resolve("pdf").toAbsolutePath());
        }
        try {
            new ResultsWriter().write(results, pdfs, o.output.resolve("results.json"));
        } catch (IOException e) {
            err.println("Fehler: results.json konnte nicht geschrieben werden: " + e.getMessage());
            if (exit == EXIT_OK) {
                exit = EXIT_FATAL;
            }
        }

        printSummary(results, out);

        // 3. Telegram, only now: CSV, every PDF and results.json are complete on disk, so nobody
        //    gets a message whose protocol is still being written (team decision 29 Nov).
        //    The command line run must not end before the messages are out.
        if (notifier != null) {
            for (int i = 0; i < results.size(); i++) {
                notifier.notifyLadderAsync(results.get(i), pdfs.get(i), o.location);
            }
            if (results.size() > 1) {
                notifier.notifySummaryAsync(results, o.today);
            }
            boolean inTime = notifier.awaitSent(TELEGRAM_TIMEOUT);
            List<String> errors = notifier.errors();
            notifier.close();
            if (inTime && errors.isEmpty()) {
                out.println("Telegram: gesendet");
            } else {
                telegramFailed = true;
            }
        }
        if (telegramFailed && exit == EXIT_OK) {
            exit = EXIT_TELEGRAM;
        }
        return exit;
    }

    private static List<Path> inputFiles(Path input) throws IOException {
        if (Files.isRegularFile(input)) {
            return List.of(input);
        }
        if (!Files.isDirectory(input)) {
            throw new IOException("not found");
        }
        try (Stream<Path> s = Files.list(input)) {
            return s.filter(p -> Files.isRegularFile(p))
                    .filter(p -> p.getFileName().toString().toLowerCase(java.util.Locale.ROOT).endsWith(".json"))
                    .filter(p -> !p.getFileName().toString().startsWith("."))
                    .sorted()
                    .toList();
        }
    }

    private static void printSummary(List<LadderResult> results, PrintStream out) {
        out.println();
        for (LadderResult r : results) {
            out.printf("%-20s %-13s %s%n", r.ladderId(), Texts.verdictShort(r.verdict()),
                    r.reasons().isEmpty() ? "" : Texts.describe(r.reasons().get(0)));
        }
        long ok = results.stream().filter(r -> r.verdict() == Verdict.OK).count();
        long notOk = results.stream().filter(r -> r.verdict() == Verdict.NOT_OK).count();
        long check = results.stream().filter(r -> r.verdict() == Verdict.PLEASE_CHECK).count();
        out.printf("%n%d Leitern: %d OK, %d NICHT OK, %d BITTE PRÜFEN%n", results.size(), ok, notOk, check);
    }

    /** Parsed command line. */
    static final class Options {
        static final String USAGE = """
                Plakette lesen: java -jar ladder-protocol.jar label --help
                Genauigkeit:    java -jar ladder-protocol.jar eval --truth ground_truth.json --json ORDNER
                Protokoll:      java -jar ladder-protocol.jar --input ORDNER_ODER_DATEI --output ORDNER [Optionen]
                  --input DIR|FILE      JSON-Dateien der Erkennung (eine pro Leiter)
                  --output DIR          Zielordner für protocol.csv und pdf/
                  --today YYYY-MM-DD    Stichtag für die Prüffrist (Standard: heute)
                  --min-confidence X    Konfidenz-Schwelle 0..1 (Standard: 0.8)
                  --stufe praxis|streng praxis (Standard): nur Mangel, Mangelverdacht und fehlende/unlesbare
                                        Plakette verhindern OK; streng: jeder nicht sicher geprüfte Punkt
                  --location TEXT       Standort/Abteilung für das Formular
                  --no-pdf              keine PDFs erzeugen
                  --allow-empty         ein Ordner ohne .json-Dateien ist kein Fehler: leeres Protokoll
                  --telegram            Ergebnis per Telegram senden
                                        (TELEGRAM_BOT_TOKEN und TELEGRAM_CHAT_ID müssen gesetzt sein)
                  --help                diese Hilfe""";

        Path input;
        Path output;
        LocalDate today = LocalDate.now();
        double minConfidence = Config.DEFAULT_MIN_CONFIDENCE;
        Config.Stufe stufe = Config.DEFAULT_STUFE;
        String location;
        boolean pdf = true;
        boolean telegram;
        boolean allowEmpty;
        boolean help;

        static Options parse(String[] args) {
            Options o = new Options();
            for (int i = 0; i < args.length; i++) {
                String a = args[i];
                switch (a) {
                    case "--input" -> o.input = Path.of(value(args, ++i, a));
                    case "--output" -> o.output = Path.of(value(args, ++i, a));
                    case "--today" -> {
                        String v = value(args, ++i, a);
                        try {
                            o.today = LocalDate.parse(v);
                        } catch (DateTimeParseException e) {
                            throw new IllegalArgumentException("--today erwartet YYYY-MM-DD, nicht " + v);
                        }
                    }
                    case "--min-confidence" -> {
                        String v = value(args, ++i, a);
                        try {
                            o.minConfidence = Double.parseDouble(v);
                        } catch (NumberFormatException e) {
                            throw new IllegalArgumentException("--min-confidence erwartet eine Zahl, nicht " + v);
                        }
                        if (!(o.minConfidence > 0 && o.minConfidence <= 1)) {
                            throw new IllegalArgumentException("--min-confidence muss in (0, 1] liegen");
                        }
                    }
                    case "--stufe" -> {
                        String v = value(args, ++i, a);
                        try {
                            o.stufe = Config.Stufe.valueOf(v.strip().toUpperCase(java.util.Locale.ROOT));
                        } catch (IllegalArgumentException e) {
                            throw new IllegalArgumentException("--stufe erwartet praxis oder streng, nicht " + v);
                        }
                    }
                    case "--location" -> o.location = value(args, ++i, a);
                    case "--no-pdf" -> o.pdf = false;
                    case "--telegram" -> o.telegram = true;
                    case "--allow-empty" -> o.allowEmpty = true;
                    case "--help", "-h" -> o.help = true;
                    default -> throw new IllegalArgumentException("unbekannte Option " + a);
                }
            }
            if (!o.help && (o.input == null || o.output == null)) {
                throw new IllegalArgumentException("--input und --output sind Pflicht");
            }
            return o;
        }

        private static String value(String[] args, int i, String option) {
            if (i >= args.length || args[i].startsWith("--")) {
                throw new IllegalArgumentException(option + " braucht einen Wert");
            }
            return args[i];
        }
    }
}

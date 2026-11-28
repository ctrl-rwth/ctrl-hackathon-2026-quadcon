package quadcon.protocol.label;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import quadcon.protocol.input.InputReader;
import quadcon.protocol.input.LabelData;
import quadcon.protocol.input.StrictJson;
import quadcon.protocol.model.Status;
import quadcon.protocol.rules.Config;
import quadcon.protocol.rules.Identity;
import quadcon.protocol.rules.ItemResult;
import quadcon.protocol.rules.LabelRules;

/**
 * Compares label JSON files (output of the {@code label} command) with a hand-made ground truth.
 *
 * <p>{@code java -jar ladder-protocol.jar eval --truth protocol/eval/ground_truth.json --json DIR}
 *
 * <p>Per field: correct / wrong / missing (truth has a value, reader returned null) /
 * invented (truth is null, reader returned a value). The inspection outcome is computed with the
 * real protocol rules. A DANGEROUS error is "VALID" when the truth is not VALID.
 */
public final class LabelEval {

    static final List<String> FIELDS = List.of("manufacturer", "ladder_type", "tread_type", "material",
            "rungs", "length_m", "article_number", "ladder_id", "inspection");

    enum Outcome { RICHTIG, FALSCH, FEHLT, ERFUNDEN }

    /** Result of one evaluation run. */
    public record Report(Map<String, int[]> perField, int dangerous, List<String> lines) {

        /** counts: index = Outcome.ordinal() */
        int correct(String field) {
            return perField.get(field)[Outcome.RICHTIG.ordinal()];
        }

        int total(String field) {
            int[] c = perField.get(field);
            return c[0] + c[1] + c[2] + c[3];
        }
    }

    private LabelEval() {
    }

    public static int run(String[] args, PrintStream out, PrintStream err) {
        Path truth = null;
        Path dir = null;
        double minConfidence = Config.DEFAULT_MIN_CONFIDENCE;
        for (int i = 0; i < args.length; i++) {
            String option = args[i];
            if (!option.equals("--truth") && !option.equals("--json") && !option.equals("--min-confidence")) {
                err.println("Fehler: unbekannte Option " + option);
                return 1;
            }
            if (i + 1 >= args.length) {
                err.println("Fehler: " + option + " braucht einen Wert");
                return 1;
            }
            String value = args[++i];
            switch (option) {
                case "--truth" -> truth = Path.of(value);
                case "--json" -> dir = Path.of(value);
                default -> {
                    try {
                        minConfidence = Double.parseDouble(value);
                    } catch (NumberFormatException e) {
                        err.println("Fehler: --min-confidence erwartet eine Zahl, nicht " + value);
                        return 1;
                    }
                }
            }
        }
        if (truth == null || dir == null) {
            err.println("Aufruf: java -jar ladder-protocol.jar eval --truth ground_truth.json --json ORDNER");
            return 1;
        }
        try {
            Report r = evaluate(truth, dir, minConfidence);
            r.lines().forEach(out::println);
            return 0;
        } catch (IOException | IllegalArgumentException e) {
            err.println("Fehler: " + e.getMessage());
            return 1;
        }
    }

    public static Report evaluate(Path truthFile, Path jsonDir, double minConfidence) throws IOException {
        JsonObject truth = StrictJson.parse(Files.readString(truthFile, StandardCharsets.UTF_8)).getAsJsonObject();
        LocalDate reference = LocalDate.parse(truth.get("reference_date").getAsString());
        Config config = new Config(minConfidence, Config.DEFAULT_MAX_YEARS_AHEAD, reference);
        JsonObject photos = truth.getAsJsonObject("photos");

        Map<String, int[]> perField = new LinkedHashMap<>();
        FIELDS.forEach(f -> perField.put(f, new int[Outcome.values().length]));
        List<String> lines = new ArrayList<>();
        int dangerous = 0;
        InputReader reader = new InputReader();
        int idReadable = 0;
        int idFound = 0;

        for (var e : photos.entrySet()) {
            String photo = e.getKey();
            JsonObject expected = e.getValue().getAsJsonObject();
            Path json = jsonDir.resolve(photo.replaceFirst("\\.[^.]+$", "") + ".json");
            LabelData label = Files.isRegularFile(json) ? reader.read(json).label() : null;

            Map<String, String> got = new LinkedHashMap<>();
            got.put("manufacturer", label == null ? null : label.manufacturer());
            got.put("ladder_type", label == null || label.type() == null ? null : label.type().name());
            got.put("tread_type", label == null || label.tread() == null ? null : label.tread().name());
            got.put("material", label == null || label.material() == null ? null : label.material().name());
            got.put("rungs", label == null || label.rungs() == null ? null : String.valueOf(label.rungs()));
            got.put("length_m", label == null || label.lengthM() == null ? null
                    : String.format(Locale.ROOT, "%.2f", label.lengthM()));
            got.put("article_number", label == null ? null : label.articleNumber());
            got.put("ladder_id", Identity.resolve(label, config).id());
            got.put("inspection", inspection(label, reference, config));

            List<String> problems = new ArrayList<>();
            JsonElement idTruth = expected.get("ladder_id");
            if (idTruth != null && hasValue(idTruth)) {
                idReadable++;
                if (got.get("ladder_id") != null && compare("ladder_id", idTruth, got.get("ladder_id")) == Outcome.RICHTIG) {
                    idFound++;
                } else {
                    problems.add("ladder_id: nicht gefunden (lesbar wäre " + idTruth + ")");
                }
            }
            for (String field : FIELDS) {
                if (!expected.has(field)) {
                    continue;
                }
                Outcome o = compare(field, expected.get(field), got.get(field));
                perField.get(field)[o.ordinal()]++;
                if (o != Outcome.RICHTIG) {
                    problems.add(field + ": " + o + " (gelesen " + got.get(field) + ", soll " + expected.get(field) + ")");
                }
                if (field.equals("inspection") && "VALID".equals(got.get(field)) && o != Outcome.RICHTIG) {
                    dangerous++;
                    problems.add("!!! GEFÄHRLICH: Plakette als gültig gelesen");
                }
            }
            lines.add(String.format("%-14s %s", photo, problems.isEmpty() ? "alles richtig" : String.join("; ", problems)));
        }

        lines.add("");
        lines.add(String.format("%-16s %8s %7s %6s %6s %9s", "Feld", "richtig", "falsch", "fehlt", "erfunden", "Quote"));
        for (String field : FIELDS) {
            int[] c = perField.get(field);
            int total = c[0] + c[1] + c[2] + c[3];
            if (total == 0) {
                continue;
            }
            lines.add(String.format("%-16s %8d %7d %6d %6d %8.0f%%", field, c[0], c[1], c[2], c[3], 100.0 * c[0] / total));
        }
        lines.add("");
        lines.add("Leiter-ID gefunden (wo lesbar): " + idFound + " von " + idReadable);
        lines.add("Gefährliche Fehler (Plakette fälschlich gültig): " + dangerous);
        return new Report(perField, dangerous, lines);
    }

    /** Inspection outcome with the real protocol rules: VALID, OVERDUE, EMPTY or UNKNOWN. */
    static String inspection(LabelData l, LocalDate reference, Config config) {
        if (l == null) {
            return "UNKNOWN";
        }
        ItemResult present = LabelRules.present(l, config);
        ItemResult valid = LabelRules.valid(l, present, reference, config);
        if (valid.status() == Status.OK) {
            return "VALID";
        }
        if (valid.status() == Status.DEFECT) {
            return Boolean.TRUE.equals(l.gridEmpty()) ? "EMPTY" : "OVERDUE";
        }
        return "UNKNOWN";
    }

    /** Truth has at least one non-null value. */
    private static boolean hasValue(JsonElement truth) {
        if (truth.isJsonArray()) {
            for (JsonElement e : truth.getAsJsonArray()) {
                if (!e.isJsonNull()) {
                    return true;
                }
            }
            return false;
        }
        return !truth.isJsonNull();
    }

    static Outcome compare(String field, JsonElement expected, String got) {
        List<JsonElement> options = new ArrayList<>();
        if (expected.isJsonArray()) {
            JsonArray a = expected.getAsJsonArray();
            a.forEach(options::add);
        } else {
            options.add(expected);
        }
        boolean nullAllowed = options.stream().anyMatch(JsonElement::isJsonNull);
        if (got == null) {
            return nullAllowed ? Outcome.RICHTIG : Outcome.FEHLT;
        }
        for (JsonElement o : options) {
            if (!o.isJsonNull() && same(field, o, got)) {
                return Outcome.RICHTIG;
            }
        }
        boolean onlyNull = options.stream().allMatch(JsonElement::isJsonNull);
        return onlyNull ? Outcome.ERFUNDEN : Outcome.FALSCH;
    }

    private static boolean same(String field, JsonElement expected, String got) {
        return switch (field) {
            case "length_m" -> Math.abs(expected.getAsDouble() - Double.parseDouble(got)) < 0.005;
            case "rungs" -> expected.getAsInt() == Integer.parseInt(got);
            case "article_number", "ladder_id" -> norm(expected.getAsString()).equals(norm(got));
            default -> expected.getAsString().equalsIgnoreCase(got.strip());
        };
    }

    private static String norm(String s) {
        return s.replaceAll("\\s+", "").toUpperCase(Locale.ROOT);
    }
}

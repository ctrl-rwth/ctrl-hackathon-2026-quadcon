package quadcon.protocol.input;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.InvalidPathException;
import java.nio.file.Path;
import java.util.List;
import java.util.Optional;
import java.util.function.Function;

/**
 * Typed, fail-safe access to JSON fields. Missing or null fields return null.
 * Fields with the wrong type also return null and add an issue. Nothing here throws.
 */
final class Fields {

    static final int MAX_TEXT_LENGTH = 500;

    private final List<String> issues;
    private final Path baseDir;

    Fields(List<String> issues, Path baseDir) {
        this.issues = issues;
        this.baseDir = baseDir;
    }

    private static boolean absent(JsonObject o, String key) {
        return o == null || !o.has(key) || o.get(key).isJsonNull();
    }

    private void wrongType(String path, String expected) {
        issues.add("Feld \"" + path + "\": " + expected + " erwartet");
    }

    JsonObject obj(JsonObject o, String key, String path) {
        if (absent(o, key)) {
            return null;
        }
        JsonElement e = o.get(key);
        if (!e.isJsonObject()) {
            wrongType(path, "Objekt");
            return null;
        }
        return e.getAsJsonObject();
    }

    JsonArray arr(JsonObject o, String key, String path) {
        if (absent(o, key)) {
            return null;
        }
        JsonElement e = o.get(key);
        if (!e.isJsonArray()) {
            wrongType(path, "Liste");
            return null;
        }
        return e.getAsJsonArray();
    }

    /** Text with control characters replaced and length limited. */
    String text(JsonObject o, String key, String path) {
        if (absent(o, key)) {
            return null;
        }
        JsonElement e = o.get(key);
        if (!e.isJsonPrimitive() || !e.getAsJsonPrimitive().isString()) {
            wrongType(path, "Text");
            return null;
        }
        String s = e.getAsString().replaceAll("\\p{Cntrl}", " ").strip();
        if (s.length() > MAX_TEXT_LENGTH) {
            s = s.substring(0, MAX_TEXT_LENGTH) + "…";
        }
        return s.isEmpty() ? null : s;
    }

    Double number(JsonObject o, String key, String path) {
        if (absent(o, key)) {
            return null;
        }
        JsonElement e = o.get(key);
        if (!e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber()) {
            wrongType(path, "Zahl");
            return null;
        }
        double d = e.getAsDouble();
        if (!Double.isFinite(d)) {
            wrongType(path, "endliche Zahl");
            return null;
        }
        return d;
    }

    Integer integer(JsonObject o, String key, String path) {
        if (absent(o, key)) {
            return null;
        }
        JsonElement e = o.get(key);
        if (!e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber()) {
            wrongType(path, "ganze Zahl");
            return null;
        }
        try {
            return new BigDecimal(e.getAsString()).intValueExact();
        } catch (ArithmeticException | NumberFormatException ex) {
            wrongType(path, "ganze Zahl");
            return null;
        }
    }

    /** List of whole numbers; any invalid element makes the whole list null (with an issue). */
    java.util.List<Integer> integerList(JsonObject o, String key, String path) {
        JsonArray a = arr(o, key, path);
        if (a == null) {
            return null;
        }
        java.util.List<Integer> out = new java.util.ArrayList<>();
        for (int i = 0; i < a.size(); i++) {
            JsonElement e = a.get(i);
            try {
                if (!e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber()) {
                    throw new NumberFormatException();
                }
                out.add(new BigDecimal(e.getAsString()).intValueExact());
            } catch (ArithmeticException | NumberFormatException ex) {
                wrongType(path, "Liste ganzer Zahlen");
                return null;
            }
        }
        return out;
    }

    /** Confidence must be a number in [0, 1]. */
    Double confidence(JsonObject o, String key, String path) {
        Double d = number(o, key, path);
        if (d != null && (d < 0.0 || d > 1.0)) {
            issues.add("Feld \"" + path + "\": Konfidenz muss zwischen 0 und 1 liegen, ist " + d);
            return null;
        }
        return d;
    }

    Boolean bool(JsonObject o, String key, String path) {
        if (absent(o, key)) {
            return null;
        }
        JsonElement e = o.get(key);
        if (!e.isJsonPrimitive() || !((JsonPrimitive) e).isBoolean()) {
            wrongType(path, "true/false");
            return null;
        }
        return e.getAsBoolean();
    }

    /** Enum from text; unknown values add an issue and return null. */
    <E> E enumValue(JsonObject o, String key, String path, Function<String, Optional<E>> parser) {
        String s = text(o, key, path);
        if (s == null) {
            return null;
        }
        Optional<E> v = parser.apply(s);
        if (v.isEmpty()) {
            issues.add("Feld \"" + path + "\": unbekannter Wert \"" + s + "\"");
            return null;
        }
        return v.get();
    }

    /** Photo path relative to the JSON file. Missing files add an issue and return null. */
    Path photo(JsonObject o, String key, String path) {
        String s = text(o, key, path);
        if (s == null) {
            return null;
        }
        Path p;
        try {
            p = Path.of(s);
        } catch (InvalidPathException ex) {
            issues.add("Feld \"" + path + "\": ungültiger Pfad \"" + s + "\"");
            return null;
        }
        if (!p.isAbsolute()) {
            p = baseDir.resolve(p);
        }
        p = p.normalize();
        if (!Files.isRegularFile(p)) {
            issues.add("Foto nicht gefunden: " + s);
            return null;
        }
        return p;
    }
}

package quadcon.protocol.input;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.google.gson.Strictness;
import com.google.gson.stream.JsonReader;
import com.google.gson.stream.JsonToken;
import java.io.IOException;
import java.io.StringReader;
import java.math.BigDecimal;

/**
 * Strict JSON parser on top of Gson's streaming reader.
 *
 * <p>Rejects what Gson's default parser silently accepts: comments, single quotes, unquoted
 * strings, NaN, trailing data, and duplicate keys (with duplicates, Gson keeps the last value,
 * so {"finding":"DEFECT","finding":"OK"} would become OK).
 */
public final class StrictJson {

    private static final int MAX_DEPTH = 32;

    private StrictJson() {
    }

    /** @throws IllegalArgumentException with a German message if the text is not strict, valid JSON */
    public static JsonElement parse(String text) {
        try (JsonReader reader = new JsonReader(new StringReader(text))) {
            reader.setStrictness(Strictness.STRICT);
            JsonElement root = read(reader, 0);
            if (reader.peek() != JsonToken.END_DOCUMENT) {
                throw new IllegalArgumentException("Daten nach dem Ende des JSON-Dokuments");
            }
            return root;
        } catch (IOException | IllegalStateException | NumberFormatException e) {
            // Gson throws MalformedJsonException (an IOException) or IllegalStateException
            throw new IllegalArgumentException("Ungültiges JSON: " + e.getMessage(), e);
        }
    }

    private static JsonElement read(JsonReader r, int depth) throws IOException {
        if (depth > MAX_DEPTH) {
            throw new IllegalArgumentException("JSON zu tief verschachtelt");
        }
        switch (r.peek()) {
            case BEGIN_OBJECT -> {
                JsonObject obj = new JsonObject();
                r.beginObject();
                while (r.hasNext()) {
                    String key = r.nextName();
                    if (obj.has(key)) {
                        throw new IllegalArgumentException("Doppelter Schlüssel: \"" + key + "\"");
                    }
                    obj.add(key, read(r, depth + 1));
                }
                r.endObject();
                return obj;
            }
            case BEGIN_ARRAY -> {
                JsonArray arr = new JsonArray();
                r.beginArray();
                while (r.hasNext()) {
                    arr.add(read(r, depth + 1));
                }
                r.endArray();
                return arr;
            }
            case STRING -> {
                return new JsonPrimitive(r.nextString());
            }
            case NUMBER -> {
                return new JsonPrimitive(new BigDecimal(r.nextString()));
            }
            case BOOLEAN -> {
                return new JsonPrimitive(r.nextBoolean());
            }
            case NULL -> {
                r.nextNull();
                return JsonNull.INSTANCE;
            }
            default -> throw new IllegalArgumentException("Unerwartetes Token: " + r.peek());
        }
    }
}

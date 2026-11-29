package quadcon.protocol.label;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import java.io.IOException;
import java.util.Base64;
import java.util.List;
import quadcon.protocol.input.StrictJson;

/**
 * Asks a vision-language model to read the inspection label, with a strict JSON schema.
 * Accuracy over completeness: the prompt allows and asks for null instead of guessing.
 */
public final class LabelVlm {

    /**
     * Keys of the answer, in schema order. The two transcription fields come first on purpose:
     * the model has to write down what it sees before it decides (fewer misreadings).
     */
    public static final List<String> KEYS = List.of(
            "label_text", "inspection_marking",
            "label_found", "readable", "manufacturer", "ladder_type", "material", "tread_type",
            "rungs", "length_m", "article_number", "ladder_id", "purchase_date",
            "inspection_grid_empty", "marked_months", "next_inspection_year", "next_inspection_month",
            "inspection_confidence", "id_confidence", "notes");

    /** Keys of the locate answer (first stage). */
    public static final List<String> LOCATE_KEYS = List.of("type_label_box", "inspection_box", "serial_box");

    static final String LOCATE_INSTRUCTIONS = """
            Find three regions in this photo of a ladder and return bounding boxes as
            [x_min, y_min, x_max, y_max], normalised to 0..1 of image width and height, origin top-left:
            - type_label_box: the manufacturer/type label with the product data (name, article number,
              length, steps, serial number). null if not visible.
            - inspection_box: the periodic inspection marking: the grid "Nächste regelmäßige Leiternprüfung"
              with year and month boxes, or a round sticker "nächster Prüftermin". null if not visible.
            - serial_box: the printed serial number of THIS ladder: usually the short text (letters and digits,
              e.g. on a white stripe) under or next to the barcode on the round factory sticker
              ("Endkontrolle"), or a "Serien-Nr." line. Tight box around that text and its barcode.
              null if not visible.
            Make type_label_box and inspection_box generous: include the complete label or sticker with some margin.""";

    static final String SYSTEM = """
            You read German ladder labels from photos for a safety inspection protocol.
            Accuracy matters more than completeness. If a value is not clearly legible in the photo,
            return null. Never guess, never infer from typical values, never invent numbers.""";

    static final String INSTRUCTIONS = """
            The first image is the whole photo. Each following image is an enlarged crop of the SAME photo;
            the text before each image says what it shows. The serial number crop is given in four
            rotations (0, 90, 180, 270 degrees) because the sticker is often glued at an angle or upside
            down: read it from the rotation where the characters stand upright. Combine all images.
            The photo shows a ladder or a close-up of its labels. Read:
            - The manufacturer/type label (e.g. orange Layher label, white euroline label).
            - The periodic inspection marking.

            First transcribe, then decide:
            - label_text: copy the relevant printed and handwritten text and numbers exactly as you see them,
              digit by digit (type name, article number, serial number under barcodes, length, number of
              steps, "Serien-Nr.", "Interne Leiter-Kennzeichnung"). Write "?" for an unreadable character.
            - inspection_marking: describe what is written or marked in each row of the inspection grid
              ("Nächste regelmäßige Leiternprüfung") or on a "nächster Prüftermin" sticker: the handwritten
              year and which month boxes are crossed/punched/marked. Say "nicht sichtbar" if there is none.
            Then fill the other fields consistently with your transcription.

            Fields:
            - label_found: is any manufacturer/type/inspection label visible at all?
            - readable: false if a label is present but so dirty/damaged/blurred that the next inspection
              date cannot be read. null if unsure.
            - ladder_type: Stehleiter/Stufenstehleiter/Doppelleiter -> STEPLADDER, Anlegeleiter -> LEANING_LADDER,
              Mehrzweckleiter -> MULTIPURPOSE_LADDER, Schiebeleiter -> EXTENSION_LADDER,
              Podestleiter/Plattformleiter -> PLATFORM_LADDER, Seilzugleiter -> ROPE_LADDER,
              Steckleiter -> SECTION_LADDER, Tritt -> STEP_STOOL. Only from label text.
              A Tritt with a platform ("Plattformtritt", "Tritt mit Plattform", "Podesttritt",
              "Alu-Tritt") is STEP_STOOL, not PLATFORM_LADDER.
            - tread_type: "Stufen" -> STEPS, "Sprossen" -> RUNGS. Only from label text.
            - material: "Alu" -> ALUMINIUM, "Holz" -> WOOD, "Stahl" -> STEEL, "Kunststoff" -> PLASTIC,
              "Edelstahl" -> STAINLESS_STEEL. Only if written on the label.
            - purchase_date: the purchase date ("Kaufdatum") as YYYY-MM-DD, only if a full date is
              written; null if the field is empty, dotted or unreadable.
            - rungs: number of steps/rungs printed on the label ("Stufen Anzahl", "Stufen 8").
            - length_m: ladder length in metres ("Leiternlänge", "Leitern Länge [m]").
            - article_number: article/type number (Layher: four digits, dot, three digits; euroline: the
              digits after the product name). Not the EAN under the barcode. If exactly one character is
              unreadable, write "?" for it; if more are unreadable, null.
            - ladder_id: the ID of THIS individual ladder: the serial number printed in plain text under the
              barcode of the round factory sticker (Layher: the two letters L and E followed by exactly six
              DIGITS 0-9; in that font a 7 can look like a T, but after LE there are only digits), "Serien-Nr.",
              or "Interne Leiter-Kennzeichnung" / inventory number. Not the article number, not the EAN.
              Prefer the printed serial number over a handwritten mark.
              Only characters you can actually read in this photo; if any character is unreadable, null.
              Do not "correct" characters: report exactly what is printed.
            Never copy example values or patterns from these instructions; read only from the photo.
            - Next periodic inspection:
              * Layher grid "Nächste regelmäßige Leiternprüfung": rows with a handwritten year left
                ("(Jahr)") and month boxes 01-12; the month is marked by a cross, stroke, punch or sticker.
                Use the LAST row that has a year written in it.
              * Round sticker "nächster Prüftermin": use only if a year/month is clearly marked.
              * A row counts as an inspection entry ONLY if a year is written in it. Marks or dirt in the
                month boxes of a row without a year are not an entry (mention them in inspection_marking).
              * inspection_grid_empty: true if an inspection grid/sticker is visible and NO row has a year
                written in it. false if at least one row has a year. null if no grid is visible.
              * marked_months: ALL month numbers (1-12) in the row with the year that show any mark at all
                (cross, stroke, punch, smudge). If one stroke touches two boxes, list both. [] if none.
              * next_inspection_year: 4 digits ("26" -> 2026).
              * next_inspection_month: 1-12, ONLY if exactly one month is clearly marked; otherwise null.
            - IMPORTANT: the round sticker "Endkontrolle <year>" (purple or yellow, with barcode and a ring of
              month numbers 1-12) is the manufacturer's final factory check. It is NOT the next periodic
              inspection. Never use its year or months for next_inspection_*.
            - inspection_confidence: 0..1, probability that your reading of the inspection marking is exactly
              right (label_found, readable, inspection_grid_empty, marked_months, year, month), INCLUDING an
              empty or not visible marking. Not about the ladder ID.
            - id_confidence: 0..1, probability that ladder_id is exactly right, character by character.
              Use 0 if ladder_id is null.
            Be calibrated: 0.95 means you would be wrong only 1 time in 20.
            - notes: short remark in German about anything unclear (or null).""";

    private final VlmClient client;
    private final String model;

    public LabelVlm(VlmClient client, String model) {
        this.client = client;
        this.model = model;
    }

    /** Name of the OpenAI model, for traceability. */
    public String model() {
        return model;
    }

    /** An image to send: bytes and MIME type. */
    public record Image(byte[] data, String mimeType, String caption) {

        /** Without caption (the whole photo). */
        public Image(byte[] data, String mimeType) {
            this(data, mimeType, null);
        }
    }

    /** One reading of all images together. @throws IOException on API errors, refusals or malformed answers */
    public Reading read(List<Image> images) throws IOException {
        String response = client.complete(request(model, images));
        return parse(response, KEYS);
    }

    /** Boxes [x0, y0, x1, y1] normalised to 0..1; null if not found or invalid. */
    public record Regions(double[] typeLabel, double[] inspection, double[] serial, long inputTokens, long outputTokens) {
    }

    /** First stage: where are the type label and the inspection marking? */
    public Regions locate(Image whole) throws IOException {
        Reading r = parse(client.complete(locateRequest(model, whole)), LOCATE_KEYS);
        return new Regions(box(r.answer().get("type_label_box")), box(r.answer().get("inspection_box")),
                box(r.answer().get("serial_box")), r.inputTokens(), r.outputTokens());
    }

    /** Validates a box; small overshoots are clamped, anything else gives null. */
    static double[] box(JsonElement e) {
        if (e == null || !e.isJsonArray() || e.getAsJsonArray().size() != 4) {
            return null;
        }
        double[] b = new double[4];
        for (int i = 0; i < 4; i++) {
            JsonElement v = e.getAsJsonArray().get(i);
            if (!v.isJsonPrimitive() || !v.getAsJsonPrimitive().isNumber()) {
                return null;
            }
            double d = v.getAsDouble();
            if (!Double.isFinite(d) || d < -0.05 || d > 1.05) {
                return null;
            }
            b[i] = Math.max(0.0, Math.min(1.0, d));
        }
        if (b[2] - b[0] < 0.01 || b[3] - b[1] < 0.01) {
            return null;
        }
        return b;
    }

    static String locateRequest(String model, Image whole) {
        JsonObject root = new JsonObject();
        root.addProperty("model", model);
        JsonArray messages = new JsonArray();
        JsonObject user = new JsonObject();
        user.addProperty("role", "user");
        JsonArray content = new JsonArray();
        JsonObject text = new JsonObject();
        text.addProperty("type", "text");
        text.addProperty("text", LOCATE_INSTRUCTIONS);
        content.add(text);
        content.add(imagePart(whole));
        user.add("content", content);
        messages.add(user);
        root.add("messages", messages);

        JsonObject props = new JsonObject();
        props.add("type_label_box", nullableNumberArray());
        props.add("inspection_box", nullableNumberArray());
        props.add("serial_box", nullableNumberArray());
        JsonObject schema = new JsonObject();
        schema.addProperty("type", "object");
        schema.add("properties", props);
        JsonArray required = new JsonArray();
        LOCATE_KEYS.forEach(required::add);
        schema.add("required", required);
        schema.addProperty("additionalProperties", false);
        root.add("response_format", format("label_regions", schema));
        return root.toString();
    }

    private static JsonObject nullableNumberArray() {
        JsonObject o = nullable("array");
        o.add("items", type("number"));
        return o;
    }

    private static JsonObject format(String name, JsonObject schema) {
        JsonObject format = new JsonObject();
        format.addProperty("type", "json_schema");
        JsonObject js = new JsonObject();
        js.addProperty("name", name);
        js.addProperty("strict", true);
        js.add("schema", schema);
        format.add("json_schema", js);
        return format;
    }

    private static JsonObject imagePart(Image image) {
        JsonObject img = new JsonObject();
        img.addProperty("type", "image_url");
        JsonObject url = new JsonObject();
        url.addProperty("url", "data:" + image.mimeType() + ";base64,"
                + Base64.getEncoder().encodeToString(image.data()));
        url.addProperty("detail", "high");
        img.add("image_url", url);
        return img;
    }

    /** Raw answer (keys of {@link #KEYS}) plus token usage for cost tracking. */
    public record Reading(JsonObject answer, long inputTokens, long outputTokens) {
    }

    static String request(String model, List<Image> images) {
        JsonObject root = new JsonObject();
        root.addProperty("model", model);

        JsonArray messages = new JsonArray();
        JsonObject system = new JsonObject();
        system.addProperty("role", "system");
        system.addProperty("content", SYSTEM);
        messages.add(system);

        JsonObject user = new JsonObject();
        user.addProperty("role", "user");
        JsonArray content = new JsonArray();
        JsonObject text = new JsonObject();
        text.addProperty("type", "text");
        text.addProperty("text", INSTRUCTIONS);
        content.add(text);
        for (Image image : images) {
            if (image.caption() != null) {
                JsonObject caption = new JsonObject();
                caption.addProperty("type", "text");
                caption.addProperty("text", image.caption());
                content.add(caption);
            }
            content.add(imagePart(image));
        }
        user.add("content", content);
        messages.add(user);
        root.add("messages", messages);
        root.add("response_format", format("ladder_label", schema()));
        return root.toString();
    }

    static JsonObject schema() {
        JsonObject props = new JsonObject();
        props.add("label_text", nullable("string"));
        props.add("inspection_marking", nullable("string"));
        props.add("label_found", type("boolean"));
        props.add("readable", nullable("boolean"));
        props.add("manufacturer", nullable("string"));
        props.add("ladder_type", nullableEnum("STEPLADDER", "LEANING_LADDER", "MULTIPURPOSE_LADDER",
                "EXTENSION_LADDER", "PLATFORM_LADDER", "ROPE_LADDER", "SECTION_LADDER", "STEP_STOOL", "OTHER"));
        props.add("material", nullableEnum("ALUMINIUM", "STEEL", "PLASTIC", "STAINLESS_STEEL", "WOOD"));
        props.add("tread_type", nullableEnum("STEPS", "RUNGS"));
        props.add("rungs", nullable("integer"));
        props.add("length_m", nullable("number"));
        props.add("article_number", nullable("string"));
        props.add("ladder_id", nullable("string"));
        props.add("purchase_date", nullable("string"));
        props.add("inspection_grid_empty", nullable("boolean"));
        JsonObject months = nullable("array");
        months.add("items", type("integer"));
        props.add("marked_months", months);
        props.add("next_inspection_year", nullable("integer"));
        props.add("next_inspection_month", nullable("integer"));
        props.add("inspection_confidence", type("number"));
        props.add("id_confidence", type("number"));
        props.add("notes", nullable("string"));

        JsonObject schema = new JsonObject();
        schema.addProperty("type", "object");
        schema.add("properties", props);
        JsonArray required = new JsonArray();
        KEYS.forEach(required::add);
        schema.add("required", required);
        schema.addProperty("additionalProperties", false);
        return schema;
    }

    private static JsonObject type(String t) {
        JsonObject o = new JsonObject();
        o.addProperty("type", t);
        return o;
    }

    private static JsonObject nullable(String t) {
        JsonObject o = new JsonObject();
        JsonArray types = new JsonArray();
        types.add(t);
        types.add("null");
        o.add("type", types);
        return o;
    }

    private static JsonObject nullableEnum(String... values) {
        JsonObject o = nullable("string");
        JsonArray e = new JsonArray();
        for (String v : values) {
            e.add(v);
        }
        e.add(JsonNull.INSTANCE);
        o.add("enum", e);
        return o;
    }

    static Reading parse(String responseBody) throws IOException {
        return parse(responseBody, KEYS);
    }

    /** Extracts the answer from a chat-completions response; every key must be present. */
    static Reading parse(String responseBody, List<String> keys) throws IOException {
        JsonObject root;
        try {
            JsonElement e = StrictJson.parse(responseBody);
            root = e.getAsJsonObject();
            JsonObject choice = root.getAsJsonArray("choices").get(0).getAsJsonObject();
            String finish = str(choice, "finish_reason");
            JsonObject message = choice.getAsJsonObject("message");
            String refusal = str(message, "refusal");
            if (refusal != null) {
                throw new IOException("Modell verweigert die Antwort");
            }
            if ("length".equals(finish)) {
                throw new IOException("Antwort abgeschnitten");
            }
            String content = str(message, "content");
            if (content == null) {
                throw new IOException("leere Antwort");
            }
            JsonObject answer = StrictJson.parse(content).getAsJsonObject();
            for (String key : keys) {
                if (!answer.has(key)) {
                    throw new IOException("Antwort ohne Feld " + key);
                }
            }
            long in = 0;
            long out = 0;
            if (root.has("usage") && root.get("usage").isJsonObject()) {
                JsonObject u = root.getAsJsonObject("usage");
                in = u.has("prompt_tokens") ? u.get("prompt_tokens").getAsLong() : 0;
                out = u.has("completion_tokens") ? u.get("completion_tokens").getAsLong() : 0;
            }
            return new Reading(answer, in, out);
        } catch (IllegalArgumentException | IllegalStateException | ClassCastException
                 | IndexOutOfBoundsException | NullPointerException | UnsupportedOperationException e) {
            throw new IOException("unerwartete Antwort vom Modell");
        }
    }

    private static String str(JsonObject o, String key) {
        if (o == null || !o.has(key) || o.get(key).isJsonNull()) {
            return null;
        }
        JsonElement e = o.get(key);
        return e instanceof JsonPrimitive p && p.isString() ? p.getAsString() : null;
    }
}

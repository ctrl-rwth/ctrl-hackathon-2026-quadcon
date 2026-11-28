package quadcon.protocol.label;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import javax.imageio.ImageIO;
import quadcon.protocol.input.InputReader;

/**
 * Turns one label photo into one ladder JSON file (format of {@link InputReader}), filling the
 * "label" block. Fail-safe: whatever goes wrong leaves fields null, which the protocol rules treat
 * as unclear; nothing here can make a ladder OK by itself.
 *
 * <ul>
 *   <li>Barcodes (ZXing): non-product barcode -> ladder_id_barcode, EAN -> "ean" (info only).</li>
 *   <li>VLM: asked {@code runs} times independently. Fields where the answers differ become null.
 *       If fewer answers than requested arrive, confidence is removed (no OK without cross-check).</li>
 * </ul>
 */
public final class LabelReader {

    static final long MAX_IMAGE_BYTES = 4L * 1024 * 1024;
    static final int MAX_IMAGE_SIDE = 2048;

    /** Free-text fields: never compared between runs, the first non-null one is kept. */
    static final java.util.Set<String> FREE_TEXT = java.util.Set.of("notes", "label_text", "inspection_marking");

    /** Known ladder manufacturers; near-misses of the VLM ("eurolite") are mapped to these. */
    static final List<String> KNOWN_MANUFACTURERS = List.of(
            "Layher", "euroline", "Hymer", "Zarges", "Krause", "Günzburger", "Hailo", "Munk", "Altrex", "Svelt");

    private final BarcodeScanner scanner;
    private final LabelVlm vlm;
    private final int runs;
    private final Clock clock;
    private final boolean locate;

    /** @param vlm null = barcode only */
    public LabelReader(BarcodeScanner scanner, LabelVlm vlm, int runs, Clock clock) {
        this(scanner, vlm, runs, clock, false);
    }

    /** @param locate first ask where label and inspection marking are, then send enlarged crops */
    public LabelReader(BarcodeScanner scanner, LabelVlm vlm, int runs, Clock clock, boolean locate) {
        if (runs < 1) {
            throw new IllegalArgumentException("runs must be >= 1");
        }
        this.scanner = scanner;
        this.vlm = vlm;
        this.runs = runs;
        this.clock = clock;
        this.locate = locate;
    }

    /** ladderJson is always complete and writable; errors explain what is missing. */
    public record Result(JsonObject ladderJson, List<String> errors, long inputTokens, long outputTokens) {
    }

    public Result read(Path photo) {
        List<String> errors = new ArrayList<>();
        Path abs = photo.toAbsolutePath().normalize();

        // 1. barcodes
        List<BarcodeScanner.Barcode> codes = List.of();
        try {
            codes = scanner.scan(abs);
        } catch (IOException | RuntimeException e) {
            errors.add("Barcode-Scan fehlgeschlagen: " + e.getMessage());
        }
        List<String> serials = codes.stream().filter(c -> !c.productCode()).map(BarcodeScanner.Barcode::text)
                .distinct().toList();
        String ean = codes.stream().filter(BarcodeScanner.Barcode::productCode).map(BarcodeScanner.Barcode::text)
                .findFirst().orElse(null);
        String serial = serials.size() == 1 ? serials.get(0) : null;
        if (serials.size() > 1) {
            errors.add("mehrere Seriennummer-Barcodes, keiner verwendet: " + serials);
        }

        // 2. VLM, several independent runs
        List<JsonObject> answers = new ArrayList<>();
        long in = 0;
        long out = 0;
        List<String> notes = new ArrayList<>();
        JsonObject regionsJson = null;
        if (vlm != null) {
            List<LabelVlm.Image> images = null;
            try {
                LabelVlm.Regions regions = null;
                if (locate) {
                    try {
                        byte[] whole = prepareImage(abs);
                        regions = vlm.locate(new LabelVlm.Image(whole, mimeType(abs, whole)));
                        in += regions.inputTokens();
                        out += regions.outputTokens();
                        regionsJson = new JsonObject();
                        regionsJson.add("type_label_box", boxJson(regions.typeLabel()));
                        regionsJson.add("inspection_box", boxJson(regions.inspection()));
                    } catch (IOException e) {
                        notes.add("Lokalisierung fehlgeschlagen, ganze Bildhälften verwendet: " + e.getMessage());
                    }
                }
                images = prepareImages(abs, regions);
            } catch (IOException e) {
                errors.add("Foto nicht lesbar: " + e.getMessage());
            }
            for (int i = 0; images != null && i < runs; i++) {
                try {
                    LabelVlm.Reading r = vlm.read(images);
                    answers.add(normalizeAnswer(r.answer(), notes));
                    in += r.inputTokens();
                    out += r.outputTokens();
                } catch (IOException e) {
                    errors.add("VLM-Abfrage " + (i + 1) + " fehlgeschlagen: " + e.getMessage());
                }
            }
        }

        JsonObject merged = null;
        List<String> disagreements = new ArrayList<>();
        if (!answers.isEmpty()) {
            merged = merge(answers, disagreements);
            if (answers.size() < runs) {
                merged.add("confidence", JsonNull.INSTANCE);
                errors.add("Gegenprüfung unvollständig (" + answers.size() + " von " + runs
                        + " Antworten), Konfidenz entfernt");
            }
        }

        // 3. build the ladder JSON
        JsonObject label = new JsonObject();
        label.addProperty("photo", abs.toString());
        if (merged != null) {
            label.add("present", merged.get("label_found"));
            label.add("readable", merged.get("readable"));
            label.add("confidence", merged.get("confidence"));
            label.add("ladder_id", merged.get("ladder_id"));
            for (String key : List.of("manufacturer", "ladder_type", "material", "tread_type", "rungs",
                    "length_m", "article_number", "inspection_grid_empty",
                    "next_inspection_year", "next_inspection_month")) {
                label.add(key, merged.get(key));
            }
            JsonElement marked = merged.get("marked_months");
            if (marked != null && marked.isJsonArray() && marked.getAsJsonArray().size() > 0) {
                label.add("next_inspection_month_candidates", marked);
                if (marked.getAsJsonArray().size() > 1) {
                    label.add("next_inspection_month", JsonNull.INSTANCE); // ambiguous: never one month
                }
            }
        }
        label.add("ladder_id_barcode", serial == null ? JsonNull.INSTANCE : new JsonPrimitive(serial));
        label.add("ean", ean == null ? JsonNull.INSTANCE : new JsonPrimitive(ean));

        JsonObject meta = new JsonObject();
        meta.addProperty("vlm_answers", answers.size());
        meta.addProperty("vlm_runs_requested", vlm == null ? 0 : runs);
        meta.add("disagreements", strings(disagreements));
        JsonArray bc = new JsonArray();
        for (BarcodeScanner.Barcode c : codes) {
            JsonObject o = new JsonObject();
            o.addProperty("format", c.format());
            o.addProperty("text", c.text());
            bc.add(o);
        }
        meta.add("barcodes", bc);
        meta.add("notes", merged == null ? JsonNull.INSTANCE : merged.get("notes"));
        meta.add("label_text", merged == null ? JsonNull.INSTANCE : merged.get("label_text"));
        meta.add("inspection_marking", merged == null ? JsonNull.INSTANCE : merged.get("inspection_marking"));
        meta.add("regions", regionsJson == null ? JsonNull.INSTANCE : regionsJson);
        meta.add("corrections", strings(notes.stream().distinct().toList()));
        meta.add("errors", strings(errors));

        JsonObject root = new JsonObject();
        root.addProperty("schema_version", InputReader.SCHEMA_VERSION);
        root.addProperty("inspected_at", OffsetDateTime.now(clock).truncatedTo(ChronoUnit.SECONDS).toString());
        root.add("label", label);
        root.add("label_reading", meta);
        return new Result(root, errors, in, out);
    }

    /**
     * Field-wise agreement of all answers. Differing fields become null and are listed.
     * Confidence: the lowest. Notes: the first non-null.
     */
    static JsonObject merge(List<JsonObject> answers, List<String> disagreements) {
        JsonObject merged = new JsonObject();
        for (String key : LabelVlm.KEYS) {
            if (key.equals("confidence")) {
                merged.add(key, lowestConfidence(answers));
                continue;
            }
            if (FREE_TEXT.contains(key)) {
                JsonElement note = JsonNull.INSTANCE;
                for (JsonObject a : answers) {
                    JsonElement n = a.get(key);
                    if (n != null && !n.isJsonNull()) {
                        note = n;
                        break;
                    }
                }
                merged.add(key, note);
                continue;
            }
            JsonElement first = valueOf(answers.get(0), key);
            boolean same = true;
            for (JsonObject a : answers) {
                if (!sameValue(key, first, valueOf(a, key))) {
                    same = false;
                    break;
                }
            }
            if (same) {
                merged.add(key, first);
            } else {
                merged.add(key, JsonNull.INSTANCE);
                disagreements.add(key);
            }
        }
        return merged;
    }

    private static JsonElement valueOf(JsonObject o, String key) {
        JsonElement e = o.get(key);
        return e == null ? JsonNull.INSTANCE : e;
    }

    private static JsonElement lowestConfidence(List<JsonObject> answers) {
        Double min = null;
        for (JsonObject a : answers) {
            JsonElement c = a.get("confidence");
            if (c == null || !c.isJsonPrimitive() || !c.getAsJsonPrimitive().isNumber()) {
                return JsonNull.INSTANCE; // one answer without confidence -> no confidence
            }
            double d = c.getAsDouble();
            min = min == null ? d : Math.min(min, d);
        }
        return min == null ? JsonNull.INSTANCE : new JsonPrimitive(min);
    }

    static boolean sameValue(String key, JsonElement a, JsonElement b) {
        if (a.isJsonNull() || b.isJsonNull()) {
            return a.isJsonNull() && b.isJsonNull();
        }
        if (a.isJsonArray() && b.isJsonArray()) {
            return new java.util.TreeSet<>(ints(a.getAsJsonArray())).equals(new java.util.TreeSet<>(ints(b.getAsJsonArray())));
        }
        if (!a.isJsonPrimitive() || !b.isJsonPrimitive()) {
            return a.equals(b);
        }
        JsonPrimitive pa = a.getAsJsonPrimitive();
        JsonPrimitive pb = b.getAsJsonPrimitive();
        if (pa.isString() && pb.isString()) {
            return normalize(key, pa.getAsString()).equals(normalize(key, pb.getAsString()));
        }
        if (pa.isNumber() && pb.isNumber()) {
            return Math.abs(pa.getAsDouble() - pb.getAsDouble()) < 1e-9;
        }
        return pa.equals(pb);
    }

    private static String normalize(String key, String s) {
        String t = s.strip().toUpperCase(Locale.ROOT);
        if (key.equals("ladder_id") || key.equals("article_number")) {
            t = t.replaceAll("\\s+", "");
        }
        return t;
    }

    private static List<Integer> ints(JsonArray a) {
        List<Integer> out = new ArrayList<>();
        for (JsonElement e : a) {
            if (e.isJsonPrimitive() && e.getAsJsonPrimitive().isNumber()) {
                out.add(e.getAsInt());
            } else {
                out.add(Integer.MIN_VALUE); // keeps the lists different
            }
        }
        return out;
    }

    /**
     * Deterministic clean-up of one answer before merging:
     * manufacturer near-misses -> known name; implausible article number / steps / length -> null.
     */
    static JsonObject normalizeAnswer(JsonObject answer, List<String> notes) {
        JsonObject a = answer.deepCopy();
        String manufacturer = text(a, "manufacturer");
        if (manufacturer != null) {
            String known = knownManufacturer(manufacturer);
            if (known != null && !known.equals(manufacturer)) {
                notes.add("Hersteller \"" + manufacturer + "\" als \"" + known + "\" erkannt");
                a.addProperty("manufacturer", known);
                manufacturer = known;
            }
        }
        String article = text(a, "article_number");
        if (article != null && manufacturer != null) {
            String compact = article.replaceAll("\\s+", "");
            boolean layherOk = !manufacturer.equals("Layher") || compact.matches("\\d{4}\\.\\d{3}");
            boolean eurolineOk = !manufacturer.equals("euroline") || compact.matches("\\d{7,8}");
            if (!layherOk || !eurolineOk) {
                notes.add("Artikelnummer \"" + article + "\" passt nicht zum Format von " + manufacturer + ", verworfen");
                a.add("article_number", JsonNull.INSTANCE);
            }
        }
        JsonElement rungs = a.get("rungs");
        if (rungs != null && rungs.isJsonPrimitive() && (rungs.getAsInt() < 2 || rungs.getAsInt() > 40)) {
            notes.add("Stufenzahl " + rungs.getAsInt() + " unplausibel, verworfen");
            a.add("rungs", JsonNull.INSTANCE);
        }
        JsonElement length = a.get("length_m");
        if (length != null && length.isJsonPrimitive()
                && (length.getAsDouble() < 0.5 || length.getAsDouble() > 15.0)) {
            notes.add("Länge " + length.getAsDouble() + " m unplausibel, verworfen");
            a.add("length_m", JsonNull.INSTANCE);
        }
        return a;
    }

    /** Closest known manufacturer within edit distance 2 (case-insensitive), or null. */
    static String knownManufacturer(String raw) {
        String s = raw.strip().toLowerCase(Locale.ROOT);
        String best = null;
        int bestDistance = Integer.MAX_VALUE;
        for (String m : KNOWN_MANUFACTURERS) {
            int d = levenshtein(s, m.toLowerCase(Locale.ROOT));
            if (d < bestDistance) {
                bestDistance = d;
                best = m;
            }
        }
        return bestDistance <= 2 && s.length() >= 4 ? best : null;
    }

    static int levenshtein(String a, String b) {
        int[] prev = new int[b.length() + 1];
        int[] cur = new int[b.length() + 1];
        for (int j = 0; j <= b.length(); j++) {
            prev[j] = j;
        }
        for (int i = 1; i <= a.length(); i++) {
            cur[0] = i;
            for (int j = 1; j <= b.length(); j++) {
                int cost = a.charAt(i - 1) == b.charAt(j - 1) ? 0 : 1;
                cur[j] = Math.min(Math.min(cur[j - 1] + 1, prev[j] + 1), prev[j - 1] + cost);
            }
            int[] t = prev;
            prev = cur;
            cur = t;
        }
        return prev[b.length()];
    }

    private static String text(JsonObject o, String key) {
        JsonElement e = o.get(key);
        return e != null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isString() ? e.getAsString() : null;
    }

    private static JsonElement boxJson(double[] box) {
        if (box == null) {
            return JsonNull.INSTANCE;
        }
        JsonArray a = new JsonArray();
        for (double d : box) {
            a.add(Math.round(d * 1000) / 1000.0);
        }
        return a;
    }

    static List<LabelVlm.Image> prepareImages(Path photo) throws IOException {
        return prepareImages(photo, null);
    }

    /**
     * Whole photo plus enlarged crops. With regions from the first stage: a crop of the type label
     * and one of the inspection marking. Without: two overlapping halves.
     * OpenAI downsizes each image to about 768 px on the short side, so crops carry far more detail.
     */
    static List<LabelVlm.Image> prepareImages(Path photo, LabelVlm.Regions regions) throws IOException {
        byte[] whole = prepareImage(photo);
        List<LabelVlm.Image> images = new ArrayList<>();
        images.add(new LabelVlm.Image(whole, mimeType(photo, whole)));
        BufferedImage img = ImageIO.read(new java.io.ByteArrayInputStream(Files.readAllBytes(photo)));
        int w = img.getWidth();
        int h = img.getHeight();
        if (regions != null && (regions.typeLabel() != null || regions.inspection() != null)) {
            if (regions.typeLabel() != null) {
                images.add(jpeg(crop(img, regions.typeLabel())));
            }
            if (regions.inspection() != null
                    && (regions.typeLabel() == null || overlap(regions.typeLabel(), regions.inspection()) < 0.6)) {
                images.add(jpeg(crop(img, regions.inspection())));
            }
            return images;
        }
        if (h >= w) {
            images.add(jpeg(img.getSubimage(0, 0, w, (int) (h * 0.6))));
            images.add(jpeg(img.getSubimage(0, (int) (h * 0.4), w, h - (int) (h * 0.4))));
        } else {
            images.add(jpeg(img.getSubimage(0, 0, (int) (w * 0.6), h)));
            images.add(jpeg(img.getSubimage((int) (w * 0.4), 0, w - (int) (w * 0.4), h)));
        }
        return images;
    }

    /**
     * Crop of a normalised box with 20 % margin on each side, at least 20 % of the image in each
     * direction (boxes from a VLM are imprecise).
     */
    static BufferedImage crop(BufferedImage img, double[] box) {
        int w = img.getWidth();
        int h = img.getHeight();
        double bw = Math.max(box[2] - box[0], 0.2);
        double bh = Math.max(box[3] - box[1], 0.2);
        double cx = (box[0] + box[2]) / 2;
        double cy = (box[1] + box[3]) / 2;
        double x0 = Math.max(0, cx - bw * 0.7);
        double x1 = Math.min(1, cx + bw * 0.7);
        double y0 = Math.max(0, cy - bh * 0.7);
        double y1 = Math.min(1, cy + bh * 0.7);
        int px = (int) (x0 * w);
        int py = (int) (y0 * h);
        int pw = Math.max(1, Math.min(w - px, (int) ((x1 - x0) * w)));
        int ph = Math.max(1, Math.min(h - py, (int) ((y1 - y0) * h)));
        return img.getSubimage(px, py, pw, ph);
    }

    /** Intersection over the smaller box: 1 = one box inside the other. */
    static double overlap(double[] a, double[] b) {
        double ix = Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]));
        double iy = Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
        double smaller = Math.min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]));
        return smaller <= 0 ? 0 : ix * iy / smaller;
    }

    /** JPEG of a crop; small crops are enlarged so the short side has at least 768 px (max 3x). */
    private static LabelVlm.Image jpeg(BufferedImage img) throws IOException {
        int shortSide = Math.min(img.getWidth(), img.getHeight());
        if (shortSide < 768) {
            img = BarcodeScanner.scale(img, Math.min(3.0, 768.0 / shortSide));
        }
        double f = Math.min(1.0, (double) MAX_IMAGE_SIDE / Math.max(img.getWidth(), img.getHeight()));
        BufferedImage scaled = BarcodeScanner.scale(img, f); // also copies the sub-image into RGB
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        ImageIO.write(scaled, "jpg", bos);
        return new LabelVlm.Image(bos.toByteArray(), "image/jpeg");
    }

    /** Original bytes if small enough, else re-encoded as JPEG with at most MAX_IMAGE_SIDE pixels. */
    static byte[] prepareImage(Path photo) throws IOException {
        byte[] raw = Files.readAllBytes(photo);
        BufferedImage img = ImageIO.read(new java.io.ByteArrayInputStream(raw));
        if (img == null) {
            throw new IOException("kein unterstütztes Bildformat");
        }
        boolean small = raw.length <= MAX_IMAGE_BYTES
                && Math.max(img.getWidth(), img.getHeight()) <= MAX_IMAGE_SIDE;
        String name = photo.getFileName().toString().toLowerCase(Locale.ROOT);
        boolean jpegOrPng = name.endsWith(".jpg") || name.endsWith(".jpeg") || name.endsWith(".png");
        if (small && jpegOrPng) {
            return raw;
        }
        double f = Math.min(1.0, (double) MAX_IMAGE_SIDE / Math.max(img.getWidth(), img.getHeight()));
        BufferedImage scaled = BarcodeScanner.scale(img, f);
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        ImageIO.write(scaled, "jpg", bos);
        return bos.toByteArray();
    }

    /** By content: PNG signature, otherwise JPEG (re-encoded images are always JPEG). */
    static String mimeType(Path photo, byte[] bytes) {
        boolean png = bytes.length > 4 && (bytes[0] & 0xFF) == 0x89 && bytes[1] == 'P' && bytes[2] == 'N'
                && bytes[3] == 'G';
        return png ? "image/png" : "image/jpeg";
    }

    private static JsonArray strings(List<String> list) {
        JsonArray a = new JsonArray();
        list.forEach(a::add);
        return a;
    }
}

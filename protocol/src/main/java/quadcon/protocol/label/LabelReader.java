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
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import javax.imageio.ImageIO;
import quadcon.protocol.catalog.CatalogMatcher;
import quadcon.protocol.input.InputReader;

/**
 * Turns one label photo into one ladder JSON file (format of {@link InputReader}), filling the
 * "label" block. Fail-safe: whatever goes wrong leaves fields null, which the protocol rules treat
 * as unclear; nothing here can make a ladder OK by itself.
 *
 * <ul>
 *   <li>Barcodes (ZXing) in the whole photo and in the enlarged crops: non-product barcode ->
 *       ladder_id_barcode, EAN-13 -> "ean".</li>
 *   <li>VLM: asked {@code runs} times independently. Inspection fields (safety relevant) must agree
 *       in every answer. Master data and the ID need a majority, and no answer may give a different
 *       value. If fewer answers than requested arrive, confidence is removed (no OK without cross-check).</li>
 *   <li>Deterministic checks: manufacturer names, article number and ID formats, plausible numbers.</li>
 *   <li>Ladder catalog ({@link CatalogMatcher}): confirms, fills or removes master data, learns new models.</li>
 * </ul>
 */
public final class LabelReader {

    static final long MAX_IMAGE_BYTES = 4L * 1024 * 1024;
    static final int MAX_IMAGE_SIDE = 2048;

    /** Free-text fields: never compared between runs, the first non-null one is kept. */
    static final Set<String> FREE_TEXT = Set.of("notes", "label_text", "inspection_marking");

    /** Confidence fields: the lowest of all answers is kept. */
    static final Set<String> CONFIDENCES = Set.of("inspection_confidence", "id_confidence");

    /**
     * Master data and ID: a majority of the answers must give the same value, the others may only be
     * null. Everything else (the inspection marking) must be identical in all answers.
     */
    static final Set<String> MAJORITY = Set.of("manufacturer", "ladder_type", "material", "tread_type",
            "rungs", "length_m", "article_number", "ladder_id", "purchase_date");

    /** Fields that the catalog compares; disagreement or correction here blocks learning. */
    static final Set<String> CATALOG_FIELDS = Set.of("manufacturer", "ladder_type", "material", "tread_type",
            "rungs", "length_m", "article_number");

    /** Known ladder manufacturers; near-misses of the VLM ("eurolite") are mapped to these. */
    static final List<String> KNOWN_MANUFACTURERS = List.of(
            "Layher", "euroline", "Hymer", "Zarges", "Krause", "Günzburger", "Hailo", "Munk", "Altrex", "Svelt");

    /** Confidence of master data confirmed by the verified manufacturer catalog (see catalogConfirmed). */
    static final double CATALOG_CONFIRMED_CONFIDENCE = 0.95;
    /**
     * Master data that every run read the same way, with no correction, but no catalog entry to
     * confirm it (labels without manufacturer or article number). Above the protocol's 0.80, so
     * type and material count; printed "lt. Plakette". Team decision 29 Nov 2026. CONFIRM
     */
    static final double LABEL_AGREED_CONFIDENCE = 0.85;

    /** Rotations of the serial number crop: stickers are glued at any angle. */
    static final int[] SERIAL_ROTATIONS = {0, 90, 180, 270};

    private final BarcodeScanner scanner;
    private final LabelVlm vlm;
    private final int runs;
    private final Clock clock;
    private final boolean locate;
    private final CatalogMatcher catalog;

    /** @param vlm null = barcode only */
    public LabelReader(BarcodeScanner scanner, LabelVlm vlm, int runs, Clock clock) {
        this(scanner, vlm, runs, clock, false, null);
    }

    /** @param locate first ask where the labels are, then send enlarged crops */
    public LabelReader(BarcodeScanner scanner, LabelVlm vlm, int runs, Clock clock, boolean locate) {
        this(scanner, vlm, runs, clock, locate, null);
    }

    /** @param catalog null = no catalog check */
    public LabelReader(BarcodeScanner scanner, LabelVlm vlm, int runs, Clock clock, boolean locate,
                       CatalogMatcher catalog) {
        if (runs < 1) {
            throw new IllegalArgumentException("runs must be >= 1");
        }
        this.scanner = scanner;
        this.vlm = vlm;
        this.runs = runs;
        this.clock = clock;
        this.locate = locate;
        this.catalog = catalog;
    }

    /** ladderJson is always complete and writable; errors explain what is missing. */
    public record Result(JsonObject ladderJson, List<String> errors, long inputTokens, long outputTokens) {
    }

    public Result read(Path photo) {
        List<String> errors = new ArrayList<>();
        List<String> notes = new ArrayList<>();
        Path abs = photo.toAbsolutePath().normalize();

        BufferedImage img = null;
        try {
            img = readImage(abs);
        } catch (IOException e) {
            errors.add("Foto nicht lesbar: " + e.getMessage());
        }

        // 1. where are the labels? (first VLM stage)
        long in = 0;
        long out = 0;
        LabelVlm.Regions regions = null;
        JsonObject regionsJson = null;
        if (vlm != null && locate && img != null) {
            try {
                byte[] whole = prepareImage(abs);
                regions = vlm.locate(new LabelVlm.Image(whole, mimeType(abs, whole)));
                in += regions.inputTokens();
                out += regions.outputTokens();
                regionsJson = new JsonObject();
                regionsJson.add("type_label_box", boxJson(regions.typeLabel()));
                regionsJson.add("inspection_box", boxJson(regions.inspection()));
                regionsJson.add("serial_box", boxJson(regions.serial()));
            } catch (IOException e) {
                notes.add("Lokalisierung fehlgeschlagen, ganze Bildhälften verwendet: " + e.getMessage());
            }
        }

        // 2. barcodes: whole photo and enlarged crops of the located labels
        List<BarcodeScanner.Barcode> codes = new ArrayList<>();
        if (img != null) {
            try {
                codes.addAll(scanner.scan(img));
                for (double[] box : regions == null ? new double[][] {} : new double[][] {regions.typeLabel(), regions.serial()}) {
                    if (box != null) {
                        codes.addAll(scanner.scan(BarcodeScanner.scale(crop(img, box), 2.0)));
                    }
                }
            } catch (RuntimeException e) {
                errors.add("Barcode-Scan fehlgeschlagen: " + e.getMessage());
            }
        }
        codes = distinct(codes);
        List<String> serials = codes.stream().filter(c -> !c.productCode()).map(BarcodeScanner.Barcode::text)
                .distinct().toList();
        List<String> eans = codes.stream().filter(BarcodeScanner.Barcode::productCode).map(BarcodeScanner.Barcode::text)
                .distinct().toList();
        String serial = serials.size() == 1 ? serials.get(0) : null;
        if (serials.size() > 1) {
            errors.add("mehrere Seriennummer-Barcodes, keiner verwendet: " + serials);
        }
        String ean = eans.size() == 1 ? eans.get(0) : null;
        if (eans.size() > 1) {
            notes.add("mehrere EAN-Barcodes, keiner verwendet: " + eans);
        }

        // 3. VLM, several independent runs
        List<JsonObject> answers = new ArrayList<>();
        if (vlm != null && img != null) {
            List<LabelVlm.Image> images = null;
            try {
                images = prepareImages(abs, img, regions);
            } catch (IOException e) {
                errors.add("Foto nicht lesbar: " + e.getMessage());
            }
            if (images != null) {
                // the runs are independent: ask in parallel, evaluate in a fixed order
                final List<LabelVlm.Image> imgs = images;
                List<java.util.concurrent.CompletableFuture<LabelVlm.Reading>> calls = new ArrayList<>();
                java.util.concurrent.ExecutorService pool = java.util.concurrent.Executors.newFixedThreadPool(runs);
                try {
                    for (int i = 0; i < runs; i++) {
                        calls.add(java.util.concurrent.CompletableFuture.supplyAsync(() -> {
                            try {
                                return vlm.read(imgs);
                            } catch (IOException e) {
                                throw new java.util.concurrent.CompletionException(e);
                            }
                        }, pool));
                    }
                    for (int i = 0; i < runs; i++) {
                        try {
                            LabelVlm.Reading r = calls.get(i).join();
                            answers.add(normalizeAnswer(r.answer(), notes));
                            in += r.inputTokens();
                            out += r.outputTokens();
                        } catch (java.util.concurrent.CompletionException e) {
                            Throwable c = e.getCause() == null ? e : e.getCause();
                            errors.add("VLM-Abfrage " + (i + 1) + " fehlgeschlagen: " + c.getMessage());
                        }
                    }
                } finally {
                    pool.shutdownNow();
                }
            }
        }

        JsonObject merged = null;
        List<String> disagreements = new ArrayList<>();
        Double idConfidence = null;
        if (!answers.isEmpty()) {
            merged = merge(answers, disagreements);
            unionMarkedMonths(answers, merged, disagreements, notes);
            agreedDefectConfidence(answers, merged, disagreements, runs, LocalDate.now(clock), notes);
            idConfidence = idConfidence(answers, merged.get("ladder_id"));
            if (answers.size() < runs) {
                merged.add("inspection_confidence", JsonNull.INSTANCE);
                idConfidence = null;
                errors.add("Gegenprüfung unvollständig (" + answers.size() + " von " + runs
                        + " Antworten), Konfidenz entfernt");
            }
        }

        // 4. build the label block
        JsonObject label = new JsonObject();
        label.addProperty("photo", abs.toString());
        if (merged != null) {
            label.add("present", merged.get("label_found"));
            label.add("readable", merged.get("readable"));
            label.add("confidence", merged.get("inspection_confidence"));
            label.add("ladder_id", merged.get("ladder_id"));
            label.add("ladder_id_confidence", merged.get("ladder_id").isJsonNull() || idConfidence == null
                    ? JsonNull.INSTANCE : new JsonPrimitive(idConfidence));
            for (String key : List.of("manufacturer", "ladder_type", "material", "tread_type", "rungs",
                    "length_m", "article_number", "purchase_date", "inspection_grid_empty",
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

        // 5. ladder catalog
        JsonObject catalogReport = null;
        // every run answered, they agree on all master data and nothing had to be corrected
        boolean high = vlm != null && runs >= 2 && answers.size() == runs && errors.isEmpty()
                && disagreements.stream().noneMatch(CATALOG_FIELDS::contains)
                && notes.stream().noneMatch(LabelReader::touchesCatalogField);
        if (catalog != null) {
            var ctx = new CatalogMatcher.Context(high, abs.toString(), vlm == null ? "-" : vlm.model(),
                    LocalDate.now(clock).toString());
            catalogReport = catalog.apply(label, ean, ctx);
            if (catalogConfirmed(catalogReport)) {
                label.addProperty("master_data_confidence", CATALOG_CONFIRMED_CONFIDENCE);
                label.addProperty("master_data_source", "catalog");
            }
        }
        // Only for labels without an article number: one the catalog could have checked but did not
        // confirm may be misread, so its master data stay untrusted (catalog decision of 28 Nov).
        boolean noArticle = merged != null && (merged.get("article_number") == null || merged.get("article_number").isJsonNull());
        if (!label.has("master_data_confidence") && high && noArticle) {
            label.addProperty("master_data_confidence", LABEL_AGREED_CONFIDENCE);
            label.addProperty("master_data_source", "label");
        }

        JsonObject meta = new JsonObject();
        meta.addProperty("vlm_answers", answers.size());
        meta.addProperty("vlm_runs_requested", vlm == null ? 0 : runs);
        meta.addProperty("model", vlm == null ? null : vlm.model());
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
        meta.add("catalog", catalogReport == null ? JsonNull.INSTANCE : catalogReport);
        meta.add("errors", strings(errors));

        JsonObject root = new JsonObject();
        root.addProperty("schema_version", InputReader.SCHEMA_VERSION);
        root.addProperty("inspected_at", OffsetDateTime.now(clock).truncatedTo(ChronoUnit.SECONDS).toString());
        root.add("label", label);
        root.add("label_reading", meta);
        return new Result(root, errors, in, out);
    }

    /**
     * Master data confirmed by a VERIFIED catalog entry: found by the EAN, by a resolved article
     * number, or by the read article number together with matching steps or length, and nothing
     * contradicts it. Then type, material, steps, length, manufacturer and article number are as
     * sure as the manufacturer's catalog, independent of how sure the inspection date was read.
     */
    static boolean catalogConfirmed(JsonObject report) {
        if (report == null || !"VERIFIED".equals(text(report, "match")) || !report.getAsJsonArray("contradictions").isEmpty()) {
            return false;
        }
        String via = text(report, "via");
        if ("EAN".equals(via) || "ARTICLE_PATTERN".equals(via)) {
            return true;
        }
        String confirmed = report.getAsJsonArray("confirmed").toString();
        return "ARTICLE".equals(via) && (confirmed.contains("\"rungs\"") || confirmed.contains("\"length_m\""));
    }

    private static boolean touchesCatalogField(String note) {
        return note.startsWith("Hersteller") || note.startsWith("Artikelnummer") || note.startsWith("Stufenzahl")
                || note.startsWith("Länge") || note.startsWith("mehrere EAN") || note.startsWith("Lokalisierung");
    }

    private static List<BarcodeScanner.Barcode> distinct(List<BarcodeScanner.Barcode> codes) {
        Map<String, BarcodeScanner.Barcode> m = new LinkedHashMap<>();
        codes.forEach(c -> m.putIfAbsent(c.format() + ":" + c.text(), c));
        return new ArrayList<>(m.values());
    }

    /**
     * Merges the answers field by field (see class comment). Differing fields become null and are
     * listed. Confidences: the lowest. Free text: the first non-null.
     */
    static JsonObject merge(List<JsonObject> answers, List<String> disagreements) {
        JsonObject merged = new JsonObject();
        for (String key : LabelVlm.KEYS) {
            if (CONFIDENCES.contains(key)) {
                merged.add(key, lowest(answers, key));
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
            if (MAJORITY.contains(key)) {
                JsonElement winner = majority(answers, key);
                if (winner == null) {
                    merged.add(key, JsonNull.INSTANCE);
                    disagreements.add(key);
                } else {
                    merged.add(key, winner);
                }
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

    /**
     * The value given by more than half of the answers, if no answer gives a different non-null
     * value. JsonNull if all answers are null. Java null if there is no such value (disagreement).
     * Examples with 3 answers: [A,A,A] -> A; [A,A,null] -> A; [A,null,null] -> disagreement;
     * [A,A,B] -> disagreement.
     */
    static JsonElement majority(List<JsonObject> answers, String key) {
        List<JsonElement> values = answers.stream().map(a -> valueOf(a, key)).toList();
        if (values.stream().allMatch(JsonElement::isJsonNull)) {
            return JsonNull.INSTANCE;
        }
        // a complete reading is preferred as candidate over one with an unreadable character
        JsonElement candidate = values.stream().filter(v -> !v.isJsonNull() && !partial(v)).findFirst()
                .orElse(values.stream().filter(v -> !v.isJsonNull()).findFirst().orElseThrow());
        int count = 0;
        for (JsonElement v : values) {
            if (v.isJsonNull()) {
                continue;
            }
            if (sameValue(key, candidate, v)) {
                count++;
            } else if (partial(v) && fits(v.getAsString(), candidate.getAsString())) {
                // "3017?18" next to "3017818": only less sure, not a different reading
                continue;
            } else {
                return null; // two different readings
            }
        }
        return count * 2 > values.size() ? candidate : null;
    }

    /** A text value with '?' for an unreadable character. */
    private static boolean partial(JsonElement v) {
        return v.isJsonPrimitive() && v.getAsJsonPrimitive().isString() && v.getAsString().contains("?");
    }

    /** Same length and equal at every position that is not '?' (ignoring spaces and case). */
    static boolean fits(String pattern, String full) {
        String p = pattern.replaceAll("\\s+", "").toUpperCase(Locale.ROOT);
        String f = full.replaceAll("\\s+", "").toUpperCase(Locale.ROOT);
        if (p.length() != f.length()) {
            return false;
        }
        for (int i = 0; i < p.length(); i++) {
            if (p.charAt(i) != '?' && p.charAt(i) != f.charAt(i)) {
                return false;
            }
        }
        return true;
    }

    /**
     * The runs agree on the year but list different marked months ("03" and "03, 04"): take all of
     * them. Several months are an ambiguous marking, which the rules can only turn into NOT_OK (all
     * overdue) or PLEASE_CHECK, never into a valid label. Only if every run saw at least one mark:
     * a run that saw none is a real disagreement.
     */
    static void unionMarkedMonths(List<JsonObject> answers, JsonObject merged, List<String> disagreements,
                                  List<String> notes) {
        if (!disagreements.contains("marked_months") || disagreements.contains("next_inspection_year")
                || disagreements.contains("inspection_grid_empty") || merged.get("next_inspection_year").isJsonNull()) {
            return;
        }
        java.util.TreeSet<Integer> all = new java.util.TreeSet<>();
        for (JsonObject a : answers) {
            JsonElement m = a.get("marked_months");
            if (m == null || !m.isJsonArray() || m.getAsJsonArray().isEmpty()) {
                return;
            }
            for (JsonElement e : m.getAsJsonArray()) {
                if (!e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber()) {
                    return;
                }
                all.add(e.getAsInt());
            }
        }
        JsonArray union = new JsonArray();
        all.forEach(union::add);
        merged.add("marked_months", union);
        disagreements.remove("marked_months");
        if (all.size() > 1) {
            merged.add("next_inspection_month", JsonNull.INSTANCE);
            disagreements.remove("next_inspection_month");
        }
        notes.add("Monatsmarkierung in den Abfragen verschieden, alle zusammen genommen: " + all);
    }

    /** Confidence given to a label that every run read as overdue or empty (see agreedDefectConfidence). */
    static final double AGREED_DEFECT_CONFIDENCE = 0.85;
    /** Below this self-reported confidence a run does not count for agreement. */
    static final double AGREEMENT_MIN_SELF_CONFIDENCE = 0.4;

    /**
     * The model is cautious with its own confidence (it read the inspection outcome right in 9-10 of
     * 10 measured photos but rarely says more than 0.8). If at least two independent runs, all of
     * them, agree on every inspection field and the label is overdue or empty, the confidence is
     * raised to {@link #AGREED_DEFECT_CONFIDENCE}. Only in this direction: a wrong NOT_OK costs a
     * look, a wrong valid label would be dangerous, so a valid reading keeps its own confidence.
     */
    static void agreedDefectConfidence(List<JsonObject> answers, JsonObject merged, List<String> disagreements,
                                       int runs, LocalDate today, List<String> notes) {
        if (answers.size() < 2 || answers.size() < runs) {
            return;
        }
        for (String key : List.of("label_found", "readable", "inspection_grid_empty", "marked_months",
                "next_inspection_year", "next_inspection_month")) {
            if (disagreements.contains(key)) {
                return;
            }
        }
        for (JsonObject a : answers) {
            JsonElement c = a.get("inspection_confidence");
            if (c == null || !c.isJsonPrimitive() || c.getAsDouble() < AGREEMENT_MIN_SELF_CONFIDENCE) {
                return;
            }
        }
        if (!Boolean.TRUE.equals(bool(merged, "label_found")) || Boolean.FALSE.equals(bool(merged, "readable"))) {
            return;
        }
        String outcome = null;
        if (Boolean.TRUE.equals(bool(merged, "inspection_grid_empty"))) {
            outcome = "Prüfraster leer";
        } else if (merged.get("next_inspection_year").isJsonPrimitive()) {
            int raw = merged.get("next_inspection_year").getAsInt();
            final int year = raw < 100 ? 2000 + raw : raw;
            List<Integer> months = new ArrayList<>();
            JsonElement m = merged.get("marked_months");
            if (m != null && m.isJsonArray()) {
                m.getAsJsonArray().forEach(e -> months.add(e.getAsInt()));
            }
            JsonElement single = merged.get("next_inspection_month");
            if (single != null && single.isJsonPrimitive()) {
                months.add(single.getAsInt());
            }
            java.time.YearMonth now = java.time.YearMonth.from(today);
            boolean overdue = year < today.getYear()
                    || (!months.isEmpty() && months.stream().allMatch(mo -> mo >= 1 && mo <= 12
                    && java.time.YearMonth.of(year, mo).isBefore(now)));
            if (overdue) {
                outcome = "Prüfung überfällig";
            }
        }
        JsonElement own = merged.get("inspection_confidence");
        if (outcome != null && (own == null || own.isJsonNull() || own.getAsDouble() < AGREED_DEFECT_CONFIDENCE)) {
            merged.addProperty("inspection_confidence", AGREED_DEFECT_CONFIDENCE);
            notes.add("Alle " + answers.size() + " Abfragen einig: " + outcome + ", Konfidenz auf "
                    + AGREED_DEFECT_CONFIDENCE + " angehoben (nur in Richtung Mangel)");
        }
    }

    private static Boolean bool(JsonObject o, String key) {
        JsonElement e = o.get(key);
        return e != null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isBoolean() ? e.getAsBoolean() : null;
    }

    /** Lowest id_confidence of the answers that gave the accepted ID. */
    static Double idConfidence(List<JsonObject> answers, JsonElement id) {
        if (id == null || id.isJsonNull()) {
            return null;
        }
        Double min = null;
        for (JsonObject a : answers) {
            if (!sameValue("ladder_id", id, valueOf(a, "ladder_id"))) {
                continue;
            }
            JsonElement c = a.get("id_confidence");
            if (c == null || !c.isJsonPrimitive() || !c.getAsJsonPrimitive().isNumber()) {
                return null;
            }
            min = min == null ? c.getAsDouble() : Math.min(min, c.getAsDouble());
        }
        return min;
    }

    private static JsonElement valueOf(JsonObject o, String key) {
        JsonElement e = o.get(key);
        return e == null ? JsonNull.INSTANCE : e;
    }

    private static JsonElement lowest(List<JsonObject> answers, String key) {
        Double min = null;
        for (JsonObject a : answers) {
            JsonElement c = a.get(key);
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
     * Deterministic clean-up of one answer before merging: manufacturer near-misses -> known name;
     * article number, ID, steps and length with an impossible format or value -> null.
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
        if (article != null) {
            String compact = article.replaceAll("\\s+", "").replace('#', '?');
            if (!compact.equals(article)) {
                a.addProperty("article_number", compact);
            }
            boolean layherOk = !"Layher".equals(manufacturer) || compact.matches("[0-9?]{4}\\.[0-9?]{3}");
            boolean eurolineOk = !"euroline".equals(manufacturer) || compact.matches("[0-9?]{7,8}");
            boolean wildcards = compact.chars().filter(c -> c == '?').count() <= 1;
            boolean chars = compact.matches("[0-9A-Z?./-]{3,20}");
            if (!layherOk || !eurolineOk || !wildcards || !chars) {
                notes.add("Artikelnummer \"" + article + "\" hat ein unmögliches Format"
                        + (manufacturer == null ? "" : " für " + manufacturer) + ", verworfen");
                a.add("article_number", JsonNull.INSTANCE);
            }
        }
        String id = text(a, "ladder_id");
        if (id != null) {
            String reason = invalidId(id);
            if (reason != null) {
                notes.add("Leiter-ID \"" + id + "\" verworfen: " + reason);
                a.add("ladder_id", JsonNull.INSTANCE);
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

    /**
     * Layher serial numbers on the factory sticker are two letters and six digits ("LE734255").
     * An ID that starts like one but does not fit is a misreading ("LET34255"). Other IDs only need
     * plausible characters. @return null if the ID is acceptable, else the reason
     */
    static String invalidId(String raw) {
        String s = raw.replaceAll("\\s+", "").toUpperCase(Locale.ROOT);
        if (s.contains("?")) {
            return "unleserliches Zeichen";
        }
        if (!s.matches("[A-Z0-9][A-Z0-9._/-]{0,39}")) {
            return "ungültige Zeichen";
        }
        if (s.startsWith("LE") && s.length() >= 6 && s.length() <= 10 && !s.matches("LE\\d{6}")) {
            return "Layher-Seriennummer hat das Format LE + 6 Ziffern";
        }
        return null;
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

    static BufferedImage readImage(Path photo) throws IOException {
        BufferedImage img = ImageIO.read(new java.io.ByteArrayInputStream(Files.readAllBytes(photo)));
        if (img == null) {
            throw new IOException("kein unterstütztes Bildformat");
        }
        return img;
    }

    static List<LabelVlm.Image> prepareImages(Path photo) throws IOException {
        return prepareImages(photo, readImage(photo), null);
    }

    /**
     * Whole photo plus enlarged crops, each with a caption. With regions from the first stage: type
     * label, inspection marking and the serial number in four rotations. Without: two overlapping halves.
     * OpenAI downsizes each image to about 768 px on the short side, so crops carry far more detail.
     */
    static List<LabelVlm.Image> prepareImages(Path photo, BufferedImage img, LabelVlm.Regions regions) throws IOException {
        byte[] whole = prepareImage(photo);
        List<LabelVlm.Image> images = new ArrayList<>();
        images.add(new LabelVlm.Image(whole, mimeType(photo, whole)));
        int w = img.getWidth();
        int h = img.getHeight();
        boolean located = regions != null
                && (regions.typeLabel() != null || regions.inspection() != null || regions.serial() != null);
        if (located) {
            if (regions.typeLabel() != null) {
                images.add(jpeg(crop(img, regions.typeLabel()), "Crop: manufacturer/type label"));
            }
            if (regions.inspection() != null
                    && (regions.typeLabel() == null || overlap(regions.typeLabel(), regions.inspection()) < 0.6)) {
                images.add(jpeg(crop(img, regions.inspection()), "Crop: periodic inspection marking"));
            }
            if (regions.serial() != null) {
                BufferedImage s = cropTight(img, regions.serial());
                for (int deg : SERIAL_ROTATIONS) {
                    BufferedImage r = deg == 0 ? s : BarcodeScanner.rotate(s, deg);
                    images.add(jpeg(r, "Crop: serial number, rotated " + deg + " degrees"));
                }
            }
            return images;
        }
        if (h >= w) {
            images.add(jpeg(img.getSubimage(0, 0, w, (int) (h * 0.6)), "Crop: upper part of the photo"));
            images.add(jpeg(img.getSubimage(0, (int) (h * 0.4), w, h - (int) (h * 0.4)), "Crop: lower part of the photo"));
        } else {
            images.add(jpeg(img.getSubimage(0, 0, (int) (w * 0.6), h), "Crop: left part of the photo"));
            images.add(jpeg(img.getSubimage((int) (w * 0.4), 0, w - (int) (w * 0.4), h), "Crop: right part of the photo"));
        }
        return images;
    }

    /**
     * Crop of a normalised box with 20 % margin on each side, at least 20 % of the image in each
     * direction (boxes from a VLM are imprecise).
     */
    static BufferedImage crop(BufferedImage img, double[] box) {
        return crop(img, box, 0.2, 0.7);
    }

    /** Small crop for the serial number: at least 8 % of the image, 50 % margin. */
    static BufferedImage cropTight(BufferedImage img, double[] box) {
        return crop(img, box, 0.08, 1.0);
    }

    private static BufferedImage crop(BufferedImage img, double[] box, double minSize, double halfFactor) {
        int w = img.getWidth();
        int h = img.getHeight();
        double bw = Math.max(box[2] - box[0], minSize);
        double bh = Math.max(box[3] - box[1], minSize);
        double cx = (box[0] + box[2]) / 2;
        double cy = (box[1] + box[3]) / 2;
        double x0 = Math.max(0, cx - bw * halfFactor);
        double x1 = Math.min(1, cx + bw * halfFactor);
        double y0 = Math.max(0, cy - bh * halfFactor);
        double y1 = Math.min(1, cy + bh * halfFactor);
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

    /** JPEG of a crop; small crops are enlarged so the short side has at least 768 px (max 4x). */
    private static LabelVlm.Image jpeg(BufferedImage img, String caption) throws IOException {
        int shortSide = Math.min(img.getWidth(), img.getHeight());
        if (shortSide < 768) {
            img = BarcodeScanner.scale(img, Math.min(4.0, 768.0 / shortSide));
        }
        double f = Math.min(1.0, (double) MAX_IMAGE_SIDE / Math.max(img.getWidth(), img.getHeight()));
        BufferedImage scaled = BarcodeScanner.scale(img, f); // also copies the sub-image into RGB
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        ImageIO.write(scaled, "jpg", bos);
        return new LabelVlm.Image(bos.toByteArray(), "image/jpeg", caption);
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

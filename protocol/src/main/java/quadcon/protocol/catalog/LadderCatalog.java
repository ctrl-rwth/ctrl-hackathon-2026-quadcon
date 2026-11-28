package quadcon.protocol.catalog;

import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.Function;
import java.util.regex.Pattern;
import quadcon.protocol.input.StrictJson;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.TreadType;

/**
 * Ladder models by article number and EAN.
 *
 * <ul>
 *   <li>Verified part: {@code /catalog/ladders.json} in the jar, built from manufacturer catalogs by
 *       {@code protocol/tools/CatalogBuilder.java}. Read-only.</li>
 *   <li>Learned part: a JSON file next to the run, filled automatically with models that were read
 *       with high confidence but are not in the verified part. Learned entries are never trusted to
 *       confirm or fill anything (team decision A1); they can only reveal contradictions.</li>
 * </ul>
 */
public final class LadderCatalog {

    public static final String RESOURCE = "/catalog/ladders.json";

    private final List<CatalogEntry> verified;
    private final List<CatalogEntry> learned;
    private final Map<String, String> gs1Prefixes;
    private final Path learnedFile;
    /** Extra data of learned entries (seen count, photos), keyed by manufacturer|article. */
    private final Map<String, JsonObject> learnedMeta = new LinkedHashMap<>();

    LadderCatalog(List<CatalogEntry> verified, Map<String, String> gs1Prefixes, Path learnedFile) {
        this.verified = List.copyOf(verified);
        this.gs1Prefixes = Map.copyOf(gs1Prefixes);
        this.learned = new ArrayList<>();
        this.learnedFile = learnedFile;
    }

    /** Verified catalog from the jar plus the learned file (created on the first learned entry). */
    public static LadderCatalog load(Path learnedFile) throws IOException {
        JsonObject root;
        try (InputStream in = LadderCatalog.class.getResourceAsStream(RESOURCE)) {
            if (in == null) {
                throw new IOException("Katalog " + RESOURCE + " fehlt im Programm");
            }
            root = StrictJson.parse(new String(in.readAllBytes(), StandardCharsets.UTF_8)).getAsJsonObject();
        }
        Map<String, String> gs1 = new LinkedHashMap<>();
        root.getAsJsonObject("gs1_prefixes").entrySet().forEach(e -> gs1.put(e.getKey(), e.getValue().getAsString()));
        List<CatalogEntry> verified = new ArrayList<>();
        for (JsonElement e : root.getAsJsonArray("ladders")) {
            verified.add(entry(e.getAsJsonObject(), CatalogEntry.Status.VERIFIED));
        }
        LadderCatalog catalog = new LadderCatalog(verified, gs1, learnedFile);
        if (learnedFile != null && Files.isRegularFile(learnedFile)) {
            JsonObject l = StrictJson.parse(Files.readString(learnedFile, StandardCharsets.UTF_8)).getAsJsonObject();
            for (JsonElement e : l.getAsJsonArray("ladders")) {
                JsonObject o = e.getAsJsonObject();
                CatalogEntry entry = entry(o, CatalogEntry.Status.LEARNED);
                catalog.learned.add(entry);
                catalog.learnedMeta.put(key(entry.manufacturer(), entry.articleNumber()), o);
            }
        }
        return catalog;
    }

    /** For tests: a catalog from given entries, without learned file. */
    public static LadderCatalog of(List<CatalogEntry> verified, Map<String, String> gs1Prefixes, Path learnedFile) {
        return new LadderCatalog(verified, gs1Prefixes, learnedFile);
    }

    public int verifiedSize() {
        return verified.size();
    }

    public int learnedSize() {
        return learned.size();
    }

    public Path learnedFile() {
        return learnedFile;
    }

    /** Manufacturer from the GS1 company prefix of an EAN-13 (first 7 digits), or null. */
    public String manufacturerForEan(String ean) {
        if (ean == null || !ean.matches("\\d{13}")) {
            return null;
        }
        return gs1Prefixes.get(ean.substring(0, 7));
    }

    /** Verified entries with this EAN. */
    public List<CatalogEntry> byEan(String ean) {
        if (ean == null) {
            return List.of();
        }
        return verified.stream().filter(e -> e.eans().contains(ean)).toList();
    }

    /**
     * Entries with this article number, verified first. With a manufacturer, only that one.
     * Several entries (same number at two manufacturers) are all returned; the caller decides.
     */
    public List<CatalogEntry> byArticle(String manufacturer, String article) {
        String a = CatalogEntry.normalizeArticle(article);
        if (a == null || a.isEmpty()) {
            return List.of();
        }
        List<CatalogEntry> out = new ArrayList<>();
        for (List<CatalogEntry> part : List.of(verified, learned)) {
            for (CatalogEntry e : part) {
                if (CatalogEntry.normalizeArticle(e.articleNumber()).equals(a) && sameManufacturer(manufacturer, e)) {
                    out.add(e);
                }
            }
        }
        return out;
    }

    /** Verified entries whose article number fits a pattern with '?' for one unreadable character. */
    public List<CatalogEntry> byArticlePattern(String manufacturer, String pattern) {
        String p = CatalogEntry.normalizeArticle(pattern);
        if (p == null || !p.contains("?")) {
            return List.of();
        }
        Pattern regex = Pattern.compile(Pattern.quote(p).replace("?", "\\E[0-9A-Z]\\Q"));
        return verified.stream()
                .filter(e -> sameManufacturer(manufacturer, e))
                .filter(e -> regex.matcher(CatalogEntry.normalizeArticle(e.articleNumber())).matches())
                .toList();
    }

    private static boolean sameManufacturer(String manufacturer, CatalogEntry e) {
        return manufacturer == null || (e.manufacturer() != null
                && e.manufacturer().toLowerCase(Locale.ROOT).equals(manufacturer.strip().toLowerCase(Locale.ROOT)));
    }

    /**
     * Adds a learned entry, or counts one more sighting of an existing learned entry, and saves the
     * learned file atomically. Never touches verified entries.
     *
     * @return true if the entry is new
     */
    public synchronized boolean learn(CatalogEntry entry, String photo, String readBy, String date) throws IOException {
        if (learnedFile == null) {
            return false;
        }
        String k = key(entry.manufacturer(), entry.articleNumber());
        JsonObject meta = learnedMeta.get(k);
        boolean isNew = meta == null;
        if (isNew) {
            learned.add(entry);
            meta = json(entry);
            meta.addProperty("seen", 1);
            meta.addProperty("first_seen", date);
            meta.addProperty("read_by", readBy);
            meta.add("photos", new JsonArray());
            learnedMeta.put(k, meta);
        } else {
            meta.addProperty("seen", meta.get("seen").getAsInt() + 1);
        }
        meta.addProperty("last_seen", date);
        JsonArray photos = meta.getAsJsonArray("photos");
        if (photo != null && photos.size() < 20 && !photos.contains(new com.google.gson.JsonPrimitive(photo))) {
            photos.add(photo);
        }
        save();
        return isNew;
    }

    private void save() throws IOException {
        JsonObject root = new JsonObject();
        JsonArray comment = new JsonArray();
        comment.add("Ladder models learned automatically from label photos (label command).");
        comment.add("NOT verified by a person: they only reveal contradictions, they never confirm or fill fields.");
        comment.add("To trust an entry, check it against the manufacturer data sheet and add it to the verified catalog.");
        root.add("_comment", comment);
        JsonArray ladders = new JsonArray();
        learnedMeta.values().forEach(ladders::add);
        root.add("ladders", ladders);
        String text = new GsonBuilder().setPrettyPrinting().serializeNulls().disableHtmlEscaping().create().toJson(root);
        Path abs = learnedFile.toAbsolutePath();
        Files.createDirectories(abs.getParent());
        Path tmp = Files.createTempFile(abs.getParent(), ".learned-", ".json.tmp");
        try {
            Files.writeString(tmp, text + "\n", StandardCharsets.UTF_8);
            try {
                Files.move(tmp, abs, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(tmp, abs, StandardCopyOption.REPLACE_EXISTING);
            }
        } finally {
            Files.deleteIfExists(tmp);
        }
    }

    private static String key(String manufacturer, String article) {
        return (manufacturer == null ? "" : manufacturer.toLowerCase(Locale.ROOT)) + "|"
                + CatalogEntry.normalizeArticle(article);
    }

    // ---------------------------------------------------------------- JSON mapping

    static CatalogEntry entry(JsonObject o, CatalogEntry.Status status) {
        return new CatalogEntry(
                text(o, "manufacturer"),
                text(o, "article_number"),
                text(o, "model"),
                parse(text(o, "ladder_type"), t -> LadderType.parse(t).orElse(null)),
                parse(text(o, "tread_type"), t -> TreadType.parse(t).orElse(null)),
                parse(text(o, "material"), t -> Material.parse(t).orElse(null)),
                integer(o, "treads"),
                integer(o, "parts"),
                numbers(o, "length_m"),
                texts(o, "ean"),
                status,
                texts(o, "sources"));
    }

    static JsonObject json(CatalogEntry e) {
        JsonObject o = new JsonObject();
        o.addProperty("manufacturer", e.manufacturer());
        o.addProperty("article_number", e.articleNumber());
        o.addProperty("model", e.model());
        o.addProperty("ladder_type", e.type() == null ? null : e.type().name());
        o.addProperty("tread_type", e.tread() == null ? null : e.tread().name());
        o.addProperty("material", e.material() == null ? null : e.material().name());
        o.addProperty("treads", e.treads());
        o.addProperty("parts", e.parts());
        JsonArray lengths = new JsonArray();
        e.lengths().forEach(lengths::add);
        o.add("length_m", lengths);
        JsonArray eans = new JsonArray();
        e.eans().forEach(eans::add);
        o.add("ean", eans);
        o.addProperty("status", e.status().name());
        JsonArray sources = new JsonArray();
        e.sources().forEach(sources::add);
        o.add("sources", sources);
        return o;
    }

    private static <T> T parse(String text, Function<String, T> f) {
        return text == null ? null : f.apply(text);
    }

    private static String text(JsonObject o, String key) {
        JsonElement e = o.get(key);
        return e == null || e instanceof JsonNull || !e.isJsonPrimitive() ? null : e.getAsString();
    }

    private static Integer integer(JsonObject o, String key) {
        JsonElement e = o.get(key);
        return e == null || !e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber() ? null : e.getAsInt();
    }

    private static List<Double> numbers(JsonObject o, String key) {
        JsonElement e = o.get(key);
        List<Double> out = new ArrayList<>();
        if (e != null && e.isJsonArray()) {
            e.getAsJsonArray().forEach(x -> out.add(x.getAsDouble()));
        } else if (e != null && e.isJsonPrimitive() && e.getAsJsonPrimitive().isNumber()) {
            out.add(e.getAsDouble());
        }
        return out;
    }

    private static List<String> texts(JsonObject o, String key) {
        JsonElement e = o.get(key);
        List<String> out = new ArrayList<>();
        if (e != null && e.isJsonArray()) {
            e.getAsJsonArray().forEach(x -> out.add(x.getAsString()));
        }
        return out;
    }
}

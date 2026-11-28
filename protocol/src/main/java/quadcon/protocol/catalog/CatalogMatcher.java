package quadcon.protocol.catalog;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.TreadType;

/**
 * Compares the label fields read by the VLM with the ladder catalog and changes the label block
 * in place. Rules (safety first, team decision A1):
 *
 * <ol>
 *   <li>The EAN barcode is exact (decoded, check digit). Its GS1 prefix names the manufacturer, and
 *       a verified entry with that EAN names the article.</li>
 *   <li>A label field that contradicts the matched entry is removed (null), never overwritten.
 *       If the entry was found by the article number read from the photo, the article number is
 *       removed too (it may be the misread one) and nothing is filled.</li>
 *   <li>Only a VERIFIED entry may fill empty fields, and only if the match is corroborated: by the
 *       EAN, or by the read article number plus at least one other read field (steps or length) that
 *       agrees, with no contradiction.</li>
 *   <li>A LEARNED entry only reveals contradictions. It never confirms or fills anything.</li>
 *   <li>An article number with one unreadable character ('?') is resolved only if exactly one
 *       verified entry fits it AND both steps and length were read and agree.</li>
 *   <li>Unknown models read with high confidence are added to the learned part.</li>
 * </ol>
 */
public final class CatalogMatcher {

    /** Length tolerance in metres (label 4,75 vs. catalog 4,74). */
    static final double LENGTH_TOLERANCE = 0.03;

    private final LadderCatalog catalog;

    public CatalogMatcher(LadderCatalog catalog) {
        this.catalog = catalog;
    }

    /**
     * Facts about how the label was read, for the decision whether a new model may be learned.
     *
     * @param highConfidence all VLM runs answered and agreed on every catalog field, nothing was corrected
     */
    public record Context(boolean highConfidence, String photo, String readBy, String date) {
    }

    /**
     * @param label the "label" block, changed in place
     * @param ean   decoded EAN-13 or null
     * @return report for "label_reading.catalog"
     */
    public JsonObject apply(JsonObject label, String ean, Context ctx) {
        JsonObject report = new JsonObject();
        JsonArray confirmed = new JsonArray();
        JsonArray filled = new JsonArray();
        JsonArray contradictions = new JsonArray();
        JsonArray notes = new JsonArray();

        // 1. manufacturer from the GS1 prefix of the EAN
        String eanManufacturer = catalog.manufacturerForEan(ean);
        String manufacturer = text(label, "manufacturer");
        if (eanManufacturer != null) {
            if (manufacturer == null) {
                label.addProperty("manufacturer", eanManufacturer);
                filled.add("manufacturer (aus EAN)");
                manufacturer = eanManufacturer;
            } else if (!manufacturer.equalsIgnoreCase(eanManufacturer)) {
                contradictions.add("Hersteller: Etikett \"" + manufacturer + "\", EAN-Präfix " + eanManufacturer);
                label.add("manufacturer", JsonNull.INSTANCE);
                manufacturer = null;
            } else {
                confirmed.add("manufacturer (EAN)");
            }
        }

        // 2. find the entry
        String article = text(label, "article_number");
        boolean pattern = article != null && article.contains("?");
        CatalogEntry entry = null;
        String via = null;
        List<CatalogEntry> eanEntries = catalog.byEan(ean);
        if (eanEntries.size() == 1) {
            entry = eanEntries.get(0);
            via = "EAN";
            if (article != null && !pattern
                    && !CatalogEntry.normalizeArticle(article).equals(CatalogEntry.normalizeArticle(entry.articleNumber()))) {
                contradictions.add("Artikelnummer: gelesen \"" + article + "\", laut EAN " + entry.articleNumber());
            }
            if (article == null || pattern || !CatalogEntry.normalizeArticle(article)
                    .equals(CatalogEntry.normalizeArticle(entry.articleNumber()))) {
                label.addProperty("article_number", entry.articleNumber());
                filled.add("article_number (aus EAN)");
            } else {
                confirmed.add("article_number (EAN)");
            }
        } else if (article != null && !pattern) {
            List<CatalogEntry> found = catalog.byArticle(manufacturer, article);
            long manufacturers = found.stream().map(e -> e.manufacturer().toLowerCase(Locale.ROOT)).distinct().count();
            if (manufacturers > 1) {
                notes.add("Artikelnummer bei mehreren Herstellern im Katalog, Hersteller unbekannt: kein Abgleich");
            } else if (!found.isEmpty()) {
                entry = found.get(0); // verified before learned
                via = "ARTICLE";
            }
        } else if (pattern) {
            entry = resolvePattern(label, manufacturer, article, notes);
            if (entry != null) {
                via = "ARTICLE_PATTERN";
                label.addProperty("article_number", entry.articleNumber());
                filled.add("article_number (\"" + article + "\" eindeutig über Katalog aufgelöst)");
            } else {
                label.add("article_number", JsonNull.INSTANCE);
            }
        }

        // 3. compare
        List<String> contradicted = new ArrayList<>();
        int corroborating = 0;
        if (entry != null) {
            for (Field f : Field.values()) {
                Verdict v = f.compare(label, entry);
                if (v == Verdict.MATCH) {
                    confirmed.add(f.key);
                    if (f == Field.RUNGS || f == Field.LENGTH) {
                        corroborating++;
                    }
                } else if (v == Verdict.CONTRADICTION) {
                    contradictions.add(f.key + ": gelesen " + label.get(f.key) + ", Katalog " + f.catalogText(entry));
                    contradicted.add(f.key);
                }
            }
        }

        // 4. act
        boolean learnedEntry = entry != null && entry.status() == CatalogEntry.Status.LEARNED;
        if (entry != null) {
            for (String key : contradicted) {
                label.add(key, JsonNull.INSTANCE);
            }
            if (!contradicted.isEmpty() && !"EAN".equals(via)) {
                label.add("article_number", JsonNull.INSTANCE);
                notes.add("Widerspruch zum Katalog: Artikelnummer und widersprüchliche Felder entfernt");
            }
            boolean corroborated = "EAN".equals(via) || "ARTICLE_PATTERN".equals(via)
                    || ("ARTICLE".equals(via) && corroborating >= 1 && contradicted.isEmpty());
            if (!learnedEntry && corroborated) {
                for (Field f : Field.values()) {
                    if (!contradicted.contains(f.key) && isNull(label, f.key) && f.fill(label, entry)) {
                        filled.add(f.key);
                    }
                }
            } else if (learnedEntry) {
                notes.add("nur gelernter (ungeprüfter) Katalogeintrag: bestätigt und ergänzt nichts");
            } else {
                notes.add("Artikelnummer allein nicht ausreichend bestätigt (Stufen/Länge fehlen): nichts ergänzt");
            }
        }

        // 5. learn unknown models
        String learnState = "nein";
        try {
            if (entry == null && !pattern && ctx != null) {
                String reason = learnable(label, ctx);
                if (reason == null) {
                    CatalogEntry learned = learnedEntry(label, ean, ctx);
                    learnState = catalog.learn(learned, ctx.photo(), ctx.readBy(), ctx.date())
                            ? "neu gelernt" : "schon bekannt";
                } else {
                    learnState = "nein: " + reason;
                }
            } else if (learnedEntry && contradicted.isEmpty() && ctx != null) {
                catalog.learn(entry, ctx.photo(), ctx.readBy(), ctx.date());
                learnState = "erneut gesehen";
            }
        } catch (IOException e) {
            learnState = "Fehler beim Speichern: " + e.getMessage();
        }

        report.addProperty("match", entry == null ? "NONE" : entry.status().name());
        report.addProperty("via", via);
        report.addProperty("entry", entry == null ? null : entry.describe());
        report.add("confirmed", confirmed);
        report.add("filled", filled);
        report.add("contradictions", contradictions);
        report.add("notes", notes);
        report.addProperty("learned", learnState);
        return report;
    }

    /** One verified entry fits the pattern, and steps AND length were read and agree. */
    private CatalogEntry resolvePattern(JsonObject label, String manufacturer, String pattern, JsonArray notes) {
        List<CatalogEntry> fitting = new ArrayList<>();
        for (CatalogEntry c : catalog.byArticlePattern(manufacturer, pattern)) {
            boolean ok = true;
            int matches = 0;
            for (Field f : Field.values()) {
                Verdict v = f.compare(label, c);
                if (v == Verdict.CONTRADICTION) {
                    ok = false;
                } else if (v == Verdict.MATCH && (f == Field.RUNGS || f == Field.LENGTH)) {
                    matches++;
                }
            }
            if (ok && matches == 2) {
                fitting.add(c);
            }
        }
        if (fitting.size() == 1) {
            return fitting.get(0);
        }
        notes.add("Artikelnummer \"" + pattern + "\" nicht eindeutig (" + fitting.size() + " passende Katalogeinträge), verworfen");
        return null;
    }

    /** @return null if the label may be learned, else the reason why not */
    private static String learnable(JsonObject label, Context ctx) {
        if (!ctx.highConfidence()) {
            return "Lesung nicht sicher genug (Abfragen uneinig, korrigiert oder unvollständig)";
        }
        String article = text(label, "article_number");
        String manufacturer = text(label, "manufacturer");
        if (article == null || manufacturer == null) {
            return "Artikelnummer oder Hersteller fehlt";
        }
        if (isNull(label, "ladder_type") || (isNull(label, "rungs") && isNull(label, "length_m"))) {
            return "Leiterart oder Stufen/Länge fehlen";
        }
        return null;
    }

    private CatalogEntry learnedEntry(JsonObject label, String ean, Context ctx) {
        String manufacturer = text(label, "manufacturer");
        List<String> eans = ean != null && manufacturer.equalsIgnoreCase(String.valueOf(catalog.manufacturerForEan(ean)))
                ? List.of(ean) : List.of();
        Double length = isNull(label, "length_m") ? null : label.get("length_m").getAsDouble();
        return new CatalogEntry(
                manufacturer,
                text(label, "article_number"),
                null,
                LadderType.parse(text(label, "ladder_type")).orElse(null),
                TreadType.parse(text(label, "tread_type")).orElse(null),
                Material.parse(text(label, "material")).orElse(null),
                isNull(label, "rungs") ? null : label.get("rungs").getAsInt(),
                null,
                length == null ? List.of() : List.of(length),
                eans,
                CatalogEntry.Status.LEARNED,
                List.of("Etikett gelesen (" + ctx.readBy() + ")"));
    }

    // ---------------------------------------------------------------- fields

    private enum Verdict { MATCH, CONTRADICTION, UNKNOWN }

    private enum Field {
        MANUFACTURER("manufacturer"),
        TYPE("ladder_type"),
        TREAD("tread_type"),
        MATERIAL("material"),
        RUNGS("rungs"),
        LENGTH("length_m");

        final String key;

        Field(String key) {
            this.key = key;
        }

        Verdict compare(JsonObject label, CatalogEntry e) {
            if (isNull(label, key)) {
                return Verdict.UNKNOWN;
            }
            switch (this) {
                case MANUFACTURER:
                    return e.manufacturer() == null ? Verdict.UNKNOWN
                            : verdict(e.manufacturer().equalsIgnoreCase(text(label, key)));
                case TYPE:
                    if (e.type() == null || e.type() == LadderType.OTHER) {
                        return Verdict.UNKNOWN;
                    }
                    return verdict(e.type().name().equals(text(label, key)));
                case TREAD:
                    return e.tread() == null ? Verdict.UNKNOWN : verdict(e.tread().name().equals(text(label, key)));
                case MATERIAL:
                    return e.material() == null ? Verdict.UNKNOWN : verdict(e.material().name().equals(text(label, key)));
                case RUNGS: {
                    if (e.treads() == null) {
                        return Verdict.UNKNOWN;
                    }
                    int read = label.get(key).getAsInt();
                    boolean total = e.parts() != null && e.parts() > 1 && read == e.treads() * e.parts();
                    return verdict(read == e.treads() || total);
                }
                case LENGTH: {
                    if (e.lengths().isEmpty()) {
                        return Verdict.UNKNOWN;
                    }
                    double read = label.get(key).getAsDouble();
                    return verdict(e.lengths().stream().anyMatch(l -> Math.abs(l - read) <= LENGTH_TOLERANCE + 1e-9));
                }
                default:
                    return Verdict.UNKNOWN;
            }
        }

        /** Writes the catalog value into an empty label field. @return true if something was written */
        boolean fill(JsonObject label, CatalogEntry e) {
            JsonElement v = switch (this) {
                case MANUFACTURER -> e.manufacturer() == null ? null : new JsonPrimitive(e.manufacturer());
                case TYPE -> e.type() == null || e.type() == LadderType.OTHER ? null : new JsonPrimitive(e.type().name());
                case TREAD -> e.tread() == null ? null : new JsonPrimitive(e.tread().name());
                case MATERIAL -> e.material() == null ? null : new JsonPrimitive(e.material().name());
                case RUNGS -> e.treads() == null ? null : new JsonPrimitive(e.treads());
                case LENGTH -> e.singleLength() == null ? null : new JsonPrimitive(e.singleLength());
            };
            if (v == null) {
                return false;
            }
            label.add(key, v);
            return true;
        }

        String catalogText(CatalogEntry e) {
            return switch (this) {
                case MANUFACTURER -> e.manufacturer();
                case TYPE -> String.valueOf(e.type());
                case TREAD -> String.valueOf(e.tread());
                case MATERIAL -> String.valueOf(e.material());
                case RUNGS -> e.parts() != null && e.parts() > 1 ? e.parts() + " x " + e.treads() : String.valueOf(e.treads());
                case LENGTH -> e.lengths().toString();
            };
        }

        private static Verdict verdict(boolean match) {
            return match ? Verdict.MATCH : Verdict.CONTRADICTION;
        }
    }

    private static boolean isNull(JsonObject o, String key) {
        JsonElement e = o.get(key);
        return e == null || e.isJsonNull();
    }

    private static String text(JsonObject o, String key) {
        JsonElement e = o.get(key);
        return e == null || e.isJsonNull() || !e.isJsonPrimitive() ? null : e.getAsString();
    }
}

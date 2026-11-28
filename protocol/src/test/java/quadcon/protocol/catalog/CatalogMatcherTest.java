package quadcon.protocol.catalog;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.TreadType;

class CatalogMatcherTest {

    @TempDir
    Path dir;

    private static final CatalogEntry TOPIC_1043_010 = new CatalogEntry("Layher", "1043.010", "Stufenstehleiter TOPIC 1043",
            LadderType.STEPLADDER, TreadType.STEPS, null, 10, 2, List.of(2.5), List.of("4035209906149"),
            CatalogEntry.Status.VERIFIED, List.of("test"));
    private static final CatalogEntry TOPIC_1042_018 = new CatalogEntry("Layher", "1042.018", "Stufenanlegeleiter TOPIC 1042",
            LadderType.LEANING_LADDER, TreadType.STEPS, null, 18, 1, List.of(4.74, 4.49, 4.75), List.of(),
            CatalogEntry.Status.VERIFIED, List.of("test"));
    private static final CatalogEntry EUROLINE_3017818 = new CatalogEntry("euroline", "3017818", "Nr. 30177 Alu-Stufenanlegeleiter",
            LadderType.LEANING_LADDER, TreadType.STEPS, Material.ALUMINIUM, 18, 1, List.of(4.65), List.of(),
            CatalogEntry.Status.VERIFIED, List.of("test"));
    private static final CatalogEntry EUROLINE_3017418 = new CatalogEntry("euroline", "3017418", "Nr. 30174 Alu-Stufenanlegeleiter",
            LadderType.LEANING_LADDER, TreadType.STEPS, Material.ALUMINIUM, 18, 1, List.of(4.65), List.of(),
            CatalogEntry.Status.VERIFIED, List.of("test"));
    private static final CatalogEntry EUROLINE_3017816 = new CatalogEntry("euroline", "3017816", "Nr. 30177 Alu-Stufenanlegeleiter",
            LadderType.LEANING_LADDER, TreadType.STEPS, Material.ALUMINIUM, 16, 1, List.of(4.17), List.of(),
            CatalogEntry.Status.VERIFIED, List.of("test"));

    private LadderCatalog catalog() {
        return LadderCatalog.of(List.of(TOPIC_1043_010, TOPIC_1042_018, EUROLINE_3017818, EUROLINE_3017418, EUROLINE_3017816),
                Map.of("4035209", "Layher", "4003311", "euroline"), dir.resolve("learned.json"));
    }

    private static final CatalogMatcher.Context SURE = new CatalogMatcher.Context(true, "/p/l.jpg", "gpt-5.5", "2026-11-28");
    private static final CatalogMatcher.Context UNSURE = new CatalogMatcher.Context(false, "/p/l.jpg", "gpt-5.5", "2026-11-28");

    /** The label of photo ladder_01: Layher stepladder 1043.010, 10 steps, 2.50 m. */
    private static JsonObject layherLabel() {
        JsonObject l = new JsonObject();
        l.addProperty("manufacturer", "Layher");
        l.addProperty("ladder_type", "STEPLADDER");
        l.add("material", JsonNull.INSTANCE);
        l.addProperty("tread_type", "STEPS");
        l.addProperty("rungs", 10);
        l.addProperty("length_m", 2.5);
        l.addProperty("article_number", "1043.010");
        return l;
    }

    @Test
    void matchingArticleIsConfirmed() {
        JsonObject label = layherLabel();
        JsonObject r = new CatalogMatcher(catalog()).apply(label, null, SURE);
        assertEquals("VERIFIED", r.get("match").getAsString());
        assertEquals("ARTICLE", r.get("via").getAsString());
        assertTrue(r.getAsJsonArray("contradictions").isEmpty());
        assertTrue(r.getAsJsonArray("confirmed").toString().contains("rungs"));
        assertEquals("1043.010", label.get("article_number").getAsString());
        assertEquals("nein", r.get("learned").getAsString(), "known models are not learned");
    }

    @Test
    void readingErrorAgainstCatalogRemovesFieldAndArticle() {
        JsonObject label = layherLabel();
        label.addProperty("article_number", "1042.018");
        label.addProperty("ladder_type", "LEANING_LADDER");
        label.addProperty("rungs", 19); // the 18-vs-19 misreading of gpt-4.1
        label.addProperty("length_m", 4.75);
        JsonObject r = new CatalogMatcher(catalog()).apply(label, null, SURE);
        assertTrue(r.getAsJsonArray("contradictions").toString().contains("rungs"), r.toString());
        assertTrue(label.get("rungs").isJsonNull(), "contradicting value removed, not overwritten");
        assertTrue(label.get("article_number").isJsonNull(), "article may be the misread one");
        assertTrue(r.getAsJsonArray("filled").isEmpty(), "nothing filled after a contradiction");
    }

    @Test
    void oneOfSeveralCatalogLengthsMatches() {
        JsonObject label = layherLabel();
        label.addProperty("article_number", "1042.018");
        label.addProperty("ladder_type", "LEANING_LADDER");
        label.addProperty("rungs", 18);
        label.addProperty("length_m", 4.75); // label of 2023, catalog 2022
        JsonObject r = new CatalogMatcher(catalog()).apply(label, null, SURE);
        assertTrue(r.getAsJsonArray("contradictions").isEmpty(), r.toString());
        assertTrue(r.getAsJsonArray("confirmed").toString().contains("length_m"));
    }

    @Test
    void corroboratedMatchFillsEmptyFields() {
        JsonObject label = new JsonObject();
        label.addProperty("manufacturer", "euroline");
        label.addProperty("article_number", "3017818");
        label.addProperty("rungs", 18);
        JsonObject r = new CatalogMatcher(catalog()).apply(label, null, SURE);
        assertEquals("LEANING_LADDER", label.get("ladder_type").getAsString());
        assertEquals("ALUMINIUM", label.get("material").getAsString());
        assertEquals(4.65, label.get("length_m").getAsDouble());
        assertTrue(r.getAsJsonArray("filled").toString().contains("material"));
    }

    @Test
    void articleAloneFillsNothing() {
        JsonObject label = new JsonObject();
        label.addProperty("manufacturer", "euroline");
        label.addProperty("article_number", "3017818");
        JsonObject r = new CatalogMatcher(catalog()).apply(label, null, SURE);
        assertFalse(label.has("material") && !label.get("material").isJsonNull());
        assertTrue(r.getAsJsonArray("filled").isEmpty());
    }

    @Test
    void eanIdentifiesManufacturerAndArticle() {
        JsonObject label = new JsonObject();
        label.addProperty("rungs", 10);
        JsonObject r = new CatalogMatcher(catalog()).apply(label, "4035209906149", UNSURE);
        assertEquals("EAN", r.get("via").getAsString());
        assertEquals("Layher", label.get("manufacturer").getAsString());
        assertEquals("1043.010", label.get("article_number").getAsString());
        assertEquals("STEPLADDER", label.get("ladder_type").getAsString());
        assertEquals(2.5, label.get("length_m").getAsDouble());
    }

    @Test
    void eanPrefixContradictsManufacturer() {
        JsonObject label = layherLabel();
        label.addProperty("manufacturer", "euroline");
        JsonObject r = new CatalogMatcher(catalog()).apply(label, "4035209000001", UNSURE);
        assertTrue(r.getAsJsonArray("contradictions").toString().contains("Hersteller"), r.toString());
    }

    @Test
    void unreadableCharacterIsResolvedOnlyWithStepsAndLength() {
        JsonObject label = new JsonObject();
        label.addProperty("manufacturer", "euroline");
        label.addProperty("article_number", "3017?18");
        label.addProperty("rungs", 18);
        label.addProperty("length_m", 4.65);
        JsonObject r = new CatalogMatcher(catalog()).apply(label, null, SURE);
        // 3017418 and 3017818 both fit: not unique -> dropped
        assertTrue(label.get("article_number").isJsonNull(), r.toString());

        JsonObject label2 = new JsonObject();
        label2.addProperty("manufacturer", "euroline");
        label2.addProperty("article_number", "301781?");
        label2.addProperty("rungs", 18);
        label2.addProperty("length_m", 4.65);
        new CatalogMatcher(catalog()).apply(label2, null, SURE);
        assertEquals("3017818", label2.get("article_number").getAsString(), "3017816 has 16 steps");

        JsonObject label3 = new JsonObject();
        label3.addProperty("manufacturer", "euroline");
        label3.addProperty("article_number", "301781?");
        label3.addProperty("rungs", 18);
        new CatalogMatcher(catalog()).apply(label3, null, SURE);
        assertTrue(label3.get("article_number").isJsonNull(), "length missing: not resolved");
    }

    @Test
    void unknownModelIsLearnedOnlyWithHighConfidence() throws IOException {
        JsonObject label = layherLabel();
        label.addProperty("article_number", "1099.010");
        LadderCatalog c = catalog();
        JsonObject r = new CatalogMatcher(c).apply(label, null, UNSURE);
        assertTrue(r.get("learned").getAsString().startsWith("nein"));
        assertTrue(Files.notExists(dir.resolve("learned.json")));

        r = new CatalogMatcher(c).apply(layherLabelWith("1099.010"), null, SURE);
        assertEquals("neu gelernt", r.get("learned").getAsString());
        assertTrue(Files.readString(dir.resolve("learned.json")).contains("1099.010"));

        // reloaded: the learned entry is found, but never fills anything
        LadderCatalog reloaded = LadderCatalog.load(dir.resolve("learned.json"));
        JsonObject sparse = new JsonObject();
        sparse.addProperty("manufacturer", "Layher");
        sparse.addProperty("article_number", "1099.010");
        sparse.addProperty("rungs", 10);
        JsonObject r2 = new CatalogMatcher(reloaded).apply(sparse, null, SURE);
        assertEquals("LEARNED", r2.get("match").getAsString());
        assertTrue(r2.getAsJsonArray("filled").isEmpty());
        assertFalse(sparse.has("length_m"));

        // ... but reveals a contradiction
        JsonObject wrong = layherLabelWith("1099.010");
        wrong.addProperty("rungs", 12);
        JsonObject r3 = new CatalogMatcher(reloaded).apply(wrong, null, SURE);
        assertTrue(wrong.get("rungs").isJsonNull());
        assertTrue(wrong.get("article_number").isJsonNull());
        assertFalse(r3.getAsJsonArray("contradictions").isEmpty());
    }

    private static JsonObject layherLabelWith(String article) {
        JsonObject l = layherLabel();
        l.addProperty("article_number", article);
        return l;
    }

    @Test
    void shippedCatalogContainsTheNesselerLadders() throws IOException {
        LadderCatalog c = LadderCatalog.load(null);
        assertTrue(c.verifiedSize() > 400, "catalog built from the manufacturer PDFs");
        CatalogEntry e = c.byArticle("Layher", "1043.010").get(0);
        assertEquals(10, e.treads());
        assertEquals(2, e.parts());
        assertEquals(List.of(2.5), e.lengths());
        assertEquals(LadderType.STEPLADDER, e.type());
        assertTrue(c.byArticle("Layher", "1042.018").get(0).lengths().contains(4.75));
        assertEquals(LadderType.LEANING_LADDER, c.byArticle("euroline", "3017818").get(0).type());
        assertEquals(8, c.byArticle("euroline", "3257708").get(0).treads());
        assertEquals("euroline", c.manufacturerForEan("4003311325080"));
        assertEquals("3257708", c.byEan("4003311325080").get(0).articleNumber());
    }
}

package quadcon.protocol.label;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import quadcon.protocol.input.InputReader;
import quadcon.protocol.input.LadderInput;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Status;
import quadcon.protocol.model.Verdict;
import quadcon.protocol.rules.Config;
import quadcon.protocol.rules.Identity;
import quadcon.protocol.rules.Inspector;
import quadcon.protocol.rules.LadderResult;

class LabelReaderTest {

    private static final Clock CLOCK = Clock.fixed(Instant.parse("2026-11-28T09:00:00Z"), ZoneId.of("Europe/Berlin"));
    private static final Config CONFIG = Config.defaults(LocalDate.of(2026, 11, 28));

    @TempDir
    Path dir;

    private Path photo;

    @BeforeEach
    void photo() throws IOException {
        photo = LabelTestData.writePng(LabelTestData.labelImage("LE734255", "4035209906149"), dir.resolve("l1.png"));
    }

    private LabelReader reader(LabelTestData.FakeClient client, int runs) {
        return new LabelReader(new BarcodeScanner(), client == null ? null : new LabelVlm(client, "m"), runs, CLOCK);
    }

    private static String resp(JsonObject a) {
        return LabelTestData.response(a);
    }

    /** Runs the generated JSON through the real protocol pipeline. */
    private LadderResult protocol(JsonObject ladderJson) throws IOException {
        Path f = Files.writeString(dir.resolve("ladder.json"), ladderJson.toString(), StandardCharsets.UTF_8);
        LadderInput in = new InputReader().read(f);
        Identity.Result id = Identity.resolve(in.label(), CONFIG);
        return new Inspector(CONFIG).inspect(in, id.id() == null ? "UNIDENTIFIED-1" : id.id(), id.issues());
    }

    private static Status status(LadderResult r, CheckItem item) {
        return r.items().stream().filter(i -> i.item() == item).findFirst().orElseThrow().status();
    }

    @Test
    void agreeingAnswersFillTheLabelBlock() throws IOException {
        var client = new LabelTestData.FakeClient().add(resp(LabelTestData.answer())).add(resp(LabelTestData.answer()));
        LabelReader.Result r = reader(client, 2).read(photo);
        assertTrue(r.errors().isEmpty(), r.errors().toString());
        assertEquals(2, client.requests.size());
        // whole photo + two enlarged halves
        assertEquals(3, client.requests.get(0).split("\"detail\"", -1).length - 1);
        assertEquals("Zeile 1: Jahr 27, Monat 04 angekreuzt",
                r.ladderJson().getAsJsonObject("label_reading").get("inspection_marking").getAsString());
        JsonObject label = r.ladderJson().getAsJsonObject("label");
        assertEquals("LE734255", label.get("ladder_id").getAsString());
        assertEquals("LE734255", label.get("ladder_id_barcode").getAsString());
        assertEquals("4035209906149", label.get("ean").getAsString());
        assertEquals(4, label.get("next_inspection_month").getAsInt());
        assertEquals(2400, r.inputTokens());
        assertEquals("2026-11-28T10:00+01:00", r.ladderJson().get("inspected_at").getAsString());

        // the generated JSON is valid input for the protocol, without issues
        Path f = Files.writeString(dir.resolve("x.json"), r.ladderJson().toString(), StandardCharsets.UTF_8);
        LadderInput in = new InputReader().read(f);
        assertTrue(in.issues().isEmpty(), in.issues().toString());

        LadderResult result = protocol(r.ladderJson());
        assertEquals("LE734255", result.ladderId());
        assertEquals(Status.OK, status(result, CheckItem.LABEL_PRESENT));
        assertEquals(Status.OK, status(result, CheckItem.LABEL_VALID));
        // no detection data yet: never OK overall
        assertEquals(Verdict.PLEASE_CHECK, result.verdict());
    }

    @Test
    void disagreementMakesFieldUnknown() throws IOException {
        JsonObject second = LabelTestData.answer();
        second.addProperty("next_inspection_month", 3);
        var client = new LabelTestData.FakeClient().add(resp(LabelTestData.answer())).add(resp(second));
        LabelReader.Result r = reader(client, 2).read(photo);
        JsonObject label = r.ladderJson().getAsJsonObject("label");
        assertTrue(label.get("next_inspection_month").isJsonNull());
        assertEquals(2027, label.get("next_inspection_year").getAsInt());
        assertTrue(r.ladderJson().getAsJsonObject("label_reading").get("disagreements").toString()
                .contains("next_inspection_month"));
        // month unknown, year in the future -> unclear, not OK
        assertEquals(Status.NOT_CHECKED, status(protocol(r.ladderJson()), CheckItem.LABEL_VALID));
    }

    @Test
    void overdueLabelLeadsToNotOk() throws IOException {
        JsonObject a = LabelTestData.answer();
        a.addProperty("next_inspection_year", 2026);
        a.addProperty("next_inspection_month", 3);
        var client = new LabelTestData.FakeClient().add(resp(a)).add(resp(a));
        LadderResult result = protocol(reader(client, 2).read(photo).ladderJson());
        assertEquals(Verdict.NOT_OK, result.verdict());
        assertEquals(CheckItem.LABEL_VALID, result.reasons().get(0).item());
    }

    @Test
    void lowestConfidenceWins() {
        JsonObject a = LabelTestData.answer();
        JsonObject b = LabelTestData.answer();
        b.addProperty("inspection_confidence", 0.6);
        JsonObject merged = LabelReader.merge(List.of(a, b), new ArrayList<>());
        assertEquals(0.6, merged.get("inspection_confidence").getAsDouble());
    }

    @Test
    void idComparisonIgnoresSpacesAndCase() {
        JsonObject a = LabelTestData.answer();
        JsonObject b = LabelTestData.answer();
        b.addProperty("ladder_id", "le 734255");
        b.addProperty("manufacturer", "LAYHER");
        b.addProperty("label_text", "anders formuliert"); // free text is never compared
        List<String> dis = new ArrayList<>();
        LabelReader.merge(List.of(a, b), dis);
        assertTrue(dis.isEmpty(), dis.toString());
    }

    @Test
    void missingSecondAnswerRemovesConfidence() throws IOException {
        var client = new LabelTestData.FakeClient().add(resp(LabelTestData.answer())).add(new IOException("timeout"));
        LabelReader.Result r = reader(client, 2).read(photo);
        assertTrue(r.ladderJson().getAsJsonObject("label").get("confidence").isJsonNull());
        assertTrue(r.errors().stream().anyMatch(e -> e.contains("Gegenprüfung unvollständig")));
        LadderResult result = protocol(r.ladderJson());
        assertEquals(Status.NOT_CHECKED, status(result, CheckItem.LABEL_PRESENT));
        // the barcode still identifies the ladder
        assertEquals("LE734255", result.ladderId());
    }

    @Test
    void allRunsFailingLeavesBarcodeOnly() throws IOException {
        var client = new LabelTestData.FakeClient().add(new IOException("down")).add(new IOException("down"));
        LabelReader.Result r = reader(client, 2).read(photo);
        JsonObject label = r.ladderJson().getAsJsonObject("label");
        assertTrue(!label.has("next_inspection_year"));
        assertEquals("LE734255", label.get("ladder_id_barcode").getAsString());
        assertEquals(2, r.errors().size());
        assertEquals(Verdict.PLEASE_CHECK, protocol(r.ladderJson()).verdict());
    }

    @Test
    void barcodeOnlyModeMakesNoApiCalls() throws IOException {
        LabelReader.Result r = reader(null, 2).read(photo);
        assertTrue(r.errors().isEmpty(), r.errors().toString());
        assertEquals(0, r.inputTokens());
        assertEquals("LE734255", r.ladderJson().getAsJsonObject("label").get("ladder_id_barcode").getAsString());
    }

    @Test
    void factoryStickerYearWouldBeCaughtByBarcodeMismatch() throws IOException {
        // model reads a wrong ID; barcode disagrees -> flagged, barcode wins
        JsonObject a = LabelTestData.answer();
        a.addProperty("ladder_id", "LE734256");
        var client = new LabelTestData.FakeClient().add(resp(a)).add(resp(a));
        LadderResult result = protocol(reader(client, 2).read(photo).ladderJson());
        assertEquals("LE734255", result.ladderId());
        assertTrue(result.issues().stream().anyMatch(i -> i.contains("widersprüchlich")));
        assertEquals(Verdict.PLEASE_CHECK, result.verdict());
    }

    @Test
    void unreadablePhotoIsReported() throws IOException {
        Path junk = Files.write(dir.resolve("junk.jpg"), new byte[] {1, 2, 3});
        var client = new LabelTestData.FakeClient();
        LabelReader.Result r = reader(client, 2).read(junk);
        assertTrue(client.requests.isEmpty(), "no API call for an unreadable file");
        assertTrue(r.errors().stream().anyMatch(e -> e.contains("Foto nicht lesbar")), r.errors().toString());
    }

    @Test
    void twoStageSendsCropsOfLocatedRegions() throws IOException {
        var client = new LabelTestData.FakeClient()
                .add(resp(LabelTestData.regions(new double[] {0.1, 0.05, 0.7, 0.3}, new double[] {0.1, 0.5, 0.7, 0.8})))
                .add(resp(LabelTestData.answer()))
                .add(resp(LabelTestData.answer()));
        var reader = new LabelReader(new BarcodeScanner(), new LabelVlm(client, "m"), 2, CLOCK, true);
        LabelReader.Result r = reader.read(photo);
        assertTrue(r.errors().isEmpty(), r.errors().toString());
        assertEquals(3, client.requests.size());
        assertEquals(1, client.requests.get(0).split("\"detail\"", -1).length - 1, "locate: whole photo only");
        assertEquals(3, client.requests.get(1).split("\"detail\"", -1).length - 1, "whole + 2 crops");
        assertTrue(r.ladderJson().getAsJsonObject("label_reading").get("regions").isJsonObject());
        assertEquals(3600, r.inputTokens()); // 3 calls x 1200
    }

    @Test
    void failedLocateFallsBackToHalves() throws IOException {
        var client = new LabelTestData.FakeClient()
                .add(new IOException("down"))
                .add(resp(LabelTestData.answer()))
                .add(resp(LabelTestData.answer()));
        var reader = new LabelReader(new BarcodeScanner(), new LabelVlm(client, "m"), 2, CLOCK, true);
        LabelReader.Result r = reader.read(photo);
        assertTrue(r.errors().isEmpty(), "locate failure is not an error: " + r.errors());
        assertEquals(3, client.requests.get(1).split("\"detail\"", -1).length - 1, "whole + 2 halves");
        assertTrue(r.ladderJson().getAsJsonObject("label_reading").get("corrections").toString()
                .contains("Lokalisierung fehlgeschlagen"));
    }

    @Test
    void ambiguousMonthsReachTheRules() throws IOException {
        JsonObject a = LabelTestData.answer();
        a.addProperty("next_inspection_year", 2026);
        a.addProperty("next_inspection_month", 4); // model committed anyway
        var marked = new com.google.gson.JsonArray();
        marked.add(3);
        marked.add(4);
        a.add("marked_months", marked);
        var client = new LabelTestData.FakeClient().add(resp(a)).add(resp(a));
        JsonObject ladder = reader(client, 2).read(photo).ladderJson();
        JsonObject label = ladder.getAsJsonObject("label");
        assertTrue(label.get("next_inspection_month").isJsonNull(), "ambiguous -> no single month");
        assertEquals(2, label.getAsJsonArray("next_inspection_month_candidates").size());
        LadderResult result = protocol(ladder);
        assertEquals(Verdict.NOT_OK, result.verdict());
        assertTrue(result.reasons().get(0).remark().contains("03/04/2026"), result.reasons().get(0).remark());
    }

    @Test
    void differentMarkedMonthsAreADisagreement() {
        JsonObject a = LabelTestData.answer();
        JsonObject b = LabelTestData.answer();
        var m = new com.google.gson.JsonArray();
        m.add(4);
        m.add(5);
        b.add("marked_months", m);
        List<String> dis = new ArrayList<>();
        JsonObject merged = LabelReader.merge(List.of(a, b), dis);
        assertTrue(dis.contains("marked_months"), dis.toString());
        assertTrue(merged.get("marked_months").isJsonNull());
    }

    @Test
    void masterDataNeedsAMajorityWithoutContradiction() {
        JsonObject a = LabelTestData.answer();
        JsonObject b = LabelTestData.answer();
        JsonObject c = LabelTestData.answer();
        c.add("ladder_id", com.google.gson.JsonNull.INSTANCE);
        c.add("rungs", com.google.gson.JsonNull.INSTANCE);
        List<String> dis = new ArrayList<>();
        JsonObject merged = LabelReader.merge(List.of(a, b, c), dis);
        assertEquals("LE734255", merged.get("ladder_id").getAsString(), "2 of 3, third unsure");
        assertEquals(10, merged.get("rungs").getAsInt());
        assertTrue(dis.isEmpty(), dis.toString());

        c.addProperty("rungs", 19); // a different reading is a contradiction, not outvoted
        dis.clear();
        merged = LabelReader.merge(List.of(a, b, c), dis);
        assertTrue(merged.get("rungs").isJsonNull());
        assertTrue(dis.contains("rungs"));

        JsonObject onlyOne = LabelTestData.answer();
        JsonObject n1 = LabelTestData.answer();
        n1.add("ladder_id", com.google.gson.JsonNull.INSTANCE);
        JsonObject n2 = n1.deepCopy();
        assertTrue(LabelReader.merge(List.of(onlyOne, n1, n2), new ArrayList<>()).get("ladder_id").isJsonNull(),
                "1 of 3 is no majority");
    }

    @Test
    void partialReadingDoesNotOutvoteAFullOne() {
        JsonObject a = LabelTestData.answer();
        JsonObject b = LabelTestData.answer();
        JsonObject c = LabelTestData.answer();
        for (JsonObject x : List.of(a, b, c)) {
            x.addProperty("manufacturer", "euroline");
        }
        a.addProperty("article_number", "3017818");
        b.addProperty("article_number", "3017?18");
        c.addProperty("article_number", "3017818");
        assertEquals("3017818", LabelReader.merge(List.of(a, b, c), new ArrayList<>()).get("article_number").getAsString());
        b.addProperty("article_number", "3017?19"); // does not fit: a different reading
        assertTrue(LabelReader.merge(List.of(a, b, c), new ArrayList<>()).get("article_number").isJsonNull());
        assertTrue(LabelReader.fits("30?7", "3017"));
        assertFalse(LabelReader.fits("30?7", "30171"));
    }

    @Test
    void inspectionFieldsMustBeUnanimous() {
        JsonObject a = LabelTestData.answer();
        JsonObject b = LabelTestData.answer();
        JsonObject c = LabelTestData.answer();
        c.add("next_inspection_month", com.google.gson.JsonNull.INSTANCE);
        List<String> dis = new ArrayList<>();
        JsonObject merged = LabelReader.merge(List.of(a, b, c), dis);
        assertTrue(merged.get("next_inspection_month").isJsonNull(), "safety field: no majority vote");
        assertTrue(dis.contains("next_inspection_month"));
    }

    @Test
    void misreadLayherSerialsAreRejected() {
        assertEquals(null, LabelReader.invalidId("LE734255"));
        assertTrue(LabelReader.invalidId("LET34255") != null, "T is no digit");
        assertTrue(LabelReader.invalidId("LE73425") != null, "too short");
        assertTrue(LabelReader.invalidId("LE7342?5") != null);
        assertEquals(null, LabelReader.invalidId("105502"), "euroline serial");
        assertEquals(null, LabelReader.invalidId("Nr. 1".replace(" ", "")));
        JsonObject a = LabelTestData.answer();
        a.addProperty("ladder_id", "LET34255");
        List<String> notes = new ArrayList<>();
        assertTrue(LabelReader.normalizeAnswer(a, notes).get("ladder_id").isJsonNull());
        assertTrue(notes.get(0).contains("LE + 6 Ziffern"), notes.toString());
    }

    @Test
    void idConfidenceComesFromTheAgreeingAnswers() {
        JsonObject a = LabelTestData.answer();
        JsonObject b = LabelTestData.answer();
        b.addProperty("id_confidence", 0.85);
        JsonObject c = LabelTestData.answer();
        c.add("ladder_id", com.google.gson.JsonNull.INSTANCE);
        c.addProperty("id_confidence", 0.0);
        assertEquals(0.85, LabelReader.idConfidence(List.of(a, b, c), new com.google.gson.JsonPrimitive("LE734255")));
    }

    @Test
    void serialCropIsSentInFourRotationsWithCaptions() throws IOException {
        var client = new LabelTestData.FakeClient()
                .add(resp(LabelTestData.regions(new double[] {0.1, 0.05, 0.7, 0.3}, new double[] {0.1, 0.5, 0.7, 0.8},
                        new double[] {0.1, 0.1, 0.6, 0.3})))
                .add(resp(LabelTestData.answer()))
                .add(resp(LabelTestData.answer()));
        var reader = new LabelReader(new BarcodeScanner(), new LabelVlm(client, "m"), 2, CLOCK, true);
        LabelReader.Result r = reader.read(photo);
        assertTrue(r.errors().isEmpty(), r.errors().toString());
        String req = client.requests.get(1);
        assertEquals(7, req.split("\"detail\"", -1).length - 1, "whole + type + inspection + 4 serial rotations");
        assertTrue(req.contains("serial number, rotated 180 degrees"));
        assertTrue(r.ladderJson().getAsJsonObject("label").get("ladder_id_confidence").getAsDouble() > 0.8);
    }

    @Test
    void catalogConfirmedMasterDataSurviveAnUnsureInspectionDate() throws IOException {
        JsonObject a = LabelTestData.answer();           // Layher 1043.010, 10 steps, 2.50 m: in the catalog
        a.addProperty("inspection_confidence", 0.6);     // month marking ambiguous
        var client = new LabelTestData.FakeClient().add(resp(a)).add(resp(a));
        var matcher = new quadcon.protocol.catalog.CatalogMatcher(quadcon.protocol.catalog.LadderCatalog.load(null));
        var reader = new LabelReader(new BarcodeScanner(), new LabelVlm(client, "m"), 2, CLOCK, false, matcher);
        JsonObject ladder = reader.read(photo).ladderJson();
        JsonObject label = ladder.getAsJsonObject("label");
        assertEquals(0.95, label.get("master_data_confidence").getAsDouble());
        assertEquals(0.6, label.get("confidence").getAsDouble());
        LadderResult result = protocol(ladder);
        assertTrue(result.labelDataTrusted(), "steps, length, maker and article go onto the form");
        assertEquals(quadcon.protocol.model.LadderType.STEPLADDER, result.profile().type());
        assertEquals(Status.NOT_CHECKED, status(result, CheckItem.LABEL_PRESENT), "the date stays unsure");
    }

    @Test
    void withoutCatalogConfirmationMasterDataFollowTheLabelConfidence() throws IOException {
        JsonObject a = LabelTestData.answer();
        a.addProperty("inspection_confidence", 0.6);
        a.addProperty("article_number", "1099.010");     // not in the catalog
        var client = new LabelTestData.FakeClient().add(resp(a)).add(resp(a));
        var matcher = new quadcon.protocol.catalog.CatalogMatcher(quadcon.protocol.catalog.LadderCatalog.load(null));
        var reader = new LabelReader(new BarcodeScanner(), new LabelVlm(client, "m"), 2, CLOCK, false, matcher);
        JsonObject ladder = reader.read(photo).ladderJson();
        assertTrue(!ladder.getAsJsonObject("label").has("master_data_confidence"));
        assertTrue(!protocol(ladder).labelDataTrusted());
    }

    @Test
    void labelWithoutArticleNumberIsTrustedWhenAllReadingsAgree() throws IOException {
        JsonObject a = LabelTestData.answer();
        a.add("article_number", com.google.gson.JsonNull.INSTANCE);
        a.add("manufacturer", com.google.gson.JsonNull.INSTANCE);
        a.addProperty("purchase_date", "2023-03-15");
        var client = new LabelTestData.FakeClient().add(resp(a)).add(resp(a));
        // no catalog: a label it does not know (like the team's printed "Plattformtritt" labels)
        var reader = new LabelReader(new BarcodeScanner(), new LabelVlm(client, "m"), 2, CLOCK, false, null);
        JsonObject label = reader.read(photo).ladderJson().getAsJsonObject("label");
        assertEquals("label", label.get("master_data_source").getAsString());
        assertEquals(LabelReader.LABEL_AGREED_CONFIDENCE, label.get("master_data_confidence").getAsDouble());
        assertEquals("2023-03-15", label.get("purchase_date").getAsString());
    }

    @Test
    void disagreeingReadingsAreNotTrusted() throws IOException {
        JsonObject a = LabelTestData.answer();
        a.add("article_number", com.google.gson.JsonNull.INSTANCE);
        JsonObject b = a.deepCopy();
        b.addProperty("ladder_type", "PLATFORM_LADDER");
        var client = new LabelTestData.FakeClient().add(resp(a)).add(resp(b));
        var reader = new LabelReader(new BarcodeScanner(), new LabelVlm(client, "m"), 2, CLOCK, false, null);
        assertTrue(!reader.read(photo).ladderJson().getAsJsonObject("label").has("master_data_confidence"));
    }

    private static JsonObject marked(JsonObject a, int year, Integer month, int... months) {
        a.addProperty("next_inspection_year", year);
        if (month == null) {
            a.add("next_inspection_month", com.google.gson.JsonNull.INSTANCE);
        } else {
            a.addProperty("next_inspection_month", month);
        }
        var m = new com.google.gson.JsonArray();
        for (int x : months) {
            m.add(x);
        }
        a.add("marked_months", m);
        return a;
    }

    @Test
    void differentMonthMarksAreCombinedAndAllOverdueIsNotOk() throws IOException {
        // the ladder_01 case: one run "26, 03", the other "26, 03 and 04"; the model is cautious
        JsonObject a = marked(LabelTestData.answer(), 2026, 3, 3);
        JsonObject b = marked(LabelTestData.answer(), 2026, null, 3, 4);
        a.addProperty("inspection_confidence", 0.68);
        b.addProperty("inspection_confidence", 0.7);
        var client = new LabelTestData.FakeClient().add(resp(a)).add(resp(b));
        JsonObject ladder = reader(client, 2).read(photo).ladderJson();
        JsonObject label = ladder.getAsJsonObject("label");
        assertEquals("[3,4]", label.get("next_inspection_month_candidates").toString());
        assertTrue(label.get("next_inspection_month").isJsonNull());
        assertEquals(LabelReader.AGREED_DEFECT_CONFIDENCE, label.get("confidence").getAsDouble());
        LadderResult result = protocol(ladder);
        assertEquals(Verdict.NOT_OK, result.verdict());
        assertEquals(CheckItem.LABEL_VALID, result.reasons().get(0).item());
    }

    @Test
    void aRunThatSawNoMarkStaysADisagreement() {
        JsonObject a = marked(LabelTestData.answer(), 2027, 11, 11);
        JsonObject b = marked(LabelTestData.answer(), 2027, null);
        List<String> dis = new ArrayList<>();
        JsonObject merged = LabelReader.merge(List.of(a, b), dis);
        LabelReader.unionMarkedMonths(List.of(a, b), merged, dis, new ArrayList<>());
        assertTrue(dis.contains("marked_months"), "never a single (valid) month from a union with an empty run");
        assertTrue(merged.get("marked_months").isJsonNull());
    }

    @Test
    void agreementRaisesConfidenceOnlyTowardsADefect() throws IOException {
        JsonObject empty = marked(LabelTestData.answer(), 2027, null);
        empty.add("next_inspection_year", com.google.gson.JsonNull.INSTANCE);
        empty.addProperty("inspection_grid_empty", true);
        empty.addProperty("inspection_confidence", 0.55);
        var client = new LabelTestData.FakeClient().add(resp(empty)).add(resp(empty));
        LadderResult r = protocol(reader(client, 2).read(photo).ladderJson());
        assertEquals(Verdict.NOT_OK, r.verdict(), "empty grid, all runs agree");

        JsonObject valid = marked(LabelTestData.answer(), 2027, 11, 11);
        valid.addProperty("inspection_confidence", 0.6);
        var client2 = new LabelTestData.FakeClient().add(resp(valid)).add(resp(valid));
        JsonObject label = reader(client2, 2).read(photo).ladderJson().getAsJsonObject("label");
        assertEquals(0.6, label.get("confidence").getAsDouble(), "a valid date is never raised");

        JsonObject unsure = empty.deepCopy();
        unsure.addProperty("inspection_confidence", 0.3);
        var client3 = new LabelTestData.FakeClient().add(resp(unsure)).add(resp(unsure));
        JsonObject l3 = reader(client3, 2).read(photo).ladderJson().getAsJsonObject("label");
        assertEquals(0.3, l3.get("confidence").getAsDouble(), "too unsure runs do not count");

        var client4 = new LabelTestData.FakeClient().add(resp(empty));
        JsonObject l4 = reader(client4, 1).read(photo).ladderJson().getAsJsonObject("label");
        assertEquals(0.55, l4.get("confidence").getAsDouble(), "one run is no agreement");
    }

    @Test
    void manufacturerNearMissesAreCorrected() {
        assertEquals("euroline", LabelReader.knownManufacturer("eurolite"));
        assertEquals("euroline", LabelReader.knownManufacturer("EUROLINE"));
        assertEquals("Layher", LabelReader.knownManufacturer("Layer"));
        assertEquals("Hymer", LabelReader.knownManufacturer("Hymmer"));
        assertEquals(null, LabelReader.knownManufacturer("Bosch"));
        assertEquals(null, LabelReader.knownManufacturer("abc"));
    }

    @Test
    void implausibleValuesAreDropped() {
        JsonObject a = LabelTestData.answer();
        a.addProperty("article_number", "1043010");   // Layher needs NNNN.NNN
        a.addProperty("rungs", 0);
        a.addProperty("length_m", 25.0);
        List<String> notes = new ArrayList<>();
        JsonObject n = LabelReader.normalizeAnswer(a, notes);
        assertTrue(n.get("article_number").isJsonNull());
        assertTrue(n.get("rungs").isJsonNull());
        assertTrue(n.get("length_m").isJsonNull());
        assertEquals(3, notes.size(), notes.toString());
        assertEquals("1043010", a.get("article_number").getAsString(), "input is not modified");

        JsonObject e = LabelTestData.answer();
        e.addProperty("manufacturer", "eurolite");
        e.addProperty("article_number", "3257708");
        JsonObject ne = LabelReader.normalizeAnswer(e, new ArrayList<>());
        assertEquals("euroline", ne.get("manufacturer").getAsString());
        assertEquals("3257708", ne.get("article_number").getAsString());
    }

    @Test
    void cropsKeepMarginAndStayInside() {
        var img = new java.awt.image.BufferedImage(1000, 2000, java.awt.image.BufferedImage.TYPE_INT_RGB);
        var c = LabelReader.crop(img, new double[] {0.9, 0.9, 1.0, 1.0});
        assertTrue(c.getWidth() > 100 && c.getHeight() > 200, "minimum size and margin");
        var all = LabelReader.crop(img, new double[] {0.0, 0.0, 1.0, 1.0});
        assertEquals(1000, all.getWidth());
        assertEquals(2000, all.getHeight());
        assertEquals(1.0, LabelReader.overlap(new double[] {0, 0, 1, 1}, new double[] {0.2, 0.2, 0.4, 0.4}), 1e-9);
        assertEquals(0.0, LabelReader.overlap(new double[] {0, 0, 0.1, 0.1}, new double[] {0.5, 0.5, 0.6, 0.6}), 1e-9);
    }

    @Test
    void largeImagesAreShrunk() throws IOException {
        var big = new java.awt.image.BufferedImage(4000, 3000, java.awt.image.BufferedImage.TYPE_INT_RGB);
        Path p = dir.resolve("big.png");
        javax.imageio.ImageIO.write(big, "png", p.toFile());
        byte[] prepared = LabelReader.prepareImage(p);
        var img = javax.imageio.ImageIO.read(new java.io.ByteArrayInputStream(prepared));
        assertEquals(LabelReader.MAX_IMAGE_SIDE, Math.max(img.getWidth(), img.getHeight()));
        assertEquals("image/jpeg", LabelReader.mimeType(p, prepared));
    }
}

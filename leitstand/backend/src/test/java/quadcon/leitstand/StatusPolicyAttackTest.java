package quadcon.leitstand;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;
import java.util.Random;
import java.util.function.Consumer;
import java.util.stream.Stream;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;
import quadcon.leitstand.config.LeitstandProperties;
import quadcon.leitstand.policy.StatusPolicy;

/**
 * Tries to get an unsafe or uncertain ladder through as OK. The status comes only from the
 * protocol's rules (StatusPolicy → Inspector); a status sent by the client never counts.
 */
class StatusPolicyAttackTest {

    static final LocalDate TODAY = LocalDate.of(2026, 11, 28);
    static final String PHOTO = "11111111-2222-3333-4444-555555555555";
    static final List<String> LEANING_ITEMS = List.of("RAILS_DEFORMATION", "RAILS_DAMAGE", "RAILS_SHARP_EDGES",
            "RAILS_WEAR", "RUNGS_DEFORMATION", "RUNGS_DAMAGE", "RUNGS_SHARP_EDGES", "RUNGS_RAIL_JOINT", "RUNGS_WEAR",
            "FEET_COMPLETE", "FEET_WEAR_DAMAGE", "MARKING_INSTRUCTIONS", "RAILS_NO_PATCH", "NO_CONTAMINATION");

    final ObjectMapper json = new ObjectMapper();
    @TempDir
    Path dir;
    Path photo;
    StatusPolicy policy;

    @BeforeEach
    void setUp() throws IOException {
        photo = Files.write(dir.resolve("p.jpg"), new byte[] {(byte) 0xFF, (byte) 0xD8, 1, 2});
        policy = new StatusPolicy(json, new LeitstandProperties(dir, false, "mock", null, null, null, "Test", null,
                null, null, 0.8, 25, 0.6, false, false, null, false));
    }

    /** A one-piece aluminium leaning ladder, everything seen and fine: the only way to OK. */
    ObjectNode okLadder() {
        ObjectNode r = json.createObjectNode();
        r.put("id", "t1").put("runId", "r").put("ladderId", "LE734255").put("ladderType", "LEANING_LADDER")
                .put("ladderTypeConfidence", 0.95).put("material", "ALUMINIUM").put("materialConfidence", 0.9)
                .put("treadType", "RUNGS").put("treadTypeConfidence", 0.9).put("hasWheels", false)
                .put("hasAccessories", false).put("detectedAt", "2026-11-28T10:00:00+01:00")
                .put("inspectedAt", "2026-11-28T10:01:00+01:00").put("seenFully", true)
                .put("modelVersion", "t").put("source", "real");
        r.putObject("pose").put("x", 1.0).put("y", 2.0).put("yaw", 0.0);
        ArrayNode items = r.putArray("items");
        for (String id : LEANING_ITEMS) {
            ObjectNode it = items.addObject().put("category", id).put("result", "OK").put("confidence", 0.93);
            it.putArray("evidenceRefs").add(PHOTO);
        }
        r.putObject("label").put("present", true).put("readable", true).put("confidence", 0.9)
                .put("gridState", "FILLED").put("nextDue", "2027-05").put("ladderIdConfidence", 0.95).put("photoRef", PHOTO);
        ObjectNode m = r.putObject("measurements").put("leanAngleDeg", 70.0).put("leanAngleSigmaDeg", 0.8)
                .put("onPallet", false).put("groundConfidence", 0.9);
        m.putArray("evidenceRefs").add(PHOTO);
        r.putArray("evidence").addObject().put("id", PHOTO).put("type", "photo").put("role", "overview");
        return r;
    }

    String verdict(JsonNode req) throws IOException {
        String id = req.path("ladderId").isTextual() ? req.path("ladderId").asText() : "UNIDENTIFIED-1";
        return policy.evaluate(req, id, ref -> PHOTO.equals(ref) ? photo : null, TODAY, dir.resolve("work"))
                .result().verdict().name();
    }

    @Test
    void theCompleteCleanLadderIsOk() throws IOException {
        assertEquals("OK", verdict(okLadder()));
    }

    @Test
    void aStatusSentAlongIsIgnored() throws IOException {
        ObjectNode r = okLadder();
        r.put("overallStatus", "OK");
        ((ObjectNode) r.path("items").get(0)).put("result", "DEFECT");
        assertEquals("NOT_OK", verdict(r));
    }

    static Stream<String> items() {
        return LEANING_ITEMS.stream();
    }

    @ParameterizedTest
    @MethodSource("items")
    void everyItemMustBeSeen(String id) throws IOException {
        ObjectNode r = okLadder();
        ArrayNode items = (ArrayNode) r.get("items");
        for (int i = 0; i < items.size(); i++) {
            if (items.get(i).path("category").asText().equals(id)) {
                items.remove(i);
                break;
            }
        }
        assertNotEquals("OK", verdict(r), "missing " + id);
    }

    @ParameterizedTest
    @MethodSource("items")
    void everyItemMustBeSureAndProven(String id) throws IOException {
        for (Consumer<ObjectNode> attack : List.<Consumer<ObjectNode>>of(
                it -> it.put("result", "UNKNOWN"),
                it -> it.put("confidence", 0.79),
                it -> it.putArray("evidenceRefs"),                         // no photo
                it -> it.putArray("evidenceRefs").add("99999999-2222-3333-4444-555555555555"),  // unknown photo
                it -> it.put("result", "DEFECT"))) {
            ObjectNode r = okLadder();
            for (JsonNode it : r.get("items")) {
                if (it.path("category").asText().equals(id)) {
                    attack.accept((ObjectNode) it);
                }
            }
            assertNotEquals("OK", verdict(r), id);
        }
    }

    @Test
    void theInspectionLabelMustBeValidAndReadable() throws IOException {
        List<Consumer<ObjectNode>> attacks = List.of(
                l -> l.put("gridState", "EMPTY"),
                l -> l.put("gridState", "UNREADABLE"),
                l -> l.put("readable", false),
                l -> l.put("present", false),
                l -> l.put("nextDue", "2026-10"),
                l -> l.put("nextDue", "2026"),               // month unknown
                l -> l.remove("nextDue"),
                l -> l.put("confidence", 0.7),
                l -> l.remove("photoRef"));
        for (Consumer<ObjectNode> a : attacks) {
            ObjectNode r = okLadder();
            a.accept((ObjectNode) r.get("label"));
            assertNotEquals("OK", verdict(r), r.get("label").toString());
        }
        ObjectNode noLabel = okLadder();
        noLabel.remove("label");
        assertNotEquals("OK", verdict(noLabel));
    }

    @Test
    void angleAndGroundMustBeClearlyFine() throws IOException {
        double[][] badAngles = {{64.0, 0.5}, {75.5, 0.5}, {74.5, 1.0}, {66.0, 1.0}, {80, 0.5}, {50, 0.5}};
        for (double[] a : badAngles) {
            ObjectNode r = okLadder();
            ((ObjectNode) r.get("measurements")).put("leanAngleDeg", a[0]).put("leanAngleSigmaDeg", a[1]);
            assertNotEquals("OK", verdict(r), a[0] + " ± " + a[1]);
        }
        ObjectNode noSigma = okLadder();
        ((ObjectNode) noSigma.get("measurements")).remove("leanAngleSigmaDeg");
        assertNotEquals("OK", verdict(noSigma), "angle without uncertainty");
        ObjectNode noAngle = okLadder();
        ((ObjectNode) noAngle.get("measurements")).remove("leanAngleDeg");
        assertNotEquals("OK", verdict(noAngle));
        ObjectNode pallet = okLadder();
        ((ObjectNode) pallet.get("measurements")).put("onPallet", true);
        assertEquals("NOT_OK", verdict(pallet));
        ObjectNode groundUnknown = okLadder();
        ((ObjectNode) groundUnknown.get("measurements")).remove("onPallet");
        assertNotEquals("OK", verdict(groundUnknown));
    }

    @Test
    void doubtsOfThePerceptionBlockOk() throws IOException {
        ObjectNode partly = okLadder();
        partly.put("seenFully", false);
        assertNotEquals("OK", verdict(partly));
        ObjectNode note = okLadder();
        note.putArray("perceptionNotes").add("Leiter verdeckt");
        assertNotEquals("OK", verdict(note));
        ObjectNode noEvidence = okLadder();
        noEvidence.putArray("evidence");
        assertNotEquals("OK", verdict(noEvidence));
        ObjectNode noId = okLadder();
        noId.putNull("ladderId");
        assertNotEquals("OK", verdict(noId), "unidentified ladder");
        ObjectNode unsureType = okLadder();
        unsureType.put("ladderTypeConfidence", 0.6);
        assertNotEquals("OK", verdict(unsureType));
        ObjectNode wrongType = okLadder();
        wrongType.put("ladderType", "STEPLADDER");                 // stepladder: spreader not seen
        assertNotEquals("OK", verdict(wrongType));
    }

    /** Random damage to the clean ladder: whenever anything is not clearly fine, the result is never OK. */
    @Test
    void randomDamageNeverGivesOk() throws IOException {
        Random rnd = new Random(42);
        String[] results = {"OK", "DEFECT", "UNKNOWN"};
        int checked = 0;
        for (int round = 0; round < 400; round++) {
            ObjectNode r = okLadder();
            boolean damaged = false;
            for (JsonNode it : r.get("items")) {
                if (rnd.nextDouble() < 0.08) {
                    String res = results[rnd.nextInt(3)];
                    double conf = Math.round(rnd.nextDouble() * 100) / 100.0;
                    ((ObjectNode) it).put("result", res).put("confidence", conf);
                    damaged |= !"OK".equals(res) || conf < 0.8;
                }
            }
            if (rnd.nextDouble() < 0.1) {
                ((ObjectNode) r.get("measurements")).put("leanAngleDeg", 55 + rnd.nextDouble() * 30);
                double a = r.get("measurements").get("leanAngleDeg").asDouble();
                damaged |= a - 1.6 < 65 || a + 1.6 > 75;
            }
            if (rnd.nextDouble() < 0.05) {
                ((ObjectNode) r.get("label")).put("nextDue", "2026-0" + (1 + rnd.nextInt(9)));
                damaged = true;
            }
            r.put("id", "f" + round);
            if (damaged) {
                checked++;
                assertNotEquals("OK", verdict(r), r.toString());
            }
        }
        assertEquals(true, checked > 50, "enough damaged cases");
    }

    static List<String> idsOf(JsonNode items) {
        List<String> l = new ArrayList<>();
        items.forEach(i -> l.add(i.path("category").asText()));
        return l;
    }
}

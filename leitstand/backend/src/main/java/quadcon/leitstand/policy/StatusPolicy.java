package quadcon.leitstand.policy;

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
import java.util.function.Function;
import org.springframework.stereotype.Component;
import quadcon.leitstand.config.LeitstandProperties;
import quadcon.protocol.input.InputReader;
import quadcon.protocol.input.LadderInput;
import quadcon.protocol.rules.Config;
import quadcon.protocol.rules.Identity;
import quadcon.protocol.rules.Inspector;
import quadcon.protocol.rules.LadderResult;

/**
 * The one place where the control room gets a ladder's status: it translates an InspectionResult
 * (API contract) into the protocol's input format (schema_version 1) and lets the protocol's
 * rules decide ({@link Inspector}). A status sent along by the client is never used.
 *
 * <p>Extra doubts of the control room, each one an input problem (at least PLEASE_CHECK):
 * the ladder was seen only partly; there is no evidence photo at all.
 */
@Component
public class StatusPolicy {

    private final ObjectMapper json;
    private final LeitstandProperties props;

    public StatusPolicy(ObjectMapper json, LeitstandProperties props) {
        this.json = json;
        this.props = props;
    }

    /** Decision for one ladder plus the protocol input file it was made from. */
    public record Evaluation(LadderResult result, Path protocolInput) {
    }

    /**
     * @param req       validated InspectionResult
     * @param ladderId  final ID (from the label, or UNIDENTIFIED-n given by the registry)
     * @param evidence  evidence id -> file; unknown ids give no photo (never OK without photo)
     * @param today     reference date for the inspection date
     */
    public Evaluation evaluate(JsonNode req, String ladderId, Function<String, Path> evidence, LocalDate today,
                               Path workDir) throws IOException {
        ObjectNode doc = toProtocolInput(req, evidence);
        Files.createDirectories(workDir);
        Path file = workDir.resolve(safe(req.path("id").asText("x")) + ".json");
        Files.writeString(file, json.writerWithDefaultPrettyPrinter().writeValueAsString(doc));
        LadderInput in = new InputReader().read(file);
        Config config = new Config(props.minConfidence() > 0 ? props.minConfidence() : Config.DEFAULT_MIN_CONFIDENCE,
                Config.DEFAULT_MAX_YEARS_AHEAD, today);
        List<String> idIssues = new ArrayList<>(Identity.resolve(in.label(), config).issues());
        if (ladderId.startsWith(Identity.UNIDENTIFIED_PREFIX)) {
            idIssues.add("keine eindeutige Leiter-ID lesbar, Zuordnung vor Ort prüfen");
        }
        LadderResult result = new Inspector(config).inspect(in, ladderId, idIssues);
        return new Evaluation(result, file);
    }

    /** InspectionResult (API) -> ladder JSON (protocol input, schema_version 1). */
    ObjectNode toProtocolInput(JsonNode req, Function<String, Path> evidence) {
        ObjectNode doc = json.createObjectNode();
        doc.put("schema_version", 1);
        doc.put("inspected_at", req.path("inspectedAt").asText());
        ArrayNode notes = doc.putArray("perception_notes");
        for (JsonNode n : req.path("perceptionNotes")) {
            notes.add(n.asText());
        }
        if (req.path("seenFully").isBoolean() && !req.path("seenFully").asBoolean()) {
            notes.add("Leiter nur teilweise gesehen");
        }

        String overview = null;
        boolean anyPhoto = false;
        for (JsonNode e : req.path("evidence")) {
            Path p = evidence.apply(e.path("id").asText());
            if (p != null && "photo".equals(e.path("type").asText())) {
                anyPhoto = true;
                if (overview == null || "overview".equals(e.path("role").asText())) {
                    overview = p.toString();
                }
            }
        }
        if (!anyPhoto) {
            notes.add("keine Belegfotos geliefert");
        }
        if (overview != null) {
            doc.put("photo_overview", overview);
        }

        // detection: ladder-level facts
        ObjectNode det = doc.putObject("detection");
        copy(req, "ladderType", det, "ladder_type");
        copy(req, "ladderTypeConfidence", det, "ladder_type_confidence");
        copy(req, "material", det, "material");
        copy(req, "materialConfidence", det, "material_confidence");
        copy(req, "treadType", det, "tread_type");
        copy(req, "treadTypeConfidence", det, "tread_type_confidence");
        copy(req, "hasWheels", det, "has_wheels");
        copy(req, "hasAccessories", det, "has_accessories");

        // label
        JsonNode l = req.path("label");
        if (l.isObject()) {
            ObjectNode label = doc.putObject("label");
            copy(l, "present", label, "present");
            copy(l, "confidence", label, "confidence");
            String grid = l.path("gridState").asText("");
            if ("UNREADABLE".equals(grid)) {
                label.put("readable", false);
            } else {
                copy(l, "readable", label, "readable");
            }
            if ("EMPTY".equals(grid)) {
                label.put("inspection_grid_empty", true);
            } else if ("FILLED".equals(grid)) {
                label.put("inspection_grid_empty", false);
            }
            if (req.hasNonNull("ladderId")) {
                label.put("ladder_id", req.get("ladderId").asText());
            }
            copy(l, "ladderIdConfidence", label, "ladder_id_confidence");
            copy(l, "manufacturer", label, "manufacturer");
            copy(l, "articleNumber", label, "article_number");
            copy(l, "rungs", label, "rungs");
            copy(l, "lengthM", label, "length_m");
            copy(l, "masterDataConfidence", label, "master_data_confidence");
            String due = l.path("nextDue").asText("");
            if (due.matches("\\d{4}(-\\d{2})?")) {
                label.put("next_inspection_year", Integer.parseInt(due.substring(0, 4)));
                if (due.length() == 7) {
                    label.put("next_inspection_month", Integer.parseInt(due.substring(5)));
                }
            }
            if (l.path("nextDueMonthCandidates").isArray() && l.path("nextDueMonthCandidates").size() > 0) {
                label.set("next_inspection_month_candidates", l.get("nextDueMonthCandidates"));
            }
            Path photo = evidence.apply(l.path("photoRef").asText(""));
            if (photo != null) {
                label.put("photo", photo.toString());
            }
        }

        // placement: angle and ground
        JsonNode m = req.path("measurements");
        if (m.isObject()) {
            ObjectNode pl = doc.putObject("placement");
            copy(m, "leanAngleDeg", pl, "angle_deg");
            copy(m, "leanAngleSigmaDeg", pl, "angle_sigma_deg");
            copy(m, "onPallet", pl, "on_pallet");
            copy(m, "groundConfidence", pl, "ground_confidence");
            for (JsonNode ref : m.path("evidenceRefs")) {
                Path p = evidence.apply(ref.asText());
                if (p != null) {
                    pl.put("photo", p.toString());
                    break;
                }
            }
            if (!pl.has("photo") && overview != null) {
                pl.put("photo", overview);
            }
            if (m.path("spreadOk").isBoolean() && !m.path("spreadOk").asBoolean()) {
                notes.add("Spreizung nicht in Ordnung gemessen");
            }
        }

        // items
        ArrayNode items = doc.putArray("items");
        for (JsonNode it : req.path("items")) {
            ObjectNode o = items.addObject();
            o.put("id", it.path("category").asText());
            String r = it.path("result").asText();
            o.put("finding", "UNKNOWN".equals(r) ? "UNCLEAR" : r);
            o.put("confidence", it.path("confidence").asDouble());
            if (it.hasNonNull("note") && !it.get("note").asText().isBlank()) {
                o.put("remark", it.get("note").asText());
            }
            for (JsonNode ref : it.path("evidenceRefs")) {
                Path p = evidence.apply(ref.asText());
                if (p != null) {
                    o.put("photo", p.toString());
                    break;
                }
            }
        }
        if (notes.isEmpty()) {
            doc.remove("perception_notes");
        }
        return doc;
    }

    private static void copy(JsonNode from, String key, ObjectNode to, String target) {
        JsonNode v = from.get(key);
        if (v != null && !v.isNull()) {
            to.set(target, v);
        }
    }

    private static String safe(String s) {
        String t = s.replaceAll("[^A-Za-z0-9_.-]", "_");
        return t.isEmpty() ? "x" : t.substring(0, Math.min(64, t.length()));
    }
}

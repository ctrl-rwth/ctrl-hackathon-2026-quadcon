package quadcon.leitstand.domain;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.IOException;
import java.nio.file.Path;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import quadcon.leitstand.config.LeitstandProperties;
import quadcon.leitstand.events.EventBus;
import quadcon.leitstand.notify.TelegramService;
import quadcon.leitstand.policy.ContractValidator;
import quadcon.leitstand.policy.StatusPolicy;
import quadcon.leitstand.robot.Pose;
import quadcon.leitstand.store.Store;
import quadcon.protocol.output.PdfFormWriter;
import quadcon.protocol.output.Texts;
import quadcon.protocol.rules.ItemResult;
import quadcon.protocol.rules.LadderResult;

/**
 * Incoming inspections: validate against the contract, let {@link StatusPolicy} decide, write the
 * nesseler PDF, store, update the register, publish events, notify Telegram. A sender's own status
 * is kept for comparison only; a difference is written to the audit log.
 */
@Service
public class InspectionService {

    private static final Logger log = LoggerFactory.getLogger(InspectionService.class);

    /** Validation or conflict problem with a message for the client. */
    public static class Rejected extends RuntimeException {
        public final int status;
        public final List<String> errors;

        public Rejected(int status, String message, List<String> errors) {
            super(message);
            this.status = status;
            this.errors = errors;
        }
    }

    private final ContractValidator validator;
    private final StatusPolicy policy;
    private final Store store;
    private final LadderRegistry registry;
    private final EventBus events;
    private final TelegramService telegram;
    private final LeitstandProperties props;
    private final ObjectMapper json;
    private final AtomicInteger pdfIndex = new AtomicInteger();

    public InspectionService(ContractValidator validator, StatusPolicy policy, Store store, LadderRegistry registry,
                             EventBus events, TelegramService telegram, LeitstandProperties props, ObjectMapper json) {
        this.validator = validator;
        this.policy = policy;
        this.store = store;
        this.registry = registry;
        this.events = events;
        this.telegram = telegram;
        this.props = props;
        this.json = json;
    }

    public synchronized JsonNode ingest(JsonNode req, String user) {
        List<String> errors = validator.validate("InspectionResult", req);
        if (!errors.isEmpty()) {
            throw new Rejected(400, "Inspektionsergebnis entspricht nicht dem Vertrag", errors);
        }
        String id = req.path("id").asText();
        if (store.inspectionExists(id)) {
            throw new Rejected(409, "Inspektion " + id + " wurde schon eingeliefert", List.of());
        }
        String source = req.path("source").asText();
        Pose pose = pose(req.path("pose"));
        String ladderId = registry.resolveId(req.path("ladderId").isTextual() ? req.path("ladderId").asText() : null, pose);

        Map<Path, String> pathToEvidence = new HashMap<>();
        StatusPolicy.Evaluation ev;
        try {
            ev = policy.evaluate(req, ladderId, refId -> store.evidence(refId).map(e -> {
                pathToEvidence.put(e.path(), e.id());
                return e.path();
            }).orElse(null), LocalDate.now(), store.dataDir().resolve("protocol-input"));
        } catch (IOException e) {
            throw new Rejected(500, "Bewertung fehlgeschlagen: " + e.getMessage(), List.of());
        }
        LadderResult r = ev.result();

        Path pdf = null;
        try {
            String location = "simulated".equals(source) ? "SIMULATION · " + props.location() : props.location();
            pdf = new PdfFormWriter(location).write(r, store.dataDir().resolve("pdf"), pdfIndex.incrementAndGet());
        } catch (IOException | RuntimeException e) {
            log.warn("PDF für {} nicht geschrieben: {}", ladderId, e.toString());
        }

        OffsetDateTime now = OffsetDateTime.now();
        ObjectNode out = json.createObjectNode();
        out.put("id", id);
        out.put("runId", req.path("runId").asText());
        out.put("ladderId", ladderId);
        out.put("verdict", r.verdict().name());
        out.put("verdictText", Texts.verdict(r.verdict()));
        ArrayNode reasons = out.putArray("reasons");
        r.reasons().forEach(i -> reasons.add(Texts.describe(i)));
        ArrayNode open = out.putArray("openItems");
        r.openItems().forEach(i -> open.add(Texts.describe(i)));
        r.issues().forEach(open::add);
        ArrayNode items = out.putArray("items");
        for (ItemResult i : r.items()) {
            ObjectNode o = items.addObject();
            o.put("id", i.item().name());
            o.put("number", i.item().number());
            o.put("section", i.item().section().label());
            o.put("label", i.item().label());
            o.put("status", i.status().name());
            if (i.confidence() != null) {
                o.put("confidence", i.confidence());
            } else {
                o.putNull("confidence");
            }
            o.put("remark", i.remark());
            ArrayNode refs = o.putArray("evidence");
            if (i.photo() != null && pathToEvidence.containsKey(i.photo())) {
                refs.add(pathToEvidence.get(i.photo()));
            }
        }
        out.set("senderStatus", req.path("overallStatus").isTextual() ? req.get("overallStatus") : null);
        out.put("nextInspection", r.nextInspection());
        out.set("pose", req.path("pose").isObject() ? req.get("pose") : null);
        out.set("ladderType", r.profile().type() == null ? null : json.getNodeFactory().textNode(r.profile().type().name()));
        out.set("label", req.path("label").isObject() ? req.get("label") : json.createObjectNode());
        out.set("measurements", req.path("measurements").isObject() ? req.get("measurements") : json.createObjectNode());
        ArrayNode evidence = out.putArray("evidence");
        for (JsonNode e : req.path("evidence")) {
            store.evidence(e.path("id").asText()).ifPresent(f -> {
                ObjectNode o = evidence.addObject();
                o.put("id", f.id());
                o.put("type", f.type());
                o.put("url", "/api/evidence/" + f.id());
                o.put("source", f.source());
                o.put("createdAt", f.createdAt());
                o.put("role", e.path("role").asText(null));
                o.set("boxes", e.path("boxes").isArray() ? e.get("boxes") : json.createArrayNode());
            });
        }
        out.put("pdfUrl", "/api/protocols/" + id + "/pdf");
        out.put("source", source);
        out.put("modelVersion", req.path("modelVersion").asText());
        out.put("inspectedAt", req.path("inspectedAt").asText());
        out.put("receivedAt", now.toString());

        store.saveInspection(id, ladderId, req.path("runId").asText(), r.verdict().name(), source, now, req, out, pdf);
        LadderRegistry.Ladder ladder = registry.inspected(out);
        String sender = req.path("overallStatus").asText("");
        if (!sender.isEmpty() && !sender.equals(r.verdict().name())) {
            store.audit("system", "SYSTEM", "SENDER_STATUS_IGNORED", ladderId, req.path("runId").asText(),
                    "Sender meldete " + sender + ", berechnet: " + r.verdict().name());
        }
        store.audit(user, "ROBOT", "INSPECTION_RECEIVED", ladderId, req.path("runId").asText(),
                r.verdict().name() + " (" + source + ")");
        events.publish("inspection.completed", source, ladder);
        if ("NOT_OK".equals(r.verdict().name())) {
            events.publish("alert.raised", source, Map.of("severity", "critical", "ladderId", ladderId,
                    "message", "NICHT OK: Leiter " + ladderId + (r.reasons().isEmpty() ? "" : " – " + Texts.describe(r.reasons().get(0)))));
        }
        telegram.ladderInspected(r, pdf, "simulated".equals(source), "/ladders/" + ladderId);
        return out;
    }

    private static Pose pose(JsonNode p) {
        return p.isObject() ? new Pose(p.path("x").asDouble(), p.path("y").asDouble(), p.path("yaw").asDouble()) : null;
    }
}

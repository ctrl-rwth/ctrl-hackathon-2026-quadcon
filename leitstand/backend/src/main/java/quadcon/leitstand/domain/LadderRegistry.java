package quadcon.leitstand.domain;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import org.springframework.stereotype.Component;
import quadcon.leitstand.robot.Pose;
import quadcon.leitstand.store.Store;

/**
 * All known ladders with their latest status. A ladder seen by the detector but not inspected yet
 * is NOT_INSPECTED. Ladders without a readable ID get UNIDENTIFIED-n; a later sighting within
 * {@link #SAME_LADDER_M} of an existing one is the same ladder (never merged by ID guessing).
 */
@Component
public class LadderRegistry {

    static final double SAME_LADDER_M = 0.8;

    /** One row of the register (API: LadderSummary). */
    public record Ladder(String ladderId, String status, String ladderType, Pose pose, String zone,
                         String lastInspectionId, OffsetDateTime lastInspectedAt, String firstReason,
                         boolean acknowledged, String source, String trackId) {

        Ladder with(String status, String lastInspectionId, OffsetDateTime at, String firstReason, String ladderType,
                    Pose pose, String source) {
            return new Ladder(ladderId, status, ladderType != null ? ladderType : this.ladderType,
                    pose != null ? pose : this.pose, zone, lastInspectionId, at, firstReason, false, source, trackId);
        }

        public Ladder acknowledged(boolean a) {
            return new Ladder(ladderId, status, ladderType, pose, zone, lastInspectionId, lastInspectedAt, firstReason,
                    a, source, trackId);
        }
    }

    private final Map<String, Ladder> ladders = new LinkedHashMap<>();
    private int unidentified;

    public LadderRegistry(Store store) {
        // rebuild from stored inspections: oldest first, so the latest wins
        List<JsonNode> all = new ArrayList<>(store.inspections(null));
        all.sort(Comparator.comparing(n -> n.path("receivedAt").asText()));
        for (JsonNode n : all) {
            String id = n.path("ladderId").asText();
            if (id.startsWith("UNIDENTIFIED-")) {
                try {
                    unidentified = Math.max(unidentified, Integer.parseInt(id.substring(13)));
                } catch (NumberFormatException ignored) {
                    // keep counting from what we have
                }
            }
            ladders.put(id, fromInspection(n));
        }
    }

    public synchronized List<Ladder> all() {
        return List.copyOf(ladders.values());
    }

    public synchronized Optional<Ladder> get(String id) {
        return Optional.ofNullable(ladders.get(id));
    }

    /** The detector saw a ladder (not inspected yet). @return the register entry */
    public synchronized Ladder detected(String trackId, Pose pose, String ladderType, String source) {
        for (Ladder l : ladders.values()) {
            if (trackId != null && trackId.equals(l.trackId())) {
                return l;
            }
            if (pose != null && l.pose() != null && l.pose().distanceTo(pose) < SAME_LADDER_M) {
                return l;
            }
        }
        String id = "SPOT-" + (trackId != null ? trackId : String.valueOf(ladders.size() + 1));
        Ladder l = new Ladder(id, "NOT_INSPECTED", ladderType, pose, null, null, null, null, false, source, trackId);
        ladders.put(id, l);
        return l;
    }

    /**
     * Final ID for an incoming inspection: the label's ID, else the UNIDENTIFIED ladder at the same
     * place, else a new UNIDENTIFIED-n.
     */
    public synchronized String resolveId(String labelId, Pose pose) {
        if (labelId != null && !labelId.isBlank()) {
            return labelId.strip();
        }
        if (pose != null) {
            for (Ladder l : ladders.values()) {
                if (l.ladderId().startsWith("UNIDENTIFIED-") && l.pose() != null
                        && l.pose().distanceTo(pose) < SAME_LADDER_M) {
                    return l.ladderId();
                }
            }
        }
        unidentified++;
        return "UNIDENTIFIED-" + unidentified;
    }

    /** Store the result of an inspection; a NOT_INSPECTED spot at the same place is replaced. */
    public synchronized Ladder inspected(JsonNode inspection) {
        Ladder updated = fromInspection(inspection);
        Pose pose = updated.pose();
        if (pose != null) {
            ladders.values().removeIf(l -> "NOT_INSPECTED".equals(l.status()) && l.pose() != null
                    && l.pose().distanceTo(pose) < SAME_LADDER_M);
        }
        Ladder old = ladders.get(updated.ladderId());
        if (old != null) {
            updated = old.with(updated.status(), updated.lastInspectionId(), updated.lastInspectedAt(),
                    updated.firstReason(), updated.ladderType(), updated.pose(), updated.source());
        }
        ladders.put(updated.ladderId(), updated);
        return updated;
    }

    public synchronized Ladder acknowledge(String ladderId) {
        Ladder l = ladders.get(ladderId);
        if (l == null) {
            throw new java.util.NoSuchElementException(ladderId);
        }
        Ladder a = l.acknowledged(true);
        ladders.put(ladderId, a);
        return a;
    }

    /** Removes all simulated entries (demo reset). */
    public synchronized void clearSimulated() {
        ladders.values().removeIf(l -> "simulated".equals(l.source()));
    }

    public synchronized Map<String, Integer> counts() {
        Map<String, Integer> c = new LinkedHashMap<>();
        c.put("total", ladders.size());
        c.put("ok", count("OK"));
        c.put("pleaseCheck", count("PLEASE_CHECK"));
        c.put("notOk", count("NOT_OK"));
        c.put("notInspected", count("NOT_INSPECTED"));
        return c;
    }

    private int count(String s) {
        return (int) ladders.values().stream().filter(l -> s.equals(l.status())).count();
    }

    static Ladder fromInspection(JsonNode n) {
        JsonNode p = n.path("pose");
        Pose pose = p.isObject() ? new Pose(p.path("x").asDouble(), p.path("y").asDouble(), p.path("yaw").asDouble()) : null;
        JsonNode reasons = n.path("reasons");
        String first = reasons.isArray() && reasons.size() > 0 ? reasons.get(0).asText()
                : n.path("openItems").isArray() && n.path("openItems").size() > 0 ? n.path("openItems").get(0).asText() : null;
        return new Ladder(n.path("ladderId").asText(), n.path("verdict").asText(),
                n.path("ladderType").isTextual() ? n.path("ladderType").asText() : null, pose, null,
                n.path("id").asText(), OffsetDateTime.parse(n.path("receivedAt").asText()), first, false,
                n.path("source").asText("real"), null);
    }
}

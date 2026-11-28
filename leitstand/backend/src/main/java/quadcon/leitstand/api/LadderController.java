package quadcon.leitstand.api;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.HttpServletRequest;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.Set;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;
import org.springframework.core.io.FileSystemResource;
import org.springframework.http.ContentDisposition;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;
import quadcon.leitstand.domain.InspectionService;
import quadcon.leitstand.domain.LadderRegistry;
import quadcon.leitstand.events.EventBus;
import quadcon.leitstand.store.Store;
import quadcon.leitstand.config.LeitstandProperties;

/** Ladder register, inspections, evidence, protocols, export, acknowledgements. */
@RestController
public class LadderController {

    private static final Set<String> ACK_KINDS = Set.of("SEEN", "LADDER_BLOCKED", "REPAIR_ORDERED", "COMMENT", "RECHECK_REQUESTED");

    private final LadderRegistry registry;
    private final InspectionService inspections;
    private final Store store;
    private final EventBus events;
    private final ObjectMapper json;
    private final LeitstandProperties props;

    public LadderController(LadderRegistry registry, InspectionService inspections, Store store, EventBus events,
                            ObjectMapper json, LeitstandProperties props) {
        this.registry = registry;
        this.inspections = inspections;
        this.store = store;
        this.events = events;
        this.json = json;
        this.props = props;
    }

    @GetMapping("/api/ladders")
    List<LadderRegistry.Ladder> ladders(@RequestParam(required = false) String status,
                                        @RequestParam(required = false) String type,
                                        @RequestParam(required = false) String q) {
        String query = q == null ? null : q.strip().toLowerCase(Locale.ROOT);
        return registry.all().stream()
                .filter(l -> status == null || status.equals(l.status()))
                .filter(l -> type == null || type.equals(l.ladderType()))
                .filter(l -> query == null || query.isEmpty() || l.ladderId().toLowerCase(Locale.ROOT).contains(query))
                .toList();
    }

    @GetMapping("/api/ladders/{ladderId}")
    Map<String, Object> ladder(@PathVariable String ladderId) {
        LadderRegistry.Ladder l = registry.get(ladderId).orElseThrow(() -> new NoSuchElementException("Leiter " + ladderId));
        List<JsonNode> history = store.inspections(ladderId);
        Map<String, Object> m = new LinkedHashMap<>(json.convertValue(l, Map.class));
        m.put("latest", history.isEmpty() ? null : history.get(0));
        m.put("history", history);
        m.put("audit", props.publicDemo() ? List.of() : store.auditEntries(ladderId, 200));
        return m;
    }

    record Ack(String kind, String comment) {
    }

    @PostMapping("/api/ladders/{ladderId}/acknowledgements")
    ResponseEntity<?> acknowledge(@PathVariable String ladderId, @RequestBody Ack body, HttpServletRequest req) {
        if (body == null || !ACK_KINDS.contains(body.kind())) {
            return Problems.problem(400, "kind muss eines von " + ACK_KINDS + " sein", null);
        }
        if (body.comment() != null && body.comment().length() > 1000) {
            return Problems.problem(400, "Kommentar höchstens 1000 Zeichen", null);
        }
        registry.get(ladderId).orElseThrow(() -> new NoSuchElementException("Leiter " + ladderId));
        long id = store.audit(StateController.user(req), StateController.role(req), "ACK_" + body.kind(), ladderId, null,
                body.comment());
        if (!"COMMENT".equals(body.kind())) {
            events.publish("ladder.detected", "real", registry.acknowledge(ladderId));
        }
        Map<String, Object> entry = store.auditEntries(ladderId, 1).get(0);
        events.publish("audit.created", "real", entry);
        return ResponseEntity.status(201).body(Map.of("id", id, "entry", entry));
    }

    @GetMapping("/api/inspections")
    List<JsonNode> inspections(@RequestParam(required = false) String status, @RequestParam(required = false) String runId,
                               @RequestParam(required = false) LocalDate from, @RequestParam(required = false) LocalDate to) {
        return store.inspections(null).stream()
                .filter(n -> status == null || status.equals(n.path("verdict").asText()))
                .filter(n -> runId == null || runId.equals(n.path("runId").asText()))
                .filter(n -> from == null || !OffsetDateTime.parse(n.path("receivedAt").asText()).toLocalDate().isBefore(from))
                .filter(n -> to == null || !OffsetDateTime.parse(n.path("receivedAt").asText()).toLocalDate().isAfter(to))
                .toList();
    }

    @PostMapping("/api/inspections")
    ResponseEntity<JsonNode> ingest(@RequestBody JsonNode body, HttpServletRequest req) {
        return ResponseEntity.status(201).body(inspections.ingest(body, StateController.user(req)));
    }

    @GetMapping("/api/inspections/{id}")
    JsonNode inspection(@PathVariable String id) {
        return store.inspection(id).orElseThrow(() -> new NoSuchElementException("Inspektion " + id));
    }

    @PostMapping(path = "/api/evidence", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    ResponseEntity<?> upload(@RequestParam("file") MultipartFile file, @RequestParam("type") String type,
                             @RequestParam(name = "source", defaultValue = "real") String source,
                             @RequestParam(name = "ladderId", required = false) String ladderId,
                             HttpServletRequest req) throws IOException {
        if (!Set.of("photo", "depth", "clip", "pdf").contains(type) || !Set.of("real", "simulated").contains(source)) {
            return Problems.problem(400, "type oder source ungültig", null);
        }
        String mime = file.getContentType() == null ? "" : file.getContentType();
        if (!Set.of("image/jpeg", "image/png", "video/mp4", "application/pdf").contains(mime)) {
            return Problems.problem(415, "Nur JPEG, PNG, MP4 oder PDF", null);
        }
        Store.EvidenceFile e = store.saveEvidence(file.getInputStream(), mime, type, source, ladderId,
                StateController.user(req), null);
        return ResponseEntity.status(201).body(evidenceJson(e));
    }

    @GetMapping("/api/evidence/{id}")
    ResponseEntity<FileSystemResource> evidence(@PathVariable String id) {
        Store.EvidenceFile e = store.evidence(id).filter(f -> !props.publicDemo() || "simulated".equals(f.source()))
                .orElseThrow(() -> new NoSuchElementException("Beleg " + id));
        return ResponseEntity.ok().contentType(MediaType.parseMediaType(e.mime()))
                .header(HttpHeaders.CACHE_CONTROL, "private, max-age=86400")
                .body(new FileSystemResource(e.path()));
    }

    @GetMapping("/api/protocols/{id}/pdf")
    ResponseEntity<FileSystemResource> pdf(@PathVariable String id) {
        var p = store.pdf(id).orElseThrow(() -> new NoSuchElementException("PDF zu " + id));
        return ResponseEntity.ok().contentType(MediaType.APPLICATION_PDF)
                .header(HttpHeaders.CONTENT_DISPOSITION, ContentDisposition.inline().filename(p.getFileName().toString()).build().toString())
                .body(new FileSystemResource(p));
    }

    @GetMapping("/api/export")
    ResponseEntity<byte[]> export(@RequestParam String format, @RequestParam(required = false) String runId) throws IOException {
        List<JsonNode> all = inspections(null, runId, null, null);
        String stamp = LocalDate.now().toString();
        switch (format) {
            case "json" -> {
                return file(json.writerWithDefaultPrettyPrinter().writeValueAsBytes(all), "application/json",
                        "pruefprotokoll-" + stamp + ".json");
            }
            case "csv" -> {
                StringBuilder sb = new StringBuilder("﻿Leiter;Ergebnis;Zeitpunkt;Quelle;Begründung;Nächste Prüfung\r\n");
                for (JsonNode n : all) {
                    String reason = n.path("reasons").size() > 0 ? n.path("reasons").get(0).asText()
                            : n.path("openItems").size() > 0 ? n.path("openItems").get(0).asText() : "";
                    sb.append(csv(n.path("ladderId").asText())).append(';').append(csv(n.path("verdictText").asText()))
                            .append(';').append(csv(n.path("receivedAt").asText())).append(';')
                            .append(csv(n.path("source").asText())).append(';').append(csv(reason)).append(';')
                            .append(csv(n.path("nextInspection").asText(""))).append("\r\n");
                }
                return file(sb.toString().getBytes(StandardCharsets.UTF_8), "text/csv; charset=UTF-8",
                        "pruefprotokoll-" + stamp + ".csv");
            }
            case "zip" -> {
                ByteArrayOutputStream bos = new ByteArrayOutputStream();
                try (ZipOutputStream zip = new ZipOutputStream(bos)) {
                    zip.putNextEntry(new ZipEntry("inspektionen.json"));
                    zip.write(json.writerWithDefaultPrettyPrinter().writeValueAsBytes(all));
                    zip.closeEntry();
                    for (JsonNode n : all) {
                        String id = n.path("id").asText();
                        var pdf = store.pdf(id);
                        if (pdf.isPresent()) {
                            zip.putNextEntry(new ZipEntry("pdf/" + pdf.get().getFileName()));
                            zip.write(Files.readAllBytes(pdf.get()));
                            zip.closeEntry();
                        }
                        for (JsonNode e : n.path("evidence")) {
                            var f = store.evidence(e.path("id").asText());
                            if (f.isPresent() && (!props.publicDemo() || "simulated".equals(f.get().source()))) {
                                zip.putNextEntry(new ZipEntry("belege/" + n.path("ladderId").asText().replaceAll("[^A-Za-z0-9._-]", "_")
                                        + "/" + f.get().path().getFileName()));
                                zip.write(Files.readAllBytes(f.get().path()));
                                zip.closeEntry();
                            }
                        }
                    }
                }
                return file(bos.toByteArray(), "application/zip", "pruefprotokoll-" + stamp + ".zip");
            }
            default -> throw new IllegalArgumentException("format muss csv, json oder zip sein");
        }
    }

    private static ResponseEntity<byte[]> file(byte[] data, String type, String name) {
        return ResponseEntity.ok().contentType(MediaType.parseMediaType(type))
                .header(HttpHeaders.CONTENT_DISPOSITION, ContentDisposition.attachment().filename(name).build().toString())
                .body(data);
    }

    /** CSV cell; formula injection (=, +, -, @) is neutralised. */
    static String csv(String s) {
        String t = s == null ? "" : s;
        if (!t.isEmpty() && "=+-@".indexOf(t.charAt(0)) >= 0) {
            t = "'" + t;
        }
        if (t.contains(";") || t.contains("\"") || t.contains("\n")) {
            t = "\"" + t.replace("\"", "\"\"") + "\"";
        }
        return t;
    }

    private static Map<String, Object> evidenceJson(Store.EvidenceFile e) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("id", e.id());
        m.put("type", e.type());
        m.put("url", "/api/evidence/" + e.id());
        m.put("source", e.source());
        m.put("createdAt", e.createdAt());
        m.put("ladderId", e.ladderId());
        m.put("user", e.user());
        return m;
    }
}

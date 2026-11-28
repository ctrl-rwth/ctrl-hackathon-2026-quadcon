package quadcon.leitstand.store;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import javax.sql.DataSource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.SingleConnectionDataSource;
import org.springframework.stereotype.Component;
import quadcon.leitstand.config.LeitstandProperties;

/**
 * SQLite database (one file) plus a folder for evidence files. Paths of evidence are generated
 * here (UUID + fixed extension), never taken from the client.
 */
@Component
public class Store {

    public static final long MAX_EVIDENCE_BYTES = 15L * 1024 * 1024;
    private static final Map<String, String> EXTENSIONS = Map.of(
            "image/jpeg", ".jpg", "image/png", ".png", "video/mp4", ".mp4", "application/pdf", ".pdf");

    private final JdbcTemplate jdbc;
    private final ObjectMapper json;
    private final Path dataDir;
    private final Path evidenceDir;

    public Store(LeitstandProperties props, ObjectMapper json) throws IOException {
        this.json = json;
        this.dataDir = props.dataDir().toAbsolutePath().normalize();
        this.evidenceDir = dataDir.resolve("evidence");
        Files.createDirectories(evidenceDir);
        Files.createDirectories(dataDir.resolve("pdf"));
        Files.createDirectories(dataDir.resolve("protocol-input"));
        DataSource ds = new SingleConnectionDataSource("jdbc:sqlite:" + dataDir.resolve("leitstand.db"), true);
        this.jdbc = new JdbcTemplate(ds);
        init();
    }

    public Path dataDir() {
        return dataDir;
    }

    private void init() {
        jdbc.execute("PRAGMA journal_mode=WAL");
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS inspections (
                  id TEXT PRIMARY KEY, ladder_id TEXT NOT NULL, run_id TEXT, verdict TEXT NOT NULL,
                  source TEXT NOT NULL, received_at TEXT NOT NULL, request_json TEXT NOT NULL,
                  result_json TEXT NOT NULL, pdf_path TEXT)""");
        jdbc.execute("CREATE INDEX IF NOT EXISTS ix_insp_ladder ON inspections(ladder_id, received_at)");
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS audit (
                  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, user TEXT NOT NULL, role TEXT NOT NULL,
                  action TEXT NOT NULL, ladder_id TEXT, patrol_id TEXT, detail TEXT)""");
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS evidence (
                  id TEXT PRIMARY KEY, type TEXT NOT NULL, mime TEXT NOT NULL, path TEXT NOT NULL,
                  source TEXT NOT NULL, created_at TEXT NOT NULL, ladder_id TEXT, user TEXT, pose_json TEXT)""");
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS patrols (
                  id TEXT PRIMARY KEY, state TEXT NOT NULL, started_at TEXT, json TEXT NOT NULL)""");
    }

    // ------------------------------------------------------------------ inspections

    public synchronized boolean inspectionExists(String id) {
        Integer n = jdbc.queryForObject("SELECT COUNT(*) FROM inspections WHERE id = ?", Integer.class, id);
        return n != null && n > 0;
    }

    public synchronized void saveInspection(String id, String ladderId, String runId, String verdict, String source,
                               OffsetDateTime at, JsonNode request, JsonNode result, Path pdf) {
        jdbc.update("INSERT INTO inspections VALUES (?,?,?,?,?,?,?,?,?)", id, ladderId, runId, verdict, source,
                at.toString(), request.toString(), result.toString(), pdf == null ? null : pdf.toString());
    }

    public synchronized List<JsonNode> inspections(String ladderId) {
        String sql = ladderId == null
                ? "SELECT result_json FROM inspections ORDER BY received_at DESC"
                : "SELECT result_json FROM inspections WHERE ladder_id = ? ORDER BY received_at DESC";
        Object[] args = ladderId == null ? new Object[0] : new Object[] {ladderId};
        return jdbc.query(sql, (rs, i) -> read(rs.getString(1)), args);
    }

    public synchronized Optional<JsonNode> inspection(String id) {
        return jdbc.query("SELECT result_json FROM inspections WHERE id = ?", (rs, i) -> read(rs.getString(1)), id)
                .stream().findFirst();
    }

    public synchronized Optional<Path> pdf(String inspectionId) {
        return jdbc.query("SELECT pdf_path FROM inspections WHERE id = ?", (rs, i) -> rs.getString(1), inspectionId)
                .stream().filter(p -> p != null).map(Path::of).filter(Files::isRegularFile).findFirst();
    }

    public synchronized void deleteSimulated() {
        jdbc.update("DELETE FROM inspections WHERE source = 'simulated'");
    }

    // ------------------------------------------------------------------ audit

    public synchronized long audit(String user, String role, String action, String ladderId, String patrolId, String detail) {
        jdbc.update("INSERT INTO audit (at, user, role, action, ladder_id, patrol_id, detail) VALUES (?,?,?,?,?,?,?)",
                OffsetDateTime.now().toString(), user, role, action, ladderId, patrolId, detail);
        Long id = jdbc.queryForObject("SELECT last_insert_rowid()", Long.class);
        return id == null ? -1 : id;
    }

    public synchronized List<Map<String, Object>> auditEntries(String ladderId, int limit) {
        String sql = ladderId == null
                ? "SELECT * FROM audit ORDER BY id DESC LIMIT ?"
                : "SELECT * FROM audit WHERE ladder_id = ? ORDER BY id DESC LIMIT ?";
        Object[] args = ladderId == null ? new Object[] {limit} : new Object[] {ladderId, limit};
        return jdbc.queryForList(sql, args);
    }

    // ------------------------------------------------------------------ patrols

    public synchronized void savePatrol(String id, String state, String startedAt, JsonNode patrol) {
        jdbc.update("INSERT OR REPLACE INTO patrols VALUES (?,?,?,?)", id, state, startedAt, patrol.toString());
    }

    public synchronized List<JsonNode> patrols() {
        return jdbc.query("SELECT json FROM patrols ORDER BY started_at DESC", (rs, i) -> read(rs.getString(1)));
    }

    // ------------------------------------------------------------------ evidence

    /** A stored evidence file. */
    public record EvidenceFile(String id, String type, String mime, Path path, String source, String createdAt,
                               String ladderId, String user, String poseJson) {
    }

    /**
     * Stores a file under a generated name. mime must be one of the allowed types; the content is
     * checked by its magic bytes, so a renamed file is refused.
     */
    public synchronized EvidenceFile saveEvidence(InputStream in, String mime, String type, String source, String ladderId,
                                     String user, String poseJson) throws IOException {
        String ext = EXTENSIONS.get(mime);
        if (ext == null) {
            throw new IllegalArgumentException("Dateityp nicht erlaubt: " + mime);
        }
        String id = UUID.randomUUID().toString();
        Path target = evidenceDir.resolve(id + ext);
        Path tmp = Files.createTempFile(evidenceDir, ".upload-", ".tmp");
        try {
            long n;
            try (InputStream limited = in) {
                n = Files.copy(limited, tmp, StandardCopyOption.REPLACE_EXISTING);
            }
            if (n > MAX_EVIDENCE_BYTES) {
                throw new IllegalArgumentException("Datei größer als 15 MB");
            }
            if (!magicMatches(tmp, mime)) {
                throw new IllegalArgumentException("Dateiinhalt passt nicht zum Typ " + mime);
            }
            Files.move(tmp, target, StandardCopyOption.ATOMIC_MOVE);
        } finally {
            Files.deleteIfExists(tmp);
        }
        String now = OffsetDateTime.now().toString();
        jdbc.update("INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?,?)", id, type, mime, target.toString(), source, now,
                ladderId, user, poseJson);
        return new EvidenceFile(id, type, mime, target, source, now, ladderId, user, poseJson);
    }

    public synchronized Optional<EvidenceFile> evidence(String id) {
        if (id == null || !id.matches("[a-f0-9-]{36}")) {
            return Optional.empty();
        }
        return jdbc.query("SELECT * FROM evidence WHERE id = ?", (rs, i) -> new EvidenceFile(rs.getString("id"),
                rs.getString("type"), rs.getString("mime"), Path.of(rs.getString("path")), rs.getString("source"),
                rs.getString("created_at"), rs.getString("ladder_id"), rs.getString("user"), rs.getString("pose_json")),
                id).stream().filter(e -> e.path().startsWith(evidenceDir) && Files.isRegularFile(e.path())).findFirst();
    }

    private static boolean magicMatches(Path file, String mime) throws IOException {
        byte[] head = new byte[12];
        int n;
        try (InputStream in = Files.newInputStream(file)) {
            n = in.read(head);
        }
        if (n < 4) {
            return false;
        }
        return switch (mime) {
            case "image/jpeg" -> (head[0] & 0xFF) == 0xFF && (head[1] & 0xFF) == 0xD8;
            case "image/png" -> (head[0] & 0xFF) == 0x89 && head[1] == 'P' && head[2] == 'N' && head[3] == 'G';
            case "application/pdf" -> head[0] == '%' && head[1] == 'P' && head[2] == 'D' && head[3] == 'F';
            case "video/mp4" -> n >= 8 && head[4] == 'f' && head[5] == 't' && head[6] == 'y' && head[7] == 'p';
            default -> false;
        };
    }

    private JsonNode read(String s) {
        try {
            return json.readTree(s);
        } catch (IOException e) {
            throw new IllegalStateException("kaputter JSON-Eintrag in der Datenbank", e);
        }
    }
}

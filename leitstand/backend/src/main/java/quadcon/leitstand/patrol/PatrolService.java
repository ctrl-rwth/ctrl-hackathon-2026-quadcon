package quadcon.leitstand.patrol;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.Duration;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import quadcon.leitstand.config.LeitstandProperties;
import quadcon.leitstand.domain.InspectionService;
import quadcon.leitstand.domain.LadderRegistry;
import quadcon.leitstand.events.EventBus;
import quadcon.leitstand.map.MapService;
import quadcon.leitstand.robot.Pose;
import quadcon.leitstand.robot.RobotEvent;
import quadcon.leitstand.robot.RobotGateway;
import quadcon.leitstand.robot.RobotStatus;
import quadcon.leitstand.store.Store;

/**
 * The patrol state machine (see {@link PatrolState}). Only one patrol at a time; invalid
 * transitions are refused; every transition is logged and published. The emergency stop goes
 * to the robot first, on its own thread, before anything else is done.
 */
@Service
public class PatrolService {

    private static final Logger log = LoggerFactory.getLogger(PatrolService.class);
    private static final Duration START_COOLDOWN = Duration.ofSeconds(5);
    private static final int TRACK_MAX = 1500;

    /** Refused request with an HTTP status. */
    public static class Refused extends RuntimeException {
        public final int status;

        public Refused(int status, String message) {
            super(message);
            this.status = status;
        }
    }

    /** One check of the preflight. */
    public record Check(String id, boolean ok, String detail) {
    }

    /** Preflight result. */
    public record Preflight(boolean ok, List<Check> checks) {
    }

    private final RobotGateway robot;
    private final EventBus events;
    private final Store store;
    private final LadderRegistry registry;
    private final InspectionService inspections;
    private final MapService map;
    private final LeitstandProperties props;
    private final ObjectMapper json;
    private final ExecutorService estopExecutor = Executors.newSingleThreadExecutor(r -> {
        Thread t = new Thread(r, "emergency-stop");
        t.setPriority(Thread.MAX_PRIORITY);
        t.setDaemon(true);
        return t;
    });

    private PatrolState state = PatrolState.IDLE;
    private Map<String, Object> current;            // the active or last patrol
    private Map<String, Object> lastCompleted;
    private Instant lastStart = Instant.EPOCH;
    private final List<Map<String, Object>> track = new ArrayList<>();

    public PatrolService(RobotGateway robot, EventBus events, Store store, LadderRegistry registry,
                         InspectionService inspections, MapService map, LeitstandProperties props, ObjectMapper json) {
        this.robot = robot;
        this.events = events;
        this.store = store;
        this.registry = registry;
        this.inspections = inspections;
        this.map = map;
        this.props = props;
        this.json = json;
        robot.subscribe(this::onRobotEvent);
    }

    public synchronized PatrolState state() {
        return state;
    }

    public synchronized Map<String, Object> current() {
        return current == null ? null : snapshot();
    }

    public synchronized Map<String, Object> lastCompleted() {
        return lastCompleted;
    }

    // ------------------------------------------------------------------ preflight and start

    public Preflight preflight() {
        RobotStatus s = robot.getStatus();
        List<Check> c = new ArrayList<>();
        c.add(new Check("ROBOT_CONNECTED", s.connected(), s.connected() ? "verbunden" : "keine Verbindung zum Roboter"));
        Double q = s.localizationQuality();
        boolean loc = s.pose() != null && q != null && q >= props.minLocalizationQuality();
        c.add(new Check("LOCALIZED", loc, loc ? String.format("Lokalisierung %.0f %%", q * 100)
                : "Roboter nicht sicher lokalisiert"));
        Double b = s.batteryPercent();
        boolean bat = b != null && b >= props.minBatteryPercent();
        c.add(new Check("BATTERY", bat, b == null ? "Akkustand unbekannt"
                : String.format("Akku %.0f %% (mindestens %.0f %%)", b, props.minBatteryPercent())));
        c.add(new Check("ESTOP_RELEASED", !s.emergencyStopActive(), s.emergencyStopActive()
                ? "Notaus aktiv – am Roboter freigeben" : "Notaus nicht aktiv"));
        boolean free;
        synchronized (this) {
            free = !state.active();
        }
        c.add(new Check("NO_ACTIVE_PATROL", free, free ? "keine laufende Runde" : "es läuft bereits eine Runde"));
        boolean mapOk = map.transform() != null;
        c.add(new Check("MAP_LOADED", mapOk, mapOk ? "Karte geladen" : "keine Karte"));
        return new Preflight(c.stream().allMatch(Check::ok), c);
    }

    public synchronized Map<String, Object> start(String scopeKind, String zoneId, String ladderId, String user) {
        if (Instant.now().isBefore(lastStart.plus(START_COOLDOWN))) {
            throw new Refused(429, "Bitte einige Sekunden warten, bevor erneut gestartet wird");
        }
        if (state.active()) {
            throw new Refused(409, "Es läuft bereits eine Runde (" + state + ")");
        }
        if (state.ended()) {
            go(PatrolState.IDLE, user, "neue Runde");
        }
        Preflight pf = preflight();
        Pose ladderPose = null;
        if ("ladder".equals(scopeKind)) {
            var l = registry.get(ladderId).orElseThrow(() -> new Refused(404, "Leiter unbekannt: " + ladderId));
            ladderPose = l.pose();
            if (ladderPose == null) {
                throw new Refused(409, "Leiter " + ladderId + " hat keine Position");
            }
        }
        lastStart = Instant.now();
        String id = "P-" + DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss").format(OffsetDateTime.now());
        current = new LinkedHashMap<>();
        current.put("id", id);
        current.put("scope", scopeMap(scopeKind, zoneId, ladderId));
        current.put("startedAt", OffsetDateTime.now().toString());
        current.put("endedAt", null);
        current.put("startedBy", user);
        current.put("phase", "START");
        current.put("laddersFound", 0);
        current.put("laddersInspected", 0);
        current.put("currentLadderId", null);
        current.put("etaSeconds", null);
        current.put("uncoveredAreas", List.of());
        current.put("source", robot.source());
        track.clear();
        go(PatrolState.PREFLIGHT, user, scopeKind);
        if (!pf.ok()) {
            String why = pf.checks().stream().filter(c -> !c.ok()).map(Check::detail).reduce((a, b) -> a + "; " + b).orElse("");
            go(PatrolState.IDLE, user, "Preflight nicht bestanden: " + why);
            current = null;
            throw new Refused(412, "Vorabprüfung nicht bestanden: " + why);
        }
        go(PatrolState.STARTING, user, null);
        try {
            robot.startPatrol(new RobotGateway.PatrolRequest(id, scopeKind, zoneId, ladderId, ladderPose));
        } catch (RuntimeException e) {
            go(PatrolState.ERROR, "system", "Start fehlgeschlagen: " + e.getMessage());
            throw new Refused(503, "Roboter hat den Start nicht angenommen: " + e.getMessage());
        }
        go(PatrolState.RUNNING, "system", null);
        return snapshot();
    }

    public synchronized Map<String, Object> pause(String user) {
        require(PatrolState.PAUSED);
        robot.pause();
        go(PatrolState.PAUSED, user, null);
        return snapshot();
    }

    public synchronized Map<String, Object> resume(String user) {
        if (state != PatrolState.PAUSED) {
            throw new Refused(409, "Runde ist nicht pausiert (" + state + ")");
        }
        robot.resume();
        go(PatrolState.RUNNING, user, null);
        return snapshot();
    }

    public synchronized Map<String, Object> abort(String user) {
        require(PatrolState.ABORTED);
        robot.abort();
        go(PatrolState.ABORTED, user, "Abbruch, Rückkehr zur Basis");
        return snapshot();
    }

    /**
     * NOTAUS: first the robot, on its own high-priority thread, without waiting for any lock;
     * then the bookkeeping. Never refused.
     */
    public RobotStatus emergencyStop(String user) {
        try {
            estopExecutor.submit(robot::emergencyStop).get(2, java.util.concurrent.TimeUnit.SECONDS);
        } catch (Exception e) {
            log.error("NOTAUS an den Roboter nicht bestätigt: {}", e.toString());
            store.audit(user, "MANAGER", "EMERGENCY_STOP_FAILED", null, null, e.toString());
            events.publish("alert.raised", robot.source(), Map.of("severity", "critical",
                    "message", "Notaus nicht bestätigt – physischen Notaus benutzen!"));
            throw new Refused(503, "Roboter hat den Notaus nicht bestätigt – physischen Notaus benutzen");
        }
        synchronized (this) {
            if (current != null && state != PatrolState.EMERGENCY_STOPPED) {
                go(PatrolState.EMERGENCY_STOPPED, user, "Notaus");
            } else {
                store.audit(user, "MANAGER", "EMERGENCY_STOP", null, null, "ohne laufende Runde");
            }
        }
        events.publish("alert.raised", robot.source(), Map.of("severity", "critical", "message", "NOTAUS ausgelöst von " + user));
        return robot.getStatus();
    }

    public synchronized Map<String, Object> goToLadder(String ladderId, String user) {
        return start("ladder", null, ladderId, user);
    }

    private void require(PatrolState to) {
        if (current == null || !state.canGo(to)) {
            throw new Refused(409, "Übergang " + state + " → " + to + " nicht erlaubt");
        }
    }

    // ------------------------------------------------------------------ robot events

    private void onRobotEvent(RobotEvent e) {
        String source = robot.source();
        switch (e.kind()) {
            case STATUS -> {
                RobotStatus s = e.status();
                events.publish("robot.status", source, s);
                if (s.pose() != null) {
                    synchronized (this) {
                        if (state.active()) {
                            track.add(Map.of("x", round(s.pose().x()), "y", round(s.pose().y()), "yaw", round(s.pose().yaw())));
                            if (track.size() > TRACK_MAX) {
                                track.remove(0);
                            }
                        }
                    }
                    events.publish("robot.pose", source, s.pose());
                }
            }
            case MISSION -> onMission(e.mission());
            case LADDER_DETECTED -> {
                var d = e.detected();
                var l = registry.detected(d.trackId(), d.pose(), d.ladderType(), source);
                events.publish("ladder.detected", source, l);
            }
            case INSPECTION_STARTED -> events.publish("inspection.started", source, Map.of("trackId", e.message()));
            case INSPECTION_RESULT -> {
                try {
                    inspections.ingest(e.inspection(), "robot");
                } catch (InspectionService.Rejected r) {
                    log.warn("Inspektion vom Roboter abgelehnt: {} {}", r.getMessage(), r.errors);
                    events.publish("alert.raised", source, Map.of("severity", "warning",
                            "message", "Inspektion abgelehnt: " + r.getMessage()));
                }
            }
            case CONNECTION_LOST -> events.publish("connection.lost", source, Map.of("severity", "warning",
                    "message", e.message() == null ? "Verbindung zum Roboter verloren" : e.message()));
            case CONNECTION_RESTORED -> events.publish("connection.restored", source, Map.of("severity", "info",
                    "message", "Verbindung zum Roboter wiederhergestellt"));
            case ERROR -> {
                synchronized (this) {
                    if (state.active()) {
                        go(PatrolState.ERROR, "robot", e.message());
                    }
                }
                events.publish("alert.raised", source, Map.of("severity", "critical", "message", String.valueOf(e.message())));
            }
            default -> { }
        }
    }

    private synchronized void onMission(RobotEvent.MissionState m) {
        if (current == null || (m.patrolId() != null && !m.patrolId().equals(current.get("id")))) {
            return;
        }
        current.put("phase", m.phase());
        current.put("laddersFound", m.laddersFound());
        current.put("laddersInspected", m.laddersInspected());
        current.put("currentLadderId", m.currentLadderId());
        current.put("etaSeconds", m.etaSeconds());
        if ("RETURN".equals(m.phase()) && state == PatrolState.RUNNING) {
            go(PatrolState.RETURNING, "robot", null);
        }
        if (m.finished() && (state == PatrolState.RUNNING || state == PatrolState.RETURNING)) {
            if (state == PatrolState.RUNNING) {
                go(PatrolState.RETURNING, "robot", null);
            }
            go(PatrolState.COMPLETED, "robot", m.laddersInspected() + " Leitern geprüft");
        }
        events.publish("patrol.progress", robot.source(), snapshot());
    }

    // ------------------------------------------------------------------ transitions

    private void go(PatrolState to, String user, String detail) {
        if (!state.canGo(to)) {
            throw new Refused(409, "Übergang " + state + " → " + to + " nicht erlaubt");
        }
        PatrolState from = state;
        state = to;
        String id = current == null ? null : (String) current.get("id");
        log.info("Runde {}: {} → {} ({}){}", id, from, to, user, detail == null ? "" : " – " + detail);
        store.audit(user, "system".equals(user) || "robot".equals(user) ? "SYSTEM" : "MANAGER",
                "PATROL_" + to.name(), null, id, detail);
        if (current != null) {
            if (to.ended()) {
                current.put("endedAt", OffsetDateTime.now().toString());
                lastCompleted = snapshot();
            }
            store.savePatrol(id, to.name(), (String) current.get("startedAt"), json.valueToTree(snapshot()));
        }
        events.publish("patrol.state", robot.source(), current == null ? Map.of("state", to.name()) : snapshot());
    }

    private Map<String, Object> snapshot() {
        Map<String, Object> m = new LinkedHashMap<>(current);
        m.put("state", state.name());
        m.put("track", List.copyOf(track));
        return m;
    }

    private static Map<String, Object> scopeMap(String kind, String zone, String ladder) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("kind", kind);
        if (zone != null) {
            m.put("zoneId", zone);
        }
        if (ladder != null) {
            m.put("ladderId", ladder);
        }
        return m;
    }

    private static double round(double v) {
        return Math.round(v * 100) / 100.0;
    }
}

package quadcon.leitstand.api;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpSession;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.springframework.http.MediaType;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import quadcon.leitstand.config.LeitstandProperties;
import quadcon.leitstand.domain.LadderRegistry;
import quadcon.leitstand.events.EventBus;
import quadcon.leitstand.map.MapService;
import quadcon.leitstand.notify.TelegramService;
import quadcon.leitstand.patrol.PatrolService;
import quadcon.leitstand.robot.RobotGateway;
import quadcon.leitstand.security.AuthInterceptor;
import quadcon.leitstand.security.AuthService;
import quadcon.leitstand.store.Store;

/** Health, snapshot, real-time events, map, login, audit. */
@RestController
public class StateController {

    private final EventBus events;
    private final LadderRegistry registry;
    private final PatrolService patrols;
    private final RobotGateway robot;
    private final MapService map;
    private final TelegramService telegram;
    private final AuthService auth;
    private final Store store;
    private final LeitstandProperties props;

    public StateController(EventBus events, LadderRegistry registry, PatrolService patrols, RobotGateway robot,
                           MapService map, TelegramService telegram, AuthService auth, Store store,
                           LeitstandProperties props) {
        this.events = events;
        this.registry = registry;
        this.patrols = patrols;
        this.robot = robot;
        this.map = map;
        this.telegram = telegram;
        this.auth = auth;
        this.store = store;
        this.props = props;
    }

    @GetMapping("/api/health")
    Map<String, Object> health() {
        boolean sim = "simulated".equals(robot.source());
        Map<String, Object> h = new LinkedHashMap<>();
        h.put("backend", "UP");
        h.put("robot", sim ? "SIMULATED" : robot.getStatus().connected() ? "UP" : "DOWN");
        h.put("camera", sim ? "SIMULATED" : props.videoBase() == null || props.videoBase().isBlank() ? "DISABLED" : "UP");
        h.put("telegram", telegram.state());
        h.put("demoMode", sim);
        h.put("version", "0.1.0");
        return h;
    }

    @GetMapping("/api/state")
    Map<String, Object> state(HttpServletRequest req) {
        Map<String, Object> s = new LinkedHashMap<>();
        s.put("lastEventId", events.lastId());
        s.put("demoMode", "simulated".equals(robot.source()));
        s.put("publicDemo", props.publicDemo());
        s.put("location", props.location());
        s.put("robot", robot.getStatus());
        s.put("patrol", patrols.current());
        s.put("lastCompletedPatrol", patrols.lastCompleted());
        s.put("ladders", registry.all());
        s.put("counts", registry.counts());
        s.put("user", Map.of("name", req.getAttribute(AuthInterceptor.USER), "role", req.getAttribute(AuthInterceptor.ROLE)));
        return s;
    }

    @GetMapping(path = "/api/events", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    SseEmitter events(@RequestHeader(name = "Last-Event-ID", required = false) String lastEventId,
                      @RequestParam(name = "lastEventId", required = false) String lastEventIdParam) {
        String raw = lastEventId != null ? lastEventId : lastEventIdParam;
        Long last = null;
        if (raw != null && raw.matches("\\d{1,18}")) {
            last = Long.parseLong(raw);
        }
        return events.subscribe(last);
    }

    @GetMapping("/api/map")
    ResponseEntity<?> map() {
        if (map.meta() == null) {
            return Problems.problem(404, "Keine Karte geladen – map.yaml + map.png nach data/map/ legen", null);
        }
        return ResponseEntity.ok(map.meta());
    }

    @GetMapping(path = "/api/map/image", produces = MediaType.IMAGE_PNG_VALUE)
    ResponseEntity<byte[]> mapImage() {
        return map.png() == null ? ResponseEntity.notFound().build() : ResponseEntity.ok(map.png());
    }

    record Login(String pin, String name) {
    }

    @PostMapping("/api/login")
    ResponseEntity<?> login(@RequestBody Login body, HttpServletRequest req) {
        if (body == null || body.pin() == null || body.name() == null || body.name().isBlank() || body.name().length() > 60) {
            return Problems.problem(400, "PIN und Name angeben", null);
        }
        AuthService.Role role;
        try {
            role = auth.login(req.getRemoteAddr(), body.pin());
        } catch (IllegalStateException e) {
            return Problems.problem(429, e.getMessage(), null);
        }
        if (role == null) {
            store.audit(body.name().strip(), "-", "LOGIN_FAILED", null, null, req.getRemoteAddr());
            return Problems.problem(401, "PIN falsch", null);
        }
        HttpSession old = req.getSession(false);
        if (old != null) {
            old.invalidate();
        }
        HttpSession s = req.getSession(true);
        s.setAttribute(AuthInterceptor.USER, body.name().strip());
        s.setAttribute(AuthInterceptor.ROLE, role.name());
        store.audit(body.name().strip(), role.name(), "LOGIN", null, null, null);
        return ResponseEntity.ok(Map.of("name", body.name().strip(), "role", role.name()));
    }

    @PostMapping("/api/logout")
    Map<String, Object> logout(HttpServletRequest req) {
        HttpSession s = req.getSession(false);
        if (s != null) {
            s.invalidate();
        }
        return Map.of("ok", true);
    }

    @GetMapping("/api/audit")
    List<Map<String, Object>> audit(@RequestParam(required = false) String ladderId,
                                    @RequestParam(defaultValue = "100") int limit) {
        return store.auditEntries(ladderId, Math.max(1, Math.min(500, limit)));
    }

    static String user(HttpServletRequest req) {
        Object u = req.getAttribute(AuthInterceptor.USER);
        return u == null ? "unbekannt" : u.toString();
    }

    static String role(HttpServletRequest req) {
        Object r = req.getAttribute(AuthInterceptor.ROLE);
        return r == null ? "-" : r.toString();
    }

    @SuppressWarnings("unused")
    private static ProblemDetail unused() {
        return null;
    }
}

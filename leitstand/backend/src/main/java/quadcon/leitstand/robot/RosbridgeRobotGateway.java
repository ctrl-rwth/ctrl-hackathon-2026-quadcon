package quadcon.leitstand.robot;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.WebSocket;
import java.time.Duration;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * ROS 2 robot via rosbridge (WebSocket, JSON protocol), topics as in leitstand/docs/ROBOT_CONTRACT.md.
 * No ROS library needed. Reconnects with exponential backoff (1 s … 30 s). The emergency stop is
 * published on /safety/estop (latched by motion_guard) and repeated three times.
 */
public class RosbridgeRobotGateway implements RobotGateway {

    private static final Logger log = LoggerFactory.getLogger(RosbridgeRobotGateway.class);
    static final Duration STALE = Duration.ofSeconds(5);

    private final URI uri;
    private final ObjectMapper json;
    private final HttpClient http = HttpClient.newHttpClient();
    private final List<Consumer<RobotEvent>> listeners = new CopyOnWriteArrayList<>();
    private final ScheduledExecutorService timer = Executors.newSingleThreadScheduledExecutor(r -> {
        Thread t = new Thread(r, "rosbridge");
        t.setDaemon(true);
        return t;
    });

    private volatile WebSocket ws;
    private volatile boolean connected;
    private volatile long backoffMs = 1000;
    private volatile Instant lastMessage = Instant.EPOCH;
    private volatile Pose pose;
    private volatile Instant poseAt;
    private volatile Double localization;
    private volatile Double battery;
    private volatile String safetyLevel;
    private volatile boolean estop;
    private volatile List<Pose> plan = List.of();
    private final StringBuilder partial = new StringBuilder();

    public RosbridgeRobotGateway(String url, ObjectMapper json) {
        this.uri = URI.create(url);
        this.json = json;
        timer.execute(this::connect);
        timer.scheduleAtFixedRate(this::watchdog, 1, 1, TimeUnit.SECONDS);
        log.info("Roboter: rosbridge {}", url);
    }

    @Override
    public String source() {
        return "real";
    }

    @Override
    public void subscribe(Consumer<RobotEvent> listener) {
        listeners.add(listener);
    }

    // ------------------------------------------------------------------ commands

    @Override
    public void startPatrol(PatrolRequest r) {
        ObjectNode c = json.createObjectNode();
        c.put("command", "ladder".equals(r.scopeKind()) ? "goto_ladder" : "start");
        c.put("patrol_id", r.patrolId());
        ObjectNode scope = c.putObject("scope");
        scope.put("kind", r.scopeKind());
        if (r.zoneId() != null) {
            scope.put("zone_id", r.zoneId());
        }
        if (r.ladderId() != null) {
            c.put("ladder_id", r.ladderId());
        }
        if (r.ladderPose() != null) {
            ObjectNode p = c.putObject("pose");
            p.put("x", r.ladderPose().x());
            p.put("y", r.ladderPose().y());
            p.put("yaw", r.ladderPose().yaw());
        }
        command(c);
    }

    @Override
    public void pause() {
        command(json.createObjectNode().put("command", "pause"));
    }

    @Override
    public void resume() {
        command(json.createObjectNode().put("command", "resume"));
    }

    @Override
    public void abort() {
        command(json.createObjectNode().put("command", "abort"));
    }

    @Override
    public void emergencyStop() {
        if (ws == null || !connected) {
            throw new IllegalStateException("keine Verbindung zum Roboter");
        }
        for (int i = 0; i < 3; i++) {
            publish("/safety/estop", "std_msgs/Bool", json.createObjectNode().put("data", true));
        }
        estop = true;
    }

    @Override
    public void goToLadder(String patrolId, String ladderId, Pose p) {
        startPatrol(new PatrolRequest(patrolId, "ladder", null, ladderId, p));
    }

    @Override
    public RobotStatus getStatus() {
        return new RobotStatus(connected, lastMessage == Instant.EPOCH ? null : OffsetDateTime.now().minus(
                Duration.between(lastMessage, Instant.now())), pose, poseAt == null ? null
                : OffsetDateTime.now().minus(Duration.between(poseAt, Instant.now())), localization, battery,
                safetyLevel, estop, plan, "real");
    }

    @Override
    public List<CameraSource> getCameraSources() {
        return List.of(new CameraSource("front_rgb", "Frontkamera", "rgb", connected, false),
                new CameraSource("front_depth", "Tiefenbild", "depth", connected, false));
    }

    private void command(ObjectNode c) {
        if (ws == null || !connected) {
            throw new IllegalStateException("keine Verbindung zum Roboter");
        }
        publish("/patrol/command", "std_msgs/String", json.createObjectNode().put("data", c.toString()));
    }

    private void publish(String topic, String type, ObjectNode msg) {
        ObjectNode adv = json.createObjectNode().put("op", "advertise").put("topic", topic).put("type", type);
        ObjectNode pub = json.createObjectNode().put("op", "publish").put("topic", topic);
        pub.set("msg", msg);
        WebSocket w = ws;
        w.sendText(adv.toString(), true).join();
        w.sendText(pub.toString(), true).join();
    }

    // ------------------------------------------------------------------ connection

    private void connect() {
        try {
            ws = http.newWebSocketBuilder().connectTimeout(Duration.ofSeconds(5)).buildAsync(uri, new Listener())
                    .get(6, TimeUnit.SECONDS);
            connected = true;
            backoffMs = 1000;
            lastMessage = Instant.now();
            for (String[] s : new String[][] {
                    {"/robot_pose", "geometry_msgs/PoseStamped"}, {"/localization/quality", "std_msgs/Float32"},
                    {"/patrol/state", "std_msgs/String"}, {"/patrol/plan", "nav_msgs/Path"},
                    {"/safety/status", "std_msgs/String"}, {"/lowstate", "unitree_go/LowState"}}) {
                ws.sendText(json.createObjectNode().put("op", "subscribe").put("topic", s[0]).put("type", s[1])
                        .put("throttle_rate", "/lowstate".equals(s[0]) ? 1000 : 100).toString(), true);
            }
            emit(RobotEvent.simple(RobotEvent.Kind.CONNECTION_RESTORED, null));
            log.info("rosbridge verbunden");
        } catch (Exception e) {
            connected = false;
            log.warn("rosbridge nicht erreichbar ({}), neuer Versuch in {} ms", e.getClass().getSimpleName(), backoffMs);
            timer.schedule(this::connect, backoffMs, TimeUnit.MILLISECONDS);
            backoffMs = Math.min(30_000, backoffMs * 2);
        }
    }

    private void watchdog() {
        if (connected && Duration.between(lastMessage, Instant.now()).compareTo(STALE) > 0) {
            connected = false;
            emit(RobotEvent.simple(RobotEvent.Kind.CONNECTION_LOST, "seit 5 s keine Daten vom Roboter"));
            WebSocket w = ws;
            if (w != null) {
                w.abort();
            }
            timer.schedule(this::connect, backoffMs, TimeUnit.MILLISECONDS);
        }
        if (connected) {
            emit(RobotEvent.status(getStatus()));
        }
    }

    private final class Listener implements WebSocket.Listener {
        @Override
        public CompletionStage<?> onText(WebSocket webSocket, CharSequence data, boolean last) {
            partial.append(data);
            if (last) {
                String msg = partial.toString();
                partial.setLength(0);
                try {
                    handle(json.readTree(msg));
                } catch (Exception e) {
                    log.debug("rosbridge-Nachricht nicht lesbar: {}", e.toString());
                }
            }
            webSocket.request(1);
            return null;
        }

        @Override
        public CompletionStage<?> onClose(WebSocket webSocket, int statusCode, String reason) {
            connected = false;
            emit(RobotEvent.simple(RobotEvent.Kind.CONNECTION_LOST, "rosbridge geschlossen"));
            timer.schedule(RosbridgeRobotGateway.this::connect, backoffMs, TimeUnit.MILLISECONDS);
            return null;
        }

        @Override
        public void onError(WebSocket webSocket, Throwable error) {
            connected = false;
            timer.schedule(RosbridgeRobotGateway.this::connect, backoffMs, TimeUnit.MILLISECONDS);
        }
    }

    void handle(JsonNode m) {
        lastMessage = Instant.now();
        if (!"publish".equals(m.path("op").asText())) {
            return;
        }
        JsonNode msg = m.path("msg");
        switch (m.path("topic").asText()) {
            case "/robot_pose" -> {
                JsonNode p = msg.path("pose");
                JsonNode q = p.path("orientation");
                double yaw = Math.atan2(2 * (q.path("w").asDouble() * q.path("z").asDouble() + q.path("x").asDouble()
                        * q.path("y").asDouble()), 1 - 2 * (q.path("y").asDouble() * q.path("y").asDouble()
                        + q.path("z").asDouble() * q.path("z").asDouble()));
                pose = new Pose(p.path("position").path("x").asDouble(), p.path("position").path("y").asDouble(), yaw);
                poseAt = Instant.now();
            }
            case "/localization/quality" -> localization = msg.path("data").asDouble();
            case "/lowstate" -> {
                JsonNode soc = msg.path("bms_state").path("soc");
                if (soc.isNumber()) {
                    battery = soc.asDouble();
                }
            }
            case "/safety/status" -> {
                try {
                    JsonNode s = json.readTree(msg.path("data").asText());
                    safetyLevel = s.path("level").asText(null);
                    estop = s.path("estop").asBoolean(estop) || "STOP".equals(safetyLevel) && s.toString().contains("estop");
                } catch (Exception ignored) {
                    // keep the last value
                }
            }
            case "/patrol/plan" -> {
                List<Pose> l = new ArrayList<>();
                for (JsonNode ps : msg.path("poses")) {
                    JsonNode p = ps.path("pose").path("position");
                    l.add(new Pose(p.path("x").asDouble(), p.path("y").asDouble(), 0));
                }
                plan = l;
            }
            case "/patrol/state" -> {
                try {
                    JsonNode s = json.readTree(msg.path("data").asText());
                    String phase = s.path("phase").asText("IDLE");
                    emit(RobotEvent.mission(new RobotEvent.MissionState(s.path("patrol_id").asText(null), phase,
                            s.path("paused").asBoolean(false), s.path("ladders_found").asInt(0),
                            s.path("ladders_inspected").asInt(0), s.path("current_ladder_id").asText(null),
                            s.path("eta_s").isNumber() ? s.path("eta_s").asInt() : null,
                            "IDLE".equals(phase) && s.path("finished").asBoolean(true) && s.hasNonNull("patrol_id"),
                            s.path("error").asText(null))));
                    if (s.hasNonNull("error")) {
                        emit(RobotEvent.simple(RobotEvent.Kind.ERROR, s.path("error").asText()));
                    }
                } catch (Exception ignored) {
                    // malformed state: ignore, the watchdog notices silence
                }
            }
            default -> { }
        }
    }

    private void emit(RobotEvent e) {
        for (Consumer<RobotEvent> l : listeners) {
            try {
                l.accept(e);
            } catch (RuntimeException ex) {
                log.warn("Listener-Fehler: {}", ex.toString());
            }
        }
    }
}

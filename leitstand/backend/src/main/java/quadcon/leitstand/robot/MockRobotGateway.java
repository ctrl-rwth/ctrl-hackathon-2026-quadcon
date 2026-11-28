package quadcon.leitstand.robot;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.awt.BasicStroke;
import java.awt.Color;
import java.awt.Font;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.time.OffsetDateTime;
import java.time.YearMonth;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;
import javax.imageio.ImageIO;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import quadcon.leitstand.domain.InspectionService;
import quadcon.leitstand.map.DemoSite;
import quadcon.leitstand.store.Store;

/**
 * Simulator: drives a virtual robot over the demo site, detects the six demo ladders and sends
 * inspection results in every state through the normal ingestion path. Every status, event,
 * photo and inspection is marked "simulated".
 */
public class MockRobotGateway implements RobotGateway {

    private static final Logger log = LoggerFactory.getLogger(MockRobotGateway.class);
    static final double SPEED_MPS = 0.6;
    static final double TICK_S = 0.2;
    static final double DETECT_RANGE_M = 2.6;
    static final double INSPECT_SECONDS = 4.0;

    private final Store store;
    private final ObjectMapper json;
    private final List<Consumer<RobotEvent>> listeners = new CopyOnWriteArrayList<>();
    private final ScheduledExecutorService loop = Executors.newSingleThreadScheduledExecutor(r -> {
        Thread t = new Thread(r, "mock-robot");
        t.setDaemon(true);
        return t;
    });

    private final Pose base = new Pose(0.8, 0.8, 0);
    private Pose pose = base;
    private double battery = 87.0;
    private boolean estop;
    private boolean paused;
    private String patrolId;
    private final List<Pose> route = new ArrayList<>();
    private int routeIndex;
    private final Set<String> detected = new HashSet<>();
    private final Set<String> inspected = new HashSet<>();
    private DemoSite.SimLadder inspecting;
    private double inspectTimer;
    private String phase = "IDLE";
    private boolean returning;
    private double missionTimer;
    private int runCounter;

    public MockRobotGateway(Store store, ObjectMapper json) {
        this.store = store;
        this.json = json;
        loop.scheduleAtFixedRate(this::tickSafe, 500, (long) (TICK_S * 1000), TimeUnit.MILLISECONDS);
        log.info("Roboter: SIMULATOR (alle Daten als simuliert markiert)");
    }

    @Override
    public String source() {
        return "simulated";
    }

    @Override
    public void subscribe(Consumer<RobotEvent> listener) {
        listeners.add(listener);
    }

    @Override
    public synchronized void startPatrol(PatrolRequest r) {
        if (estop) {
            throw new IllegalStateException("Notaus aktiv");
        }
        patrolId = r.patrolId();
        runCounter++;
        route.clear();
        detected.clear();
        inspected.clear();
        inspecting = null;
        paused = false;
        returning = false;
        routeIndex = 0;
        if ("ladder".equals(r.scopeKind()) && r.ladderPose() != null) {
            Pose lp = r.ladderPose();
            route.add(approachPoint(lp));
            route.add(base);
        } else {
            route.addAll(DemoSite.ROUTE);
        }
        phase = "SEARCH";
    }

    @Override
    public synchronized void pause() {
        paused = true;
    }

    @Override
    public synchronized void resume() {
        paused = false;
    }

    @Override
    public synchronized void abort() {
        route.clear();
        route.add(base);
        routeIndex = 0;
        inspecting = null;
        returning = true;
        phase = "RETURN";
        patrolId = null;           // no further mission reports for the aborted patrol
    }

    @Override
    public void emergencyStop() {
        // no lock: must work even if the loop hangs
        estop = true;
        log.warn("SIMULATOR: Notaus aktiv");
    }

    /** Releases the simulated emergency stop (on the real robot: /safety/reset at the robot). */
    public synchronized void releaseEmergencyStop() {
        estop = false;
        route.clear();
        patrolId = null;
        phase = "IDLE";
    }

    @Override
    public synchronized void goToLadder(String patrolIdArg, String ladderId, Pose ladderPose) {
        startPatrol(new PatrolRequest(patrolIdArg, "ladder", null, ladderId, ladderPose));
    }

    @Override
    public synchronized RobotStatus getStatus() {
        List<Pose> plan = new ArrayList<>();
        for (int i = routeIndex; i < route.size(); i++) {
            plan.add(route.get(i));
        }
        return new RobotStatus(true, OffsetDateTime.now(), pose, OffsetDateTime.now(), 0.93,
                Math.round(battery * 10) / 10.0, estop ? "STOP" : route.isEmpty() ? "IDLE" : "OK", estop, plan, "simulated");
    }

    @Override
    public List<CameraSource> getCameraSources() {
        return List.of(new CameraSource("front_rgb", "Frontkamera (SIMULATION)", "rgb", true, true),
                new CameraSource("front_depth", "Tiefenbild (SIMULATION)", "depth", true, true));
    }

    // ------------------------------------------------------------------ simulation loop

    private void tickSafe() {
        try {
            tick();
        } catch (RuntimeException e) {
            log.error("Simulator-Fehler", e);
        }
    }

    private void tick() {
        List<Runnable> after = new ArrayList<>();
        synchronized (this) {
            battery = Math.max(5, battery - (route.isEmpty() ? 0.0005 : 0.004));
            boolean moving = !estop && !paused && !route.isEmpty();
            if (moving && inspecting != null) {
                inspectTimer -= TICK_S;
                if (inspectTimer <= 0) {
                    DemoSite.SimLadder l = inspecting;
                    inspecting = null;
                    inspected.add(l.trackId());
                    phase = "SEARCH";
                    String run = patrolId;
                    after.add(() -> emit(RobotEvent.inspection(inspection(l, run))));
                }
            } else if (moving) {
                Pose target = route.get(routeIndex);
                double d = pose.distanceTo(target);
                double step = SPEED_MPS * TICK_S;
                double yaw = Math.atan2(target.y() - pose.y(), target.x() - pose.x());
                if (d <= step) {
                    pose = new Pose(target.x(), target.y(), yaw);
                    routeIndex++;
                    if (routeIndex >= route.size()) {
                        route.clear();
                        routeIndex = 0;
                        if (patrolId != null) {
                            String id = patrolId;
                            int found = detected.size();
                            int done = inspected.size();
                            after.add(() -> emit(RobotEvent.mission(new RobotEvent.MissionState(id, "RETURN", false,
                                    found, done, null, 0, true, null))));
                        }
                        patrolId = null;
                        phase = "IDLE";
                    }
                } else {
                    pose = new Pose(pose.x() + step * Math.cos(yaw), pose.y() + step * Math.sin(yaw), yaw);
                }
                // detection: ladders in range that are not yet known in this patrol
                for (DemoSite.SimLadder l : DemoSite.LADDERS) {
                    if (patrolId != null && !detected.contains(l.trackId()) && pose.distanceTo(l.pose()) < DETECT_RANGE_M) {
                        detected.add(l.trackId());
                        after.add(() -> emit(RobotEvent.detected(new RobotEvent.Detected(l.trackId(), l.pose(), l.type()))));
                        // approach and inspect right away
                        route.add(routeIndex, approachPoint(l.pose()));
                        phase = "APPROACH";
                    }
                }
                // arrived at an approach point of a detected, not inspected ladder
                for (DemoSite.SimLadder l : DemoSite.LADDERS) {
                    if (inspecting == null && detected.contains(l.trackId()) && !inspected.contains(l.trackId())
                            && pose.distanceTo(approachPoint(l.pose())) < 0.05) {
                        inspecting = l;
                        inspectTimer = INSPECT_SECONDS;
                        phase = "INSPECT";
                        pose = new Pose(pose.x(), pose.y(), Math.atan2(l.pose().y() - pose.y(), l.pose().x() - pose.x()));
                        after.add(() -> emit(RobotEvent.inspectionStarted(l.trackId())));
                    }
                }
                if (returning && route.isEmpty()) {
                    returning = false;
                }
            }
            missionTimer += TICK_S;
            if (missionTimer >= 1.0 && patrolId != null) {
                missionTimer = 0;
                int remaining = 0;
                Pose p = pose;
                for (int i = routeIndex; i < route.size(); i++) {
                    remaining += (int) Math.round(p.distanceTo(route.get(i)) / SPEED_MPS);
                    p = route.get(i);
                }
                String id = patrolId;
                String ph = phase;
                boolean ps = paused;
                int found = detected.size();
                int done = inspected.size();
                String cur = inspecting == null ? null : inspecting.ladderId();
                int eta = remaining;
                after.add(() -> emit(RobotEvent.mission(new RobotEvent.MissionState(id, ph, ps, found, done, cur, eta,
                        false, null))));
            }
        }
        emit(RobotEvent.status(getStatus()));
        after.forEach(Runnable::run);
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

    /** 1 m in front of the ladder, on the side it faces. */
    static Pose approachPoint(Pose ladder) {
        return new Pose(ladder.x() - Math.cos(ladder.yaw()) * 1.0, ladder.y() - Math.sin(ladder.yaw()) * 1.0, ladder.yaw());
    }

    // ------------------------------------------------------------------ simulated inspection

    /** Writes one sample per demo ladder through the normal inspection pipeline. */
    public void seedInspections(InspectionService inspections) {
        for (DemoSite.SimLadder ladder : DemoSite.LADDERS) {
            if (!store.inspectionExists("demo-" + ladder.trackId())) {
                ObjectNode sample = inspection(ladder, "demo");
                sample.put("id", "demo-" + ladder.trackId());
                inspections.ingest(sample, "simulator");
            }
        }
    }

    private ObjectNode inspection(DemoSite.SimLadder l, String run) {
        String overview = photo(l, false);
        String label = photo(l, true);
        boolean leaning = "LEANING_LADDER".equals(l.type());
        ObjectNode r = json.createObjectNode();
        r.put("id", "sim-" + runCounter + "-" + l.trackId() + "-" + System.currentTimeMillis());
        r.put("runId", run == null ? "sim" : run);
        if (l.ladderId() != null && !"label_unreadable".equals(l.scenario())) {
            r.put("ladderId", l.ladderId());
        } else {
            r.putNull("ladderId");
        }
        r.put("ladderType", l.type());
        r.put("ladderTypeConfidence", 0.95);
        r.put("material", "ALUMINIUM");
        r.put("materialConfidence", 0.9);
        r.put("treadType", leaning ? "RUNGS" : "STEPS");
        r.put("treadTypeConfidence", 0.9);
        r.put("hasWheels", false);
        r.put("hasAccessories", false);
        ObjectNode p = r.putObject("pose");
        p.put("x", l.pose().x());
        p.put("y", l.pose().y());
        p.put("yaw", Math.max(-3.1416, Math.min(3.1416, l.pose().yaw())));
        String now = OffsetDateTime.now().toString();
        r.put("detectedAt", now);
        r.put("inspectedAt", now);
        r.putNull("overallStatus");
        r.put("seenFully", true);
        r.putArray("perceptionNotes");
        ArrayNode items = r.putArray("items");
        String[] all = {"RAILS_DEFORMATION", "RAILS_DAMAGE", "RAILS_SHARP_EDGES", "RAILS_WEAR", "RUNGS_DEFORMATION",
                "RUNGS_DAMAGE", "RUNGS_SHARP_EDGES", "RUNGS_RAIL_JOINT", "RUNGS_WEAR", "SPREADER_COMPLETE",
                "SPREADER_DAMAGE", "FITTINGS_DAMAGE_CORROSION", "FITTINGS_COMPLETE", "FITTINGS_WEAR", "FEET_COMPLETE",
                "FEET_WEAR_DAMAGE", "MARKING_INSTRUCTIONS", "RAILS_NO_PATCH", "NO_CONTAMINATION"};
        for (String id : all) {
            if (leaning && (id.startsWith("SPREADER") || id.startsWith("FITTINGS"))) {
                continue;
            }
            ObjectNode it = items.addObject();
            it.put("category", id);
            boolean loose = "spreader_loose".equals(l.scenario()) && "SPREADER_COMPLETE".equals(id);
            it.put("result", loose ? "DEFECT" : "OK");
            it.put("confidence", loose ? 0.91 : 0.93);
            if (loose) {
                it.put("note", "Spreizgurt hängt lose (SIMULATION)");
            }
            it.putArray("evidenceRefs").add(overview);
        }
        ObjectNode lab = r.putObject("label");
        lab.put("present", true);
        boolean unreadable = "label_unreadable".equals(l.scenario());
        lab.put("readable", !unreadable);
        lab.put("confidence", unreadable ? 0.85 : 0.9);
        lab.put("gridState", unreadable ? "UNREADABLE" : "FILLED");
        lab.put("nextDue", YearMonth.now().plusMonths("overdue".equals(l.scenario()) ? -8 : 6).toString());
        lab.put("ladderIdConfidence", 0.95);
        lab.put("rawText", "SIMULATION – kein echtes Prüfschild");
        lab.put("photoRef", label);
        ObjectNode m = r.putObject("measurements");
        if (leaning) {
            m.put("leanAngleDeg", "too_steep".equals(l.scenario()) ? 79.0 : 70.0);
            m.put("leanAngleSigmaDeg", 0.8);
        }
        m.put("onPallet", "on_pallet".equals(l.scenario()));
        m.put("groundConfidence", 0.9);
        m.put("baseHeightM", "on_pallet".equals(l.scenario()) ? 0.14 : 0.0);
        m.putArray("evidenceRefs").add(overview);
        ArrayNode ev = r.putArray("evidence");
        ObjectNode e1 = ev.addObject();
        e1.put("id", overview);
        e1.put("type", "photo");
        e1.put("role", "overview");
        ObjectNode box = e1.putArray("boxes").addObject();
        box.put("cls", "ladder");
        box.put("conf", 0.88);
        box.put("x", 250);
        box.put("y", 60);
        box.put("w", 300);
        box.put("h", 480);
        ObjectNode e2 = ev.addObject();
        e2.put("id", label);
        e2.put("type", "photo");
        e2.put("role", "label");
        e2.putArray("boxes");
        r.put("modelVersion", "SIMULATOR 1.0");
        r.put("source", "simulated");
        return r;
    }

    /** A drawn evidence picture with a large SIMULATION watermark. @return evidence id */
    private String photo(DemoSite.SimLadder l, boolean labelCloseUp) {
        BufferedImage img = new BufferedImage(800, 600, BufferedImage.TYPE_INT_RGB);
        Graphics2D g = img.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
        g.setColor(new Color(58, 64, 72));
        g.fillRect(0, 0, 800, 600);
        g.setColor(new Color(80, 88, 98));
        g.fillRect(0, 470, 800, 130);
        if (labelCloseUp) {
            g.setColor(new Color(226, 102, 26));
            g.fillRoundRect(300, 80, 200, 440, 12, 12);
            g.setColor(Color.WHITE);
            g.setFont(new Font(Font.SANS_SERIF, Font.BOLD, 22));
            g.drawString("Prüfschild", 330, 130);
            g.setFont(new Font(Font.MONOSPACED, Font.PLAIN, 18));
            g.drawString(l.ladderId() == null || "label_unreadable".equals(l.scenario()) ? "????????" : l.ladderId(), 320, 180);
            g.drawString("overdue".equals(l.scenario()) ? "03/2026" : "05/2027", 340, 240);
        } else {
            g.setColor(new Color(200, 205, 212));
            g.setStroke(new BasicStroke(12));
            boolean leaning = "LEANING_LADDER".equals(l.type());
            int tilt = "too_steep".equals(l.scenario()) ? 30 : leaning ? 90 : 0;
            if ("on_pallet".equals(l.scenario())) {
                g.setColor(new Color(160, 120, 70));
                g.fillRect(260, 470, 280, 40);
                g.setColor(new Color(200, 205, 212));
            }
            g.drawLine(330 + tilt, 80, 300, 470);
            g.drawLine(470 + tilt, 80, 500, 470);
            g.setStroke(new BasicStroke(6));
            for (int y = 130; y < 470; y += 55) {
                double f = (y - 80) / 390.0;
                g.drawLine((int) (330 + tilt - (30 + tilt) * f), y, (int) (470 + tilt + (30 - tilt) * f), y);
            }
        }
        g.setColor(new Color(255, 214, 0, 200));
        g.setFont(new Font(Font.SANS_SERIF, Font.BOLD, 72));
        g.rotate(-0.35, 400, 300);
        g.drawString("SIMULATION", 160, 330);
        g.dispose();
        try {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            ImageIO.write(img, "jpg", bos);
            return store.saveEvidence(new ByteArrayInputStream(bos.toByteArray()), "image/jpeg", "photo", "simulated",
                    l.ladderId(), "simulator", null).id();
        } catch (IOException e) {
            throw new IllegalStateException("Simulator-Foto nicht gespeichert", e);
        }
    }
}

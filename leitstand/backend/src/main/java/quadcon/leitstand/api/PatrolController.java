package quadcon.leitstand.api;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.servlet.http.HttpServletRequest;
import java.util.List;
import java.util.Map;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;
import quadcon.leitstand.patrol.PatrolService;
import quadcon.leitstand.policy.ContractValidator;
import quadcon.leitstand.robot.MockRobotGateway;
import quadcon.leitstand.robot.RobotGateway;
import quadcon.leitstand.robot.RobotStatus;
import quadcon.leitstand.store.Store;

/** Patrols and robot commands. The emergency stop has its own path and is never refused by a role. */
@RestController
public class PatrolController {

    private final PatrolService patrols;
    private final ContractValidator validator;
    private final RobotGateway robot;
    private final Store store;

    public PatrolController(PatrolService patrols, ContractValidator validator, RobotGateway robot, Store store) {
        this.patrols = patrols;
        this.validator = validator;
        this.robot = robot;
        this.store = store;
    }

    @GetMapping("/api/patrols")
    List<JsonNode> list() {
        return store.patrols();
    }

    @GetMapping("/api/patrols/preflight")
    PatrolService.Preflight preflight() {
        return patrols.preflight();
    }

    @PostMapping("/api/patrols")
    ResponseEntity<?> start(@RequestBody JsonNode body, HttpServletRequest req) {
        List<String> errors = validator.validate("PatrolRequest", body);
        if (!errors.isEmpty()) {
            return Problems.problem(400, "Ungültiger Auftrag (Bereich frei bestätigt?)", errors);
        }
        JsonNode scope = body.path("scope");
        return ResponseEntity.accepted().body(patrols.start(scope.path("kind").asText(),
                scope.path("zoneId").asText(null), scope.path("ladderId").asText(null), StateController.user(req)));
    }

    @PostMapping("/api/patrols/{id}/{action}")
    Map<String, Object> action(@PathVariable String id, @PathVariable String action, HttpServletRequest req) {
        Map<String, Object> cur = patrols.current();
        if (cur == null || !id.equals(cur.get("id"))) {
            throw new PatrolService.Refused(409, "Runde " + id + " ist nicht die aktuelle");
        }
        String user = StateController.user(req);
        return switch (action) {
            case "pause" -> patrols.pause(user);
            case "resume" -> patrols.resume(user);
            case "abort" -> patrols.abort(user);
            default -> throw new IllegalArgumentException("Aktion muss pause, resume oder abort sein");
        };
    }

    @PostMapping("/api/robot/emergency-stop")
    RobotStatus emergencyStop(HttpServletRequest req) {
        return patrols.emergencyStop(StateController.user(req));
    }

    /** Simulator only: on the real robot the emergency stop is released at the robot (/safety/reset). */
    @PostMapping("/api/robot/emergency-stop/release")
    ResponseEntity<?> release(HttpServletRequest req) {
        if (!(robot instanceof MockRobotGateway mock)) {
            return Problems.problem(409, "Notaus wird am Roboter freigegeben (/safety/reset), nicht im Leitstand", null);
        }
        mock.releaseEmergencyStop();
        store.audit(StateController.user(req), StateController.role(req), "EMERGENCY_STOP_RELEASED", null, null, "Simulator");
        return ResponseEntity.ok(robot.getStatus());
    }

    @PostMapping("/api/robot/goto-ladder/{ladderId}")
    ResponseEntity<Map<String, Object>> gotoLadder(@PathVariable String ladderId, HttpServletRequest req) {
        return ResponseEntity.accepted().body(patrols.goToLadder(ladderId, StateController.user(req)));
    }
}

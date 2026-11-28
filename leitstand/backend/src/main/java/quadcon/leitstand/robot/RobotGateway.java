package quadcon.leitstand.robot;

import java.util.List;
import java.util.function.Consumer;

/**
 * Everything the control room asks of the robot. Implementations: {@link MockRobotGateway}
 * (simulator, all data marked simulated) and {@link RosbridgeRobotGateway} (ROS 2 via rosbridge).
 * Chosen by configuration (leitstand.robot-gateway), not by code.
 */
public interface RobotGateway {

    /** A patrol: whole area, one zone or one ladder. */
    record PatrolRequest(String patrolId, String scopeKind, String zoneId, String ladderId, Pose ladderPose) {
    }

    /** One camera source. */
    record CameraSource(String id, String name, String type, boolean available, boolean simulated) {
    }

    void startPatrol(PatrolRequest request);

    void pause();

    void resume();

    void abort();

    /** Must return quickly and work even if everything else hangs. */
    void emergencyStop();

    void goToLadder(String patrolId, String ladderId, Pose pose);

    RobotStatus getStatus();

    List<CameraSource> getCameraSources();

    /** Events from the robot side (status, mission, detections, inspections). */
    void subscribe(Consumer<RobotEvent> listener);

    /** "real" or "simulated": how the data of this gateway must be labelled. */
    String source();
}

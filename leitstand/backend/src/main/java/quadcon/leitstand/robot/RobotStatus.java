package quadcon.leitstand.robot;

import java.time.OffsetDateTime;
import java.util.List;

/** What the control room knows about the robot right now. */
public record RobotStatus(
        boolean connected,
        OffsetDateTime lastHeartbeat,
        Pose pose,
        OffsetDateTime poseAt,
        Double localizationQuality,
        Double batteryPercent,
        String safetyLevel,
        boolean emergencyStopActive,
        List<Pose> plannedPath,
        String source) {
}

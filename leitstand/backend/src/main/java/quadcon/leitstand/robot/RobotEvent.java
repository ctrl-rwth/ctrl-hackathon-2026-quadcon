package quadcon.leitstand.robot;

import com.fasterxml.jackson.databind.JsonNode;

/** Something the robot side reports. Exactly one of the payload fields is set. */
public record RobotEvent(Kind kind, RobotStatus status, MissionState mission, Detected detected,
                         JsonNode inspection, String message) {

    public enum Kind { STATUS, MISSION, LADDER_DETECTED, INSPECTION_STARTED, INSPECTION_RESULT, CONNECTION_LOST,
        CONNECTION_RESTORED, ERROR }

    /** Mission progress as reported by the robot (/patrol/state). */
    public record MissionState(String patrolId, String phase, boolean paused, int laddersFound, int laddersInspected,
                               String currentLadderId, Integer etaSeconds, boolean finished, String error) {
    }

    /** A ladder seen by the detector, before it is inspected. */
    public record Detected(String trackId, Pose pose, String ladderType) {
    }

    public static RobotEvent status(RobotStatus s) {
        return new RobotEvent(Kind.STATUS, s, null, null, null, null);
    }

    public static RobotEvent mission(MissionState m) {
        return new RobotEvent(Kind.MISSION, null, m, null, null, null);
    }

    public static RobotEvent detected(Detected d) {
        return new RobotEvent(Kind.LADDER_DETECTED, null, null, d, null, null);
    }

    public static RobotEvent inspectionStarted(String trackId) {
        return new RobotEvent(Kind.INSPECTION_STARTED, null, null, null, null, trackId);
    }

    public static RobotEvent inspection(JsonNode result) {
        return new RobotEvent(Kind.INSPECTION_RESULT, null, null, null, result, null);
    }

    public static RobotEvent simple(Kind kind, String message) {
        return new RobotEvent(kind, null, null, null, null, message);
    }
}

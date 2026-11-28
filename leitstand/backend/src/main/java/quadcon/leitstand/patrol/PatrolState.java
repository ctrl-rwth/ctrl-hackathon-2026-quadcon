package quadcon.leitstand.patrol;

import java.util.EnumSet;
import java.util.Map;
import java.util.Set;

/**
 * States of a patrol and the only allowed transitions:
 * IDLE → PREFLIGHT → STARTING → RUNNING ⇄ PAUSED → RETURNING → COMPLETED,
 * any active state → ABORTED / ERROR, any state → EMERGENCY_STOPPED,
 * end states → IDLE (next patrol).
 */
public enum PatrolState {
    IDLE, PREFLIGHT, STARTING, RUNNING, PAUSED, RETURNING, COMPLETED, ABORTED, EMERGENCY_STOPPED, ERROR;

    private static final Map<PatrolState, Set<PatrolState>> NEXT = Map.of(
            IDLE, EnumSet.of(PREFLIGHT),
            PREFLIGHT, EnumSet.of(STARTING, IDLE, ABORTED, ERROR),
            STARTING, EnumSet.of(RUNNING, ABORTED, ERROR),
            RUNNING, EnumSet.of(PAUSED, RETURNING, ABORTED, ERROR),
            PAUSED, EnumSet.of(RUNNING, RETURNING, ABORTED, ERROR),
            RETURNING, EnumSet.of(COMPLETED, ABORTED, ERROR),
            COMPLETED, EnumSet.of(IDLE),
            ABORTED, EnumSet.of(IDLE),
            EMERGENCY_STOPPED, EnumSet.of(IDLE),
            ERROR, EnumSet.of(IDLE));

    public boolean canGo(PatrolState to) {
        return to == EMERGENCY_STOPPED || NEXT.get(this).contains(to);
    }

    /** A patrol in one of these states occupies the robot. */
    public boolean active() {
        return this == PREFLIGHT || this == STARTING || this == RUNNING || this == PAUSED || this == RETURNING;
    }

    public boolean ended() {
        return this == COMPLETED || this == ABORTED || this == EMERGENCY_STOPPED || this == ERROR;
    }
}

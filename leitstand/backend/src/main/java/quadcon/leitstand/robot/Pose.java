package quadcon.leitstand.robot;

/** Pose in the map frame: metres, yaw in radians (0 = +x, counter-clockwise positive). */
public record Pose(double x, double y, double yaw) {

    public double distanceTo(Pose o) {
        return Math.hypot(x - o.x, y - o.y);
    }
}

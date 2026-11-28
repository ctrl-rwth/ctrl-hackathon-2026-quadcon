package quadcon.leitstand.map;

import java.util.List;
import quadcon.leitstand.robot.Pose;

/**
 * The simulated test area (10 x 10 m hall, as in the challenge): walls, columns, pallets and six
 * ladders that cover every outcome. Used only by the simulator; real runs use the mapping team's map.
 */
public final class DemoSite {

    private DemoSite() {
    }

    public static final double RESOLUTION = 0.05;
    public static final double ORIGIN_X = -1.0;
    public static final double ORIGIN_Y = -1.0;
    public static final int SIZE_PX = 240;           // 12 m incl. margin

    /** Axis-aligned obstacle rectangle in metres. */
    public record Box(double x0, double y0, double x1, double y1, String name) {
    }

    public static final List<Box> OBSTACLES = List.of(
            new Box(-0.15, -0.15, 10.15, 0.0, "Wand Süd"),
            new Box(-0.15, 10.0, 10.15, 10.15, "Wand Nord"),
            new Box(-0.15, 0.0, 0.0, 10.0, "Wand West"),
            new Box(10.0, 0.0, 10.15, 10.0, "Wand Ost"),
            new Box(3.2, 3.2, 3.6, 3.6, "Säule"),
            new Box(6.4, 3.2, 6.8, 3.6, "Säule"),
            new Box(3.2, 6.4, 3.6, 6.8, "Säule"),
            new Box(6.4, 6.4, 6.8, 6.8, "Säule"),
            new Box(8.2, 0.6, 9.4, 1.4, "Big Bags"),
            new Box(0.6, 8.6, 1.8, 9.4, "Paletten"),
            new Box(4.6, 9.0, 5.8, 10.0, "Container"));

    /** One simulated ladder and what the simulator will report about it. */
    public record SimLadder(String trackId, String ladderId, Pose pose, String type, String scenario) {
    }

    public static final List<SimLadder> LADDERS = List.of(
            new SimLadder("T1", "LE734255", new Pose(1.2, 2.0, Math.PI / 2), "LEANING_LADDER", "ok"),
            new SimLadder("T2", "105502", new Pose(5.0, 1.4, 0.0), "STEPLADDER", "spreader_loose"),
            new SimLadder("T3", "LE582651", new Pose(8.8, 4.8, Math.PI), "LEANING_LADDER", "too_steep"),
            new SimLadder("T4", null, new Pose(8.4, 8.4, -Math.PI / 2), "STEPLADDER", "label_unreadable"),
            new SimLadder("T5", "107022", new Pose(2.4, 7.4, Math.PI / 2), "STEPLADDER", "overdue"),
            new SimLadder("T6", "LE600118", new Pose(5.2, 5.0, 0.0), "STEPLADDER", "on_pallet"));

    /** Patrol route through the free corridors (metres). */
    public static final List<Pose> ROUTE = List.of(
            new Pose(0.8, 0.8, 0), new Pose(2.2, 1.0, 0), new Pose(4.8, 0.7, 0), new Pose(7.6, 2.2, 0),
            new Pose(9.2, 3.0, 0), new Pose(9.2, 5.6, 0), new Pose(8.4, 7.4, 0), new Pose(7.4, 9.0, 0),
            new Pose(5.0, 8.0, 0), new Pose(3.0, 7.8, 0), new Pose(1.4, 6.6, 0), new Pose(1.0, 4.8, 0),
            new Pose(2.4, 2.6, 0), new Pose(5.0, 4.4, 0), new Pose(4.8, 2.4, 0), new Pose(0.8, 0.8, 0));
}

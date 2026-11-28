package quadcon.leitstand;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;
import quadcon.leitstand.map.MapTransform;
import quadcon.leitstand.patrol.PatrolState;

class MapAndStateTest {

    @Test
    void originIsTheLowerLeftCorner() {
        MapTransform t = new MapTransform(0.05, -1.0, -1.0, 0, 240, 240);
        double[] p = t.toPixel(-1.0, -1.0);
        assertEquals(0, p[0], 1e-9);
        assertEquals(240, p[1], 1e-9, "origin = bottom edge of the image");
        double[] q = t.toPixel(0, 0);
        assertEquals(20, q[0], 1e-9);
        assertEquals(220, q[1], 1e-9, "y up in metres = up in the image");
        double[] top = t.toPixel(-1.0, 11.0);
        assertEquals(0, top[1], 1e-9);
    }

    @Test
    void roundTripAlsoWithRotatedOrigin() {
        for (double yaw : new double[] {0, 0.3, -1.2, Math.PI / 2}) {
            MapTransform t = new MapTransform(0.04, 2.5, -3.0, yaw, 500, 300);
            for (double[] xy : new double[][] {{0, 0}, {3.3, 1.7}, {-2, 5}, {10, -4}}) {
                double[] px = t.toPixel(xy[0], xy[1]);
                double[] back = t.toMap(px[0], px[1]);
                assertEquals(xy[0], back[0], 1e-9);
                assertEquals(xy[1], back[1], 1e-9);
            }
        }
    }

    @Test
    void stateMachineAllowsOnlyTheContract() {
        assertTrue(PatrolState.IDLE.canGo(PatrolState.PREFLIGHT));
        assertFalse(PatrolState.IDLE.canGo(PatrolState.RUNNING), "no start without preflight");
        assertTrue(PatrolState.RUNNING.canGo(PatrolState.PAUSED));
        assertTrue(PatrolState.PAUSED.canGo(PatrolState.RUNNING));
        assertFalse(PatrolState.COMPLETED.canGo(PatrolState.RUNNING), "end state needs IDLE first");
        assertFalse(PatrolState.PAUSED.canGo(PatrolState.COMPLETED), "completed only via RETURNING");
        for (PatrolState s : PatrolState.values()) {
            assertTrue(s.canGo(PatrolState.EMERGENCY_STOPPED), "emergency stop from " + s);
        }
        assertTrue(PatrolState.RUNNING.active());
        assertFalse(PatrolState.COMPLETED.active());
    }
}

package quadcon.protocol.rules;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static quadcon.protocol.rules.TestData.CONFIG;
import static quadcon.protocol.rules.TestData.PHOTO;

import org.junit.jupiter.api.Test;
import quadcon.protocol.input.LabelData;

class IdentityTest {

    private static LabelData ids(String text, String barcode, double conf) {
        return new LabelData(true, true, conf, PHOTO, text, barcode, null, null, null, null,
                null, null, null, false, 2027, 1);
    }

    @Test
    void matchingIds() {
        var r = Identity.resolve(ids("LE 734255", "le734255", 0.9), CONFIG);
        assertEquals("LE734255", r.id());
        assertTrue(r.issues().isEmpty());
    }

    @Test
    void barcodeWinsOnMismatchWithIssue() {
        var r = Identity.resolve(ids("LE734256", "LE734255", 0.9), CONFIG);
        assertEquals("LE734255", r.id());
        assertTrue(r.issues().get(0).contains("widersprüchlich"));
    }

    @Test
    void textOnlyNeedsConfidence() {
        assertEquals("NR1", Identity.resolve(ids("Nr1", null, 0.9), CONFIG).id());
        var low = Identity.resolve(ids("Nr1", null, 0.5), CONFIG);
        assertNull(low.id());
        assertTrue(low.issues().get(0).contains("unsicher"));
    }

    @Test
    void barcodeIsTrustedWithoutVlmConfidence() {
        assertEquals("LE734255", Identity.resolve(ids(null, "LE734255", 0.1), CONFIG).id());
    }

    @Test
    void invalidAndReservedIds() {
        var bad = Identity.resolve(ids("=cmd|x", null, 0.9), CONFIG);
        assertNull(bad.id());
        assertTrue(bad.issues().get(0).contains("ungültig"));
        assertNull(Identity.resolve(ids("UNIDENTIFIED-1", null, 0.9), CONFIG).id());
        assertNull(Identity.resolve(ids("A".repeat(41), null, 0.9), CONFIG).id());
    }

    @Test
    void noLabelNoId() {
        assertNull(Identity.resolve(null, CONFIG).id());
        assertNull(Identity.resolve(ids(null, null, 0.9), CONFIG).id());
        assertNull(Identity.resolve(ids("   ", null, 0.9), CONFIG).id());
    }
}

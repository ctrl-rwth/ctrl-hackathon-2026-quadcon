package quadcon.protocol.model;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;
import org.junit.jupiter.api.Test;

class CheckItemTest {

    @Test
    void formSectionsHaveSameItemCountAsNesselerForm() {
        // Counts taken from kontrollblatt_checkliste_leitern_tritte.pdf, pages 2-3.
        assertEquals(5, CheckItem.of(Section.RAILS).size());
        assertEquals(5, CheckItem.of(Section.RUNGS).size());
        assertEquals(3, CheckItem.of(Section.SPREADER).size());
        assertEquals(5, CheckItem.of(Section.FITTINGS).size());
        assertEquals(3, CheckItem.of(Section.FEET).size());
        assertEquals(1, CheckItem.of(Section.ACCESSORIES).size());
        assertEquals(1, CheckItem.of(Section.MARKING).size());
    }

    @Test
    void phaseSplitMatchesDecisionDocument() {
        // leiterpruefung_entscheidungslogik.md 4.1: "Phase 1 = 13 Punkte, Phase 2 = 10 Punkte."
        long hard = Arrays.stream(CheckItem.values())
                .filter(i -> i.section().onForm() && i.phase() == Phase.HARD).count();
        long soft = Arrays.stream(CheckItem.values())
                .filter(i -> i.section().onForm() && i.phase() == Phase.SOFT).count();
        assertEquals(13, hard);
        assertEquals(10, soft);
    }

    @Test
    void agreedDeviationsFromDocument() {
        // Agreed with the team: overdue/empty label and placement are hard (NOT_OK).
        assertEquals(Phase.HARD, CheckItem.LABEL_VALID.phase());
        assertEquals(Phase.SOFT, CheckItem.LABEL_PRESENT.phase());
        assertEquals(Phase.HARD, CheckItem.PLACEMENT_ANGLE.phase());
        assertEquals(Phase.HARD, CheckItem.PLACEMENT_GROUND.phase());
        assertEquals(Phase.HARD, CheckItem.RAILS_NO_PATCH.phase());
        assertEquals(Phase.SOFT, CheckItem.NO_CONTAMINATION.phase());
    }

    @Test
    void numbersAreUniqueAndMatchSection() {
        Set<String> seen = new HashSet<>();
        for (CheckItem item : CheckItem.values()) {
            assertTrue(seen.add(item.number()), "duplicate number " + item.number());
            assertTrue(item.number().startsWith(item.section().code()), item.name());
        }
    }

    @Test
    void onlyDetectionItemsComeFromTheItemsList() {
        for (CheckItem item : CheckItem.values()) {
            Origin expected = switch (item.section()) {
                case LABEL -> Origin.LABEL;
                case PLACEMENT -> Origin.PLACEMENT;
                case OUT_OF_SERVICE -> Origin.TAG;
                default -> Origin.DETECTION;
            };
            assertEquals(expected, item.origin(), item.name());
        }
    }

    @Test
    void everyItemHasAGermanLabel() {
        for (CheckItem item : CheckItem.values()) {
            assertFalse(item.label().isBlank(), item.name());
        }
    }

    @Test
    void fromIdFindsKnownItems() {
        assertEquals(CheckItem.SPREADER_FUNCTION, CheckItem.fromId("SPREADER_FUNCTION").orElseThrow());
        assertEquals(CheckItem.SPREADER_FUNCTION, CheckItem.fromId(" SPREADER_FUNCTION ").orElseThrow());
    }

    @Test
    void fromIdRejectsUnknownAndNull() {
        assertTrue(CheckItem.fromId(null).isEmpty());
        assertTrue(CheckItem.fromId("").isEmpty());
        assertTrue(CheckItem.fromId("spreader_function").isEmpty()); // case-sensitive on purpose
        assertTrue(CheckItem.fromId("SPREADER").isEmpty());
        assertTrue(CheckItem.fromId("3.2").isEmpty());
    }

    @Test
    void enumParsingAcceptsNameAndGermanOnly() {
        assertEquals(LadderType.STEPLADDER, LadderType.parse("STEPLADDER").orElseThrow());
        assertEquals(LadderType.STEPLADDER, LadderType.parse(" stehleiter ").orElseThrow());
        assertEquals(Material.ALUMINIUM, Material.parse("Aluminium").orElseThrow());
        assertEquals(TreadType.STEPS, TreadType.parse("Stufen").orElseThrow());
        assertTrue(LadderType.parse("Leiter").isEmpty());
        assertTrue(LadderType.parse("").isEmpty());
        assertTrue(LadderType.parse(null).isEmpty());
        assertTrue(Material.parse("Alu").isEmpty());
    }
}

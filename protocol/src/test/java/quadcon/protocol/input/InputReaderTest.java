package quadcon.protocol.input;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.TreadType;

class InputReaderTest {

    @TempDir
    Path dir;

    private final InputReader reader = new InputReader();

    @BeforeEach
    void photos() throws IOException {
        Files.createDirectories(dir.resolve("photos"));
        Files.write(dir.resolve("photos/label.jpg"), new byte[] {1});
        Files.write(dir.resolve("photos/spreader.jpg"), new byte[] {1});
    }

    private LadderInput readJson(String json) throws IOException {
        Path file = dir.resolve("ladder.json");
        Files.writeString(file, json, StandardCharsets.UTF_8);
        return reader.read(file);
    }

    private static boolean hasIssue(LadderInput in, String fragment) {
        return in.issues().stream().anyMatch(i -> i.contains(fragment));
    }

    @Test
    void readsCompleteValidFile() throws IOException {
        LadderInput in = readJson("""
                {
                  "schema_version": 1,
                  "inspected_at": "2026-11-28T10:42:00+01:00",
                  "label": {
                    "present": true, "readable": true, "confidence": 0.9,
                    "photo": "photos/label.jpg",
                    "ladder_id": "LE734255", "ladder_id_barcode": "LE734255",
                    "manufacturer": "Layher", "ladder_type": "STEPLADDER", "material": "ALUMINIUM",
                    "tread_type": "STEPS", "rungs": 10, "length_m": 2.5, "article_number": "1043.010",
                    "inspection_grid_empty": false, "next_inspection_year": 2027, "next_inspection_month": 4
                  },
                  "detection": {"ladder_type": "Stehleiter", "ladder_type_confidence": 0.95,
                                "has_wheels": false, "has_accessories": false},
                  "placement": {"on_pallet": false, "ground_confidence": 0.9},
                  "items": [
                    {"id": "SPREADER_FUNCTION", "finding": "ok", "confidence": 0.92,
                     "remark": "gespannt", "photo": "photos/spreader.jpg"}
                  ]
                }
                """);
        assertEquals(0, in.issues().size(), in.issues().toString());
        assertEquals(2026, in.inspectedAt().getYear());
        LabelData l = in.label();
        assertEquals("LE734255", l.ladderIdText());
        assertEquals(LadderType.STEPLADDER, l.type());
        assertEquals(Material.ALUMINIUM, l.material());
        assertEquals(TreadType.STEPS, l.tread());
        assertEquals(10, l.rungs());
        assertEquals(4, l.nextMonth());
        assertEquals(dir.resolve("photos/label.jpg").toAbsolutePath().normalize(), l.photo());
        assertEquals(LadderType.STEPLADDER, in.detection().type());
        assertEquals(1, in.observations().size());
        Observation o = in.observations().get(0);
        assertEquals(CheckItem.SPREADER_FUNCTION, o.item());
        assertEquals(Finding.OK, o.finding());
        assertEquals(0.92, o.confidence());
        assertNotNull(o.photo());
    }

    @Test
    void brokenJsonGivesIssueAndEmptyInput() throws IOException {
        LadderInput in = readJson("{ \"schema_version\": 1, ");
        assertTrue(hasIssue(in, "Ungültiges JSON"), in.issues().toString());
        assertNull(in.label());
        assertTrue(in.observations().isEmpty());
    }

    @Test
    void lenientJsonIsRejected() throws IOException {
        assertTrue(hasIssue(readJson("{'schema_version': 1}"), "JSON"));
        assertTrue(hasIssue(readJson("{\"schema_version\": 1} // comment"), "JSON"));
        LadderInput trailing = readJson("{\"schema_version\": 1} {}");
        assertTrue(hasIssue(trailing, "JSON"), trailing.issues().toString());
        assertNull(trailing.label());
        assertTrue(hasIssue(readJson("{\"a\": NaN}"), "JSON"));
    }

    @Test
    void duplicateKeysAreRejected() throws IOException {
        LadderInput in = readJson("""
                {"schema_version": 1, "items": [
                  {"id": "SPREADER_FUNCTION", "finding": "DEFECT", "finding": "OK", "confidence": 0.9}
                ]}
                """);
        assertTrue(hasIssue(in, "Doppelter Schlüssel"), in.issues().toString());
        assertTrue(in.observations().isEmpty());
    }

    @Test
    void rootMustBeObject() throws IOException {
        assertTrue(hasIssue(readJson("[1,2]"), "kein Objekt"));
    }

    @Test
    void missingOrWrongSchemaVersion() throws IOException {
        assertTrue(hasIssue(readJson("{}"), "schema_version fehlt"));
        assertTrue(hasIssue(readJson("{\"schema_version\": 2}"), "nicht unterstützt"));
        assertTrue(hasIssue(readJson("{\"schema_version\": \"1\"}"), "ganze Zahl"));
    }

    @Test
    void wrongTypesBecomeNullWithIssue() throws IOException {
        LadderInput in = readJson("""
                {"schema_version": 1,
                 "label": {"readable": "yes", "confidence": "high", "next_inspection_month": 4.5,
                           "ladder_type": "Leiter"},
                 "placement": {"angle_deg": "68"}}
                """);
        assertNull(in.label().readable());
        assertNull(in.label().confidence());
        assertNull(in.label().nextMonth());
        assertNull(in.label().type());
        assertNull(in.placement().angleDeg());
        assertTrue(hasIssue(in, "label.readable"));
        assertTrue(hasIssue(in, "label.confidence"));
        assertTrue(hasIssue(in, "label.next_inspection_month"));
        assertTrue(hasIssue(in, "unbekannter Wert \"Leiter\""));
        assertTrue(hasIssue(in, "placement.angle_deg"));
    }

    @Test
    void confidenceOutsideRangeIsRejected() throws IOException {
        LadderInput in = readJson("""
                {"schema_version": 1, "items": [
                  {"id": "RAILS_DAMAGE", "finding": "OK", "confidence": 1.5}
                ]}
                """);
        assertNull(in.observations().get(0).confidence());
        assertTrue(hasIssue(in, "zwischen 0 und 1"));
    }

    @Test
    void unknownAndComputedItemIdsAreRejected() throws IOException {
        LadderInput in = readJson("""
                {"schema_version": 1, "items": [
                  {"id": "SPREADER", "finding": "OK", "confidence": 0.9},
                  {"id": "LABEL_VALID", "finding": "OK", "confidence": 0.9},
                  {"id": "PLACEMENT_ANGLE", "finding": "OK", "confidence": 0.9},
                  "not an object"
                ]}
                """);
        assertTrue(in.observations().isEmpty());
        assertTrue(hasIssue(in, "unbekannter Prüfpunkt \"SPREADER\""));
        assertTrue(hasIssue(in, "LABEL_VALID wird aus label/placement berechnet"));
        assertTrue(hasIssue(in, "PLACEMENT_ANGLE wird aus label/placement berechnet"));
        assertTrue(hasIssue(in, "items[3]"));
    }

    @Test
    void unknownFindingBecomesNull() throws IOException {
        LadderInput in = readJson("""
                {"schema_version": 1, "items": [{"id": "RAILS_DAMAGE", "finding": "FINE", "confidence": 0.9}]}
                """);
        assertNull(in.observations().get(0).finding());
        assertTrue(hasIssue(in, "unbekannter Wert \"FINE\""));
    }

    @Test
    void missingPhotoFileIsReported() throws IOException {
        LadderInput in = readJson("""
                {"schema_version": 1, "items": [
                  {"id": "RAILS_DAMAGE", "finding": "OK", "confidence": 0.9, "photo": "photos/missing.jpg"}]}
                """);
        assertNull(in.observations().get(0).photo());
        assertTrue(hasIssue(in, "Foto nicht gefunden: photos/missing.jpg"));
    }

    @Test
    void invalidDateIsReported() throws IOException {
        LadderInput in = readJson("{\"schema_version\": 1, \"inspected_at\": \"gestern\"}");
        assertNull(in.inspectedAt());
        assertTrue(hasIssue(in, "ungültiges Datum"));
    }

    @Test
    void invalidUtf8IsReported() throws IOException {
        Path file = dir.resolve("bad.json");
        Files.write(file, new byte[] {'{', '"', (byte) 0xC3, (byte) 0x28, '"', ':', '1', '}'});
        assertTrue(hasIssue(reader.read(file), "UTF-8"));
    }

    @Test
    void byteOrderMarkIsTolerated() throws IOException {
        LadderInput in = readJson("﻿{\"schema_version\": 1}");
        assertEquals(0, in.issues().size(), in.issues().toString());
    }

    @Test
    void missingFileIsReported() {
        LadderInput in = reader.read(dir.resolve("does-not-exist.json"));
        assertTrue(hasIssue(in, "nicht lesbar"));
    }

    @Test
    void controlCharactersAndLongTextsAreCleaned() throws IOException {
        String longText = "x".repeat(Fields.MAX_TEXT_LENGTH + 50);
        LadderInput in = readJson("{\"schema_version\": 1, \"items\": ["
                + "{\"id\": \"RAILS_DAMAGE\", \"finding\": \"OK\", \"confidence\": 0.9, \"remark\": \"a\\nb\"},"
                + "{\"id\": \"RAILS_WEAR\", \"finding\": \"OK\", \"confidence\": 0.9, \"remark\": \"" + longText + "\"}]}");
        assertEquals("a b", in.observations().get(0).remark());
        assertEquals(Fields.MAX_TEXT_LENGTH + 1, in.observations().get(1).remark().length());
    }
}

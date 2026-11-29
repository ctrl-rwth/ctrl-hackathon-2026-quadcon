package quadcon.protocol.input;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.Origin;
import quadcon.protocol.model.TreadType;

/**
 * Reads one ladder JSON file. Never throws and never drops a ladder:
 * whatever goes wrong becomes an issue in the returned {@link LadderInput}.
 *
 * <p>Format: see protocol/README.md and protocol/examples/.
 */
public final class InputReader {

    public static final int SCHEMA_VERSION = 1;
    private static final long MAX_FILE_BYTES = 1_000_000;

    public LadderInput read(Path file) {
        List<String> issues = new ArrayList<>();
        Path baseDir = file.toAbsolutePath().getParent();
        Fields f = new Fields(issues, baseDir);

        JsonObject root = parseFile(file, issues);
        if (root == null) {
            return new LadderInput(file, null, null, null, null, null, List.of(), issues);
        }

        Integer version = f.integer(root, "schema_version", "schema_version");
        if (version == null) {
            issues.add("schema_version fehlt");
        } else if (version != SCHEMA_VERSION) {
            issues.add("schema_version " + version + " wird nicht unterstützt (erwartet " + SCHEMA_VERSION + ")");
        }

        OffsetDateTime inspectedAt = null;
        String ts = f.text(root, "inspected_at", "inspected_at");
        if (ts != null) {
            try {
                inspectedAt = OffsetDateTime.parse(ts);
            } catch (DateTimeParseException e) {
                issues.add("Feld \"inspected_at\": ungültiges Datum \"" + ts + "\"");
            }
        }

        Path overview = f.photo(root, "photo_overview", "photo_overview");
        LabelData label = readLabel(f, f.obj(root, "label", "label"));
        DetectionData detection = readDetection(f, f.obj(root, "detection", "detection"));
        PlacementData placement = readPlacement(f, f.obj(root, "placement", "placement"));
        TagData tag = readTag(f, f.obj(root, "out_of_service_tag", "out_of_service_tag"));
        List<Observation> observations = readItems(f, f.arr(root, "items", "items"), issues);
        readPerceptionNotes(f.arr(root, "perception_notes", "perception_notes"), issues);

        return new LadderInput(file, inspectedAt, overview, label, detection, placement, tag, observations, issues);
    }

    /**
     * Doubts of the perception (e.g. "seen only twice: may not be a ladder", "label and picture
     * disagree on the type"). Each one is an input problem, so the ladder is at least PLEASE_CHECK.
     */
    private static void readPerceptionNotes(com.google.gson.JsonArray notes, List<String> issues) {
        if (notes == null) {
            return;
        }
        for (com.google.gson.JsonElement e : notes) {
            if (e.isJsonPrimitive() && e.getAsJsonPrimitive().isString() && !e.getAsString().isBlank()) {
                issues.add("Erkennung: " + e.getAsString().strip());
            } else {
                issues.add("Feld \"perception_notes\": Eintrag ist kein Text");
            }
        }
    }

    private static JsonObject parseFile(Path file, List<String> issues) {
        String text;
        try {
            if (Files.size(file) > MAX_FILE_BYTES) {
                issues.add("Datei zu groß (> 1 MB)");
                return null;
            }
            byte[] bytes = Files.readAllBytes(file);
            text = StandardCharsets.UTF_8.newDecoder()
                    .onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT)
                    .decode(java.nio.ByteBuffer.wrap(bytes))
                    .toString();
        } catch (CharacterCodingException e) {
            issues.add("Datei ist kein gültiges UTF-8");
            return null;
        } catch (IOException e) {
            issues.add("Datei nicht lesbar: " + e.getMessage());
            return null;
        }
        if (text.startsWith("﻿")) {
            text = text.substring(1); // tolerate a UTF-8 byte order mark
        }
        JsonElement root;
        try {
            root = StrictJson.parse(text);
        } catch (IllegalArgumentException e) {
            issues.add(e.getMessage());
            return null;
        }
        if (!root.isJsonObject()) {
            issues.add("JSON-Wurzel ist kein Objekt");
            return null;
        }
        return root.getAsJsonObject();
    }

    private static LabelData readLabel(Fields f, JsonObject o) {
        if (o == null) {
            return null;
        }
        return new LabelData(
                f.bool(o, "present", "label.present"),
                f.bool(o, "readable", "label.readable"),
                f.confidence(o, "confidence", "label.confidence"),
                f.photo(o, "photo", "label.photo"),
                f.text(o, "ladder_id", "label.ladder_id"),
                f.text(o, "ladder_id_barcode", "label.ladder_id_barcode"),
                f.text(o, "manufacturer", "label.manufacturer"),
                f.enumValue(o, "ladder_type", "label.ladder_type", LadderType::parse),
                f.enumValue(o, "material", "label.material", Material::parse),
                f.enumValue(o, "tread_type", "label.tread_type", TreadType::parse),
                f.integer(o, "rungs", "label.rungs"),
                f.number(o, "length_m", "label.length_m"),
                f.text(o, "article_number", "label.article_number"),
                f.bool(o, "inspection_grid_empty", "label.inspection_grid_empty"),
                f.integer(o, "next_inspection_year", "label.next_inspection_year"),
                f.integer(o, "next_inspection_month", "label.next_inspection_month"),
                f.integerList(o, "next_inspection_month_candidates", "label.next_inspection_month_candidates"),
                f.confidence(o, "ladder_id_confidence", "label.ladder_id_confidence"),
                f.confidence(o, "master_data_confidence", "label.master_data_confidence"),
                f.text(o, "master_data_source", "label.master_data_source"),
                f.text(o, "purchase_date", "label.purchase_date"));
    }

    private static DetectionData readDetection(Fields f, JsonObject o) {
        if (o == null) {
            return null;
        }
        return new DetectionData(
                f.enumValue(o, "ladder_type", "detection.ladder_type", LadderType::parse),
                f.confidence(o, "ladder_type_confidence", "detection.ladder_type_confidence"),
                f.enumValue(o, "material", "detection.material", Material::parse),
                f.confidence(o, "material_confidence", "detection.material_confidence"),
                f.enumValue(o, "tread_type", "detection.tread_type", TreadType::parse),
                f.confidence(o, "tread_type_confidence", "detection.tread_type_confidence"),
                f.bool(o, "has_wheels", "detection.has_wheels"),
                f.bool(o, "has_accessories", "detection.has_accessories"));
    }

    private static PlacementData readPlacement(Fields f, JsonObject o) {
        if (o == null) {
            return null;
        }
        return new PlacementData(
                f.number(o, "angle_deg", "placement.angle_deg"),
                f.number(o, "angle_sigma_deg", "placement.angle_sigma_deg"),
                f.bool(o, "on_pallet", "placement.on_pallet"),
                f.confidence(o, "ground_confidence", "placement.ground_confidence"),
                f.photo(o, "photo", "placement.photo"));
    }

    private static TagData readTag(Fields f, JsonObject o) {
        if (o == null) {
            return null;
        }
        return new TagData(
                f.confidence(o, "confidence", "out_of_service_tag.confidence"),
                f.photo(o, "photo", "out_of_service_tag.photo"));
    }

    private static List<Observation> readItems(Fields f, JsonArray arr, List<String> issues) {
        List<Observation> result = new ArrayList<>();
        if (arr == null) {
            return result;
        }
        for (int i = 0; i < arr.size(); i++) {
            String path = "items[" + i + "]";
            JsonElement e = arr.get(i);
            if (!e.isJsonObject()) {
                issues.add("Feld \"" + path + "\": Objekt erwartet");
                continue;
            }
            JsonObject o = e.getAsJsonObject();
            String id = f.text(o, "id", path + ".id");
            Optional<CheckItem> item = CheckItem.fromId(id);
            if (item.isEmpty()) {
                issues.add("Feld \"" + path + ".id\": unbekannter Prüfpunkt \"" + id + "\"");
                continue;
            }
            if (item.get().origin() != Origin.DETECTION) {
                issues.add("Feld \"" + path + ".id\": " + id
                        + " wird aus label/placement berechnet und nicht aus items übernommen");
                continue;
            }
            Finding finding = f.enumValue(o, "finding", path + ".finding", Finding::parse);
            Double confidence = f.confidence(o, "confidence", path + ".confidence");
            String remark = f.text(o, "remark", path + ".remark");
            Path photo = f.photo(o, "photo", path + ".photo");
            result.add(new Observation(item.get(), finding, confidence, remark, photo));
        }
        return result;
    }
}

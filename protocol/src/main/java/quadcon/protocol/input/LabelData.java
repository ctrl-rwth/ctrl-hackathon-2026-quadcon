package quadcon.protocol.input;

import java.nio.file.Path;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;
import quadcon.protocol.model.TreadType;

/**
 * The "label" block: what the VLM (and the barcode reader) read on the inspection label.
 * Every field is null if missing or invalid.
 *
 * @param present          label found on the ladder at all
 * @param readable         label could be read
 * @param confidence       overall confidence of the label reading, 0..1
 * @param ladderIdText     unique ladder ID as read by the VLM (e.g. "LE734255")
 * @param ladderIdBarcode  the same ID decoded from the barcode (deterministic)
 * @param gridEmpty        inspection grid has no marking at all
 * @param nextYear         year of next inspection (2- or 4-digit as read)
 * @param nextMonth        month of next inspection, 1..12
 * @param nextMonthCandidates all months that show a mark in the grid row (empty if not given);
 *                         more than one means the marking is ambiguous
 * @param ladderIdConfidence confidence of the ID text alone, 0..1; null = use {@code confidence}
 * @param masterDataConfidence confidence of type, material, steps, length, manufacturer and article
 *                         number (e.g. confirmed by the manufacturer catalog); null = use {@code confidence}
 * @param masterDataSource "catalog" (confirmed by the manufacturer catalog) or "label" (every reading
 *                         agreed, no catalog entry); null if not trusted
 * @param purchaseDate     "Kaufdatum" as written on the label, YYYY-MM-DD; null if not read
 */
public record LabelData(
        Boolean present,
        Boolean readable,
        Double confidence,
        Path photo,
        String ladderIdText,
        String ladderIdBarcode,
        String manufacturer,
        LadderType type,
        Material material,
        TreadType tread,
        Integer rungs,
        Double lengthM,
        String articleNumber,
        Boolean gridEmpty,
        Integer nextYear,
        Integer nextMonth,
        java.util.List<Integer> nextMonthCandidates,
        Double ladderIdConfidence,
        Double masterDataConfidence,
        String masterDataSource,
        String purchaseDate) {

    public LabelData {
        nextMonthCandidates = nextMonthCandidates == null ? java.util.List.of() : java.util.List.copyOf(nextMonthCandidates);
    }

    /** Without source of the master data and purchase date. */
    public LabelData(Boolean present, Boolean readable, Double confidence, Path photo, String ladderIdText,
                     String ladderIdBarcode, String manufacturer, LadderType type, Material material,
                     TreadType tread, Integer rungs, Double lengthM, String articleNumber, Boolean gridEmpty,
                     Integer nextYear, Integer nextMonth, java.util.List<Integer> nextMonthCandidates,
                     Double ladderIdConfidence, Double masterDataConfidence) {
        this(present, readable, confidence, photo, ladderIdText, ladderIdBarcode, manufacturer, type, material,
                tread, rungs, lengthM, articleNumber, gridEmpty, nextYear, nextMonth, nextMonthCandidates,
                ladderIdConfidence, masterDataConfidence, null, null);
    }

    /** Without separate master data confidence. */
    public LabelData(Boolean present, Boolean readable, Double confidence, Path photo, String ladderIdText,
                     String ladderIdBarcode, String manufacturer, LadderType type, Material material,
                     TreadType tread, Integer rungs, Double lengthM, String articleNumber, Boolean gridEmpty,
                     Integer nextYear, Integer nextMonth, java.util.List<Integer> nextMonthCandidates,
                     Double ladderIdConfidence) {
        this(present, readable, confidence, photo, ladderIdText, ladderIdBarcode, manufacturer, type, material,
                tread, rungs, lengthM, articleNumber, gridEmpty, nextYear, nextMonth, nextMonthCandidates,
                ladderIdConfidence, null, null, null);
    }

    /** Without separate ID confidence. */
    public LabelData(Boolean present, Boolean readable, Double confidence, Path photo, String ladderIdText,
                     String ladderIdBarcode, String manufacturer, LadderType type, Material material,
                     TreadType tread, Integer rungs, Double lengthM, String articleNumber, Boolean gridEmpty,
                     Integer nextYear, Integer nextMonth, java.util.List<Integer> nextMonthCandidates) {
        this(present, readable, confidence, photo, ladderIdText, ladderIdBarcode, manufacturer, type, material,
                tread, rungs, lengthM, articleNumber, gridEmpty, nextYear, nextMonth, nextMonthCandidates, null, null);
    }

    /** Confidence that counts for type, material, steps, length, manufacturer and article number. */
    public Double masterConfidence() {
        return masterDataConfidence != null ? masterDataConfidence : confidence;
    }

    /** Confidence that counts for the ID text: its own if given, else the label confidence. */
    public Double idConfidence() {
        return ladderIdConfidence != null ? ladderIdConfidence : confidence;
    }

    /** Without month candidates. */
    public LabelData(Boolean present, Boolean readable, Double confidence, Path photo, String ladderIdText,
                     String ladderIdBarcode, String manufacturer, LadderType type, Material material,
                     TreadType tread, Integer rungs, Double lengthM, String articleNumber, Boolean gridEmpty,
                     Integer nextYear, Integer nextMonth) {
        this(present, readable, confidence, photo, ladderIdText, ladderIdBarcode, manufacturer, type, material,
                tread, rungs, lengthM, articleNumber, gridEmpty, nextYear, nextMonth, java.util.List.of(), null, null);
    }
}

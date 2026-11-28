package quadcon.protocol.rules;

import quadcon.protocol.input.TagData;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.Status;

/**
 * Item A1: is the ladder already tagged "do not use"?
 *
 * <p>The tag detector (Judy's YOLO model, DinoVLM/models/best.pt, run by ssp/tag_detector.py)
 * gives one number: the highest score of a tag box on the ladder's photos.
 * <pre>
 *   no block, or no valid score     -> NOT_CHECKED  (nobody looked)
 *   score >= TAG_MIN_CONFIDENCE     -> DEFECT       (hard: NOT_OK, damage check skipped)
 *   score >= TAG_HINT_CONFIDENCE    -> NOT_CHECKED  (maybe a tag: a person has to look)
 *   lower, with a photo             -> OK           (no tag on the photos)
 *   lower, without a photo          -> NOT_CHECKED  (no evidence)
 * </pre>
 * Fails when the tag hangs on the side the camera did not see: then A1 is OK and the ladder is
 * inspected like any other, so a missed tag never skips a check.
 */
public final class TagRules {

    /** Judy's threshold for "tag detected" (DinoVLM/main.py). ssp/tag_detector.py uses the same. CONFIRM */
    public static final double TAG_MIN_CONFIDENCE = 0.60;
    /**
     * Below this a box is ignored. Measured 28 Nov on nesseler photos without any tag: on the whole
     * photo red things beside the ladder scored up to 0.42 (wooden blocks), on the ladder crop that
     * ssp/tag_detector.py actually uses the highest was 0.18 (red spreader strap, ladder_07), others
     * 0.0. No photo with a real tag was available, so the gap above 0.25 is not measured. CONFIRM
     */
    public static final double TAG_HINT_CONFIDENCE = 0.25;

    static final String TAG_FOUND = "„Nicht benutzen“-Schild erkannt: Leiter bereits außer Betrieb";
    static final String SKIPPED = "entfällt: Leiter bereits mit „Nicht benutzen“ gekennzeichnet";

    private TagRules() {
    }

    public static ItemResult evaluate(TagData tag) {
        CheckItem item = CheckItem.OUT_OF_SERVICE_TAG;
        if (tag == null) {
            return ItemResult.notChecked(item, "nicht geprüft (Schild-Erkennung nicht gelaufen)");
        }
        Double c = tag.confidence();
        if (c == null) {
            return new ItemResult(item, Status.NOT_CHECKED, null, "Konfidenz fehlt oder ungültig", tag.photo());
        }
        if (c >= TAG_MIN_CONFIDENCE) {
            return new ItemResult(item, Status.DEFECT, c, TAG_FOUND, tag.photo());
        }
        if (c >= TAG_HINT_CONFIDENCE) {
            return new ItemResult(item, Status.NOT_CHECKED, c,
                    "mögliches „Nicht benutzen“-Schild (" + Fmt.conf(c) + " < " + Fmt.conf(TAG_MIN_CONFIDENCE)
                            + "), bitte ansehen", tag.photo());
        }
        if (tag.photo() == null) {
            return ItemResult.notChecked(item, "kein Foto als Nachweis");
        }
        // The score is that of the strongest box, not a confidence that there is no tag: not reported as one.
        return new ItemResult(item, Status.OK, null,
                "kein Schild erkannt (stärkster Treffer " + Fmt.conf(c) + ")", tag.photo());
    }

    /** True if the ladder is tagged "do not use" (A1 is a defect). */
    public static boolean outOfService(ItemResult a1) {
        return a1.item() == CheckItem.OUT_OF_SERVICE_TAG && a1.status() == Status.DEFECT;
    }
}

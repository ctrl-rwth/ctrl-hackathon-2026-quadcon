package quadcon.protocol.output;

import java.util.EnumMap;
import java.util.Map;
import quadcon.protocol.model.CheckItem;
import quadcon.protocol.model.LadderType;
import quadcon.protocol.model.Material;

/**
 * Coordinates on templates/kontrollblatt_leitern.pdf, measured with PDFBox text positions.
 * All y values are text baselines measured from the TOP of the page (as PDFBox reports them);
 * {@link PdfFormWriter} converts them. FormLayoutTest checks every row against the template text.
 */
final class FormLayout {

    static final float PAGE1_HEIGHT = 841.68f;
    static final float TABLE_PAGE_HEIGHT = 595.2f;

    // Page 1: value column and the check circles
    static final float P1_VALUE_X = 270f;
    static final float P1_NEXT_INSPECTION_X = 356f;
    static final float P1_CIRCLE_LEFT_X = 352.5f;
    static final float P1_CIRCLE_RIGHT_X = 459.5f;
    static final float P1_INVENTORY_Y = 385.5f;
    static final float P1_LOCATION_Y = 400.0f;
    static final float P1_RUNGS_Y = 530.7f;
    static final float P1_LENGTH_Y = 545.3f;
    static final float P1_MANUFACTURER_Y = 559.8f;
    static final float P1_ARTICLE_Y = 574.3f;
    static final float P1_PURCHASE_Y = 588.8f;
    static final float P1_RETIREMENT_Y = 603.3f;
    /** Small box right of the label "Nächste Prüfung" (x 180..265). */
    static final float P1_NEXT_INSPECTION_LEFT_X = 184f;
    static final float P1_INSPECTOR_Y = 617.7f;
    static final float P1_NEXT_INSPECTION_Y = 646.9f;
    static final float P1_BANNER_Y = 720f;
    /** Free right half of the "Sonstige" row and of the "Holz" row: where "not recognised" is written. */
    static final float P1_UNKNOWN_X = 372f;
    static final float P1_TYPE_UNKNOWN_Y = 472.6f;
    static final float P1_MATERIAL_UNKNOWN_Y = 516.2f;

    /** Distance from text baseline up to the vertical centre of its row. */
    static final float ROW_CENTER_OFFSET = 3.65f;

    // Pages 2-3: column "1. Prüfung". The boxes sit 3 pt further right on page 3
    // (widget rectangles: page 2 x=389.9..404.9, page 3 x=392.9..407.9).
    static final float COL1_TEXT_X = 366.5f;

    /** @param pageIndex 1 (page 2) or 2 (page 3) */
    static float boxCenterX(int pageIndex) {
        return pageIndex == 1 ? 397.4f : 400.4f;
    }

    /** x for the confidence, right of the box. */
    static float confX(int pageIndex) {
        return pageIndex == 1 ? 406.5f : 409.5f;
    }
    /** Above the n.core logo (which sits at about 120-140 from the top). */
    static final float P3_BANNER_Y = 100f;

    /** "7. Kennzeichnung" is the only section heading with a white (fillable) row. */
    static final float P3_MARKING_HEADING_Y = 213.3f;

    // Page 3, section 8
    static final float P3_RESULT_OK_Y = 256.9f;
    static final float P3_RESULT_REPAIR_Y = 271.4f;
    static final float P3_RESULT_DISCARD_Y = 285.9f;
    static final float P3_REMARKS_Y = 300.4f;
    static final float P3_NEXT_INSPECTION_Y = 315.0f;
    static final float P3_DATE_Y = 329.5f;

    /** Item rows on the form: page index (1 or 2) and baseline. Items Z*, S* are not on the form. */
    record Row(int page, float y) {
    }

    static final Map<CheckItem, Row> ROWS = new EnumMap<>(CheckItem.class);

    static {
        ROWS.put(CheckItem.RAILS_DEFORMATION, new Row(1, 141.4f));
        ROWS.put(CheckItem.RAILS_DAMAGE, new Row(1, 155.9f));
        ROWS.put(CheckItem.RAILS_SHARP_EDGES, new Row(1, 170.4f));
        ROWS.put(CheckItem.RAILS_WEAR, new Row(1, 184.9f));
        ROWS.put(CheckItem.RAILS_WOOD_PROTECTION, new Row(1, 199.5f));
        ROWS.put(CheckItem.RUNGS_DEFORMATION, new Row(1, 228.5f));
        ROWS.put(CheckItem.RUNGS_DAMAGE, new Row(1, 243.1f));
        ROWS.put(CheckItem.RUNGS_SHARP_EDGES, new Row(1, 257.6f));
        ROWS.put(CheckItem.RUNGS_RAIL_JOINT, new Row(1, 279.2f)); // two-line row 272.0 / 286.5
        ROWS.put(CheckItem.RUNGS_WEAR, new Row(1, 301.1f));
        ROWS.put(CheckItem.SPREADER_COMPLETE, new Row(1, 330.2f));
        ROWS.put(CheckItem.SPREADER_FUNCTION, new Row(1, 344.7f));
        ROWS.put(CheckItem.SPREADER_DAMAGE, new Row(1, 359.2f));
        ROWS.put(CheckItem.FITTINGS_DAMAGE_CORROSION, new Row(1, 388.3f));
        ROWS.put(CheckItem.FITTINGS_COMPLETE, new Row(1, 402.8f));
        ROWS.put(CheckItem.FITTINGS_FUNCTION, new Row(1, 417.3f));
        ROWS.put(CheckItem.FITTINGS_WEAR, new Row(1, 431.9f));
        ROWS.put(CheckItem.FITTINGS_LUBRICATION, new Row(1, 446.4f));
        ROWS.put(CheckItem.FEET_COMPLETE, new Row(1, 475.4f));
        ROWS.put(CheckItem.FEET_WEAR_DAMAGE, new Row(1, 489.9f));
        ROWS.put(CheckItem.FEET_FUNCTION, new Row(1, 504.5f));
        ROWS.put(CheckItem.ACCESSORIES_COMPLETE, new Row(2, 198.7f));
        ROWS.put(CheckItem.MARKING_INSTRUCTIONS, new Row(2, 227.8f));
    }

    /** Circle for a ladder type on page 1: x and baseline of the label in the same row. */
    record Circle(float x, float y) {
    }

    static Circle circle(LadderType t) {
        return switch (t) {
            case LEANING_LADDER -> new Circle(P1_CIRCLE_LEFT_X, 414.5f);
            case MULTIPURPOSE_LADDER -> new Circle(P1_CIRCLE_RIGHT_X, 414.5f);
            case EXTENSION_LADDER -> new Circle(P1_CIRCLE_LEFT_X, 429.1f);
            case PLATFORM_LADDER -> new Circle(P1_CIRCLE_RIGHT_X, 429.1f);
            case ROPE_LADDER -> new Circle(P1_CIRCLE_LEFT_X, 443.6f);
            case SECTION_LADDER -> new Circle(P1_CIRCLE_RIGHT_X, 443.6f);
            case STEPLADDER -> new Circle(P1_CIRCLE_LEFT_X, 458.1f);
            case STEP_STOOL -> new Circle(P1_CIRCLE_RIGHT_X, 458.1f);
            case OTHER -> new Circle(P1_CIRCLE_LEFT_X, 472.6f);
        };
    }

    static Circle circle(Material m) {
        return switch (m) {
            case ALUMINIUM -> new Circle(P1_CIRCLE_LEFT_X, 487.1f);
            case STEEL -> new Circle(P1_CIRCLE_RIGHT_X, 487.1f);
            case PLASTIC -> new Circle(P1_CIRCLE_LEFT_X, 501.7f);
            case STAINLESS_STEEL -> new Circle(P1_CIRCLE_RIGHT_X, 501.7f);
            case WOOD -> new Circle(P1_CIRCLE_LEFT_X, 516.2f);
        };
    }

    private FormLayout() {
    }
}

package quadcon.protocol.rules;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;
import quadcon.protocol.input.LabelData;

/**
 * Unique ladder ID from the label (team decision: ID on the label, not map position).
 * The barcode is deterministic and wins over the VLM text. A mismatch is reported.
 * Ladders without a readable ID get "UNIDENTIFIED-n" in {@link ProtocolRun}.
 */
public final class Identity {

    public static final String UNIDENTIFIED_PREFIX = "UNIDENTIFIED-";
    private static final Pattern VALID_ID = Pattern.compile("[A-Z0-9][A-Z0-9._/-]{0,39}");

    private Identity() {
    }

    /** @param id the resolved ID, or null if none could be read */
    public record Result(String id, List<String> issues) {
    }

    public static Result resolve(LabelData label, Config config) {
        List<String> issues = new ArrayList<>();
        if (label == null) {
            return new Result(null, issues);
        }
        String barcode = normalize(label.ladderIdBarcode(), "Barcode", issues);
        String text = normalize(label.ladderIdText(), "Plakettentext", issues);
        if (text != null && !config.confident(label.idConfidence())) {
            issues.add("Leiter-ID " + text + " nur unsicher gelesen, nicht verwendet");
            text = null;
        }
        if (barcode != null && text != null && !barcode.equals(text)) {
            issues.add("Leiter-ID widersprüchlich: Barcode " + barcode + ", Text " + text);
        }
        String id = barcode != null ? barcode : text;
        if (id != null && id.startsWith(UNIDENTIFIED_PREFIX)) {
            issues.add("Leiter-ID " + id + " kollidiert mit reservierten IDs");
            id = null;
        }
        return new Result(id, issues);
    }

    /** Upper case, whitespace removed. Invalid IDs return null and add an issue. */
    static String normalize(String raw, String source, List<String> issues) {
        if (raw == null) {
            return null;
        }
        String s = raw.replaceAll("\\s+", "").toUpperCase(Locale.ROOT);
        if (s.isEmpty()) {
            return null;
        }
        if (!VALID_ID.matcher(s).matches()) {
            issues.add("Leiter-ID aus " + source + " ungültig: \"" + raw + "\"");
            return null;
        }
        return s;
    }
}

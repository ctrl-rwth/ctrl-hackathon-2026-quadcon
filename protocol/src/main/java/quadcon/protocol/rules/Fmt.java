package quadcon.protocol.rules;

import java.util.Locale;

/** German number formatting for remarks and output (decimal comma). */
public final class Fmt {

    private Fmt() {
    }

    public static String conf(Double c) {
        return c == null ? "" : String.format(Locale.GERMANY, "%.2f", c);
    }

    public static String deg(double d) {
        return String.format(Locale.GERMANY, "%.1f°", d);
    }

    public static String num(Double d) {
        return d == null ? "" : String.format(Locale.GERMANY, "%.2f", d);
    }
}

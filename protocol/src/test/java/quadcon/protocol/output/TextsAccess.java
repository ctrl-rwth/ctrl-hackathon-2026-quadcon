package quadcon.protocol.output;

import quadcon.protocol.rules.LadderResult;

/** Lets rule tests read the verdict text. */
public final class TextsAccess {
    private TextsAccess() {
    }

    public static String verdict(LadderResult r) {
        return Texts.verdict(r);
    }
}

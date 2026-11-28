package quadcon.protocol.model;

/**
 * Result of a single check item.
 *
 * <p>Safety rule: anything that was not positively verified is NOT_CHECKED, never OK.
 */
public enum Status {
    /** Item was checked and found in order. */
    OK,
    /** Item was checked and a defect was found. */
    DEFECT,
    /** Item was not checked, or the result is uncertain / missing / invalid. */
    NOT_CHECKED,
    /** Item does not exist on this ladder type (e.g. spreader on a leaning ladder). */
    NOT_APPLICABLE
}

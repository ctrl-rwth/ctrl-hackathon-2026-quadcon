package quadcon.protocol.model;

/**
 * Overall result for one ladder.
 *
 * <p>Mapping to section 8 of the nesseler form:
 * OK = "Leiter i. O. und verwendungsfaehig", NOT_OK = "Leiter sofort aussondern",
 * PLEASE_CHECK = no box ticked, remark "bitte pruefen".
 */
public enum Verdict {
    OK,
    NOT_OK,
    PLEASE_CHECK
}

package quadcon.protocol.model;

/** Where the result of an item comes from. */
public enum Origin {
    /** Delivered by the ML detection in the "items" list of the input JSON. */
    DETECTION,
    /** Computed by us from the "label" block (VLM + barcode). */
    LABEL,
    /** Computed by us from the "placement" block (angle, pallet). */
    PLACEMENT,
    /** Computed by us from the "out_of_service_tag" block (detector for the "do not use" tag). */
    TAG
}

package quadcon.protocol.label;

import java.io.IOException;

/** Sends one chat-completions request body and returns the response body. Fakeable in tests. */
public interface VlmClient {

    String complete(String requestJson) throws IOException;
}

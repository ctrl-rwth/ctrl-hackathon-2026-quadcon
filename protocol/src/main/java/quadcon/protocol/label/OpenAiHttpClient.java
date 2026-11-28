package quadcon.protocol.label;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;

/**
 * OpenAI chat completions over plain HTTPS. The API key is only sent in the header and never
 * appears in exceptions (OpenAI error messages can contain a masked key, so we only keep type/code).
 */
public final class OpenAiHttpClient implements VlmClient {

    private static final URI ENDPOINT = URI.create("https://api.openai.com/v1/chat/completions");

    private final String apiKey;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(15)).build();

    public OpenAiHttpClient(String apiKey) {
        this.apiKey = apiKey;
    }

    @Override
    public String complete(String requestJson) throws IOException {
        HttpRequest req = HttpRequest.newBuilder(ENDPOINT)
                .timeout(Duration.ofSeconds(120))
                .header("Authorization", "Bearer " + apiKey)
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(requestJson, StandardCharsets.UTF_8))
                .build();
        for (int attempt = 1; ; attempt++) {
            HttpResponse<String> res;
            try {
                res = http.send(req, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IOException("abgebrochen");
            } catch (IOException e) {
                if (attempt < 2) {
                    continue;
                }
                throw new IOException("Netzwerkfehler (" + e.getClass().getSimpleName() + ")");
            }
            int status = res.statusCode();
            if (status == 200) {
                return res.body();
            }
            if ((status == 429 || status >= 500) && attempt < 2) {
                sleep(3000);
                continue;
            }
            throw new IOException("OpenAI antwortet " + status + " " + errorType(res.body()));
        }
    }

    /** Only type/code of the error, never the message text. */
    static String errorType(String body) {
        try {
            JsonObject err = JsonParser.parseString(body).getAsJsonObject().getAsJsonObject("error");
            String type = err.has("type") && !err.get("type").isJsonNull() ? err.get("type").getAsString() : "";
            String code = err.has("code") && !err.get("code").isJsonNull() ? err.get("code").getAsString() : "";
            return (type + " " + code).strip();
        } catch (RuntimeException e) {
            return "";
        }
    }

    private static void sleep(long ms) throws IOException {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IOException("abgebrochen");
        }
    }
}

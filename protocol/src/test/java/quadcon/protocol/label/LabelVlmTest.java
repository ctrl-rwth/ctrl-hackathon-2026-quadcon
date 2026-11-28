package quadcon.protocol.label;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.IOException;
import org.junit.jupiter.api.Test;

class LabelVlmTest {

    @Test
    void requestHasImageModelAndStrictSchema() {
        String req = LabelVlm.request("gpt-test", java.util.List.of(
                new LabelVlm.Image(new byte[] {1, 2, 3}, "image/jpeg"),
                new LabelVlm.Image(new byte[] {4}, "image/png")));
        JsonObject root = JsonParser.parseString(req).getAsJsonObject();
        assertEquals("gpt-test", root.get("model").getAsString());
        assertFalse(root.has("temperature"), "some models reject temperature");
        var user = root.getAsJsonArray("messages").get(1).getAsJsonObject();
        var content = user.getAsJsonArray("content");
        assertEquals(3, content.size(), "text + 2 images");
        var image = content.get(1).getAsJsonObject().getAsJsonObject("image_url");
        assertEquals("data:image/jpeg;base64,AQID", image.get("url").getAsString());
        assertEquals("high", image.get("detail").getAsString());
        assertEquals("data:image/png;base64,BA==",
                content.get(2).getAsJsonObject().getAsJsonObject("image_url").get("url").getAsString());
        // transcription first, decision later
        assertEquals("label_text", LabelVlm.KEYS.get(0));
        assertEquals("inspection_marking", LabelVlm.KEYS.get(1));

        var format = root.getAsJsonObject("response_format");
        assertEquals("json_schema", format.get("type").getAsString());
        var js = format.getAsJsonObject("json_schema");
        assertTrue(js.get("strict").getAsBoolean());
        var schema = js.getAsJsonObject("schema");
        assertFalse(schema.get("additionalProperties").getAsBoolean());
        assertEquals(LabelVlm.KEYS.size(), schema.getAsJsonArray("required").size());
        assertEquals(LabelVlm.KEYS.size(), schema.getAsJsonObject("properties").size());
    }

    /** Regression: the model copied "LE734255" from the prompt and invented "LE734257". */
    @Test
    void promptContainsNoConcreteExampleValues() {
        String all = LabelVlm.SYSTEM + LabelVlm.INSTRUCTIONS + LabelVlm.LOCATE_INSTRUCTIONS;
        assertFalse(all.matches("(?s).*[A-Z]{2}\\d{4,}.*"), "no serial-number-like examples");
        assertFalse(all.matches("(?s).*\\d{4}\\.\\d{3}.*"), "no article-number-like examples");
        assertFalse(all.matches("(?s).*\\d{6,}.*"), "no long digit sequences");
        assertTrue(all.contains("Never copy example values"));
    }

    @Test
    void promptWarnsAboutFactorySticker() {
        assertTrue(LabelVlm.INSTRUCTIONS.contains("Endkontrolle"));
        assertTrue(LabelVlm.INSTRUCTIONS.contains("NOT the next periodic"));
        assertTrue(LabelVlm.SYSTEM.contains("return null"));
    }

    @Test
    void parsesAnswerAndUsage() throws IOException {
        var r = LabelVlm.parse(LabelTestData.response(LabelTestData.answer()));
        assertEquals("LE734255", r.answer().get("ladder_id").getAsString());
        assertEquals(1200, r.inputTokens());
        assertEquals(150, r.outputTokens());
    }

    @Test
    void refusalTruncationAndGarbageAreErrors() {
        JsonObject refusal = JsonParser.parseString(LabelTestData.response(LabelTestData.answer())).getAsJsonObject();
        refusal.getAsJsonArray("choices").get(0).getAsJsonObject().getAsJsonObject("message")
                .addProperty("refusal", "no");
        assertThrows(IOException.class, () -> LabelVlm.parse(refusal.toString()));

        JsonObject cut = JsonParser.parseString(LabelTestData.response(LabelTestData.answer())).getAsJsonObject();
        cut.getAsJsonArray("choices").get(0).getAsJsonObject().addProperty("finish_reason", "length");
        assertThrows(IOException.class, () -> LabelVlm.parse(cut.toString()));

        JsonObject partial = LabelTestData.answer();
        partial.remove("ladder_id");
        assertThrows(IOException.class, () -> LabelVlm.parse(LabelTestData.response(partial)));

        assertThrows(IOException.class, () -> LabelVlm.parse("not json"));
        assertThrows(IOException.class, () -> LabelVlm.parse("{\"choices\": []}"));
    }

    @Test
    void boxValidation() {
        assertTrue(LabelVlm.box(JsonParser.parseString("[0.1, 0.2, 0.5, 0.6]")) != null);
        double[] clamped = LabelVlm.box(JsonParser.parseString("[-0.02, 0.0, 1.03, 1.0]"));
        assertEquals(0.0, clamped[0]);
        assertEquals(1.0, clamped[2]);
        assertEquals(null, LabelVlm.box(JsonParser.parseString("[0.5, 0.2, 0.1, 0.6]")), "x1 < x0");
        assertEquals(null, LabelVlm.box(JsonParser.parseString("[0.1, 0.2, 0.5]")), "3 values");
        assertEquals(null, LabelVlm.box(JsonParser.parseString("[0.1, 0.2, 5, 0.6]")), "out of range");
        assertEquals(null, LabelVlm.box(JsonParser.parseString("null")));
        assertEquals(null, LabelVlm.box(null));
    }

    @Test
    void locateRequestAndParsing() throws IOException {
        String req = LabelVlm.locateRequest("m", new LabelVlm.Image(new byte[] {1}, "image/jpeg"));
        JsonObject root = JsonParser.parseString(req).getAsJsonObject();
        var schema = root.getAsJsonObject("response_format").getAsJsonObject("json_schema").getAsJsonObject("schema");
        assertEquals(3, schema.getAsJsonArray("required").size());
        var client = new LabelTestData.FakeClient().add(LabelTestData.response(
                LabelTestData.regions(new double[] {0.1, 0.1, 0.4, 0.3}, null)));
        LabelVlm.Regions r = new LabelVlm(client, "m").locate(new LabelVlm.Image(new byte[] {1}, "image/jpeg"));
        assertEquals(0.4, r.typeLabel()[2]);
        assertEquals(null, r.inspection());
        assertEquals(1200, r.inputTokens());
    }

    @Test
    void errorTypeNeverContainsMessage() {
        String body = "{\"error\":{\"message\":\"Incorrect API key provided: sk-proj-****abcd\","
                + "\"type\":\"invalid_request_error\",\"code\":\"invalid_api_key\"}}";
        String t = OpenAiHttpClient.errorType(body);
        assertEquals("invalid_request_error invalid_api_key", t);
        assertFalse(t.contains("sk-"));
        assertEquals("", OpenAiHttpClient.errorType("garbage"));
    }
}

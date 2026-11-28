package quadcon.leitstand.policy;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.fasterxml.jackson.dataformat.yaml.YAMLFactory;
import com.networknt.schema.JsonSchema;
import com.networknt.schema.JsonSchemaFactory;
import com.networknt.schema.SpecVersion;
import com.networknt.schema.ValidationMessage;
import java.io.IOException;
import java.io.InputStream;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.stereotype.Component;

/**
 * Validates request bodies against the schemas of leitstand/api/openapi.yaml (copied into the jar
 * as contract/openapi.yaml). The contract file is the only definition: no second schema in code.
 */
@Component
public class ContractValidator {

    private final JsonNode spec;
    private final Map<String, JsonSchema> schemas = new ConcurrentHashMap<>();
    private final JsonSchemaFactory factory = JsonSchemaFactory.getInstance(SpecVersion.VersionFlag.V202012);

    public ContractValidator() throws IOException {
        try (InputStream in = ContractValidator.class.getResourceAsStream("/contract/openapi.yaml")) {
            if (in == null) {
                throw new IOException("contract/openapi.yaml fehlt im Programm");
            }
            spec = new ObjectMapper(new YAMLFactory()).readTree(in);
        }
    }

    /** @return error messages, empty if valid */
    public List<String> validate(String schemaName, JsonNode body) {
        JsonSchema schema = schemas.computeIfAbsent(schemaName, this::load);
        return schema.validate(body).stream().map(ValidationMessage::getMessage).sorted().toList();
    }

    private JsonSchema load(String name) {
        if (!spec.path("components").path("schemas").has(name)) {
            throw new IllegalArgumentException("Schema fehlt im Vertrag: " + name);
        }
        ObjectNode root = spec.deepCopy();
        root.put("$schema", "https://json-schema.org/draft/2020-12/schema");
        root.put("$ref", "#/components/schemas/" + name);
        return factory.getSchema(root);
    }
}

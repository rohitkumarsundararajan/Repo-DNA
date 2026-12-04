package com.repodna.api.section;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.networknt.schema.JsonSchema;
import com.networknt.schema.JsonSchemaFactory;
import com.networknt.schema.SpecVersion;
import com.networknt.schema.ValidationMessage;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;

/** Checks section payloads against contract/section.schema.json and the rules catalogue. */
@Component
public class SectionSchemaValidator {

    private final ObjectMapper mapper =
            new ObjectMapper().enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);
    private final JsonSchema schema;
    private final Map<String, String> categoryByRule = new HashMap<>();

    public SectionSchemaValidator() {
        try (InputStream schemaIn = new ClassPathResource("contract/section.schema.json").getInputStream();
             InputStream rulesIn = new ClassPathResource("contract/rules_catalog.json").getInputStream()) {
            this.schema = JsonSchemaFactory.getInstance(SpecVersion.VersionFlag.V7).getSchema(schemaIn);
            for (JsonNode rule : mapper.readTree(rulesIn).path("rules")) {
                categoryByRule.put(rule.path("rule_id").asText(), rule.path("category").asText());
            }
        } catch (IOException e) {
            throw new IllegalStateException("Cannot load the section contract from classpath", e);
        }
    }

    /** The body as a JSON object, or null if it is not one. */
    public JsonNode parse(String body) {
        try {
            JsonNode root = mapper.readTree(body);
            return root != null && root.isObject() ? root : null;
        } catch (JsonProcessingException e) {
            return null;
        }
    }

    /** True for exactly {"status":"RUNNING"}. */
    public boolean isRunningMarker(JsonNode root) {
        return root.size() == 1 && "RUNNING".equals(root.path("status").asText());
    }

    /** Schema errors of a finished section payload; empty when it is valid. */
    public List<String> validate(JsonNode root) {
        if (containsNulCharacter(root)) {
            return List.of("text must not contain the NUL character");
        }
        return schema.validate(root).stream()
                .map(ValidationMessage::getMessage)
                .sorted()
                .toList();
    }

    /** True if the rule is in the catalogue and belongs to this section. */
    public boolean isKnownRule(String ruleId, String section) {
        return section.equals(categoryByRule.get(ruleId));
    }

    // PostgreSQL cannot store the NUL character, so reject it here with a clear 400.
    private boolean containsNulCharacter(JsonNode node) {
        if (node.isTextual()) {
            return node.textValue().indexOf(0) >= 0;
        }
        Iterator<String> names = node.fieldNames();
        while (names.hasNext()) {
            if (names.next().indexOf(0) >= 0) {
                return true;
            }
        }
        for (JsonNode child : node) {
            if (containsNulCharacter(child)) {
                return true;
            }
        }
        return false;
    }
}

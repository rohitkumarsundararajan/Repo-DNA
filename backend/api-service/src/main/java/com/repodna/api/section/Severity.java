package com.repodna.api.section;

import jakarta.persistence.AttributeConverter;
import jakarta.persistence.Converter;

import java.util.Locale;

/** Finding severity. Lowercase in the database and in JSON. */
public enum Severity {
    INFO,
    LOW,
    MEDIUM,
    HIGH,
    CRITICAL;

    /** Lowercase form used in the database and in JSON. */
    public String value() {
        return name().toLowerCase(Locale.ROOT);
    }

    public static Severity fromValue(String value) {
        return valueOf(value.toUpperCase(Locale.ROOT));
    }

    @Converter
    public static class JpaConverter implements AttributeConverter<Severity, String> {

        @Override
        public String convertToDatabaseColumn(Severity attribute) {
            return attribute == null ? null : attribute.value();
        }

        @Override
        public Severity convertToEntityAttribute(String dbData) {
            return dbData == null ? null : Severity.fromValue(dbData);
        }
    }
}

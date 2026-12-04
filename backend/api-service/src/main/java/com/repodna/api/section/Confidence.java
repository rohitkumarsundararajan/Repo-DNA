package com.repodna.api.section;

import jakarta.persistence.AttributeConverter;
import jakarta.persistence.Converter;

import java.util.Locale;

/** Finding confidence. Lowercase in the database and in JSON. */
public enum Confidence {
    LOW,
    MEDIUM,
    HIGH;

    /** Lowercase form used in the database and in JSON. */
    public String value() {
        return name().toLowerCase(Locale.ROOT);
    }

    public static Confidence fromValue(String value) {
        return valueOf(value.toUpperCase(Locale.ROOT));
    }

    @Converter
    public static class JpaConverter implements AttributeConverter<Confidence, String> {

        @Override
        public String convertToDatabaseColumn(Confidence attribute) {
            return attribute == null ? null : attribute.value();
        }

        @Override
        public Confidence convertToEntityAttribute(String dbData) {
            return dbData == null ? null : Confidence.fromValue(dbData);
        }
    }
}

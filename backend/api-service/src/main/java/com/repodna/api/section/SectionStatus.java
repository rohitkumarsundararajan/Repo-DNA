package com.repodna.api.section;

import jakarta.persistence.AttributeConverter;
import jakarta.persistence.Converter;

/** Progress of one analysis section. Stored and sent in UPPERCASE. */
public enum SectionStatus {
    PENDING,
    RUNNING,
    OK,
    PARTIAL,
    SKIPPED,
    FAILED;

    @Converter
    public static class JpaConverter implements AttributeConverter<SectionStatus, String> {

        @Override
        public String convertToDatabaseColumn(SectionStatus attribute) {
            return attribute == null ? null : attribute.name();
        }

        @Override
        public SectionStatus convertToEntityAttribute(String dbData) {
            return dbData == null ? null : SectionStatus.valueOf(dbData);
        }
    }
}

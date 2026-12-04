package com.repodna.api.section;

/** Section counters shown on a job. partial means at least one section is PARTIAL or FAILED. */
public record SectionProgress(int complete, int total, boolean partial) {
}

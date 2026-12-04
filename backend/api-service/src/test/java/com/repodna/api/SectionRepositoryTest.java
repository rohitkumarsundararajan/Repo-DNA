package com.repodna.api;

import com.repodna.api.job.JobRepository;
import com.repodna.api.section.Confidence;
import com.repodna.api.section.DebtScore;
import com.repodna.api.section.DebtScoreRepository;
import com.repodna.api.section.Finding;
import com.repodna.api.section.FindingRepository;
import com.repodna.api.section.JobSection;
import com.repodna.api.section.JobSectionRepository;
import com.repodna.api.section.SectionStatus;
import com.repodna.api.section.Severity;
import java.math.BigDecimal;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.domain.PageRequest;
import org.springframework.transaction.support.TransactionTemplate;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** Saves and reads the Phase 2 section tables against a real Postgres. */
class SectionRepositoryTest extends ApiTestBase {

    @Autowired JobSectionRepository sections;
    @Autowired FindingRepository findings;
    @Autowired DebtScoreRepository debts;
    @Autowired JobRepository jobs;
    @Autowired TransactionTemplate tx;

    private Finding finding(UUID jobId, Severity severity, Confidence confidence, String file) {
        Finding f = new Finding();
        f.setJobId(jobId);
        f.setFingerprint("a".repeat(40));
        f.setCategory("smell");
        f.setRuleId("SMELL_LONG_METHOD");
        f.setSeverity(severity);
        f.setConfidence(confidence);
        f.setFile(file);
        f.setMessage("message");
        f.setEvidence("{\"k\":1}");
        return f;
    }

    @Test
    void sectionTablesRoundTrip() throws Exception {
        UUID jobId = createJob(registerAndGetToken());

        sections.save(new JobSection(jobId, "smell"));
        JobSection section = sections.findByJobIdAndSection(jobId, "smell").orElseThrow();
        section.setStatus(SectionStatus.OK);
        section.setSummary("{\"counts_by_rule\":{}}");
        sections.save(section);
        assertTrue(sections.findByJobId(jobId).get(0).getSummary().contains("counts_by_rule"));

        findings.save(finding(jobId, Severity.LOW, Confidence.HIGH, "b.py"));
        findings.save(finding(jobId, Severity.HIGH, Confidence.MEDIUM, "a.py"));
        findings.save(finding(jobId, Severity.MEDIUM, Confidence.LOW, "a.py"));

        var page = findings.search(jobId, null, null, null, null, false, PageRequest.of(0, 1));
        assertEquals(2, page.getTotalElements());
        assertEquals(Severity.HIGH, page.getContent().get(0).getSeverity());
        assertTrue(page.getContent().get(0).getEvidence().contains("k"));
        assertEquals(3, findings.search(jobId, "smell", null, null, null, true,
                PageRequest.of(0, 50)).getTotalElements());
        assertEquals(1, findings.search(jobId, null, null, null, "low", false,
                PageRequest.of(0, 50)).getTotalElements());
        assertEquals(1, findings.search(jobId, null, "low", "b.py", null, false,
                PageRequest.of(0, 50)).getTotalElements());

        DebtScore debt = new DebtScore();
        debt.setJobId(jobId);
        debt.setScore(new BigDecimal("42.50"));
        debt.setBreakdown("{}");
        debt.setTopFiles("[]");
        debts.save(debt);
        assertEquals("[]", debts.findById(jobId).orElseThrow().getTopFiles());

        int deleted = tx.execute(status -> findings.deleteByJobIdAndCategory(jobId, "smell"));
        assertEquals(3, deleted);

        // Deleting a job removes its section rows too.
        jobs.deleteById(jobId);
        assertTrue(sections.findByJobId(jobId).isEmpty());
        assertTrue(debts.findById(jobId).isEmpty());
    }
}

package com.repodna.api.section;

import com.repodna.api.job.Job;
import com.repodna.api.job.JobService;
import com.repodna.api.job.JobStatus;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.security.core.Authentication;
import org.springframework.stereotype.Service;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.function.Function;
import java.util.stream.Collectors;

/** Read side of the sections. Every public endpoint checks job ownership (404 if not yours). */
@Service
public class SectionQueryService {

    private static final int MAX_PAGE_SIZE = 200;

    private final JobService jobService;
    private final JobSectionRepository sections;
    private final FindingRepository findings;
    private final DebtScoreRepository debtScores;
    private final ObjectMapper objectMapper;

    public SectionQueryService(JobService jobService,
                               JobSectionRepository sections,
                               FindingRepository findings,
                               DebtScoreRepository debtScores,
                               ObjectMapper objectMapper) {
        this.jobService = jobService;
        this.sections = sections;
        this.findings = findings;
        this.debtScores = debtScores;
        this.objectMapper = objectMapper;
    }

    public StageResponse stages(UUID jobId, Authentication authentication) {
        Job job = ownedJob(jobId, authentication);
        List<StageResponse.Stage> stages = stagesOf(job);
        SectionProgress progress = count(stages);
        return new StageResponse(job.getId(), progress.complete(), progress.total(), stages);
    }

    /** Counters for a job the caller has already been allowed to see. */
    public SectionProgress progress(Job job) {
        return count(stagesOf(job));
    }

    public FindingPage findings(UUID jobId, Authentication authentication,
                                String category, String severity, String file,
                                boolean includeLow, int page, int pageSize) {
        Job job = ownedJob(jobId, authentication);
        String wantedCategory = blankToNull(category);
        String wantedSeverity = blankToNull(severity);
        if (wantedCategory != null
                && ("debt".equals(wantedCategory) || !JobSection.SECTIONS.contains(wantedCategory))) {
            throw new IllegalArgumentException("Unknown category");
        }
        if (wantedSeverity != null && !isSeverity(wantedSeverity)) {
            throw new IllegalArgumentException("Unknown severity");
        }
        if (page < 0 || pageSize < 1) {
            throw new IllegalArgumentException("page must be 0 or more and page_size 1 or more");
        }
        int size = Math.min(pageSize, MAX_PAGE_SIZE);

        Page<Finding> found = findings.search(job.getId(), wantedCategory, wantedSeverity,
                blankToNull(file), null, includeLow, PageRequest.of(page, size));
        return new FindingPage(found.getContent().stream().map(this::toResponse).toList(),
                page, size, found.getTotalElements(), found.getTotalPages());
    }

    public SectionResponse section(UUID jobId, String name, Authentication authentication) {
        if (!JobSection.SECTIONS.contains(name)) {
            throw new IllegalArgumentException("Unknown section");
        }
        Job job = ownedJob(jobId, authentication);
        return sections.findByJobIdAndSection(job.getId(), name)
                .map(row -> new SectionResponse(job.getId(), name, row.getStatus().name(),
                        row.getReason(), row.getDurationMs(), objectMapper.readTree(row.getSummary())))
                .orElseGet(() -> new SectionResponse(job.getId(), name, missingStatus(job).name(),
                        null, null, objectMapper.createObjectNode()));
    }

    public DebtResponse debt(UUID jobId, Authentication authentication) {
        Job job = ownedJob(jobId, authentication);
        SectionStatus status = sections.findByJobIdAndSection(job.getId(), "debt")
                .map(JobSection::getStatus)
                .orElseGet(() -> missingStatus(job));
        if (hasScore(status)) {
            DebtScore debt = debtScores.findById(job.getId()).orElse(null);
            if (debt != null) {
                return new DebtResponse(status.name(), debt.getScore().doubleValue(),
                        objectMapper.readTree(debt.getBreakdown()),
                        objectMapper.readTree(debt.getTopFiles()));
            }
        }
        return new DebtResponse(status.name(), null, null, objectMapper.createArrayNode());
    }

    /** The debt score of a job, or null while the debt section has none. */
    public Double debtScore(UUID jobId) {
        boolean ready = sections.findByJobIdAndSection(jobId, "debt")
                .map(row -> hasScore(row.getStatus()))
                .orElse(false);
        if (!ready) {
            return null;
        }
        return debtScores.findById(jobId).map(d -> d.getScore().doubleValue()).orElse(null);
    }

    // ---- helpers ----

    private Job ownedJob(UUID jobId, Authentication authentication) {
        return jobService.getOwnedJob(jobId, jobService.currentUserId(authentication));
    }

    /**
     * All nine sections in display order. A finished job without any row (Phase 1 job or failed
     * job) has none, so clients stop polling.
     */
    private List<StageResponse.Stage> stagesOf(Job job) {
        Map<String, JobSection> rows = sections.findByJobId(job.getId()).stream()
                .collect(Collectors.toMap(JobSection::getSection, Function.identity()));
        if (rows.isEmpty() && isFinished(job)) {
            return List.of();
        }
        List<StageResponse.Stage> stages = new ArrayList<>();
        for (String name : JobSection.SECTIONS) {
            JobSection row = rows.get(name);
            stages.add(row == null
                    ? new StageResponse.Stage(name, SectionStatus.PENDING.name(), null, null)
                    : new StageResponse.Stage(name, row.getStatus().name(), row.getReason(),
                            row.getDurationMs()));
        }
        return stages;
    }

    private static SectionProgress count(List<StageResponse.Stage> stages) {
        int complete = 0;
        boolean partial = false;
        for (StageResponse.Stage stage : stages) {
            SectionStatus status = SectionStatus.valueOf(stage.status());
            if (status != SectionStatus.PENDING && status != SectionStatus.RUNNING) {
                complete++;
            }
            partial |= status == SectionStatus.PARTIAL || status == SectionStatus.FAILED;
        }
        return new SectionProgress(complete, stages.size(), partial);
    }

    private FindingResponse toResponse(Finding f) {
        return new FindingResponse(f.getFingerprint(), f.getCategory(), f.getRuleId(),
                f.getSeverity().value(), f.getConfidence().value(), f.getFile(),
                f.getLineStart(), f.getLineEnd(), f.getSymbol(), f.getMessage(),
                objectMapper.readTree(f.getEvidence()));
    }

    private static boolean isFinished(Job job) {
        return job.getStatus() == JobStatus.DONE || job.getStatus() == JobStatus.FAILED;
    }

    private static SectionStatus missingStatus(Job job) {
        return isFinished(job) ? SectionStatus.SKIPPED : SectionStatus.PENDING;
    }

    private static boolean hasScore(SectionStatus status) {
        return status == SectionStatus.OK || status == SectionStatus.PARTIAL;
    }

    private static boolean isSeverity(String value) {
        for (Severity severity : Severity.values()) {
            if (severity.value().equals(value)) {
                return true;
            }
        }
        return false;
    }

    private static String blankToNull(String value) {
        return value == null || value.isBlank() ? null : value;
    }
}

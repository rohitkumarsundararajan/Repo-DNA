package com.repodna.api.section;

import com.fasterxml.jackson.annotation.JsonProperty;
import com.repodna.api.common.ApiError;
import com.repodna.api.result.InternalRequestException;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

/** Section callbacks of the worker (protected by X-Internal-Key). */
@RestController
@RequestMapping("/internal/jobs")
public class InternalSectionController {

    public record Accepted(@JsonProperty("job_id") UUID jobId, String section, String status) {
    }

    private final SectionIngestionService service;

    public InternalSectionController(SectionIngestionService service) {
        this.service = service;
    }

    // Raw body on purpose: it is validated against the schema first.
    @PostMapping(value = "/{id}/sections/{section}", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Accepted section(@PathVariable UUID id,
                            @PathVariable String section,
                            @RequestBody String body) {
        SectionStatus status = service.ingest(id, section, body);
        return new Accepted(id, section, status.name());
    }

    @ExceptionHandler(InternalRequestException.class)
    public ResponseEntity<ApiError> handle(InternalRequestException e, HttpServletRequest request) {
        return ResponseEntity.status(e.getStatus()).body(ApiError.of(
                e.getStatus().value(), e.getStatus().getReasonPhrase(),
                e.getMessage(), request.getRequestURI()));
    }
}

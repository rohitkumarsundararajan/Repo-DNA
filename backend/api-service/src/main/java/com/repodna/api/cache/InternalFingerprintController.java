package com.repodna.api.cache;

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

/** Cache callbacks of the worker (protected by X-Internal-Key). */
@RestController
@RequestMapping("/internal/jobs")
public class InternalFingerprintController {

    private final AnalysisCacheService service;

    public InternalFingerprintController(AnalysisCacheService service) {
        this.service = service;
    }

    @PostMapping(value = "/{id}/fingerprint", consumes = MediaType.APPLICATION_JSON_VALUE)
    public FingerprintResponse fingerprint(@PathVariable UUID id,
                                           @RequestBody FingerprintRequest request) {
        return service.handle(id, request);
    }

    @ExceptionHandler(InternalRequestException.class)
    public ResponseEntity<ApiError> handle(InternalRequestException e, HttpServletRequest request) {
        return ResponseEntity.status(e.getStatus()).body(ApiError.of(
                e.getStatus().value(), e.getStatus().getReasonPhrase(),
                e.getMessage(), request.getRequestURI()));
    }
}
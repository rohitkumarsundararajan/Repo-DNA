package com.repodna.api.section;

import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.UUID;

@RestController
@RequestMapping("/jobs/{id}")
public class SectionController {

    private final SectionQueryService service;

    public SectionController(SectionQueryService service) {
        this.service = service;
    }

    @GetMapping("/stages")
    public StageResponse stages(@PathVariable UUID id, Authentication authentication) {
        return service.stages(id, authentication);
    }

    @GetMapping("/findings")
    public FindingPage findings(@PathVariable UUID id,
                                @RequestParam(name = "category", required = false) String category,
                                @RequestParam(name = "severity", required = false) String severity,
                                @RequestParam(name = "file", required = false) String file,
                                @RequestParam(name = "include_low", defaultValue = "false") boolean includeLow,
                                @RequestParam(name = "page", defaultValue = "0") int page,
                                @RequestParam(name = "page_size", defaultValue = "50") int pageSize,
                                Authentication authentication) {
        return service.findings(id, authentication, category, severity, file, includeLow, page, pageSize);
    }

    @GetMapping("/debt")
    public DebtResponse debt(@PathVariable UUID id, Authentication authentication) {
        return service.debt(id, authentication);
    }

    @GetMapping("/sections/{section}")
    public SectionResponse section(@PathVariable UUID id,
                                   @PathVariable String section,
                                   Authentication authentication) {
        return service.section(id, section, authentication);
    }
}

# Phase 2 API response shapes

Frozen with `section.schema.json`. Any change needs all 3 backend owners to agree. Errors use the same `ApiError` body as Phase 1.

Case rule: `severity` and `confidence` are lowercase everywhere; section status and job status are UPPERCASE.

## Section names and status

- Sections: `smell`, `solid`, `pattern`, `security`, `test`, `duplicate`, `doc`, `strength`, `debt` (9 in total)
- Section status: `PENDING`, `RUNNING`, `OK`, `PARTIAL`, `SKIPPED`, `FAILED`
- "Complete" = OK, PARTIAL, SKIPPED or FAILED

## Internal endpoints (header `X-Internal-Key`)

`POST /internal/jobs/{id}/sections/{section}`

- Body: `{"status": "RUNNING"}` or a full payload (`section.schema.json`)
- 200: `{"job_id": "<uuid>", "section": "smell", "status": "OK"}`
- 400: invalid body, unknown section, unknown `rule_id`, more findings than `MAX_FINDINGS_PER_SECTION`, or `section` in the body differs from the URL
- 401: missing or wrong key. 404: unknown job. 409: job is FAILED
- Posting the same section again replaces it (idempotent). Never changes `jobs.status`.

`POST /internal/jobs/{id}/fingerprint`

- Body (FingerprintRequest): `{"repo_url": "...", "commit_sha": "...", "analyzer_version": "...", "stage": "LOOKUP" | "CLONED"}`
- Response (FingerprintResponse): `{"result": "HIT" | "MISS"}` (`CLONED` always returns `MISS`)

## Public endpoints (JWT, owner only)

Another user's job returns 404, no token 401, bad uuid 400, unknown section name 400.

### GET /jobs/{id}/stages (StageResponse)

```json
{
  "job_id": "uuid",
  "sections_complete": 6,
  "sections_total": 9,
  "sections": [
    {"section": "smell", "status": "OK", "reason": null, "duration_ms": 420},
    {"section": "debt", "status": "PENDING", "reason": null, "duration_ms": null}
  ]
}
```

A DONE job from Phase 1 has no section rows: `sections` is `[]`, `sections_total` is 0 and `sections_complete` is 0, so clients stop polling.

### GET /jobs/{id}/findings (FindingPage)

Query: `category`, `severity`, `file` (exact match), `include_low` (default `false`), `page` (0-based, default 0), `page_size` (default 50, max 200).

Order: severity (critical first), then file, then `line_start`, then id.

```json
{
  "items": [ { "...": "Finding, exactly as in section.schema.json" } ],
  "page": 0,
  "page_size": 50,
  "total_items": 12,
  "total_pages": 1
}
```

- No `category` returns every category
- `include_low=false` leaves out findings with `confidence` low; `include_low=true` returns them with `confidence` set so the UI can flag them

### GET /jobs/{id}/debt (DebtResponse)

```json
{
  "status": "OK",
  "score": 68.0,
  "breakdown": {"architecture": 80, "duplication": 62, "complexity": 55, "testing": 48, "dependencies": 85, "documentation": 70},
  "top_files": [ {"file": "src/a.py", "risk_score": 91.0, "reasons": ["god class"]} ]
}
```

Until the debt section is OK or PARTIAL: `score` is null, `breakdown` is null and `top_files` is `[]`. With PARTIAL the score is shown and `status` says so. Higher score = healthier.

### GET /jobs/{id}/sections/{section} (SectionResponse)

```json
{"job_id": "uuid", "section": "test", "status": "OK", "reason": null, "duration_ms": 130, "summary": { "...": "summary keys of that section" }}
```

Works for all 9 sections. Not finished yet: returns the status with `summary` set to `{}` (no 409). A finished job without section rows (Phase 1 or failed job) reports `SKIPPED`.

## Additive changes to Phase 1 endpoints

- `GET /jobs/{id}` adds `sections_complete` (int), `sections_total` (int) and `partial` (true if any section is PARTIAL or FAILED)
- `GET /jobs/{id}/dashboard` adds `debt` (the score, or null until the debt section is OK or PARTIAL)
- Low-confidence findings never count in dashboard numbers
- `POST /jobs` can return 429 with a `Retry-After` header (seconds) and a message that names the limit (hourly submit limit or active-job cap)

## Summary keys per section

| Section | summary keys |
|---|---|
| smell, solid | `counts_by_rule{rule_id: count}` |
| pattern | `patterns[{name (repository, dao, dependency_injection), confidence, evidence_files[]}]` |
| security | `counts_by_severity{info, low, medium, high, critical}`, `tools{semgrep, gitleaks}` each OK, PARTIAL or SKIPPED |
| test | `test_file_count`, `source_file_count`, `test_to_code_ratio` (test files / source files), `link_method` (imports or names_only), `by_layer[{layer, source_files, linked_files}]`, `untested_critical_files[]` |
| duplicate | `group_count`, `duplicated_function_count`, `groups[{group_id, kind (exact or near), size_lines, locations[{file, symbol, line_start, line_end}]}]` |
| doc | `comment_density` (0-1 or null), `checks[{id, label, status (pass, fail, na), detail}]` |
| strength | `count` |
| debt | `score` (0-100), `breakdown{architecture, duplication, complexity, testing, dependencies, documentation}` (each 0-100), `top_files[{file, risk_score, reasons[]}]` (max 10) |

SKIPPED and FAILED sections send `summary: {}` and no findings.

## Finding rules

- `file` is `""` and `symbol` is `""` when not applicable; `line_start` and `line_end` are `null` for file-level and repo-level findings
- `category` equals the section the finding is posted in
- `critical` severity is only for category `security` with confidence `high`
- `fingerprint` = sha1(`rule_id|file|symbol|tiebreaker`); tiebreaker = occurrence number of that rule in that file in line order (duplicates: body hash); never the line number or a secret value
- Security evidence holds only `file`, `line`, `rule_id`, `tool`: no matched code and no secret value
- `rule_id` must exist in `rules_catalog.json`

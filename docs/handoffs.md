# RepoDNA Handoffs

Single reference for who hands what to whom, the queue key, callback URLs, environment variables, API endpoints and how to run everything. If something here changes, update this file in the same PR.

## 1. Finalised stack

Do not pick older versions from outdated tutorials or docs.

| Component | Version / choice |
|---|---|
| Java | 21 |
| Spring Boot | 4.1.1 (Spring Security 7, Jackson 3 `tools.jackson.*`) |
| Python (analysis worker) | 3.12 |
| Database | PostgreSQL 16, schema managed by Flyway |
| Queue | Redis 7 (list `repodna:jobs`) |
| Auth | JWT (HS256) for users, `X-Internal-Key` for the worker |

## 2. Overall flow

```
User -> API service -> Postgres (job row, QUEUED)
                    -> Redis LPUSH repodna:jobs
Analysis worker <- BRPOP repodna:jobs
  clone in sandbox -> detect -> parse -> metrics
  -> graph / cycles / architecture / scoring / assemble
  -> POST /internal/jobs/{id}/status and /result  (X-Internal-Key)
API service -> Postgres (job DONE + results)
Frontend -> GET /jobs/{id}, /result, /graph, /dashboard, /cycles, /violations
```

The JSON contract in `contract/` is the handshake between all three backend owners. Changes need sign-off from all three plus a `schema_version` bump.

## 3. Who gives what to whom

| From | To | What | Where |
|---|---|---|---|
| API service | Analysis worker | Job message on the queue | Redis list `repodna:jobs` |
| Analysis worker | API service | Status updates and final result | `POST /internal/jobs/{id}/status`, `POST /internal/jobs/{id}/result` |
| Analysis worker | Graph and scoring | `ParsedFile` objects and metrics | Python modules in `backend/analysis-worker/` |
| Graph and scoring | Analysis worker | Graph, cycles, architecture, scores, assembled result | Functions called by the pipeline orchestrator |
| All three | Everyone | JSON contract and sample fixture | `contract/result.schema.json`, `contract/job_message.schema.json`, `contract/fixtures/sample_result.json` |
| API service | Frontend | Public REST endpoints and base API URL | Section 6 |
| API service | Everyone | Database schema | `db/migrations/` (Flyway) |

## 4. Queue

- **Key:** `repodna:jobs` (configurable via `QUEUE_JOBS_KEY`, default `repodna:jobs`)
- **Producer:** API pushes with `LPUSH` after the job row is committed.
- **Consumer:** the worker moves each job atomically from the queue to its own processing list (`BLMOVE` to `repodna:jobs:processing:<WORKER_ID>`) and removes it only when the job is finished. If the worker stops mid-job, it marks that job `FAILED` (`worker_restarted`) on the next start; the user submits it again. Each worker replica needs its own `WORKER_ID`.
- **Message:** JSON matching `contract/job_message.schema.json`.

| Field | Meaning |
|---|---|
| `job_id` | UUID of the job (required) |
| `source_type` | `git` or `zip` (required) |
| `repo_url` | Set when `source_type` is `git`, otherwise null |
| `zip_path` | Set when `source_type` is `zip`, otherwise null |

Exactly one of `repo_url` and `zip_path` is set.

If Redis is unreachable when a job is created, the job is marked `FAILED` with error `queue_unavailable`.

## 5. Worker callbacks (internal)

Protected by the `X-Internal-Key` header, which must equal `INTERNAL_API_KEY`. User JWTs do not work on these endpoints.

| Method and path | Body | Result |
|---|---|---|
| `POST /internal/jobs/{id}/status` | `{"status": "RUNNING"}` or `{"status": "FAILED", "error": "..."}` | `204` |
| `POST /internal/jobs/{id}/result` | Full result JSON, validated against `contract/result.schema.json` | `204`, job becomes `DONE` |

Behaviour to know:

| Case | Response |
|---|---|
| Missing or wrong `X-Internal-Key` | `401` |
| Unknown job id | `404` |
| Result posted again for a finished job | `409` |
| Result fails schema validation | `400`, job becomes `FAILED` with error `invalid_result` |
| Job stays `RUNNING` longer than `JOB_RUNNING_TIMEOUT_MINUTES` (default 10) | Marked `FAILED` with error `worker_timeout` by a cleanup task running every 60 seconds |

Results are saved in a single transaction: `job_results` (jsonb), `file_metrics` and `dna_scores`.

## 6. Public API endpoints

Base URL: `http://localhost:8080` for local development (confirm the port in your run config). **Frontend: add the deployed base URL here when the Frontend work starts.**

All endpoints except `/auth/**` need the header `Authorization: Bearer <jwt>`. Users only see their own jobs; another user's job returns `404`.

### Auth

| Method and path | Purpose | Notes |
|---|---|---|
| `POST /auth/register` | Create account, returns a JWT (auto-login) | `201`; duplicate email `409`; password under 8 characters `400` |
| `POST /auth/login` | Log in, returns a JWT | `200`; wrong password `401` |

### Jobs

| Method and path | Purpose | Notes |
|---|---|---|
| `POST /jobs` | Submit a repo. JSON `{"repo_url": "https://github.com/..."}` or multipart ZIP upload | Returns `{"job_id": "..."}`; only https GitHub or GitLab URLs, otherwise `400` |
| `GET /jobs` | List your jobs | |
| `GET /jobs/{id}` | Job status (`QUEUED`, `RUNNING`, `DONE`, `FAILED`) and error if any | |

### Results (job must be `DONE`, otherwise `409`)

| Method and path | Returns |
|---|---|
| `GET /jobs/{id}/result` | Full result JSON |
| `GET /jobs/{id}/graph` | Dependency graph (nodes and edges) |
| `GET /jobs/{id}/dashboard` | Three DNA scores plus top 10 complexity hotspots |
| `GET /jobs/{id}/cycles` | Dependency cycles |
| `GET /jobs/{id}/violations` | Architecture boundary violations |

### Common error responses

Errors share one JSON shape (`ApiError`). Status codes used: `400`, `401`, `403`, `404`, `409`, `429`, `500`.

A Postman collection with all of the above is in `docs/postman_collection.json`.

## 7. Environment variables

Names only. Real values live in `infra/.env`, which is never committed. `infra/.env.example` is committed and lists the names.

| Variable | Used by | Purpose |
|---|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Postgres container | Database bootstrap |
| `DB_URL`, `DB_USER`, `DB_PASSWORD` | API | JDBC connection |
| `REDIS_HOST` | API, worker | Redis host |
| `QUEUE_JOBS_KEY` | API | Queue key, default `repodna:jobs` |
| `JWT_SECRET` | API | HS256 signing key, 32+ characters, no default |
| `JWT_EXPIRY_MINUTES` | API | Token lifetime, default 60 |
| `INTERNAL_API_KEY` | API, worker | Shared secret for `X-Internal-Key` |
| `ZIP_DIR` | API | Where uploaded ZIPs are saved, default `./uploads` |
| `JOB_RUNNING_TIMEOUT_MINUTES` | API | Stuck-job timeout, default 10 |
| `QUEUE_KEY` | Worker | Queue key; compose sets it from `QUEUE_JOBS_KEY` so both sides always match |
| `WORKER_ID` | Worker | Stable id of this worker replica (default `worker-1`) |
| `API_URL` | Worker | API base URL (compose: `http://api-service:8080`) |
| `SANDBOX_IMAGE` | Worker | Prebuilt sandbox image (default `repodna-sandbox:latest`) |
| `ZIP_ROOT` | Worker | Where uploaded ZIPs are mounted read-only (default `/data/uploads`) |
| `JOB_TIMEOUT_SECONDS` | Worker | Hard limit per job, default 480; keep below the API's stuck-job timeout |
| `SANDBOX_TIMEOUT_SECONDS`, `SANDBOX_MEMORY`, `SANDBOX_CPUS`, `SANDBOX_PIDS_LIMIT` | Worker | Sandbox limits (defaults 120 s, 1g, 1 CPU, 256 processes) |
| `MAX_FILES`, `MAX_FILE_SIZE_MB`, `MAX_REPO_SIZE_MB` | Worker | Repository ceilings (defaults 10000, 50, 500) |
| `ALLOWED_GIT_HOSTS` | Worker | Hosts that may be cloned (default `github.com,gitlab.com`) |

Never hardcode secrets in code or commit them.

## 8. How to run

### Everything with Docker Compose

Prerequisites: Docker Desktop running, `infra/.env` created from `infra/.env.example` with real values.

```
cd infra
docker compose up --build
```

Services:

| Service | Image / source | Purpose |
|---|---|---|
| `postgres` | `postgres:16` | Database (named volume, healthcheck) |
| `redis` | `redis:7` | Job queue |
| `sandbox-image` | `infra/sandbox.Dockerfile` | Builds the `repodna-sandbox` image once and exits |
| `scanner-image` | `infra/scanner.Dockerfile` | Builds the `repodna-scanner` image (Semgrep, Gitleaks, rules) once and exits |
| `docker-proxy` | `tecnativa/docker-socket-proxy` | Only holder of the Docker socket; the worker reaches Docker through it |
| `api-service` | `backend/api-service/Dockerfile` (Java 21 base) | REST API; saves uploaded ZIPs to the `uploads` volume |
| `analysis-worker` | `backend/analysis-worker/Dockerfile` (Python 3.12, built from the repo root so it contains `contract/`) | Analysis pipeline; reads ZIPs from the `uploads` volume (read-only); starts sandbox and scanner containers through `docker-proxy` |

Flyway applies the migrations in `db/migrations/` when the API starts. Never edit an already applied migration; add a new `V` file.

### API only, for local development

1. Start Docker Desktop, then start Postgres and Redis (compose with only those two services, or the existing containers).
2. From `backend/api-service`, run the app with the database and secret variables set in the same command.
3. Windows note: a leftover system variable such as `DB_USER` overrides the app's value. Set `DB_USER` and `DB_PASSWORD` in the same PowerShell command that starts the app.

```
cd backend\api-service
mvn spring-boot:run
```

### Tests

Docker Desktop must be running (tests use Testcontainers Postgres).

```
cd backend\api-service
mvn test
```

Run `mvn test` before every push.

## 9. How the worker runs one job

1. Takes the job from the queue and posts `RUNNING`.
2. **Git job:** starts a disposable sandbox container (non-root, no capabilities, 1 GB memory, 1 CPU, process and file-size limits, 120 s time limit), runs `git clone --depth 1` for a public https GitHub or GitLab URL, copies the files out as a tar stream into a temporary folder and removes the container. **ZIP job:** safely extracts the uploaded ZIP from the shared `uploads` volume.
3. Checks the repository limits, then detects languages and frameworks, parses Python, JavaScript and TypeScript files, computes metrics, builds the dependency graph, finds cycles, detects the architecture pattern and violations, and computes the three DNA scores.
4. Validates the result against `contract/result.schema.json` and posts it. Any failure posts `FAILED` with a short message and always cleans up.

Notes:

- Only the clone runs in the sandbox. Parsing and metrics run in the worker container but only read files; they never execute repository code.
- A repository with no Python, JavaScript or TypeScript files fails with a clear message instead of getting perfect scores.
- Self imports (a file importing itself) are not reported as cycles; the contract needs at least two files.
- The worker reaches Docker only through `docker-proxy` (see Docker access below).

## Docker access

**Decision:** the worker no longer mounts the Docker socket. A `docker-proxy` service holds it and allows only the container and image parts of the Docker API; the worker connects with `DOCKER_HOST=tcp://docker-proxy:2375` on an internal network.

**Why:** it removes access to volumes, networks, exec, secrets, swarm and system settings with one extra service and no change to how containers are started. A separate spawner service or rootless Docker would be stronger but is more work than Phase 2 allows.

**Remaining risk:** a taken-over worker could still create a container with unsafe settings (for example a host folder mount). Run the stack on a trusted host. Rootless Docker is the next hardening step.

## Scanner containers

- Image: `repodna-scanner:latest` (`SCANNER_IMAGE`), built from `infra/scanner.Dockerfile`. Rules are inside the image, so rebuild it after changing `infra/semgrep-rules/` or `infra/gitleaks.toml`.
- Rebuild: `docker compose build scanner-image`.
- Each scan: new container, no network, non-root, no capabilities, memory, CPU and process limits. The worker copies the repository into `/repo` as read-only files (no host folder is mounted).
- Scanner output reports paths under `/repo/`; strip that prefix before creating findings. Semgrep rule ids are prefixed with `semgrep-rules.`; use `metadata.rule_id`.

## Submit limits

`POST /jobs` answers `429` with a `Retry-After` header when a user has submitted `SUBMIT_RATE_LIMIT_PER_HOUR` (20) jobs in the last hour or has `MAX_ACTIVE_JOBS_PER_USER` (3) jobs still being analysed (queued, running, or done with open sections).

Sections still open after `INTELLIGENCE_TIMEOUT_MINUTES` (10) become `FAILED` with reason `section_timeout`.

## Timing repos

Used for the limits task, the real-repo validation and the end-to-end run. Fill in the times with `python scripts/time_repos.py` while the stack is running.

| Size | Repository | Core result | All sections |
|---|---|---|---|
| Small (Python) | https://github.com/pallets/itsdangerous | not measured | not measured |
| Medium (JavaScript) | https://github.com/expressjs/express | not measured | not measured |
| Large (TypeScript) | https://github.com/nestjs/nest | not measured | not measured |

## Phase 2 internal endpoints

Same `X-Internal-Key` rule as section 5. Exact bodies and responses: `contract/api_responses.md`.

| Method and path | Body | Result |
|---|---|---|
| `POST /internal/jobs/{id}/sections/{section}` | `{"status": "RUNNING"}` or a full payload (`contract/section.schema.json`) | `200` with `{job_id, section, status}` |
| `POST /internal/jobs/{id}/fingerprint` | `{repo_url, commit_sha, analyzer_version, stage}` with stage `LOOKUP` or `CLONED` | `200` with `{"result": "HIT"}` or `{"result": "MISS"}` |

| Case | Response |
|---|---|
| Missing or wrong key | `401` |
| Unknown job | `404` |
| Unknown section, invalid payload, unknown `rule_id`, more than `MAX_FINDINGS_PER_SECTION` findings, `section` in the body differs from the URL | `400` |
| Section posted for a `FAILED` job | `409` |
| Fingerprint call for a job that is already `DONE` or `FAILED` | `409` |

Sections never change `jobs.status`. Posting the same section again replaces it, so a retry is safe.

## Phase 2 public endpoints

Same rules as section 6 (JWT, owner only, another user gets `404`, bad uuid `400`).

| Method and path | Returns |
|---|---|
| `GET /jobs/{id}/stages` | Progress of the 9 sections: `sections_complete`, `sections_total`, and each section's status, reason and duration |
| `GET /jobs/{id}/findings` | One page of findings. Query: `category`, `severity`, `file` (exact), `include_low` (default false), `page` (from 0), `page_size` (default 50, max 200). Worst severity first |
| `GET /jobs/{id}/debt` | Debt status and score, breakdown and top files (score is null until the debt section is OK or PARTIAL) |
| `GET /jobs/{id}/sections/{section}` | Status and summary of one section (all 9) |

Additions to existing endpoints: `GET /jobs/{id}` has `sections_complete`, `sections_total` and `partial`; `GET /jobs/{id}/dashboard` has `debt`; `POST /jobs` can answer `429` (see Submit limits).

A job that finished before Phase 2 has no section rows: `sections_total` is 0, so the frontend stops polling.

## Section handshake

1. The worker posts the core result. The API saves it, marks the job `DONE` and creates 9 section rows as `PENDING` in the same transaction. The core dashboard can be shown now.
2. For each analyzer the worker posts `{"status": "RUNNING"}`, then the full section payload (`OK`, `PARTIAL`, `SKIPPED` or `FAILED`). Order: analyzers first, then `strength`, then `debt` last.
3. The frontend polls `GET /jobs/{id}/stages` until `sections_complete` equals `sections_total`, and reads each panel from `/findings` and `/sections/{section}`.
4. A section still `PENDING` or `RUNNING` after `INTELLIGENCE_TIMEOUT_MINUTES` becomes `FAILED` with reason `section_timeout`. The job stays `DONE`. A late result from the worker still replaces that failure.
5. Repository-level findings (strengths, missing README) use `file` "" and `symbol` "" with `line_start` and `line_end` null.

## Analysis cache

Identical public repositories are not analysed twice.

- **Key:** normalised `repo_url` (lowercase, no trailing slash, no `.git`) plus `commit_sha` plus `analyzer_version`. Bump `ANALYZER_VERSION` whenever analyzer logic, thresholds or rules change, so old results stop matching.
- **LOOKUP** (before cloning): `commit_sha` is required. The worker gets it without a full clone, for example with `git ls-remote <url> HEAD` inside the sandbox. If it cannot, it skips LOOKUP and only sends `CLONED`. The worker does this in `pipeline.py` (`stage_zero`); any error counts as a MISS and never fails the job.
- ZIP jobs: the worker computes the ZIP's sha256 but the API does not store it yet, so it is only kept on the job in memory.
- **HIT:** the API copies the result, file metrics, scores, sections, findings and debt of the earlier job to this job, marks it `DONE` and returns `{"result": "HIT"}`. The worker must stop and post nothing more for that job (further posts get `409`).
- **CLONED** (after cloning): the worker sends `git rev-parse HEAD` and the API stores it with the analyzer version on the job. It always answers `MISS`. This is what makes a later identical request hit.
- **Only reused:** results where all 9 sections are `OK`, from `git` jobs. ZIP jobs and private repositories are never cached.
- `CACHE_ENABLED=false` makes every LOOKUP answer `MISS`.
- A cache hit still counts as a submitted job for the hourly limit but not as an active job.

## Contract files and their copies

Change the source, then run the sync. A check script and a test compare the copies.

| File | Source | Copy |
|---|---|---|
| `section.schema.json` | `contract/` | `backend/api-service/src/main/resources/contract/` |
| `rules_catalog.json` | `contract/` | `backend/api-service/src/main/resources/contract/` |
| `api_responses.md` | `contract/` | none (documentation only) |

Check: `python contract/check_contract.py`. Sync: `python contract/check_contract.py --sync`. Sample sections for tests are in `contract/fixtures/sample_sections/`.

## Phase 2 environment variables

All optional; the value shown is the default. Names are listed in `infra/.env.example`.

| Variable | Used by | Default | Purpose |
|---|---|---|---|
| `INTELLIGENCE_TIMEOUT_MINUTES` | API | 10 | Age after which an open section becomes `FAILED` |
| `MAX_FINDINGS_PER_SECTION` | API, worker | 500 | Findings kept per section |
| `CACHE_ENABLED` | API, worker | true | Turns the analysis cache on or off |
| `MAX_ACTIVE_JOBS_PER_USER` | API | 3 | Jobs a user may have being analysed at once |
| `SUBMIT_RATE_LIMIT_PER_HOUR` | API | 20 | Jobs a user may submit per hour |
| `SEMGREP_RULES_DIR` | Worker | `infra/semgrep-rules` | Security rules folder |
| `SCAN_TIMEOUT_SECONDS` | Worker | 60 | Time limit of one scanner run |
| `CLONE_DEPTH` | Worker | 1 | Depth of `git clone` |
| `ANALYZER_TIMEOUT_SECONDS` | Worker | 120 | Time limit of one analyzer |
| `SCANNER_IMAGE` | Worker | `repodna-scanner:latest` | Scanner image |

## End-to-end checklist

Run with the whole stack up (`cd infra`, `docker compose up --build`) and tick each line. The timing table above is filled in during this run.

- [ ] Seeded repository: the core dashboard shows first, then `GET /jobs/{id}/stages` counts up to 9 of 9 and every panel fills in.
- [ ] Kill the worker during the sections (`docker compose kill analysis-worker`): after `INTELLIGENCE_TIMEOUT_MINUTES` the open sections are `FAILED` with `section_timeout` and the job is still `DONE`.
- [ ] No secret anywhere: submit the seeded repository with its fake secret, then search the database (`evidence` and `message` columns of `findings`) and the container logs for the secret text. Both must be empty.
- [ ] Scanner has no network: start the scanner image with network disabled and confirm an outgoing request fails.
- [ ] Timings of the three repositories in the table above are filled in.
- [ ] Cache: submit the same public repository twice; the second job is `DONE` within a few seconds and shows the same findings.
- [ ] Limits: submit 4 jobs quickly; the 4th answers `429` with `Retry-After`.

## 10. Open items

Decisions still to confirm with the team:

- Cleaning up uploaded ZIPs after a job finishes (they stay on the `uploads` volume).
- Frameworks in the result use the language ecosystem as `category` (`python`, `javascript`, `java`).
- Supporting more languages than Python, JavaScript and TypeScript.
- DNA score formulas and exact cognitive complexity rules.

"""Configuration for the analysis worker.

Every setting comes from an environment variable with a safe default, so the same
image runs unchanged on a laptop, in docker compose and in production.
"""

import os
import tempfile


def _int_setting(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _float_setting(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc


def _bool_setting(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    if value.strip().lower() not in ("true", "false"):
        raise ValueError(f"{name} must be true or false")
    return value.strip().lower() == "true"


def _list_setting(name: str, default: str) -> frozenset[str]:
    raw = os.getenv(name, default)
    return frozenset(item.strip().lower() for item in raw.split(",") if item.strip())


# --- Queue and API ---------------------------------------------------------
REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = _int_setting("REDIS_PORT", 6379)
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD") or None
QUEUE_KEY = os.getenv("QUEUE_KEY", "repodna:jobs")
# Each worker replica needs its own stable id: it owns the "processing" list
# repodna:jobs:processing:<WORKER_ID> used to recover jobs after a crash.
WORKER_ID = os.getenv("WORKER_ID", "worker-1")
API_URL = os.getenv("API_URL", "http://api-service:8080").rstrip("/")
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY", "")

# --- Limits ----------------------------------------------------------------
MAX_FILES = _int_setting("MAX_FILES", 10_000)
MAX_FILE_SIZE_MB = _int_setting("MAX_FILE_SIZE_MB", 50)
MAX_REPO_SIZE_MB = _int_setting("MAX_REPO_SIZE_MB", 500)
# Must stay below the API's stuck-job timeout (JOB_RUNNING_TIMEOUT_MINUTES,
# default 10 minutes = 600 s), otherwise the API can fail a job that is still running.
JOB_TIMEOUT_SECONDS = _int_setting("JOB_TIMEOUT_SECONDS", 480)
ANALYZER_TIMEOUT_SECONDS = _int_setting("ANALYZER_TIMEOUT_SECONDS", 120)
REQUEST_TIMEOUT_SECONDS = _int_setting("REQUEST_TIMEOUT_SECONDS", 10)
RETRY_COUNT = _int_setting("RETRY_COUNT", 3)

# --- Sandbox (disposable container used to clone untrusted repositories) ----
SANDBOX_IMAGE = os.getenv("SANDBOX_IMAGE", "repodna-sandbox:latest")
SANDBOX_TIMEOUT_SECONDS = _int_setting("SANDBOX_TIMEOUT_SECONDS", 120)
SANDBOX_MEMORY = os.getenv("SANDBOX_MEMORY", "1g")
SANDBOX_CPUS = _float_setting("SANDBOX_CPUS", 1.0)
SANDBOX_PIDS_LIMIT = _int_setting("SANDBOX_PIDS_LIMIT", 256)
SCANNER_IMAGE = os.getenv("SCANNER_IMAGE", "repodna-scanner:latest")
SCAN_TIMEOUT_SECONDS = _int_setting("SCAN_TIMEOUT_SECONDS", 60)
SCANNER_MEMORY = os.getenv("SCANNER_MEMORY", "1g")
SCANNER_CPUS = _float_setting("SCANNER_CPUS", 1.0)
SCANNER_PIDS_LIMIT = _int_setting("SCANNER_PIDS_LIMIT", 256)
MAX_SCAN_OUTPUT_CHARS = _int_setting("MAX_SCAN_OUTPUT_CHARS", 1_000_000)
# Only these hosts may be cloned (defence in depth; the API validates too).
ALLOWED_GIT_HOSTS = _list_setting("ALLOWED_GIT_HOSTS", "github.com,gitlab.com")

# --- Phase 2 ----------------------------------------------------------------
CLONE_DEPTH = max(1, _int_setting("CLONE_DEPTH", 1))
# Larger source files are treated as noise and skipped.
MAX_SOURCE_FILE_BYTES = _int_setting("MAX_SOURCE_FILE_BYTES", 1024 * 1024)
MAX_FINDINGS_PER_SECTION = _int_setting("MAX_FINDINGS_PER_SECTION", 500)
CACHE_ENABLED = _bool_setting("CACHE_ENABLED", True)
# The scanner image already contains the rules; this names their source folder.
SEMGREP_RULES_DIR = os.getenv("SEMGREP_RULES_DIR", "infra/semgrep-rules")

# --- Files -----------------------------------------------------------------
# Uploaded ZIPs live on a volume shared with the API (read-only for the worker).
ZIP_ROOT = os.getenv("ZIP_ROOT", "/data/uploads")
# Scratch space for one job; removed when the job ends.
WORK_DIR = os.getenv("WORK_DIR") or tempfile.gettempdir()
# 0 means "use every CPU core".
PARSE_WORKERS = _int_setting("PARSE_WORKERS", 0)

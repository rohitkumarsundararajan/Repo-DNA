"""HTTP client for worker callbacks to the API service."""

from typing import Any

import requests

from repodna_worker.consumer import config


def _post(path: str, payload: dict[str, Any]) -> requests.Response:
    headers = {"X-Internal-Key": config.INTERNAL_API_KEY}
    url = f"{config.API_URL}/internal/jobs/{path}"

    last_error: requests.RequestException | None = None
    for _ in range(config.RETRY_COUNT):
        try:
            response = requests.post(
                url,
                json=payload,
                headers=headers,
                timeout=config.REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            last_error = exc

    if last_error is not None:
        raise last_error
    raise RuntimeError("Callback retry count must be greater than zero")


def post_status(job_id: str, status: str, error: str | None = None) -> requests.Response:
    """Post a worker status update for a job."""
    return _post(f"{job_id}/status", {"status": status, "error": error})


def post_result(job_id: str, result: dict[str, Any]) -> requests.Response:
    """Post the completed analysis result for a job."""
    return _post(f"{job_id}/result", result)


def post_section(job_id: str, section: str, payload: dict[str, Any]) -> requests.Response:
    """Post one intelligence section for a job."""
    return _post(f"{job_id}/sections/{section}", payload)


def post_section_running(job_id: str, section: str) -> requests.Response:
    """Mark one intelligence section as running."""
    return post_section(job_id, section, {"status": "RUNNING"})


def post_fingerprint(
    job_id: str,
    repo_url: str | None,
    commit_sha: str | None,
    analyzer_version: str,
    stage: str,
) -> requests.Response:
    """Post repository fingerprint metadata without including repository content."""
    return _post(
        f"{job_id}/fingerprint",
        {
            "repo_url": repo_url,
            "commit_sha": commit_sha,
            "analyzer_version": analyzer_version,
            "stage": stage,
        },
    )
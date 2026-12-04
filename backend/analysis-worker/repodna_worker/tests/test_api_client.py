import json
from pathlib import Path

import requests

from repodna_worker.consumer import api_client, config


FIXTURES = Path(__file__).parent / "fixtures" / "sample_sections"


def test_section_and_fingerprint_callbacks_use_internal_endpoints(monkeypatch):
    calls = []

    class Response:
        def raise_for_status(self):
            pass

    monkeypatch.setattr(config, "API_URL", "http://api-service:8080")
    monkeypatch.setattr(
        requests,
        "post",
        lambda url, **kwargs: calls.append((url, kwargs)) or Response(),
    )
    section = json.loads((FIXTURES / "architecture.json").read_text(encoding="utf-8"))

    api_client.post_section_running("job-1", "architecture")
    api_client.post_section("job-1", "architecture", section)
    api_client.post_fingerprint("job-1", "https://github.com/a/b", "abc123", "2.0.0", "core")

    assert calls[0][0] == "http://api-service:8080/internal/jobs/job-1/sections/architecture"
    assert calls[0][1]["json"] == {"status": "RUNNING"}
    assert calls[0][1]["headers"] == {"X-Internal-Key": config.INTERNAL_API_KEY}
    assert calls[1][1]["json"] == section
    assert calls[2][0] == "http://api-service:8080/internal/jobs/job-1/fingerprint"
    assert calls[2][1]["json"] == {
        "repo_url": "https://github.com/a/b",
        "commit_sha": "abc123",
        "analyzer_version": "2.0.0",
        "stage": "core",
    }


def test_section_callback_retries_three_times(monkeypatch):
    calls = []

    def fail(_url, **_kwargs):
        calls.append(True)
        raise requests.ConnectionError("unavailable")

    monkeypatch.setattr(config, "RETRY_COUNT", 3)
    monkeypatch.setattr(requests, "post", fail)

    try:
        api_client.post_section("job-1", "metrics", {})
    except requests.ConnectionError:
        pass

    assert len(calls) == 3

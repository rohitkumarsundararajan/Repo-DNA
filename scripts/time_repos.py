"""Time the 3 shared repos through a running stack (docker compose up) and update docs/handoffs.md.

Usage (stack running on http://localhost:8080):
    python scripts/time_repos.py
Runs every repo twice: the second run should be a cache hit (needs stage 0 and the API cache).
Standard library only. Uses a throw-away user.
"""

import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8080"
REPOS = [
    ("Small (Python)", "https://github.com/pallets/itsdangerous"),
    ("Medium (JavaScript)", "https://github.com/expressjs/express"),
    ("Large (TypeScript)", "https://github.com/nestjs/nest"),
]
LIMIT_SECONDS = 600
DOC = Path(__file__).resolve().parents[1] / "docs" / "handoffs.md"


def call(method, path, body=None, token=None):
    request = urllib.request.Request(
        API + path, method=method, data=json.dumps(body).encode() if body is not None else None
    )
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{method} {path} -> {error.code} {error.read()[:200]!r}")


def login():
    email, password = f"timing-{uuid.uuid4().hex[:8]}@example.com", "timing-pass-1234"
    call("POST", "/auth/register", {"email": email, "password": password})
    data = call("POST", "/auth/login", {"email": email, "password": password})
    return data.get("token") or data.get("access_token")


def run(token, url):
    started = time.monotonic()
    job_id = call("POST", "/jobs", {"repo_url": url}, token)["job_id"]
    core = None
    while time.monotonic() - started < LIMIT_SECONDS:
        job = call("GET", f"/jobs/{job_id}", token=token)
        if job["status"] == "FAILED":
            return None, None, f"FAILED: {job.get('error')}"
        if job["status"] == "DONE" and core is None:
            core = time.monotonic() - started
        if core is not None and job.get("sections_complete") == job.get("sections_total"):
            return core, time.monotonic() - started, "ok"
        time.sleep(1)
    return core, None, "timed out"


def fmt(value):
    return "n/a" if value is None else f"{value:.1f} s"


def main():
    token = login()
    rows = []
    for label, url in REPOS:
        print(label, url)
        first = run(token, url)
        print("  first run :", fmt(first[0]), fmt(first[1]), first[2])
        second = run(token, url)
        print("  second run:", fmt(second[0]), fmt(second[1]), second[2], "(cache hit expected)")
        rows.append((label, url, first, second))
        time.sleep(1)

    table = [
        "| Size | Repository | Core result | All sections | Repeat run (cache) |",
        "|---|---|---|---|---|",
    ]
    for label, url, first, second in rows:
        table.append(f"| {label} | {url} | {fmt(first[0])} | {fmt(first[1])} | {fmt(second[1])} |")
    text = DOC.read_text(encoding="utf-8")
    start = text.index("| Size | Repository")
    end = text.index("\n\n", start)
    DOC.write_text(text[:start] + "\n".join(table) + text[end:], encoding="utf-8")
    print("docs/handoffs.md updated")


if __name__ == "__main__":
    main()

"""Pipeline orchestrator: runs the core result, then optional intelligence.

Flow: RUNNING -> sandbox -> detect -> parse -> metrics
      -> build_graph -> find_cycles -> detect_architecture -> compute_scores -> assemble
      -> validate -> POST result.
The intelligence hook starts only after the result is posted. Core exceptions post
FAILED with a short message; intelligence exceptions are logged and ignored.
Sandbox cleanup always runs.

Every stage is injected through `Stages`, so the real implementations (and Venky's
functions) can be swapped in without touching the orchestration logic.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import shutil
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, ContextManager, Iterator

import requests
from jsonschema import Draft202012Validator

from ..intelligence.thresholds import ANALYZER_VERSION
from ..sandbox.resource_limits import validate_repository
from . import config

log = logging.getLogger("repodna.pipeline")

_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_RESULT_SCHEMA_PATH = _REPO_ROOT / "contract" / "result.schema.json"

MAX_FAILURE_MESSAGE_CHARS = 500


@contextmanager
def _job_deadline(seconds: int) -> Iterator[float]:
    """Interrupt a job at its deadline where the runtime supports SIGALRM."""
    deadline = time.monotonic() + seconds
    can_interrupt = (
        hasattr(signal, "setitimer")
        and threading.current_thread() is threading.main_thread()
    )
    if not can_interrupt:
        yield deadline
        return

    started = time.monotonic()
    previous_handler = signal.getsignal(signal.SIGALRM)
    previous_timer = signal.getitimer(signal.ITIMER_REAL)

    def timeout_handler(_signum, _frame) -> None:
        raise TimeoutError(f"job exceeded {seconds} second timeout")

    signal.signal(signal.SIGALRM, timeout_handler)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield deadline
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        if previous_timer[0] > 0:
            remaining = max(previous_timer[0] - (time.monotonic() - started), 0.001)
            signal.setitimer(signal.ITIMER_REAL, remaining, previous_timer[1])


# --------------------------------------------------------------------------- #
# Stage signatures (AGREE THE VENKY ONES WITH HIM BEFORE MERGING)
# --------------------------------------------------------------------------- #
def _stub_intelligence(job: dict, parsed: list, graph: Any) -> None:
    """Keep the later intelligence stage disabled until its analyzers are ready."""
    log.info("job_id=%s intelligence stage skipped", job.get("job_id"))


@dataclass
class Stages:
    # Ours
    acquire: Callable[[dict], ContextManager[Path]]  # job -> ctx yielding repo path; cleans up on exit
    detect: Callable[[Path], Any]  # repo_path -> detection (languages, files)
    parse: Callable[[Path, Any], list]  # repo_path, detection -> parsed_files
    compute_metrics: Callable[[list], Any]  # parsed_files -> metrics
    # Venky's
    build_graph: Callable[[list], Any]  # parsed_files -> graph
    find_cycles: Callable[[Any], Any]  # graph -> cycles
    detect_architecture: Callable[[Any, list], Any]  # graph, parsed_files -> architecture
    compute_scores: Callable[[Any, Any, Any, Any], Any]  # graph, cycles, architecture, metrics -> scores
    assemble: Callable[[dict, Any, Any, Any, Any, Any], dict]  # job, graph, cycles, architecture, metrics, scores -> result
    intelligence: Callable[[dict, list, Any], Any] = _stub_intelligence  # job, parsed_files, graph
    commit_sha: Callable[[str], str | None] = lambda repo_url: None  # repo_url -> newest commit or None

    @classmethod
    def stubs(cls) -> "Stages":
        return cls(
            acquire=_stub_acquire,
            detect=lambda repo: _stub("detect", {}),
            parse=lambda repo, detection: _stub("parse", []),
            compute_metrics=lambda parsed: _stub("metrics", {}),
            build_graph=lambda parsed: _stub("build_graph", {"nodes": [], "edges": []}),
            find_cycles=lambda graph: _stub("find_cycles", []),
            detect_architecture=lambda graph, parsed: _stub("detect_architecture", {}),
            compute_scores=lambda graph, cycles, arch, metrics: _stub("compute_scores", {}),
            assemble=_stub_assemble,
            intelligence=_stub_intelligence,
        )


def _stub(name: str, value: Any) -> Any:
    log.warning("stage %r is a stub", name)
    return value


@contextmanager
def _stub_acquire(job: dict) -> Iterator[Path]:
    log.warning("stage 'sandbox' is a stub (no clone/extract)")
    path = Path(tempfile.mkdtemp(prefix="repodna-stub-"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _stub_assemble(job: dict, graph: Any, cycles: Any, architecture: Any, metrics: Any, scores: Any) -> dict:
    log.warning("stage 'assemble' is a stub; result will not satisfy result.schema.json")
    return {"job_id": job.get("job_id"), "stub": True}


# --------------------------------------------------------------------------- #
# API client (internal callbacks)
# --------------------------------------------------------------------------- #
class ApiClient:
    """Posts status and results to the API service, secured by INTERNAL_API_KEY.

    Matches the API contract (docs/handoffs.md section 5): header `X-Internal-Key`,
    POST /internal/jobs/{id}/status with {"status", "error"} and
    POST /internal/jobs/{id}/result with the full result JSON.
    """

    def __init__(self, base_url: str, api_key: str, timeout: float = 10.0, attempts: int = 3) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._attempts = attempts
        self._session = requests.Session()
        self._session.headers.update({"X-Internal-Key": api_key})

    @classmethod
    def from_env(cls) -> "ApiClient":
        if not config.INTERNAL_API_KEY:
            raise RuntimeError("INTERNAL_API_KEY is not set; the worker cannot call the API")
        return cls(base_url=config.API_URL, api_key=config.INTERNAL_API_KEY)

    def post_status(self, job_id: str, status: str, message: str | None = None) -> None:
        body: dict[str, Any] = {"status": status}
        if message:
            body["error"] = message
        self._post(f"/internal/jobs/{job_id}/status", body)

    def post_result(self, job_id: str, result: dict) -> None:
        self._post(f"/internal/jobs/{job_id}/result", result)

    def post_fingerprint(
        self, job_id: str, repo_url: str | None, commit_sha: str, analyzer_version: str, stage: str
    ) -> str | None:
        """Returns "HIT" or "MISS". Sends only the URL, a commit id and the version."""
        resp = self._post(
            f"/internal/jobs/{job_id}/fingerprint",
            {"repo_url": repo_url, "commit_sha": commit_sha,
             "analyzer_version": analyzer_version, "stage": stage},
        )
        return resp.json().get("result") if resp is not None else None

    def _post(self, path: str, body: dict):
        url = self._base_url + path
        last_exc: Exception | None = None
        for attempt in range(1, self._attempts + 1):
            try:
                resp = self._session.post(url, json=body, timeout=self._timeout)
                if resp.status_code < 500:
                    resp.raise_for_status()  # 4xx is not retried
                    return resp
                last_exc = requests.HTTPError(f"{resp.status_code} from {path}")
            except requests.HTTPError:
                raise
            except requests.RequestException as exc:
                last_exc = exc
            if attempt < self._attempts:
                time.sleep(2 ** (attempt - 1))
        raise RuntimeError(f"POST {path} failed after {self._attempts} attempts: {last_exc}")


# --------------------------------------------------------------------------- #
# Orchestrator
# --------------------------------------------------------------------------- #
class Pipeline:
    def __init__(
        self,
        stages: Stages,
        api: ApiClient,
        result_validator: Draft202012Validator | None = None,
    ) -> None:
        self._stages = stages
        self._api = api
        self._validator = result_validator

    @classmethod
    def from_env(cls, stages: Stages | None = None) -> "Pipeline":
        schema_path = Path(os.getenv("RESULT_SCHEMA_PATH") or _DEFAULT_RESULT_SCHEMA_PATH)
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        return cls(stages or Stages.stubs(), ApiClient.from_env(), Draft202012Validator(schema))

    def __call__(self, job: dict) -> None:
        """Run one job. Never raises for stage failures; they are reported as FAILED."""
        job_id = job.get("job_id")
        stage = "start"
        deadline = float("inf")

        def step(name: str, fn: Callable[..., Any], *args: Any) -> Any:
            nonlocal stage
            stage = name
            if time.monotonic() >= deadline:
                raise TimeoutError(f"job exceeded {config.JOB_TIMEOUT_SECONDS} second timeout")
            started = time.monotonic()
            out = fn(*args)
            if time.monotonic() >= deadline:
                raise TimeoutError(f"job exceeded {config.JOB_TIMEOUT_SECONDS} second timeout")
            log.info("job_id=%s stage=%s done in %.2fs", job_id, name, time.monotonic() - started)
            return out

        try:
            with _job_deadline(config.JOB_TIMEOUT_SECONDS) as deadline:
                if not job_id:
                    raise ValueError("job has no job_id")

                step("status:running", self._api.post_status, job_id, "RUNNING")

                # Stage 0: an identical, already analysed commit is copied by the API.
                if step("cache", self.stage_zero, job):
                    log.info("job_id=%s served from the analysis cache", job_id)
                    return

                # ExitStack guarantees sandbox cleanup, even when a later stage raises.
                with ExitStack() as stack:
                    parsed, graph = self.run_core(job, stack, step)

                    # post_result is the core/DONE boundary. Intelligence must not
                    # turn an already successful core job into FAILED.
                    try:
                        step("intelligence", self.run_intelligence, job, parsed, graph)
                    except Exception:
                        log.exception("job_id=%s intelligence stage failed", job_id)

            log.info("job_id=%s completed", job_id)
        except Exception as exc:
            log.exception("job_id=%s failed at stage=%s", job_id, stage)
            self._report_failure(job_id, stage, exc)

    def run_core(
        self,
        job: dict,
        stack: ExitStack,
        step: Callable[..., Any],
    ) -> tuple[list, Any]:
        """Run the existing result-producing pipeline and post the core result."""
        job_id = job["job_id"]
        repo = stack.enter_context(step("sandbox", self._stages.acquire, job))
        step("fingerprint", self._post_cloned, job)
        step("limits", validate_repository, repo)
        detection = step("detect", self._stages.detect, repo)
        parsed = step("parse", self._stages.parse, repo, detection)
        metrics = step("metrics", self._stages.compute_metrics, parsed)

        graph = step("build_graph", self._stages.build_graph, parsed)
        cycles = step("find_cycles", self._stages.find_cycles, graph)
        architecture = step("detect_architecture", self._stages.detect_architecture, graph, parsed)
        scores = step("compute_scores", self._stages.compute_scores, graph, cycles, architecture, metrics)
        result = step("assemble", self._stages.assemble, job, graph, cycles, architecture, metrics, scores)

        step("validate", self._validate_result, result)
        step("post_result", self._api.post_result, job_id, result)
        return parsed, graph

    def run_intelligence(self, job: dict, parsed: list, graph: Any) -> None:
        """Run intelligence after core completion using the original parsed inputs."""
        self._stages.intelligence(job, parsed, graph)

    # -- stage 0: fingerprint and cache --------------------------------------------

    @staticmethod
    def _cacheable(job: dict) -> bool:
        return config.CACHE_ENABLED and job.get("source_type") == "git"

    def stage_zero(self, job: dict) -> bool:
        """True when the API answered HIT. Any problem counts as a MISS and never fails the job."""
        if not self._cacheable(job):
            return False
        try:
            sha = self._stages.commit_sha(job["repo_url"])
            if not sha:
                return False
            answer = self._api.post_fingerprint(
                job["job_id"], job["repo_url"], sha, ANALYZER_VERSION, "LOOKUP"
            )
            return answer == "HIT"
        except Exception as exc:
            log.warning("job_id=%s cache lookup skipped: %s", job.get("job_id"), type(exc).__name__)
            return False

    def _post_cloned(self, job: dict) -> None:
        """Tell the API which commit was really cloned (the only value ever used as a key)."""
        sha = job.get("commit_sha")
        if not sha or not self._cacheable(job):
            return
        try:
            self._api.post_fingerprint(job["job_id"], job.get("repo_url"), sha, ANALYZER_VERSION, "CLONED")
        except Exception as exc:
            log.warning("job_id=%s could not record the cloned commit: %s", job.get("job_id"), type(exc).__name__)

    # -- helpers -----------------------------------------------------------

    def _validate_result(self, result: dict) -> None:
        if self._validator is None:
            return
        errors = sorted(self._validator.iter_errors(result), key=lambda e: list(e.path))
        if errors:
            shown = "; ".join(f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errors[:5])
            more = f" (+{len(errors) - 5} more)" if len(errors) > 5 else ""
            raise ValueError(f"result failed schema validation: {shown}{more}")

    def fail_job(self, job_id: str, message: str) -> None:
        """Mark a job FAILED without running it (bad message, worker restarted, ...)."""
        self._api.post_status(job_id, "FAILED", message[:MAX_FAILURE_MESSAGE_CHARS])

    def _report_failure(self, job_id: str | None, stage: str, exc: Exception) -> None:
        if not job_id:
            return
        message = f"{stage}: {type(exc).__name__}: {exc}"[:MAX_FAILURE_MESSAGE_CHARS]
        try:
            self._api.post_status(job_id, "FAILED", message)
        except Exception:
            log.exception("job_id=%s could not post FAILED status", job_id)

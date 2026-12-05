"""Runner paths: SKIPPED, PARTIAL, FAILED, and one failure never stops the others."""

from concurrent.futures import ThreadPoolExecutor

from repodna_worker.intelligence.models import AnalysisContext, SectionResult, SectionStatus
from repodna_worker.intelligence.registry import ANALYZERS, NOT_READY_REASON, not_ready
from repodna_worker.intelligence.runner import SECTION_NAMES, RunnerContext, run_sections


class Api:
    def __init__(self):
        self.posted = {}

    def post_section_running(self, job_id, section):
        pass

    def post_section(self, job_id, section, payload):
        self.posted[section] = payload


def _ok(_ctx):
    return SectionResult(status=SectionStatus.COMPLETE)


def _crash(_ctx):
    raise RuntimeError("boom")


def _odd(_ctx):
    return "not a result"


def _java_only(_ctx):
    return _ok(_ctx)


_java_only.supported_languages = {"Java"}


def test_each_outcome_is_posted_and_isolated(tmp_path):
    api = Api()
    context = AnalysisContext(repo_path=tmp_path, languages=["Python"])
    run_sections(
        RunnerContext(context, "job", api),
        analyzers={"smell": _crash, "solid": _odd, "pattern": _java_only, "doc": _ok},
        executor_factory=ThreadPoolExecutor,
    )
    statuses = {name: payload["status"] for name, payload in api.posted.items()}
    assert statuses["smell"] == "FAILED"
    assert statuses["solid"] == "PARTIAL"
    assert statuses["pattern"] == "SKIPPED"
    assert statuses["doc"] == "OK"
    assert statuses["strength"] == statuses["debt"] == "PARTIAL"


def test_missing_analyzers_are_skipped_not_ok():
    assert set(ANALYZERS) == set(SECTION_NAMES)
    missing = [name for name, analyzer in ANALYZERS.items() if analyzer is not_ready]
    assert "security" not in missing and "smell" not in missing
    assert not_ready(None).error == NOT_READY_REASON

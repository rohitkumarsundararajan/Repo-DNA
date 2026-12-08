"""Task 9: planted problems must be found and a clean app must stay quiet.

The two security tests need the scanner image (Docker) and are skipped without it.
Fake secrets are joined from parts at run time, so none is ever committed.
"""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from repodna_worker.consumer import config
from repodna_worker.consumer.stages import AnalysisStages
from repodna_worker.intelligence.models import AnalysisContext
from repodna_worker.intelligence.registry import ANALYZERS, DEBT, STRENGTH, not_ready
from repodna_worker.intelligence.runner import RunnerContext, run_sections
from repodna_worker.parsing.runner import parse_repository

SAMPLE_REPOS = Path(__file__).resolve().parents[1] / "fixtures" / "sample_repos"
EXPECTED = json.loads((SAMPLE_REPOS / "seeded_repo" / "expected.json").read_text(encoding="utf-8"))
# Proposed limit; confirm with the team after the first real run.
MAX_MEDIUM_OR_HIGHER = 3


def _scanner_ready():
    try:
        import docker

        docker.from_env().images.get(config.SCANNER_IMAGE)
        return True
    except Exception:
        return False


needs_scanner = pytest.mark.skipif(not _scanner_ready(), reason="scanner image or Docker not available")


class Api:
    def __init__(self):
        self.posted = {}

    def post_section_running(self, job_id, section):
        pass

    def post_section(self, job_id, section, payload):
        self.posted[section] = payload


def _copy(name, tmp_path):
    return Path(shutil.copytree(SAMPLE_REPOS / name, tmp_path / name, ignore=shutil.ignore_patterns("expected.json", "__pycache__")))


def _analyze(repo, security=False):
    """Run the real core stages and every analyzer; return the posted sections."""
    stages = AnalysisStages()
    stages._repo = repo  # normally set by acquire()
    detection = stages.detect(repo)
    parsed = parse_repository(repo, executor_cls=ThreadPoolExecutor)
    graph = stages.build_graph(parsed)
    metrics = stages.compute_metrics(parsed)
    cycles = stages.find_cycles(graph)
    architecture = stages.detect_architecture(graph, parsed)
    scores = stages.compute_scores(graph, cycles, architecture, metrics)
    job = {"job_id": "00000000-0000-0000-0000-000000000009", "source_type": "zip"}
    result = stages.assemble(job, graph, cycles, architecture, metrics, scores)

    analyzers = dict(ANALYZERS)
    if not security:
        analyzers["security"] = not_ready
    context = AnalysisContext(
        repo_path=repo,
        parsed_files=parsed,
        graph=graph,
        core_result=result,
        languages=[item["name"] for item in detection["languages"]],
    )
    api = Api()
    run_sections(
        RunnerContext(context, job["job_id"], api),
        analyzers=analyzers,
        strength=STRENGTH,
        debt=DEBT,
        executor_factory=ThreadPoolExecutor,
    )
    broken = {
        name: payload.get("reason")
        for name, payload in api.posted.items()
        if payload["status"] != "OK" and (security or name not in ("security", "strength", "debt"))
    }
    assert not broken, f"sections did not finish: {broken}"
    return api.posted


def _findings(posted):
    return [finding for payload in posted.values() for finding in payload["findings"]]


def _missing(posted, wanted):
    return [
        item for item in wanted
        if not any(
            f["rule_id"] == item["rule_id"] and f["file"] == item["file"]
            for f in posted[item["section"]]["findings"]
        )
    ]


def _loud(posted):
    return [f for f in _findings(posted) if f["severity"] in ("medium", "high", "critical")]


def test_seeded_repo_all_found(tmp_path):
    posted = _analyze(_copy("seeded_repo", tmp_path))
    assert _missing(posted, EXPECTED["findings"]) == []


def test_clean_app_no_false_alarms(tmp_path):
    posted = _analyze(_copy("clean_app", tmp_path))
    assert not [f for f in _findings(posted) if f["severity"] == "critical"]
    loud = [(f["rule_id"], f["file"]) for f in _loud(posted)]
    assert len(loud) <= MAX_MEDIUM_OR_HIGHER, loud


def _plant_secrets(repo):
    # Not real keys. Split so no scanner sees them in this source file.
    key = "AKIA" + "Q7RZ2MPL" + "XK4TBN6W"
    for relative in ("config/secrets.py", "tests/test_secrets.py"):
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f'AWS_ACCESS_KEY_ID = "{key}"\n', encoding="utf-8")
    return key


@needs_scanner
def test_seeded_repo_security_found(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORK_DIR", str(tmp_path))
    repo = _copy("seeded_repo", tmp_path)
    key = _plant_secrets(repo)
    posted = _analyze(repo, security=True)
    assert _missing(posted, EXPECTED["security_findings"]) == []
    assert key not in json.dumps(posted)
    # A fake password in a test file is lowered, so the report can hide it.
    in_tests = [f for f in posted["security"]["findings"] if f["file"] == "tests/test_secrets.py"]
    assert all(f["confidence"] == "low" and f["severity"] != "critical" for f in in_tests)


@needs_scanner
def test_clean_app_no_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORK_DIR", str(tmp_path))
    posted = _analyze(_copy("clean_app", tmp_path), security=True)
    assert not [f for f in posted["security"]["findings"]
                if f["rule_id"] == "SECURITY_HARDCODED_SECRET" or f["severity"] == "critical"]

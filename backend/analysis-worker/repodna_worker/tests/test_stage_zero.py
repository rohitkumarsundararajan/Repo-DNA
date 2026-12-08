"""Stage 0: fingerprint lookup before the clone and the CLONED report after it."""

import hashlib
from contextlib import contextmanager
from pathlib import Path

from repodna_worker.consumer import config
from repodna_worker.consumer.pipeline import Pipeline, Stages
from repodna_worker.intelligence.thresholds import ANALYZER_VERSION
from repodna_worker.sandbox import clone

SHA = "a" * 40
JOB = {"job_id": "j1", "source_type": "git", "repo_url": "https://github.com/a/b"}


class Api:
    def __init__(self, answer="MISS", fail=False):
        self.answer, self.fail, self.calls, self.statuses = answer, fail, [], []

    def post_status(self, job_id, status, message=None):
        self.statuses.append(status)

    def post_result(self, job_id, result):
        self.statuses.append("RESULT")

    def post_fingerprint(self, job_id, repo_url, commit_sha, analyzer_version, stage):
        self.calls.append((stage, commit_sha, analyzer_version))
        if self.fail:
            raise RuntimeError("api down")
        return self.answer


def make(api, sha=SHA, cloned=True):
    ran = []

    @contextmanager
    def acquire(job):
        ran.append("acquire")
        if cloned:
            job["commit_sha"] = SHA
        yield Path(".")

    def boom(*_args):
        raise RuntimeError("stop after clone")

    stages = Stages.stubs()
    stages.acquire = acquire
    stages.commit_sha = lambda url: sha
    stages.detect = boom
    return Pipeline(stages, api), ran


def test_hit_stops_before_cloning():
    api = Api("HIT")
    pipeline, ran = make(api)
    pipeline(dict(JOB))
    assert ran == [] and api.calls == [("LOOKUP", SHA, ANALYZER_VERSION)]
    assert api.statuses == ["RUNNING"]


def test_miss_continues_and_reports_the_cloned_commit():
    api = Api("MISS")
    pipeline, ran = make(api, sha="b" * 40)
    pipeline(dict(JOB))
    assert ran == ["acquire"]
    assert [c[:2] for c in api.calls] == [("LOOKUP", "b" * 40), ("CLONED", SHA)]


def test_api_error_is_a_miss_not_a_failure():
    api = Api(fail=True)
    pipeline, ran = make(api)
    pipeline(dict(JOB))
    assert ran == ["acquire"]


def test_unknown_commit_skips_lookup():
    api = Api()
    pipeline, ran = make(api, sha=None)
    pipeline(dict(JOB))
    assert [c[0] for c in api.calls] == ["CLONED"] and ran == ["acquire"]


def test_cache_disabled_and_zip_jobs_skip_everything(monkeypatch):
    api = Api("HIT")
    pipeline, ran = make(api)
    pipeline({**JOB, "source_type": "zip", "zip_path": "x.zip"})
    monkeypatch.setattr(config, "CACHE_ENABLED", False)
    pipeline(dict(JOB))
    assert api.calls == [] and ran == ["acquire", "acquire"]


class FakeSandbox:
    def __init__(self, output):
        self.output, self.command = output, None

    @contextmanager
    def run(self, command, environment=None):
        self.command = command

        class Container:
            def logs(_self, stdout=True, stderr=False):
                return self.output

        yield Container()


def test_get_commit_sha_reads_ls_remote_output():
    sandbox = FakeSandbox(f"{SHA}\tHEAD\n".encode())
    assert clone.get_commit_sha("https://github.com/a/b", sandbox=sandbox) == SHA
    assert "ls-remote" in sandbox.command[2] and sandbox.command[-1] == "https://github.com/a/b"


def test_get_commit_sha_rejects_garbage_and_bad_urls():
    assert clone.get_commit_sha("https://github.com/a/b", sandbox=FakeSandbox(b"fatal: nope")) is None
    try:
        clone.get_commit_sha("https://evil.example/a/b", sandbox=FakeSandbox(b""))
    except ValueError:
        return
    raise AssertionError("host must be validated")


def test_zip_sha256(tmp_path):
    archive = tmp_path / "a.zip"
    archive.write_bytes(b"hello")
    assert clone.zip_sha256(archive) == hashlib.sha256(b"hello").hexdigest()

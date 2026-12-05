"""A hostile repository must not hang the worker or make it read outside the repo."""

import shutil
import sys
import time
from pathlib import Path

import pytest

from repodna_worker.consumer import config
from repodna_worker.detect.language import detect_languages, skip_noise
from repodna_worker.parsing.runner import parse_repository
from repodna_worker.sandbox.resource_limits import RepositoryLimitError, validate_repository

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sample_repos" / "hostile_repo"


@pytest.fixture
def hostile(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    (repo / "huge.py").write_text("x = 1\n" * (config.MAX_SOURCE_FILE_BYTES // 2))
    (repo / "bomb.js").write_text("const s = '" + "a" * 200_000 + "!';\n/(a+)+$/.test(s);\n")
    (repo / "deep.py").write_text("x = " + "(" * 3000 + "1" + ")" * 3000 + "\n")
    if sys.platform != "win32":
        (repo / "<img src=x onerror=alert(1)>.py").write_text("y = 2\n")
    return repo


def test_parsing_finishes_and_skips_the_huge_file(hostile):
    started = time.monotonic()
    paths = {parsed.path for parsed in parse_repository(hostile, max_workers=2)}
    assert time.monotonic() - started < 60
    assert "app.py" in paths and "huge.py" not in paths


def test_symlink_outside_the_repo_is_ignored(hostile, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("SECRET = 1\n")
    try:
        (hostile / "link.py").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are not allowed on this machine")
    assert "link.py" not in {p.path for p in parse_repository(hostile, max_workers=1)}
    assert sum(stat.files for stat in detect_languages(hostile)) < len(list(hostile.iterdir()))


def test_file_count_limit(hostile):
    with pytest.raises(RepositoryLimitError):
        validate_repository(hostile, max_files=1)


@pytest.mark.parametrize("path, noise", [
    ("vendor/a.py", True), ("web/app.min.js", True), ("api/user_pb2.py", True),
    ("src\\generated\\a.ts", True), ("src/app.py", False), ("generated.py", False),
])
def test_skip_noise(path, noise):
    assert skip_noise(path) is noise

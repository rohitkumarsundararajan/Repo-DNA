"""Estimated test mapping."""

from repodna_worker.graph.builder import GraphBuilder
from repodna_worker.intelligence.models import AnalysisContext
from repodna_worker.intelligence.testmap.mapper import find_source_files, find_test_files, map_tests
from repodna_worker.parsing.runner import parse_repository


def _repo(tmp_path, files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    parsed = parse_repository(tmp_path, max_workers=1)
    return AnalysisContext(tmp_path, parsed_files=parsed, graph=GraphBuilder(tmp_path).build(parsed))


def test_test_file_rules():
    paths = [
        "src/user.py", "tests/test_user.py", "web/a.spec.ts", "src/UserTest.java",
        "tests/fixtures/data.py", "docs/test_example.py", "src/contest.py", "src/__init__.py",
    ]
    assert find_test_files(paths) == ["src/UserTest.java", "tests/test_user.py", "web/a.spec.ts"]
    assert find_source_files(paths) == ["src/contest.py", "src/user.py"]


def test_links_by_import_and_by_name(tmp_path):
    result = map_tests(_repo(tmp_path, {
        "app/services/order_service.py": "def total():\n    return 1\n",
        "app/services/user_service.py": "def name():\n    return 'a'\n",
        "app/services/mail_service.py": "def send():\n    return 1\n",
        "tests/test_checkout.py": "from app.services.order_service import total\n",
        "tests/test_user_service.py": "def test_x():\n    assert True\n",
    }))
    metrics = result.metrics
    assert (metrics["test_file_count"], metrics["source_file_count"]) == (2, 3)
    assert metrics["link_method"] == "imports"
    assert metrics["by_layer"] == [{"layer": "service", "source_files": 3, "linked_files": 2}]
    assert metrics["untested_critical_files"] == ["app/services/mail_service.py"]
    assert [f.rule_id for f in result.findings] == ["TEST_UNTESTED_CRITICAL_FILE"]


def test_repository_without_tests(tmp_path):
    result = map_tests(_repo(tmp_path, {"main.py": "x = 1\n"}))
    assert [f.rule_id for f in result.findings] == ["TEST_NO_TESTS_FOUND"]
    assert result.metrics["test_to_code_ratio"] == 0


def test_other_languages_link_by_name_only(tmp_path):
    result = map_tests(_repo(tmp_path, {
        "src/main/java/service/UserService.java": "class UserService {}\n",
        "src/test/java/service/UserServiceTest.java": "class UserServiceTest {}\n",
    }))
    assert result.metrics["link_method"] == "names_only"
    assert result.metrics["test_file_count"] == 1
    assert result.metrics["untested_critical_files"] == []

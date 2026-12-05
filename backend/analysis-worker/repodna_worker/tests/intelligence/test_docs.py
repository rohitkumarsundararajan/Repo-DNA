"""Documentation checks."""

import json
from pathlib import Path

from repodna_worker.intelligence.documentation.checker import RULES, check_docs
from repodna_worker.intelligence.models import AnalysisContext, SectionStatus
from repodna_worker.parsing.models import ParsedFile

CATALOG = Path(__file__).resolve().parents[5] / "contract" / "rules_catalog.json"
GOOD_README = "# Shop\n\n" + "A small shop service used to sell things. " * 10 + "\n\n## Installation\n\npip install -r requirements.txt\n"


def _write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _rules(result):
    return {f.rule_id for f in result.findings}


def _checks(result):
    return {c["id"]: c["status"] for c in result.metrics["checks"]}


def test_good_readme_passes(tmp_path):
    _write(tmp_path, "README.md", GOOD_README)
    files = [ParsedFile("app.py", "python", 100, comment_lines=20)]
    result = check_docs(AnalysisContext(tmp_path, parsed_files=files))
    assert result.status == SectionStatus.COMPLETE and not result.findings
    assert result.metrics["comment_density"] == 0.2
    assert _checks(result)["readme_present"] == "pass"
    assert _checks(result)["api_docs"] == "na"


def test_missing_readme_and_undocumented_api(tmp_path):
    files = [ParsedFile("src/routes/users.py", "python", 100)]
    result = check_docs(AnalysisContext(tmp_path, parsed_files=files))
    assert _rules(result) == {
        "DOC_README_MISSING", "DOC_NO_SETUP_INSTRUCTIONS", "DOC_NO_API_DOCS", "DOC_LOW_COMMENT_DENSITY",
    }
    assert all(f.fingerprint for f in result.findings)


def test_setup_and_api_docs_can_live_in_docs_folder(tmp_path):
    _write(tmp_path, "README.md", "x" * 400)
    _write(tmp_path, "docs/guide.md", "## Setup\n\n## API\n\nGET /users\n")
    result = check_docs(AnalysisContext(tmp_path, core_result={"frameworks": [{"name": "Flask"}]}))
    assert _checks(result)["setup_instructions"] == "pass"
    assert _checks(result)["api_docs"] == "pass"


def test_readme_config_mismatch(tmp_path):
    _write(tmp_path, "README.md", GOOD_README + "\nData is stored in PostgreSQL.\n")
    _write(tmp_path, "infra/docker-compose.yml", "services:\n  db:\n    image: mysql:8\n")
    result = check_docs(AnalysisContext(tmp_path))
    finding = next(f for f in result.findings if f.rule_id == "DOC_README_CONFIG_MISMATCH")
    assert finding.file == "README.md"
    assert finding.evidence == {
        "readme_says": "postgresql", "config_says": "mysql", "config_file": "infra/docker-compose.yml",
    }


def test_non_python_repo_has_no_comment_density(tmp_path):
    _write(tmp_path, "README.md", GOOD_README)
    result = check_docs(AnalysisContext(tmp_path, languages=["Java"]))
    assert result.metrics["comment_density"] is None
    assert _checks(result)["comment_density"] == "na"
    assert "DOC_LOW_COMMENT_DENSITY" not in _rules(result)


def test_rules_match_the_catalogue():
    catalog = {r["rule_id"]: r for r in json.loads(CATALOG.read_text(encoding="utf-8"))["rules"]}
    assert set(RULES) == {r for r, v in catalog.items() if v["category"] == "doc"}
    for rule_id, (severity, confidence) in RULES.items():
        assert (catalog[rule_id]["severity"], catalog[rule_id]["confidence"]) == (severity, confidence)

import json
from pathlib import Path

import pytest

from repodna_worker.intelligence.duplicates import detector as duplicates
from repodna_worker.intelligence.smells import detectors as smells
from repodna_worker.intelligence.solid import heuristics as solid


def _contract_rules():
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "contract" / "rules_catalog.json"
        if candidate.is_file():
            return {r["rule_id"]: r for r in json.loads(candidate.read_text(encoding="utf-8"))["rules"]}
    return None


def test_low_confidence_rules_are_exactly_the_hidden_by_default_rules():
    contract = _contract_rules()
    if contract is None:
        pytest.skip("contract/rules_catalog.json is not available here")
    confidence = {rule_id: conf for rule_id, (_, _, conf) in {**smells.RULES, **solid.RULES}.items()}
    confidence.update({rule_id: conf for rule_id, _, _, conf in duplicates.RULES.values()})
    for rule_id, conf in confidence.items():
        assert contract[rule_id]["confidence"] == conf, rule_id
        assert contract[rule_id]["hidden_by_default"] == (conf == "low"), rule_id
    # the sheet: feature envy and the type-check chain (OCP) are low confidence and hidden
    assert {rule_id for rule_id, conf in confidence.items() if conf == "low"} == {"SMELL_FEATURE_ENVY", "SOLID_OCP"}

"""The rule catalogue shared by analyzer implementations."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping


@dataclass(frozen=True)
class Rule:
    """Metadata for a finding rule."""

    rule_id: str
    category: str
    title: str
    severity: str = "warning"
    description: str = ""
    thresholds: Mapping[str, Any] = MappingProxyType({})


def load_catalog() -> Mapping[str, Rule]:
    """Load the canonical analyzer rules from the shared contract."""

    path = Path(__file__).resolve().parents[4] / "contract" / "rules_catalog.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise ValueError(f"invalid rules catalogue: {path}")
    return MappingProxyType({
        item["rule_id"]: Rule(
            rule_id=item["rule_id"],
            category=item["category"],
            title=item["title"],
            severity=item["severity"],
            description=item["why"],
        )
        for item in rules
    })


_CATALOG: Mapping[str, Rule] = load_catalog()


def canonical_rule_id(rule_id: str) -> str:
    """Translate legacy scanner IDs to the IDs exposed by the contract."""

    if rule_id.startswith("SECURITY_GITLEAKS_"):
        return "SECURITY_HARDCODED_SECRET"
    if rule_id == "SECURITY_INSECURE_CONFIG":
        return "SECURITY_DEBUG_ENABLED"
    if rule_id.endswith("_JS"):
        return rule_id[:-3]
    return rule_id


def get_rule(rule_id: str) -> Rule:
    """Return a rule or fail loudly when an analyzer uses an unknown rule."""

    try:
        return _CATALOG[canonical_rule_id(rule_id)]
    except KeyError as exc:
        raise KeyError(f"unknown intelligence rule_id: {rule_id}") from exc

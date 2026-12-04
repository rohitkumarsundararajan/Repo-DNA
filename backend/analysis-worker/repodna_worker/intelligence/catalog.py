"""The rule catalogue shared by analyzer implementations."""

from __future__ import annotations

from dataclasses import dataclass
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


# Keep this catalogue deliberately data-only. Analyzer owners can add their
# rules without changing the contract consumed by the rest of the worker.
_CATALOG: dict[str, Rule] = {
    "SMELL_LONG_METHOD": Rule(
        "SMELL_LONG_METHOD",
        "smell",
        "Long method",
        severity="medium",
        description="Long functions are hard to read, test and change safely.",
    ),
    "SMELL_GOD_CLASS": Rule(
        "SMELL_GOD_CLASS",
        "smell",
        "God class",
        severity="medium",
        description="A class with too many methods and fields does too many jobs, so every change risks breaking something else.",
    ),
    "SMELL_LONG_PARAM_LIST": Rule(
        "SMELL_LONG_PARAM_LIST",
        "smell",
        "Long parameter list",
        severity="low",
        description="Many parameters make calls error-prone and hint that data belongs together.",
    ),
    "SMELL_DEEP_NESTING": Rule(
        "SMELL_DEEP_NESTING",
        "smell",
        "Deep nesting",
        severity="medium",
        description="Deeply nested code is hard to follow and to test.",
    ),
    "SMELL_HIGH_COMPLEXITY": Rule(
        "SMELL_HIGH_COMPLEXITY",
        "smell",
        "High complexity",
        severity="medium",
        description="Many branches mean many paths to test and more places for bugs.",
    ),
    "SMELL_GOD_MODULE": Rule(
        "SMELL_GOD_MODULE",
        "smell",
        "God module",
        severity="medium",
        description="A file that holds too much code is hard to navigate and merge.",
    ),
    "SMELL_ORPHAN_FILE": Rule(
        "SMELL_ORPHAN_FILE",
        "smell",
        "Possibly unused file",
        severity="low",
        description="No other file imports it and it is not a known entry point, so it may be dead code.",
    ),
    "SMELL_FEATURE_ENVY": Rule(
        "SMELL_FEATURE_ENVY",
        "smell",
        "Possible feature envy",
        severity="low",
        description="A method that mostly uses another class's data may belong in that class.",
    ),
    "SECURITY_SQL_INJECTION": Rule(
        "SECURITY_SQL_INJECTION",
        "security",
        "potential SQL injection",
        description="potential SQL injection from dynamically concatenated query text.",
    ),
    "SECURITY_EVAL_EXEC": Rule(
        "SECURITY_EVAL_EXEC",
        "security",
        "potential dynamic code execution",
        description="potential use of eval, exec, or an equivalent dynamic-code API.",
    ),
    "SECURITY_UNSAFE_DESERIALIZATION": Rule(
        "SECURITY_UNSAFE_DESERIALIZATION",
        "security",
        "potential unsafe deserialization",
        description="potential deserialization of untrusted data using an unsafe loader.",
    ),
    "SECURITY_WEAK_HASH": Rule(
        "SECURITY_WEAK_HASH",
        "security",
        "potential weak password hash",
        description="potential use of MD5 or SHA-1 for password or secret material.",
    ),
    "SECURITY_INSECURE_CONFIG": Rule(
        "SECURITY_INSECURE_CONFIG",
        "security",
        "potential insecure configuration",
        description="potential debug, TLS verification, or wildcard CORS configuration.",
    ),
    "SECURITY_GITLEAKS_AWS_ACCESS_KEY": Rule(
        "SECURITY_GITLEAKS_AWS_ACCESS_KEY",
        "security",
        "potential AWS access key",
        description="potential AWS access key detected in repository content.",
    ),
    "SECURITY_GITLEAKS_GITHUB_TOKEN": Rule(
        "SECURITY_GITLEAKS_GITHUB_TOKEN",
        "security",
        "potential GitHub token",
        description="potential GitHub token detected in repository content.",
    ),
    "SECURITY_GITLEAKS_SLACK_TOKEN": Rule(
        "SECURITY_GITLEAKS_SLACK_TOKEN",
        "security",
        "potential Slack token",
        description="potential Slack token detected in repository content.",
    ),
    "SECURITY_GITLEAKS_PRIVATE_KEY": Rule(
        "SECURITY_GITLEAKS_PRIVATE_KEY",
        "security",
        "potential private key",
        description="potential private key material detected in repository content.",
    ),
}


def load_catalog() -> Mapping[str, Rule]:
    """Return the immutable rule catalogue."""

    return MappingProxyType(_CATALOG.copy())


def get_rule(rule_id: str) -> Rule:
    """Return a rule or fail loudly when an analyzer uses an unknown rule."""

    try:
        return _CATALOG[rule_id]
    except KeyError as exc:
        raise KeyError(f"unknown intelligence rule_id: {rule_id}") from exc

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

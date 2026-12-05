"""Turn scanner hits into catalogue-backed findings."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any

from ..catalog import canonical_rule_id
from ..fingerprint import assign_occurrences
from ..models import Finding

_CATALOG_PATH = Path(__file__).resolve().parents[5] / "contract" / "rules_catalog.json"


@lru_cache(maxsize=1)
def _security_rules() -> dict[str, dict]:
    rules = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))["rules"]
    return {rule["rule_id"]: rule for rule in rules if rule["category"] == "security"}


def _enclosing_symbol(parsed_files: Sequence[Any], file: str, line: int) -> str:
    """Name of the innermost parsed function around `line`, or "" if none."""

    for parsed in parsed_files:
        if PurePosixPath(str(parsed.path).replace("\\", "/")).as_posix() != file:
            continue
        around = [f for f in parsed.functions if f.start_line <= line <= f.end_line]
        if around:
            return min(around, key=lambda f: f.end_line - f.start_line).name
    return ""


def normalize_findings(
    tool: str, hits: Iterable[dict], parsed_files: Sequence[Any] = ()
) -> list[Finding]:
    """Build findings. Evidence never holds matched code or a secret value."""

    findings: list[Finding] = []
    for hit in sorted(hits, key=lambda h: (h["file"], h["line"], h["rule_id"])):
        rule_id = canonical_rule_id(hit["rule_id"])
        rule = _security_rules().get(rule_id)
        if rule is None:
            raise KeyError(f"unknown security rule_id: {rule_id}")
        findings.append(
            Finding(
                rule_id=rule_id,
                category="security",
                file=hit["file"],
                line=hit["line"],
                symbol=_enclosing_symbol(parsed_files, hit["file"], hit["line"]),
                message=rule["title"],
                severity=rule["severity"],
                confidence=rule["confidence"],
                evidence={
                    "file": hit["file"],
                    "line": hit["line"],
                    "line_end": hit["line_end"],  # the runner moves this to line_end
                    "rule_id": rule_id,
                    "tool": tool,
                },
            )
        )
    return assign_occurrences(findings)

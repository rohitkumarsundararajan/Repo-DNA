"""Run gitleaks (always with --redact) and read its JSON report."""

from __future__ import annotations

import json
from pathlib import Path

from ...sandbox.scan_container import PARTIAL_MARKER, run_scanner
from .semgrep_runner import ToolRun, relative_path


def run_gitleaks(repo_path: Path) -> ToolRun:
    output = run_scanner(repo_path, "gitleaks")
    if output.startswith(PARTIAL_MARKER):
        return ToolRun("PARTIAL", reason="gitleaks timed out")
    try:
        # Only these fields are copied. Match, Secret and friends are never kept.
        hits = [
            {
                "rule_id": "SECURITY_HARDCODED_SECRET",
                "file": relative_path(item["File"]),
                "line": int(item["StartLine"]),
                "line_end": int(item.get("EndLine") or item["StartLine"]),
            }
            for item in json.loads(output)
        ]
    except (ValueError, KeyError, TypeError, AttributeError):
        return ToolRun("PARTIAL", reason="gitleaks report was incomplete")
    # A default rule and a team rule can both match one secret: keep one per location.
    unique = {(hit["file"], hit["line"], hit["line_end"]): hit for hit in hits}
    return ToolRun("OK", list(unique.values()))

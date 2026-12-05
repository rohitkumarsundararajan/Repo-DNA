"""Run semgrep in the scanner container and read its JSON report."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ...sandbox.scan_container import PARTIAL_MARKER, run_scanner


@dataclass
class ToolRun:
    """Outcome of one scanner run. `reason` never contains scanner output."""

    status: str = "OK"  # OK | PARTIAL | SKIPPED
    hits: list[dict] = field(default_factory=list)  # only rule, file and lines
    reason: str | None = None


def relative_path(path: str) -> str:
    """Turn a path inside the scanner container into a repository path."""

    return path.removeprefix("/repo/").removeprefix("./")


def run_semgrep(repo_path: Path) -> ToolRun:
    output = run_scanner(repo_path, "semgrep")
    if output.startswith(PARTIAL_MARKER):
        return ToolRun("PARTIAL", reason="semgrep timed out")
    try:
        report = json.loads(output)
        hits = [
            {
                "rule_id": (item.get("extra", {}).get("metadata", {}).get("rule_id")
                            or item["check_id"].rsplit(".", 1)[-1]),
                "file": relative_path(item["path"]),
                "line": int(item["start"]["line"]),
                "line_end": int(item["end"]["line"]),
            }
            for item in report["results"]
        ]
        failed = any(error.get("level") == "error" for error in report.get("errors", []))
    except (ValueError, KeyError, TypeError, AttributeError):
        # The parse error is dropped on purpose so no scanner output leaks.
        return ToolRun("PARTIAL", reason="semgrep report was incomplete")
    if failed:
        return ToolRun("PARTIAL", hits, "semgrep could not scan every file")
    return ToolRun("OK", hits)

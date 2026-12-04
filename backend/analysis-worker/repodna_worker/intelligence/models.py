"""Common data contracts used by all intelligence analyzers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, Sequence


class SectionStatus(StrEnum):
    """Lifecycle state of an analyzer section."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETE = "complete"
    SKIPPED = "skipped"
    PARTIAL = "partial"
    FAILED = "failed"


@dataclass
class Finding:
    """A stable, user-visible analyzer finding."""

    rule_id: str
    file: str
    symbol: str | None = None
    line: int | None = None
    message: str = ""
    severity: str = "info"
    category: str = ""
    confidence: str | float | None = None
    evidence: Mapping[str, Any] = field(default_factory=dict)
    fingerprint: str | None = None
    body_hash: str | None = None


@dataclass
class SectionResult:
    """Result produced by one analyzer section."""

    status: SectionStatus = SectionStatus.PENDING
    findings: list[Finding] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass(frozen=True)
class AnalysisContext:
    """Read-only inputs shared by analyzers during one repository analysis."""

    repo_path: Path
    parsed_files: Sequence[Any] = field(default_factory=tuple)
    graph: Any = None
    layers: Mapping[str, Any] = field(default_factory=dict)
    core_result: Mapping[str, Any] = field(default_factory=dict)
    languages: Sequence[str] = field(default_factory=tuple)
    thresholds: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "repo_path", Path(self.repo_path).resolve())
        object.__setattr__(self, "languages", tuple(self.languages))
        object.__setattr__(self, "layers", MappingProxyType(dict(self.layers)))
        object.__setattr__(self, "core_result", MappingProxyType(dict(self.core_result)))
        object.__setattr__(self, "thresholds", MappingProxyType(dict(self.thresholds)))

    def __reduce__(self):
        """Keep immutable mapping fields picklable for process-based analyzers."""
        return (
            type(self),
            (
                self.repo_path,
                self.parsed_files,
                self.graph,
                dict(self.layers),
                dict(self.core_result),
                self.languages,
                dict(self.thresholds),
            ),
        )

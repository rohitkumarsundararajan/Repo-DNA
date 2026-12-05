"""The analyzers the pipeline runs. Add each new analyzer here when it is ready."""

from __future__ import annotations

from collections.abc import Mapping

from .models import AnalysisContext, SectionResult, SectionStatus
from .runner import SECTION_NAMES
from .documentation.checker import check_docs
from .security import run_security
from .smells.detectors import detect_smells
from .strengths.good_decisions import find_strengths
from .testmap.mapper import map_tests

NOT_READY_REASON = "analyzer not available yet"


def not_ready(_ctx: AnalysisContext) -> SectionResult:
    """Report a missing analyzer honestly instead of as an empty OK section."""

    return SectionResult(status=SectionStatus.SKIPPED, error=NOT_READY_REASON)


def not_ready_summary(
    ctx: AnalysisContext, _results: Mapping[str, SectionResult]
) -> SectionResult:
    return not_ready(ctx)


ANALYZERS = {name: not_ready for name in SECTION_NAMES}
ANALYZERS.update(security=run_security, smell=detect_smells, test=map_tests, doc=check_docs)
STRENGTH = find_strengths
DEBT = not_ready_summary

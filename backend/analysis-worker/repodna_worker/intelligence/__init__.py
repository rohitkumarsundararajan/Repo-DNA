"""Shared contracts and utilities for repository intelligence analyzers."""

from .fingerprint import assign_occurrences, make_fingerprint
from .models import AnalysisContext, Finding, SectionResult, SectionStatus

__all__ = [
    "AnalysisContext",
    "Finding",
    "SectionResult",
    "SectionStatus",
    "assign_occurrences",
    "make_fingerprint",
]

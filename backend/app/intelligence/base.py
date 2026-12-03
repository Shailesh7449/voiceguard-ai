"""Abstract interface for replaceable AI safety auditors."""

from collections.abc import Sequence
from typing import Protocol

from app.intelligence.schemas import AIAuditResult


class SafetyAuditor(Protocol):
    """Replaceable semantic safety auditing interface."""

    async def analyze_call(
        self,
        segments: Sequence[object],
        policies: Sequence[object],
    ) -> AIAuditResult:
        """Analyze transcript segments against active policies."""
        ...

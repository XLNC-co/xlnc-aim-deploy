"""A Score stand-in used when inspect_ai is not installed. Matches Inspect's Score.unscored() contract."""
from __future__ import annotations

import math
from typing import Any, Optional


class StandInScore:
    """Minimal Score used by the adapter tests and by callers without inspect_ai installed."""

    def __init__(
        self,
        value: Any,
        answer: Optional[str] = None,
        explanation: Optional[str] = None,
        metadata: Optional[dict] = None,
        reason: Optional[str] = None,
    ) -> None:
        self.value = value
        self.answer = answer
        self.explanation = explanation
        self.metadata = metadata
        self.reason = reason
        self.history = []

    @classmethod
    def unscored(
        cls,
        *,
        reason: Optional[str] = None,
        answer: Optional[str] = None,
        explanation: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> "StandInScore":
        return cls(
            value=math.nan,
            answer=answer,
            explanation=explanation,
            metadata=metadata,
            reason=reason,
        )

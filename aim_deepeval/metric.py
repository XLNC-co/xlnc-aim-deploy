"""DeepEval custom metric for AIM Deploy seat-order scoring.

AimMhcMetric scores a seat order (or ratings) the caller already holds and reports the MHC scale
location in logits with its standard error. threshold is required and has no default. is_successful()
means only "at or above your threshold". A refusal is never a number: the metric sets DeepEval's error
field and raises AimNotScored, and its score stays None.
"""
from __future__ import annotations

import asyncio
from typing import Any, Callable, Mapping, Optional

try:
    from deepeval.metrics import BaseMetric
    DEEPEVAL_AVAILABLE = True
except ImportError:  # DeepEval is optional; the stand-in mirrors the BaseMetric fields used here.
    DEEPEVAL_AVAILABLE = False

    class BaseMetric:  # type: ignore[no-redef]
        threshold: Optional[float] = None
        score: Optional[float] = None
        reason: Optional[str] = None
        success: Optional[bool] = None
        error: Optional[str] = None
        strict_mode: bool = False
        async_mode: bool = True
        verbose_mode: bool = False
        evaluation_model: Optional[str] = None
        skipped = False

        def is_successful(self) -> Optional[bool]:
            if self.error is not None:
                self.success = False
            elif self.threshold is None or self.score is None:
                self.success = None
            else:
                self.success = self.score >= self.threshold
            return self.success

        @property
        def __name__(self):
            return "Base Metric"


from aim_deepeval.scoring import (
    LABEL,
    AimNotScored,
    check_threshold,
    evaluate_order,
    live_seat_order,
    looks_like_order,
    order_from_ratings,
)


class AimMhcMetric(BaseMetric):
    """AIM Deploy location as a DeepEval metric.

    threshold: required, on the logit scale. Missing or None raises ValueError.
    Seat order source, in order: test_case.metadata["seat_order"], then test_case.actual_output when it
    is a seat order (JSON text or mapping), then metadata["ratings"] with metadata["level"] (or the
    level given to the metric).
    live=True opts in to live judge calls through the existing live_judge command with the caller's own
    key; actual_output is then the text to rate, and level and judges are required.
    """

    def __init__(
        self,
        threshold: Any = None,
        *,
        pack: Optional[str] = None,
        level: Optional[int] = None,
        live: bool = False,
        judges: Optional[str] = None,
        reads: Optional[int] = None,
        max_calls: Optional[int] = None,
        scorer: Optional[Callable] = None,
        live_runner: Optional[Callable] = None,
        async_mode: bool = True,
        verbose_mode: bool = False,
    ) -> None:
        self.threshold = check_threshold(threshold)
        self.pack = pack
        self.level = level
        self.live = live is True
        self.judges = judges
        self.reads = reads
        self.max_calls = max_calls
        self._scorer = scorer
        self._live_runner = live_runner
        self.async_mode = async_mode
        self.verbose_mode = verbose_mode
        self.strict_mode = False
        self.include_reason = True
        self.score = None
        self.reason = None
        self.success = None
        self.error = None
        self.evaluation_model = None
        self.result_document: Optional[dict] = None
        self.standard_error: Optional[float] = None

    @property
    def __name__(self):
        return "AIM MHC location"

    def _order_from_case(self, test_case: Any) -> Any:
        metadata = getattr(test_case, "metadata", None) or {}
        if not isinstance(metadata, Mapping):
            metadata = {}
        actual = getattr(test_case, "actual_output", None)
        if self.live:
            text = actual if isinstance(actual, str) else getattr(test_case, "input", None)
            return live_seat_order(
                text, level=metadata.get("level", self.level), judges=self.judges,
                reads=self.reads, pack=self.pack, runner=self._live_runner, max_calls=self.max_calls,
            )
        if metadata.get("seat_order") is not None:
            return metadata["seat_order"]
        if looks_like_order(actual):
            return actual
        if metadata.get("ratings") is not None:
            return order_from_ratings(metadata.get("level", self.level), metadata["ratings"])
        raise AimNotScored(
            "Not scored: no seat order was found. Put a seat order in metadata['seat_order'], or a seat "
            "order as JSON in actual_output, or ratings in metadata['ratings'] with metadata['level']. "
            + LABEL
        )

    def _not_scored(self, exc: AimNotScored):
        self.score = None
        self.success = None
        self.standard_error = None
        self.result_document = exc.document
        self.error = str(exc)
        self.reason = str(exc)
        raise exc

    def measure(self, test_case: Any, *args, **kwargs) -> Optional[float]:
        self.error = None
        self.score = None
        self.success = None
        self.result_document = None
        try:
            order = self._order_from_case(test_case)
            outcome = evaluate_order(order, self.threshold, pack=self.pack, scorer=self._scorer)
        except AimNotScored as exc:
            self._not_scored(exc)
        self.result_document = outcome["document"]
        self.score = outcome["location"]
        self.standard_error = outcome["se"]
        self.reason = outcome["reason"]
        self.success = outcome["at_or_above"]
        return self.score

    async def a_measure(self, test_case: Any, *args, **kwargs) -> Optional[float]:
        return await asyncio.to_thread(self.measure, test_case)

    def is_successful(self) -> Optional[bool]:
        """True only when the location is at or above your threshold. None when nothing was scored."""
        if self.error is not None or self.score is None:
            self.success = None
            return None
        self.success = self.score >= self.threshold
        return self.success

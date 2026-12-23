"""Inspect AI adapter for AIM Deploy seat-order scoring. Optional; Inspect AI is not a runtime dependency.

The adapter scores a seat order with aim.deploy.seat_scoring.score_order_document and maps the result to an
Inspect Score. A refusal becomes Score.unscored(), never 0, pass, or fail. A scored result carries the location
in logits and its standard error. The location is a measurement, not a pass or fail.

The bundled packs are COMMUNITY / UNSIGNED and are not a credential.
"""
from aim_inspect.scorer import aim_seat_scorer, score_seat_order

__all__ = ["aim_seat_scorer", "score_seat_order"]

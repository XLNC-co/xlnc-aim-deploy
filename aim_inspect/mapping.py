"""Map an AIM Deploy seat result document to an Inspect Score. No network, no live judge calls."""
from __future__ import annotations

import math
from typing import Any, Mapping, Optional

from aim.deploy.severity import RESULT_LABEL

PACK_NOTICE = RESULT_LABEL
NOT_A_CREDENTIAL = (
    "The bundled packs are COMMUNITY / UNSIGNED and are not a credential."
)
LOCATION_NOTE = (
    "The location is in logits on the Oct 25, 2026 linked calibration scale. "
    "It is a measurement, not a pass or fail."
)


def score_class(score_cls: Optional[type] = None) -> type:
    """Inspect's Score when inspect_ai is installed, otherwise the local stand-in."""
    if score_cls is not None:
        return score_cls
    try:
        from inspect_ai.scorer import Score
        return Score
    except ImportError:
        from aim_inspect.standin import StandInScore
        return StandInScore


def _notice_block() -> str:
    return PACK_NOTICE + "\n" + NOT_A_CREDENTIAL


def _calibration_age_metadata(pack_id=None):
    from aim.deploy.calibration_age import calibration_age
    return calibration_age(pack_id)


def document_to_score(document: Mapping[str, Any], *, score_cls: Optional[type] = None, pack_id=None):
    """Turn one seat result document into an Inspect Score.

    A refusal maps to Score.unscored(). The refusal code is the score reason. The refusal message is kept in
    the explanation and in metadata. A scored result uses a dict value with location and se. The location is
    never turned into a pass or fail.
    """
    Score = score_class(score_cls)
    notice = _notice_block()
    if not document.get("scored"):
        refusal = document.get("refusal") or {}
        code = refusal.get("code") or "INTERNAL_ERROR"
        message = refusal.get("message") or "The order was not scored."
        explanation = (
            "Not scored. Refusal " + str(code) + ": " + str(message) + "\n" + notice
        )
        metadata = {
            "scored": False,
            "refusal_code": code,
            "refusal_message": message,
            "refusal": dict(refusal) if isinstance(refusal, Mapping) else refusal,
            "pack_notice": PACK_NOTICE,
            "not_a_credential": NOT_A_CREDENTIAL,
            "result_document": dict(document),
            "calibration_age": _calibration_age_metadata(pack_id),
        }
        return Score.unscored(
            reason=str(code),
            explanation=explanation,
            metadata=metadata,
        )

    location = document["location"]
    se = document["se"]
    block = document.get("block_lines") or []
    explanation_lines = list(block) if block else [
        notice,
        LOCATION_NOTE,
        "Location: %s logits" % location,
        "Standard error: %s" % se,
    ]
    if PACK_NOTICE not in "\n".join(explanation_lines):
        explanation_lines = [PACK_NOTICE] + explanation_lines
    if "not a credential" not in "\n".join(explanation_lines).lower():
        explanation_lines.append(NOT_A_CREDENTIAL)
    metadata = {
        "scored": True,
        "location": location,
        "se": se,
        "units": document.get("units"),
        "range_low": document.get("range_low"),
        "range_high": document.get("range_high"),
        "range_words": document.get("range_words"),
        "level_named_by_caller": document.get("level_named_by_caller"),
        "pack_notice": document.get("result_label") or PACK_NOTICE,
        "not_a_credential": NOT_A_CREDENTIAL,
        "claim_note": document.get("claim_note"),
        "location_note": LOCATION_NOTE,
        "result_document": dict(document),
        "calibration_age": _calibration_age_metadata(pack_id),
    }
    return Score(
        value={"location": location, "se": se},
        explanation="\n".join(explanation_lines),
        metadata=metadata,
    )


def is_unscored_value(value: Any) -> bool:
    """True when value is the NaN sentinel Inspect uses for Score.unscored()."""
    return isinstance(value, float) and math.isnan(value)

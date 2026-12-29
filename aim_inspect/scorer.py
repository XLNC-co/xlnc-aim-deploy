"""Score a seat order with the AIM Deploy scorer and return an Inspect Score. Offline only."""
from __future__ import annotations

from typing import Any, Optional

from aim.deploy import seat_data as sd
from aim.deploy import seat_scoring as ss

from aim_inspect.mapping import document_to_score


def _load_data(pack: Optional[str]):
    from aim.deploy.pack_select import load_seat_data as load_resolved_seat_data
    return load_resolved_seat_data(pack_id=pack)


def score_seat_order(order: Any, *, pack: Optional[str] = None, score_cls: Optional[type] = None):
    """Score one seat order and map the result to an Inspect Score.

    order is a seat order mapping, JSON text, or UTF-8 bytes (schema aim.deploy.seat_order.v1). pack names a
    seat pack; without it the default pack is used. Scoring is offline: no judge call, no key, no network.
    """
    data = None
    try:
        data = _load_data(pack)
    except sd.SeatDataRefused as e:
        document = ss.refusal_document(e.code, detail=e.detail, file=e.file)
        return document_to_score(document, score_cls=score_cls, pack_id=pack)
    except Exception as e:
        from aim.deploy.pack_select import PackSelectError
        if not isinstance(e, PackSelectError):
            raise
        if e.code == "PACK_UNKNOWN":
            document = ss.refusal_document("PACK_UNKNOWN", file=pack)
        else:
            document = ss.refusal_document("SEAT_DATA_INVALID", file=getattr(e, "file", None))
        return document_to_score(document, score_cls=score_cls, pack_id=pack)
    document = ss.score_order_document(order, data=data)
    return document_to_score(document, score_cls=score_cls, pack_id=pack)


def _order_from_sample(state: Any, target: Any) -> Any:
    metadata = getattr(state, "metadata", None) or {}
    if isinstance(metadata, dict) and metadata.get("seat_order") is not None:
        return metadata["seat_order"]
    text = getattr(target, "text", None)
    if text:
        return text
    output = getattr(state, "output", None)
    completion = getattr(output, "completion", None)
    if completion:
        return completion
    return getattr(state, "input_text", None)


def _pack_from_sample(state: Any) -> Optional[str]:
    metadata = getattr(state, "metadata", None) or {}
    if isinstance(metadata, dict):
        pack = metadata.get("pack")
        if isinstance(pack, str) and pack:
            return pack
    return None


def aim_seat_scorer():
    """Inspect scorer factory. Requires inspect_ai. Reads the seat order from sample metadata, target, or output.

    Metrics are per-key means of location and standard error. They are not accuracy, pass rate, or a 0 to 1 score.
    """
    try:
        from inspect_ai.scorer import mean, scorer, stderr
    except ImportError as e:
        raise ImportError(
            "aim_seat_scorer requires inspect_ai, an optional dependency. "
            "Install it in a separate environment with: "
            "python3 -m pip install -r aim_inspect/requirements-inspect.txt"
        ) from e

    @scorer(metrics={"location": [mean(), stderr()], "se": [mean()]})
    def aim_seat_order():
        async def score(state, target):
            return score_seat_order(
                _order_from_sample(state, target),
                pack=_pack_from_sample(state),
            )

        return score

    return aim_seat_order()

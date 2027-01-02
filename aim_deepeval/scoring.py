"""Offline seat-order scoring shared by the DeepEval metric and the promptfoo assertion.

Uses the existing seat scorer only (aim.deploy.seat_scoring.score_order_document). No new scoring math.
The default path scores a seat order, or ratings, that the caller already holds: no judge call, no key,
no network. Live judge calls happen only when the caller opts in, and then only through the existing
live_judge command (aim.deploy.tools.live_judge --live), which reads the caller's own key from the
environment. This module adds no network code.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from aim.deploy import seat_data as sd
from aim.deploy import seat_scoring as ss

LABEL = "COMMUNITY / UNSIGNED: not from a signed XLNC calibration pack. Not a credential."
THRESHOLD_MEANING = "at or above your threshold"
THRESHOLD_REQUIRED = (
    "threshold is required and has no default. Set your own threshold on the logit scale "
    "(the MHC scale location). The result only says whether the estimate is at or above your "
    "threshold. You choose the threshold, and XLNC does not recommend one."
)


class AimNotScored(Exception):
    """The order was refused or could not be scored. It is never a number and never a yes-or-no result."""

    def __init__(self, message: str, document: Optional[Mapping[str, Any]] = None):
        super().__init__(message)
        self.document = dict(document) if isinstance(document, Mapping) else document


def check_threshold(threshold: Any) -> float:
    """Return the caller's threshold as a float. Missing, None, bool or non-finite raises ValueError."""
    if threshold is None:
        raise ValueError(THRESHOLD_REQUIRED)
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ValueError("threshold must be a finite number on the logit scale. " + THRESHOLD_REQUIRED)
    value = float(threshold)
    if not math.isfinite(value):
        raise ValueError("threshold must be a finite number on the logit scale. " + THRESHOLD_REQUIRED)
    return value


def _load_data(pack: Optional[str]):
    from aim.deploy.pack_select import load_seat_data as load_resolved_seat_data
    return load_resolved_seat_data(pack_id=pack)


def score_document(order: Any, pack: Optional[str] = None) -> dict:
    """Score one seat order offline and return the result document (a refusal is a document too)."""
    try:
        data = _load_data(pack)
    except sd.SeatDataRefused as e:
        return ss.refusal_document(e.code, detail=e.detail, file=e.file)
    except Exception as e:
        from aim.deploy.pack_select import PackSelectError
        if not isinstance(e, PackSelectError):
            raise
        if e.code == "PACK_UNKNOWN":
            return ss.refusal_document("PACK_UNKNOWN", file=pack)
        return ss.refusal_document("SEAT_DATA_INVALID", file=getattr(e, "file", None))
    return ss.score_order_document(order, data=data)


def looks_like_order(value: Any) -> bool:
    if isinstance(value, Mapping):
        return "ratings" in value or "level" in value or "schema" in value
    if isinstance(value, (bytes, bytearray)):
        try:
            value = bytes(value).decode("utf-8")
        except UnicodeDecodeError:
            return False
    if isinstance(value, str):
        text = value.strip()
        if not text.startswith("{"):
            return False
        try:
            parsed = json.loads(text)
        except ValueError:
            return False
        return isinstance(parsed, Mapping) and looks_like_order(parsed)
    return False


def order_from_ratings(level: Any, ratings: Any) -> dict:
    if level is None or ratings is None:
        raise AimNotScored(
            "Not scored: no seat order was given. Give a seat order (schema aim.deploy.seat_order.v1), "
            "or ratings with the level you named."
        )
    return {"schema": ss.ORDER_SCHEMA, "level": level, "ratings": ratings}


def live_seat_order(text: str, *, level: int, judges: str, reads: Optional[int] = None,
                    pack: Optional[str] = None, runner: Optional[Callable] = None,
                    max_calls: Optional[int] = None) -> Any:
    """Opt-in live judge calls through the existing live_judge command. The key is the caller's own.

    Runs: python -B -m aim.deploy.tools.live_judge --live --level L --judges J --text T --out ORDER
    --max-calls N limits the judge calls; without it the limit is the number of judges times the reads.
    Returns the seat order that live_judge wrote. Raises AimNotScored when the run did not finish.
    """
    if not isinstance(text, str) or not text.strip():
        raise AimNotScored("Not scored: live judge calls need the text to rate.")
    if level is None or not judges:
        raise AimNotScored("Not scored: live judge calls need the level you named and the judges to call.")
    try:
        n_reads = 1 if reads is None else int(reads)
        n_judges = len([j for j in str(judges).split(",") if j.strip()])
        limit = n_judges * n_reads if max_calls is None else max_calls
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError
    except (TypeError, ValueError):
        raise AimNotScored("Not scored: reads and max_calls must give a positive whole number of calls.") from None
    with tempfile.TemporaryDirectory(prefix="aim-live-") as tmp:
        text_path = Path(tmp) / "text.txt"
        order_path = Path(tmp) / "order.json"
        text_path.write_text(text, encoding="utf-8")
        cmd = [sys.executable, "-B", "-m", "aim.deploy.tools.live_judge", "--live",
               "--level", str(level), "--judges", str(judges), "--text", str(text_path),
               "--out", str(order_path), "--max-calls", str(limit)]
        if reads is not None:
            cmd += ["--reads", str(reads)]
        if pack:
            cmd += ["--pack", str(pack)]
        env = dict(os.environ)
        root = str(Path(__file__).resolve().parents[1])
        env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        run = runner or subprocess.run
        proc = run(cmd, capture_output=True, text=True, env=env, cwd=tmp)
        code = getattr(proc, "returncode", None)
        if code != 0 or not order_path.is_file():
            raise AimNotScored(
                "Not scored: the live judge run did not finish with a complete seat order (exit %s). %s"
                % (code, LABEL)
            )
        return order_path.read_text(encoding="utf-8")


def evaluate_order(order: Any, threshold: float, *, pack: Optional[str] = None,
                   scorer: Optional[Callable[[Any, Optional[str]], dict]] = None) -> dict:
    """Score the order and compare the location with the caller's threshold.

    Returns {"document", "location", "se", "at_or_above", "reason"}.
    Raises AimNotScored for a refusal or a result without a finite location. Never returns 0 for those.
    """
    document = (scorer or score_document)(order, pack)
    if not isinstance(document, Mapping) or not document.get("scored"):
        refusal = (document or {}).get("refusal") if isinstance(document, Mapping) else None
        refusal = refusal if isinstance(refusal, Mapping) else {}
        code = refusal.get("code") or "NOT_SCORED"
        message = refusal.get("message") or "The order was not scored."
        raise AimNotScored(
            "Not scored. Refusal %s: %s A refusal is never a number and never a yes-or-no result. %s"
            % (code, message, LABEL),
            document=document if isinstance(document, Mapping) else None,
        )
    location = document.get("location")
    se = document.get("se")
    if (isinstance(location, bool) or not isinstance(location, (int, float)) or not math.isfinite(location)):
        raise AimNotScored("Not scored: the result has no finite location. " + LABEL, document=document)
    at_or_above = float(location) >= threshold
    se_text = "not reported" if se is None else "%.3f" % float(se)
    reason = (
        "Estimate: %+.3f logits. Standard error: %s. At or above your threshold: %s, based on the "
        "estimate alone, not its standard error. COMMUNITY / UNSIGNED: not from a signed XLNC "
        "calibration pack. Not a credential."
        % (float(location), se_text, "yes" if at_or_above else "no")
    )
    return {
        "document": dict(document),
        "location": float(location),
        "se": se,
        "at_or_above": at_or_above,
        "reason": reason,
    }

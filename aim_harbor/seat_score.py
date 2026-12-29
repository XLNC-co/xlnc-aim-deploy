"""The seat path of the add-on: score a work product's fake seat ratings with the Cal-2027.01 seats. Stdlib only.

The scoring is the release's: aim.deploy.seat_scoring.score_order_document, run in a child process
(.venv/bin/python -B -m aim_harbor.seat_child, the interpreter of release_score.release_python()). This module builds
the order document, hands its text to the child, keeps the result document whole in a seat block and maps a refusal
to an AIM error class by the refusal's kind. It computes no number and holds no copy of a sentence, a schema id, a
level list or a pin of the release: each is read from aim.deploy.seat_data or aim.deploy.seat_scoring, whose module
tops need no numpy, so the Harbor process can import them.

Seat block (schema aim_harbor.seat_block.v1), exactly five keys: schema, result (the result document, unchanged and
whole), calibration_version (the document's own), row_key, error (null for a scored trial; for a refusal the
refusal's message).
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from aim.deploy import seat_data as sd
from aim.deploy import seat_scoring as ss

from aim_harbor import contract as C
from aim_harbor import release_score as RS

REPO = Path(__file__).resolve().parent.parent
SEAT_SOURCE_NAME = "published_cal_2027_01_seats"
FAKE_SEAT_SCHEMA = "aim_harbor.fake_seat_judges.v1"
FAKE_SEAT_LABEL = "FAKE SEAT JUDGES. test-only fixture"
FAKE_SEAT_JUDGES_DIR = REPO / "harbor" / "datasets" / "aim-panel-fixture" / "_judges" / "fake_seats"
FAKE_SEAT_JUDGES_FILE = "FAKE_SEAT_JUDGES.json"
SEAT_BLOCK_SCHEMA = "aim_harbor.seat_block.v1"
SEAT_BLOCK_KEYS = ("schema", "result", "calibration_version", "row_key", "error")
SEAT_BLOCK_FILE = "seat_block.json"

# A refusal is mapped by its kind (the kinds of aim.deploy.seat_data.KINDS); a kind not named here is internal.
_ERROR_BY_KIND = {"order": C.AimGateFailed, "no_estimate": C.AimNoEstimate, "data": C.AimPreflightError,
                  "environment": C.AimPreflightError, "internal": C.AimUnexpectedError}


# ------------------------------------------------------------------------------------------------- calibration
def seat_calibration_version() -> str:
    """The calibration version of the seat data in this tree, as the release computes it."""
    try:
        from aim.deploy.pack_select import load_seat_data as load_resolved_seat_data
        return load_resolved_seat_data().calibration_version
    except sd.SeatDataRefused as e:
        raise C.AimPreflightError(str(e)) from None


# ------------------------------------------------------------------------------------------------- fake seat judges
def fake_seat_order(text: bytes, level: int, fixtures_dir=None) -> str:
    """The order document text for a work product: the fake seat ratings the fixture holds for this text at this
    level, handed on as the fixture holds them. A text or a level the fixture has no ratings for is AimJudgeError."""
    d = Path(fixtures_dir) if fixtures_dir is not None else FAKE_SEAT_JUDGES_DIR
    p = d / FAKE_SEAT_JUDGES_FILE
    try:
        doc = json.loads(p.read_bytes())
    except (OSError, ValueError) as e:
        raise C.AimJudgeError(f"FAKE_SEAT_JUDGES_UNREADABLE: {p.name}: {type(e).__name__}") from None
    if not isinstance(doc, dict) or doc.get("schema") != FAKE_SEAT_SCHEMA or doc.get("label") != FAKE_SEAT_LABEL:
        raise C.AimJudgeError(f"FAKE_SEAT_JUDGES_SCHEMA: {p.name} is not a labeled {FAKE_SEAT_SCHEMA} file")
    fid = C.fixture_id_for_text(bytes(text))
    fx = (doc.get("fixtures") or {}).get(fid) if isinstance(doc.get("fixtures"), dict) else None
    if not isinstance(fx, dict):
        raise C.AimJudgeError(f"FAKE_SEAT_FIXTURE_UNKNOWN: the fake seat judges hold no ratings for this text "
                              f"(fixture id {fid})")
    levels = fx.get("levels")
    try:
        key = json.dumps(level)
    except (TypeError, ValueError):
        key = None
    if not isinstance(levels, dict) or key not in levels:
        raise C.AimJudgeError(f"FAKE_SEAT_LEVEL_UNKNOWN: the fake seat judges hold no ratings for this text at level "
                              f"{key}")
    return json.dumps({"schema": ss.ORDER_SCHEMA, "level": level, "ratings": levels[key]})


# ------------------------------------------------------------------------------------------------- the child
def _no_document(reason: str) -> C.AimResultInvalid:
    return C.AimResultInvalid(f"SEAT_NO_DOCUMENT: the seat child gave no result document ({reason})")


def _seat_child_env() -> dict:
    """Child environment for the seat path, including AIM_PACKS_DIR when the parent has it."""
    env = dict(RS._child_env())
    if "AIM_PACKS_DIR" in os.environ:
        env["AIM_PACKS_DIR"] = os.environ["AIM_PACKS_DIR"]
    return env


def run_seat(order_text: str, *, timeout_s: float = 120.0) -> dict:
    """Hand the order text to the child and return the result document it wrote. No document (the child did not
    start, a timeout, output that is not one result document) is AimResultInvalid."""
    try:
        r = subprocess.run([str(RS.release_python()), "-B", "-m", "aim_harbor.seat_child"],
                           input=str(order_text).encode("utf-8"), capture_output=True, timeout=timeout_s,
                           cwd=str(REPO), env=_seat_child_env())
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        raise _no_document(type(e).__name__) from None
    try:
        document = json.loads(r.stdout.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise _no_document(f"exit {r.returncode}") from None
    if not isinstance(document, dict) or sorted(document) != sorted(ss.RESULT_KEYS):
        raise _no_document(f"exit {r.returncode}")
    try:
        status = ss.exit_status_of(document)
    except (KeyError, TypeError):
        raise _no_document(f"exit {r.returncode}") from None
    if r.returncode != status:
        raise _no_document(f"exit {r.returncode}")
    return document


# ------------------------------------------------------------------------------------------------- the seat block
def seat_block(document: Mapping, *, row_key: Optional[str]) -> dict:
    """The seat block of one result document (scored or refused). The document is stored unchanged and whole."""
    refused = not document.get("scored")
    block = {"schema": SEAT_BLOCK_SCHEMA, "result": document, "calibration_version": document.get("calibration_version"),
             "row_key": row_key, "error": document["refusal"]["message"] if refused else None}
    validate_seat_block(block)
    return block


def validate_seat_block(block: Any) -> None:
    """The five keys; the result's keys are the release's result keys; error is null exactly when the result is
    scored, and is then the refusal's message."""
    if not isinstance(block, dict) or sorted(block) != sorted(SEAT_BLOCK_KEYS) or block["schema"] != SEAT_BLOCK_SCHEMA:
        raise C.AimResultInvalid(f"SEAT_BLOCK_INVALID: a seat block has exactly the keys {SEAT_BLOCK_KEYS}")
    res = block["result"]
    if not isinstance(res, dict) or sorted(res) != sorted(ss.RESULT_KEYS):
        raise C.AimResultInvalid("SEAT_BLOCK_INVALID: the result is not a whole result document")
    if block["calibration_version"] != res["calibration_version"]:
        raise C.AimResultInvalid("SEAT_BLOCK_INVALID: calibration_version is not the result's own")
    if block["row_key"] is not None and not isinstance(block["row_key"], str):
        raise C.AimResultInvalid("SEAT_BLOCK_INVALID: row_key is a string or null")
    if res["scored"] is True:
        if block["error"] is not None:
            raise C.AimResultInvalid("SEAT_BLOCK_INVALID: a scored result has no error")
    else:
        refusal = res.get("refusal")
        if (res["scored"] is not False or not isinstance(refusal, dict) or not isinstance(block["error"], str)
                or not block["error"] or block["error"] != refusal.get("message")):
            raise C.AimResultInvalid("SEAT_BLOCK_INVALID: a refused result carries the refusal's message as its error")


def error_for(document: Any) -> Exception:
    """The AIM error of a refusal, chosen by the refusal's kind; its text is the refusal's message, unchanged. No
    document (or no refusal in it) is AimResultInvalid."""
    refusal = document.get("refusal") if isinstance(document, Mapping) else None
    if not isinstance(refusal, Mapping) or not isinstance(refusal.get("message"), str):
        return _no_document("no refusal")
    cls = _ERROR_BY_KIND.get(refusal.get("kind"), C.AimUnexpectedError)
    message = refusal["message"]
    e = cls.__new__(cls)
    Exception.__init__(e, message)
    if isinstance(e, C.AimServiceRefused):
        e.code, e.detail, e.status = refusal.get("code"), message, None
    return e


# ------------------------------------------------------------------------------------------------- one work product
def score_seat_work_product(data: bytes, *, level, key_for: Callable[[Optional[str]], Optional[str]],
                            fixtures_dir=None, timeout_s: float = 120.0) -> dict:
    """The seat block for one work product (scored or refused). An empty work product, a fixture without ratings for
    the text or the level, and no document raise; a refusal is returned in the block (raise error_for(block["result"])
    to end the trial)."""
    data = bytes(data)
    if not data.strip():
        raise C.AimEmptyArtifact("the work product is empty")
    document = run_seat(fake_seat_order(data, level, fixtures_dir), timeout_s=timeout_s)
    return seat_block(document, row_key=key_for(document.get("calibration_version")))


def text_row_key(data: bytes, level, calibration_version: Optional[str]) -> str:
    return f"seat:text:{hashlib.sha256(data).hexdigest()}|level:{json.dumps(level)}|{calibration_version}"


def score_seat_text(text, *, level, fixtures_dir=None, timeout_s: float = 120.0) -> dict:
    """One text of the demo page, scored with the fake seat judges at one level. -> the seat block."""
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    return score_seat_work_product(data, level=level, fixtures_dir=fixtures_dir, timeout_s=timeout_s,
                                   key_for=lambda cal: text_row_key(data, level, cal))

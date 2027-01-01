"""Opt-in live judge calls with a caller-supplied Venice key. Default is offline: without --live and without
--dry-run this command refuses and makes zero network calls.

Usage:
  python3 -B -m aim.deploy.tools.live_judge --live --level L --judges a,b --text FILE
      [--prompt FILE] [--reads N] [--out ORDER.json] [--pack PACK_ID] [--score] [--max-calls N] [--surfaces FILE]
      [--mode fast|full] [--se-target LOGITS] [--max-dollars USD] [--cost-table FILE] [--max-seconds SECONDS]
      [--journal JOURNAL | --resume JOURNAL] [--record PATH] [--save-raw-replies]
      [--accept-rerouted-judges]
  python3 -B -m aim.deploy.tools.live_judge --dry-run --level L --judges a,b --text FILE [--prompt FILE] [...]
  python3 -B -m aim.deploy.tools.live_judge --help

The key is read from VENICE_API_KEY. It is never written to disk, logged, or placed in the order file.
Without --prompt, the built-in Model of Hierarchical Complexity (MHC) scale prompt is used.
--prompt FILE overrides that default and accepts both JSON prompt schemas.
Without --mode and without --se-target, --reads is a fixed count (default 1).
--mode fast|full and --se-target turn on adaptive early stopping through sequential_test and data/stop_config.
--max-dollars and --max-seconds are optional extra stops. Omitting them keeps today's behavior.
Each call is recorded in a journal (aim.deploy.run_journal) before the next call. A failed read never discards the
ratings already collected: they are saved as a partial order (exit 7) and --resume continues the run.
A run record (aim.deploy.run_record.v1) is written beside --out: what was asked of which model, with which settings and
prompt, the sha256 of each text and of each reply, the order and the result. It holds no text, no reply and no key;
--save-raw-replies adds the reply texts. Check it with python3 -B -m aim.deploy.tools.verify_record RECORD.json.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import shutil
import sys
import uuid
from dataclasses import replace
from pathlib import Path
from time import monotonic

from aim.deploy import run_record as RR
from aim.deploy.calibration_age import utc_now
from aim.deploy.live.call_limits import (
    COST_UNKNOWN_NOTE,
    MAX_FAILED_READS,
    OUT_OF_CREDIT_CODE,
    OUT_OF_CREDIT_NOTE,
    OUT_OF_TIME_CODES,
    REASON_COST_UNKNOWN,
    REASON_DOLLAR_LIMIT,
    REASON_FAILED_READS,
    REASON_JOURNAL_FAILED,
    REASON_NO_JUDGE_LEFT,
    REASON_OUT_OF_CREDIT,
    REASON_READS_MISSING,
    REASON_TIME_LIMIT,
    CostTableError,
    call_deadline,
    dollar_limit_would_exceed,
    load_cost_table,
    parse_limit_number,
    reserved_call_cost,
    time_limit_reached,
)
from aim.deploy.live.rating import (
    LEVELS,
    build_order,
    dumps_order,
    list_level_identities,
    load_pack_manifest,
    load_prompt,
    load_routes,
    load_surfaces,
    model_id_for,
    rate_one,
    rerouted_judges,
    rerouted_text,
)
from aim.deploy.live.venice import LiveError, redact_key
from aim.deploy.run_journal import SUFFIX as JOURNAL_SUFFIX
from aim.deploy.run_journal import JournalError, RunJournal, keep_earlier, make_header, read_journal, read_run

EXIT_OK = 0
EXIT_REFUSED = 2  # refused, nothing was called
EXIT_PARTIAL = 7  # stopped early, partial ratings saved
EXIT_ARGS = 64
EXIT_UNEXPECTED = 70
NO_JUDGE_CALLED = "No judge was called."
KEY_NAME = "VENICE_API_KEY"
VALUE_FLAGS = (
    "--level", "--judges", "--disable-judges", "--text", "--items", "--prompt", "--reads", "--out", "--pack",
    "--max-calls", "--surfaces", "--mode", "--se-target", "--max-dollars", "--cost-table",
    "--max-seconds", "--journal", "--resume", "--record",
)
SWITCHES = ("--live", "--dry-run", "--score", "--save-raw-replies", "--accept-rerouted-judges", "--help")
RECORD_SUFFIX = ".record.json"
COMPLETED = "COMPLETED"
MAX_FLAG_LINES = 10  # flagged lines named on standard error; the run record holds them all
MODES = ("fast", "full")


def _refuse(msg: str, key: str = "") -> int:
    sys.stderr.write(redact_key("live_judge refused: " + msg + "\n", key))
    return EXIT_REFUSED


def _args(msg: str) -> int:
    sys.stderr.write("live_judge refused: " + msg + ". Exit 64; nothing was called.\n")
    return EXIT_ARGS


def _out_target(path: str) -> Path:
    """The file --out names, with symbolic links followed so a rename lands on the real file."""
    if os.path.abspath(path).startswith("/dev/"):
        return Path(path)
    return Path(os.path.realpath(path))


def _is_stream(target: Path) -> bool:
    """A device or pipe such as /dev/stdout: written directly, because a rename would replace it."""
    if os.path.abspath(target).startswith("/dev/"):
        return True
    return target.exists() and not target.is_file() and not target.is_dir()


def _write_beside(target: Path, text: str) -> Path:
    """Write text to a new file in the folder of target. Nothing is left behind when that fails."""
    temp = target.with_name(".live_judge-" + uuid.uuid4().hex + ".tmp")
    try:
        with open(temp, "x", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        temp.unlink(missing_ok=True)
        raise
    return temp


def out_path_problem(path: str, flag: str = "--out"):
    """One plain sentence when a file could not be written to path, else None. Leaves no file behind."""
    try:
        target = _out_target(path)
        if target.is_dir():
            return "%s names a folder, not a file" % flag
        if target.exists() and not os.access(target, os.W_OK):
            return "the %s file is read-only" % flag
        if not _is_stream(target):
            _write_beside(target, "").unlink()
    except (OSError, ValueError) as exc:
        return "a file cannot be written in the folder of %s (%s)" % (flag, _why(exc))
    return None


def journal_path(got):
    """The journal file of this run: --resume, else --journal, else beside --out. None when there is no --out file."""
    for flag in ("--resume", "--journal"):
        if flag in got:
            return got[flag]
    if "--out" in got and not _is_stream(_out_target(got["--out"])):
        return got["--out"] + JOURNAL_SUFFIX
    return None


def journal_problem(got):
    """One plain sentence when the journal could not be kept, else None. Leaves no file behind."""
    path = journal_path(got)
    if path is None:
        return None
    flag = "--resume" if "--resume" in got else "--journal"
    problem = out_path_problem(path, flag)
    if problem:
        return problem
    if _is_stream(_out_target(path)):
        return "%s must name a regular file" % flag
    if "--out" in got and os.path.realpath(path) == os.path.realpath(got["--out"]):
        return "--out and the journal name the same file"
    if os.path.exists(path) and os.path.getsize(path):
        try:
            read_journal(path)
        except JournalError as exc:
            return "%s: %s" % (path, exc)
    return None


def record_path(got):
    """The run record of this run: --record, else beside --out. None when there is no --out file."""
    if "--record" in got:
        return got["--record"]
    if "--out" in got and not _is_stream(_out_target(got["--out"])):
        return got["--out"] + RECORD_SUFFIX
    return None


def record_problem(got):
    """One plain sentence when the run record could not be written, else None. Leaves no file behind."""
    path = record_path(got)
    if path is None:
        return "--save-raw-replies needs --out or --record" if "--save-raw-replies" in got else None
    flag = "--record" if "--record" in got else "the run record (--out with %s added)" % RECORD_SUFFIX
    for other, name in ((got.get("--out"), "--out"), (journal_path(got), "the journal")):
        if other is not None and os.path.realpath(path) == os.path.realpath(other):
            return "%s and %s name the same file" % (flag, name)
    inputs = [got[name] for name in ("--text", "--items", "--prompt", "--surfaces", "--cost-table") if name in got]
    return RR.path_problem(path, flag, inputs)


def _open_journal(got, header: dict):
    """The journal of this run, open for writing, or None. An earlier journal at the same path is kept."""
    path = journal_path(got)
    if path is None:
        return None
    if "--resume" in got:
        return RunJournal.resume(path, header)
    kept = keep_earlier(path)
    if kept is not None and kept[1]:
        sys.stderr.write("live_judge: an earlier unfinished run is kept as %s. Use --resume with that file to "
                         "continue it without repeating a paid call.\n" % kept[0])
    return RunJournal.create(path, header)


def _why(exc: Exception) -> str:
    return getattr(exc, "strerror", None) or type(exc).__name__


def _save_order(path, blob: str) -> bool:
    """Write the order by temporary file plus rename. False, with the reason on standard error, when that fails."""
    try:
        target = _out_target(path)
        if _is_stream(target):
            target.write_text(blob, encoding="utf-8")
            return True
        temp = _write_beside(target, blob)
        try:
            if target.exists():
                shutil.copymode(target, temp)
            os.replace(temp, target)
        except OSError:
            temp.unlink(missing_ok=True)
            raise
    except (OSError, ValueError) as exc:
        sys.stderr.write("live_judge: the order could not be written to --out (%s), so it is printed on standard "
                         "output instead.\n" % _why(exc))
        return False
    return True


def parse(argv):
    got, i = {}, 0
    while i < len(argv):
        flag = argv[i]
        if flag not in VALUE_FLAGS + SWITCHES:
            return None, "unknown argument"
        if flag in got:
            return None, flag + " given twice"
        if flag in SWITCHES:
            got[flag] = True
            i += 1
            continue
        if i + 1 >= len(argv) or argv[i + 1].startswith("--") or argv[i + 1] == "":
            return None, flag + " needs exactly one value"
        got[flag] = argv[i + 1]
        i += 2
    return got, None


def _level(text: str):
    raw = text[1:] if text[:1] in ("L", "l") else text
    if raw not in [str(n) for n in LEVELS]:
        return None
    return int(raw)


def _reads(text: str):
    if not text.isdigit():
        return None
    n = int(text)
    if n < 1:
        return None
    return n


def _positive_int(text: str):
    if not text.isdigit():
        return None
    return int(text)


def parse_mode(text: str):
    if text in MODES:
        return text
    return None


def parse_se_target(value):
    """A positive finite float, or None when the value is not usable."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _load_texts(got) -> tuple:
    """(texts, sha256 of the file they came from). The file is read once, so it may be a pipe."""
    if "--text" in got and "--items" in got:
        raise LiveError("ARGS", "give --text or --items, not both")
    if "--text" not in got and "--items" not in got:
        raise LiveError("ARGS", "missing --text or --items")
    data = Path(got["--text"] if "--text" in got else got["--items"]).read_bytes()
    # The same reading as Path.read_text: UTF-8, with every line end read as a newline.
    text = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8").read()
    return ([text] if "--text" in got else _items_in(text)), hashlib.sha256(data).hexdigest()


def _items_in(raw: str) -> list:
    try:
        doc = json.loads(raw)
    except ValueError:
        lines = [line for line in raw.splitlines() if line.strip()]
        if not lines:
            raise LiveError("ARGS", "the items file is empty")
        return lines
    if isinstance(doc, list) and all(isinstance(x, str) for x in doc):
        if not doc:
            raise LiveError("ARGS", "the items file is empty")
        return doc
    if isinstance(doc, dict) and isinstance(doc.get("items"), list) and all(isinstance(x, str) for x in doc["items"]):
        if not doc["items"]:
            raise LiveError("ARGS", "the items file is empty")
        return list(doc["items"])
    raise LiveError("ARGS", "the items file is not a list of texts")


def _help() -> str:
    return "\n".join((
        "Opt-in live judge calls. Without --live and without --dry-run this command refuses and makes no network call.",
        "python3 -B -m aim.deploy.tools.live_judge --live --level 10 --judges JUDGE --text TEXT.txt --out ORDER.json",
        "--dry-run validates the inputs, pack and surfaces, builds the requests, and prints the exact call count with zero network calls.",
        "--dry-run also checks that --out can be written and that the scorer can score the named judges at the level.",
        "The same checks run before the first live call (the scorer check with --mode, --se-target or --score). A failed check stops the command and no judge is called.",
        "In a dry run without --mode, --se-target and --score, a failed scorer check is only a warning: collecting those reads needs no scorer.",
        "Before the first call, and in a dry run, each text is checked for lines that read like a rating answer or like instructions to the judge. They are named on standard error and in the run record (text_flags). The text is sent unchanged.",
        "Without --mode and without --se-target, --reads N is a fixed count of reads per judge (default 1).",
        "--mode fast|full turns on adaptive early stopping with the canonical sequential_test engine and data/stop_config.",
        "--mode fast stops early at a nominal one-sided 80% boundary. --mode full stops early at a nominal one-sided 95% boundary.",
        "The stop rule is UNCERTIFIED: do not report a stopped run as a verified decision at nominal 80% or nominal 95%.",
        "The one-sided test uses the level cut as the standard. No extra cutoff flag is required.",
        "--se-target LOGITS stops once canonical SE_test is less than or equal to LOGITS (for example 0.35). LOGITS must be a positive finite float.",
        "--mode and --se-target may be combined: the run stops when the one-sided test decides or when SE_test reaches the target.",
        "--mode alone still uses the stop config SE_test backstop (0.35 logits) after the minimum reads.",
        "--max-calls N is the hard ceiling on judge calls in every mode, fixed or adaptive.",
        "In fixed-read mode, --max-calls refuses before any request when the planned call count is above N.",
        "In adaptive mode, --max-calls stops the run at N calls so cost stays bounded after uncertainty reaches the target.",
        "--max-dollars USD stops before the next judge call when counted dollars plus that call's reserved table cost would exceed USD.",
        "--cost-table FILE is the local table of one fixed dollar amount per judge call for each Venice model. Required with --max-dollars.",
        "The table is not priced from Venice cost.usd or from token counts. A missing model stops a dollar-limited run because the cost is unknown.",
        "Retries are reserved at the Venice transport worst case before each call.",
        "--max-seconds SECONDS stops before the next judge call when monotonic elapsed time from the start of the run has reached SECONDS.",
        "It also bounds the call in progress: no attempt, wait or retry starts after that time, and an attempt gets no more than the time left. A call cut short this way is a missing read, and its judge is not set aside. A reply that arrives after that time is recorded in the journal as LATE and is not used.",
        "A dollar or time stop stays not decided yet. It is not a certainty decision. Omit these flags to keep today's behavior.",
        "--out writes only aim.deploy.seat_order.v1 (schema, level, ratings of identity and category).",
        "Each call is recorded in ORDER.json.journal.jsonl beside --out (or --journal JOURNAL) before the next call: judge, category or error code, time. It holds no key and no text.",
        "Without --out and without --journal there is no journal. An earlier journal at the same path is kept: a finished run as JOURNAL.previous (one copy), an unfinished run as JOURNAL.1, JOURNAL.2 and so on.",
        "A run record is written to ORDER.json.record.json beside --out: for each judge call the model asked for and the model that answered, host, settings, prompt sha256, reply sha256 and time; the sha256 and length of each text; the build, the order and, with --score, the result.",
        "--record PATH names another file for the run record and works without --out. A file already there is replaced. With no rating in hand a record is written only for --record. A run that stopped early has status INCOMPLETE and no result in its record.",
        "--save-raw-replies also stores the text of each judge reply, in the run record and in the journal. A reply can quote your text. Without this flag only its sha256 is stored.",
        "A failed read is recorded as missing, never as a rating, and that judge is set aside for the run. The other named judges carry on. No judge is added.",
        "The run stops after %d failed reads, when no named judge is left, or at the first sign that the provider account is out of credit (HTTP 402)." % MAX_FAILED_READS,
        "--resume JOURNAL continues a stopped run of the same text, prompt, pack, level and judges. Reads already recorded are used and never paid for again. Every named judge may be called again.",
        "With --resume, another --mode, --se-target or --reads is allowed and named on standard error, with the number of recorded ratings a smaller --reads leaves out of the order. When no call is left to make, no key is needed.",
        "With --resume, --max-calls and --max-dollars count the calls made before the stop too. --max-seconds starts again.",
        "Exit 0: the run finished. Exit 2: refused, nothing was called. Exit 64: refused arguments, nothing was called.",
        "Exit 7: stopped early, partial ratings saved. A fault ended the run or left a planned read missing. The order holds the ratings in hand; with none in hand no order is written.",
        "Exit 3, 4 or 5: the scorer refused. Exit 70: an unexpected error or a failed final write (order or run record).",
        "Adaptive runs print JSON with the order and adaptive_stop metadata (stop reason, calls made, max calls, SE_test, decision status).",
        "--score prints the calibrated seat score of that order.",
        "The key is read from VENICE_API_KEY. Live calls are opt-in BYOK. Default offline scoring remains $0.",
        "Without --prompt, the built-in Model of Hierarchical Complexity (MHC) scale prompt is used.",
        "--prompt FILE overrides the default. JSON may use system/user or system_prompt/user_template.",
        "--accept-rerouted-judges is needed for a live run on an unsigned local pack that sends a named judge to another model than the shipped packs do. Each such judge is listed first. Without the flag the command refuses and no judge is called.",
        "--disable-judges a,b leaves those identities out of --judges. Disabled judges are never called.",
        "If every named judge is disabled, the command refuses and makes no network call.",
        "Optional anonymous count: off unless you say yes. It sends, once, only "
        '{"event": "first_score_completed", "version": "<AIM Deploy version>"}. '
        "Switch it with python3 -B -m aim.deploy.tools.telemetry on | off | status. See docs/PRIVACY.md.",
    )) + "\n"


def plan_calls(n_items: int, n_judges: int, reads: int) -> int:
    return n_items * n_judges * reads


def planned_reads(n_items: int, judges: list, reads: int):
    """Every (item index, judge, read index) of a fixed-read run, in call order."""
    for item_index in range(n_items):
        taken = dict.fromkeys(judges, 0)
        for identity in judges:
            for _ in range(reads):
                yield item_index, identity, taken[identity]
                taken[identity] += 1


def adaptive_ceiling(n_items: int, max_reads: int, max_calls):
    planned = n_items * max_reads
    if max_calls is None:
        return planned
    return min(planned, max_calls)


def load_adaptive_config(mode: str):
    from aim.deploy.ladder import open_pack_stop_config
    return open_pack_stop_config(mode)


def standard_logit_for(level: int) -> float:
    from aim.deploy import cut_se
    cuts = cut_se.load_cut_se()
    return float(cuts.lower_cuts[int(level)])


class ScoringStopped(Exception):
    """The scorer refused for its environment or its data after some calls. Holds the ratings already collected."""

    def __init__(self, document: dict, ratings: list, calls_made: int):
        self.document = document
        self.ratings = ratings
        self.calls_made = calls_made
        super().__init__(document["refusal"]["code"])


def score_with_pack(order, pack_id: str) -> dict:
    """The canonical result document of an order. A refused data file gives its refusal document."""
    from aim.deploy import seat_data as sd
    from aim.deploy import seat_scoring
    from aim.deploy.pack_select import load_seat_data
    try:
        data = load_seat_data(pack_id=pack_id)
    except sd.SeatDataRefused as exc:
        return seat_scoring.refusal_document(exc.code, detail=exc.detail, file=exc.file)
    return seat_scoring.score_order_document(order, data=data)


def scoring_refusal(level: int, judges: list, pack_id: str):
    """The refusal document that ratings from these judges at this level would meet, or None. Makes no call.

    The canonical scorer reads a probe order with one rating per named judge. The probe location is thrown away.
    A no_estimate refusal is about the categories in an order, not about the judges, so it does not count here.
    """
    probe = build_order(level, [{"identity": j, "category": int(level) - 5} for j in dict.fromkeys(judges)])
    doc = score_with_pack(probe, pack_id)
    if doc.get("scored") or doc["refusal"]["kind"] == "no_estimate":
        return None
    return doc


def canonical_estimate(level: int, ratings: list, pack_id: str, cfg) -> dict:
    """Score the ratings in hand and compute canonical SE_test. Never uses the scorer's plain SE as SE_test.

    When the scorer refuses, the estimate is empty and "refusal" holds the scorer's refusal document.
    """
    from aim.deploy import seat_scoring
    from aim.deploy.sequential_test import SequentialTestError, se_test_judge_by_text

    empty = {"theta": None, "se_test": None, "finite": False, "scored": False}
    if not ratings:
        return empty
    from aim.deploy.pack_select import load_seat_data
    data = load_seat_data(pack_id=pack_id)
    order = build_order(level, ratings)
    doc = seat_scoring.score_order_document(order, data=data)
    if not doc.get("scored"):
        return {**empty, "refusal": doc}
    judges = doc.get("judges") or []
    by_judge = {}
    for row in judges:
        n = row.get("n_ratings")
        info = row.get("information")
        seat_se = row.get("seat_se")
        if not isinstance(n, int) or n < 1:
            return empty
        by_judge[row["identity"]] = {
            "n": n,
            "info": float(info) / float(n),
            "lambda_se": float(seat_se),
        }
    try:
        se_test = se_test_judge_by_text(by_judge, rho_e=cfg.rho_e, info_floor=cfg.info_floor)
    except SequentialTestError:
        return empty
    theta = doc.get("location")
    finite = isinstance(theta, (int, float)) and not isinstance(theta, bool) and math.isfinite(theta)
    finite = finite and isinstance(se_test, float) and math.isfinite(se_test) and se_test > 0
    return {"theta": theta if finite else None, "se_test": se_test if finite else None,
            "finite": finite, "scored": True, "score": doc}


def _stop_record(*, mode, se_target, reason, calls_made, max_calls, se_test, decision_status, outcome,
                max_dollars=None, dollars_counted=None, max_seconds=None, elapsed_seconds=None,
                cost_note=None):
    rec = {
        "mode": mode,
        "se_target": se_target,
        "stop_reason": reason,
        "calls_made": calls_made,
        "max_calls": max_calls,
        "se_test": se_test,
        "decision_status": decision_status,
        "outcome": outcome,
    }
    if max_dollars is not None:
        rec["max_dollars"] = max_dollars
        rec["dollars_counted"] = 0.0 if dollars_counted is None else dollars_counted
    if max_seconds is not None:
        rec["max_seconds"] = max_seconds
        rec["elapsed_seconds"] = 0.0 if elapsed_seconds is None else elapsed_seconds
    if cost_note:
        rec["cost_note"] = cost_note
    return rec


def _limit_stop(*, mode, se_target, max_calls, calls_made, se_test, max_dollars, dollars_counted,
                max_seconds, elapsed_seconds, model, cost_table, started, clock):
    """Return a not-decided stop record when a dollar or time limit blocks the next call."""
    from aim.deploy import sequential_test as SQ

    now = clock()
    elapsed = now - started
    if time_limit_reached(started, now, max_seconds):
        return _stop_record(
            mode=mode, se_target=se_target, reason=REASON_TIME_LIMIT, calls_made=calls_made,
            max_calls=max_calls, se_test=se_test, decision_status=SQ.NOT_DECIDED_YET,
            outcome=SQ.NOT_DECIDED_YET, max_dollars=max_dollars, dollars_counted=dollars_counted,
            max_seconds=max_seconds, elapsed_seconds=elapsed,
        ), None
    reserved = None
    if max_dollars is not None:
        reserved = reserved_call_cost(cost_table or {}, model)
        if reserved is None:
            return _stop_record(
                mode=mode, se_target=se_target, reason=REASON_COST_UNKNOWN, calls_made=calls_made,
                max_calls=max_calls, se_test=se_test, decision_status=SQ.NOT_DECIDED_YET,
                outcome=SQ.NOT_DECIDED_YET, max_dollars=max_dollars, dollars_counted=dollars_counted,
                max_seconds=max_seconds, elapsed_seconds=elapsed, cost_note=COST_UNKNOWN_NOTE,
            ), None
        if dollar_limit_would_exceed(dollars_counted, reserved, max_dollars):
            return _stop_record(
                mode=mode, se_target=se_target, reason=REASON_DOLLAR_LIMIT, calls_made=calls_made,
                max_calls=max_calls, se_test=se_test, decision_status=SQ.NOT_DECIDED_YET,
                outcome=SQ.NOT_DECIDED_YET, max_dollars=max_dollars, dollars_counted=dollars_counted,
                max_seconds=max_seconds, elapsed_seconds=elapsed,
            ), reserved
    return None, reserved


def _estimate_or_stop(level, item_ratings, pack_id, cfg, collected, calls_made) -> dict:
    """canonical_estimate, but an environment or data refusal ends the run: no later read could change it."""
    from aim.deploy import seat_data as sd
    from aim.deploy import seat_scoring
    try:
        est = canonical_estimate(level, item_ratings, pack_id, cfg)
        doc = est.get("refusal")
    except sd.SeatDataRefused as exc:
        est, doc = None, seat_scoring.refusal_document(exc.code, detail=exc.detail, file=exc.file)
    if doc is not None and doc["refusal"]["kind"] in ("environment", "data"):
        raise ScoringStopped(doc, collected + item_ratings, calls_made)
    return est


class AdaptiveCanceled(Exception):
    """The caller asked to stop before the next judge call."""


def _rating(text_index: int, identity: str, read_index: int, category: int) -> dict:
    """One rating in hand. The seat order keeps its identity and category only; the run record uses the rest."""
    return {"identity": identity, "category": category, "text_index": text_index, "read_index": read_index}


class JudgeRun:
    """The judge calls of one run: reads in hand, judges set aside, the journal, and why the run ended early.

    A judge whose call fails is retired for the run, as in the canonical pool rule, and only judges the caller named
    are ever called. A resumed run is a new start: it uses the recorded reads and may call every named judge.
    calls holds every judge call with its provenance, in order, the failed and the earlier ones included. The text of
    a reply is kept only with keep_replies.
    """

    def __init__(self, judges, journal=None, earlier=(), keep_replies=False):
        self.judges = list(judges)
        self.journal = journal
        self.earlier = list(earlier if journal is None else journal.attempts)
        self.calls = list(self.earlier)
        self.keep_replies = keep_replies
        self.reads = {}  # (item index, judge, read index) -> category
        for row in self.earlier:
            if row["category"] is not None:
                self.reads[(row["item_index"], row["identity"], row["read_index"])] = row["category"]
        self.retired = {}  # judge -> error code
        self.stop_reason = None
        self.code = None
        self.message = ""

    def seated(self) -> list:
        return [j for j in self.judges if j not in self.retired]

    def recorded(self, item_index: int) -> list:
        """The ratings of one item that are already in hand, in the order they were made."""
        return [_rating(*place, category) for place, category in self.reads.items() if place[0] == item_index]

    def next_read_index(self, item_index: int, identity: str) -> int:
        n = 0
        while (item_index, identity, n) in self.reads:
            n += 1
        return n

    def earlier_dollars(self, routes, cost_table) -> float:
        """What the calls before a resume are counted at. A judge with no table price adds nothing here."""
        return sum(reserved_call_cost(cost_table or {}, model_id_for(row["identity"], routes)) or 0.0
                   for row in self.earlier)

    def read(self, rater, item_index: int, identity: str, read_index: int, *, out_of_time=None, **call):
        """Make one call and record it before returning. The category, or None for a missing read.

        A judge whose call the time limit of the run cut short (out_of_time) did not fail: it is not set aside.
        """
        category, code, message = None, "UNPARSEABLE", "The judge gave no usable category."
        if self.keep_replies:
            call["keep_reply"] = True
        try:
            got = rater(identity=identity, **call)
            category, facts = got.get("category"), got.get("provenance")
        except LiveError as exc:
            code, message, facts = exc.code, exc.message, exc.provenance
        except Exception:
            self._record(item_index, identity, read_index, None, "UNEXPECTED")
            raise
        if category is None:
            if not (code in OUT_OF_TIME_CODES and out_of_time is not None and out_of_time()):
                self._retire(identity, code, message)
        else:
            self.reads[(item_index, identity, read_index)] = category
        self._record(item_index, identity, read_index, category, None if category is not None else code, facts)
        return category

    def _retire(self, identity: str, code: str, message: str) -> None:
        self.retired[identity] = code
        if code == OUT_OF_CREDIT_CODE:
            self._stop(REASON_OUT_OF_CREDIT, code, OUT_OF_CREDIT_NOTE)
        elif not self.seated():
            self._stop(REASON_NO_JUDGE_LEFT, code, message)
        elif len(self.retired) >= MAX_FAILED_READS:
            self._stop(REASON_FAILED_READS, code, message)
        else:
            self.code, self.message = code, message

    def _stop(self, reason: str, code: str, message: str) -> None:
        if self.stop_reason is None:
            self.stop_reason, self.code, self.message = reason, code, message

    def missing_planned_read(self) -> None:
        """A fixed plan ran to its end without the reads of a judge that was set aside."""
        self._stop(REASON_READS_MISSING, self.code, self.message)

    def _record(self, item_index, identity, read_index, category, error_code, provenance=None) -> None:
        call = dict(identity=identity, item_index=item_index, read_index=read_index, category=category,
                    error_code=error_code, provenance=provenance)
        self.calls.append(call)
        if self.journal is None:
            return
        try:
            self.journal.attempt(**call)
        except JournalError as exc:
            self._stop(REASON_JOURNAL_FAILED, REASON_JOURNAL_FAILED, "%s." % (str(exc)[:1].upper() + str(exc)[1:]))

    def close(self, stop_reason: str, *, partial: bool) -> None:
        """Write the closing line of the journal. The ratings are already in hand, so a failure here is not fatal."""
        if self.journal is None:
            return
        try:
            self.journal.stopped(stop_reason, partial=partial)
        except JournalError:
            pass


def collect_adaptive_ratings(*, texts, judges, level, routes, sys_prompt, user_template, key, surfaces,
                             pack_id, mode, se_target, max_calls, transport=None, max_dollars=None,
                             max_seconds=None, cost_table=None, clock=None, rate_fn=None,
                             should_stop=None, run=None):
    """Read until any selected stop: certainty, SE target, read cap, call cap, dollars, or time.

    A failed read is missing, not fatal. When run (a JudgeRun) says the run cannot go on, the ratings in hand are
    returned and run.stop_reason names the fault. Reads run already holds are used before any new call.
    """
    from aim.deploy import sequential_test as SQ

    run = JudgeRun(judges) if run is None else run
    clock = monotonic if clock is None else clock
    started = clock()
    rater = rate_one if rate_fn is None else rate_fn
    cfg_mode = mode or SQ.MODE_FULL
    cfg = load_adaptive_config(cfg_mode)
    if se_target is not None:
        cfg = replace(cfg, se_backstop=SQ.BACKSTOP_SE_TEST, se_backstop_logit=float(se_target))
    standard = standard_logit_for(level) if mode else 0.0
    ratings = []
    calls_made = len(run.earlier)
    dollars_counted = run.earlier_dollars(routes, cost_table)

    def stop_after_read(item_ratings, billed):
        """The stop record when the reads in hand decide this item, else None."""
        est = _estimate_or_stop(level, item_ratings, pack_id, cfg, ratings, calls_made)
        reason, status = None, SQ.NOT_DECIDED_YET
        if se_target is not None and est["se_test"] is not None and est["se_test"] <= se_target:
            reason = SQ.REASON_SE_BACKSTOP
        elif mode:
            decision = SQ.decide_on_reads(
                est["theta"], None, standard, billed, cfg, level=level,
                finite_estimate=est["finite"], se_test=est["se_test"],
            )
            if decision.stopped:
                reason, status = decision.reason, decision.outcome
        elif len(billed) >= cfg.max_reads:
            reason = SQ.REASON_READ_CAP
        if reason is None:
            return None
        return _stop_record(
            mode=mode, se_target=se_target, reason=reason, calls_made=calls_made, max_calls=max_calls,
            se_test=est["se_test"], decision_status=status, outcome=status, max_dollars=max_dollars,
            dollars_counted=dollars_counted, max_seconds=max_seconds, elapsed_seconds=clock() - started,
        )

    last_stop = _stop_record(mode=mode, se_target=se_target, reason=None, calls_made=0, max_calls=max_calls,
                             se_test=None, decision_status=SQ.CONTINUE, outcome=SQ.CONTINUE,
                             max_dollars=max_dollars, dollars_counted=dollars_counted,
                             max_seconds=max_seconds, elapsed_seconds=0.0)
    for item_index, text in enumerate(texts):
        item_ratings = run.recorded(item_index)
        billed = [SQ.Read(judge_id=row["identity"], category=row["category"]) for row in item_ratings]
        item_calls = len(billed)
        item_stop = stop_after_read(item_ratings, billed) if billed else None
        while item_stop is None:
            if should_stop is not None and should_stop():
                raise AdaptiveCanceled()
            if run.stop_reason is not None:
                est = _estimate_or_stop(level, item_ratings, pack_id, cfg, ratings, calls_made)
                item_stop = _stop_record(
                    mode=mode, se_target=se_target, reason=run.stop_reason, calls_made=calls_made,
                    max_calls=max_calls, se_test=est["se_test"], decision_status=SQ.NOT_DECIDED_YET,
                    outcome=SQ.NOT_DECIDED_YET, max_dollars=max_dollars, dollars_counted=dollars_counted,
                    max_seconds=max_seconds, elapsed_seconds=clock() - started,
                )
                break
            if max_calls is not None and calls_made >= max_calls:
                est = _estimate_or_stop(level, item_ratings, pack_id, cfg, ratings, calls_made)
                item_stop = _stop_record(
                    mode=mode, se_target=se_target, reason=SQ.REASON_COST_STOP, calls_made=calls_made,
                    max_calls=max_calls, se_test=est["se_test"], decision_status=SQ.NOT_DECIDED_YET,
                    outcome=SQ.NOT_DECIDED_YET, max_dollars=max_dollars, dollars_counted=dollars_counted,
                    max_seconds=max_seconds, elapsed_seconds=clock() - started,
                )
                break
            if len(billed) >= cfg.max_reads or item_calls >= cfg.max_reads:
                est = _estimate_or_stop(level, item_ratings, pack_id, cfg, ratings, calls_made)
                item_stop = _stop_record(
                    mode=mode, se_target=se_target, reason=SQ.REASON_READ_CAP, calls_made=calls_made,
                    max_calls=max_calls, se_test=est["se_test"], decision_status=SQ.NOT_DECIDED_YET,
                    outcome=SQ.NOT_DECIDED_YET, max_dollars=max_dollars, dollars_counted=dollars_counted,
                    max_seconds=max_seconds, elapsed_seconds=clock() - started,
                )
                break
            seated = run.seated()
            identity = seated[len(billed) % len(seated)]
            model = model_id_for(identity, routes)
            limit_stop, reserved = _limit_stop(
                mode=mode, se_target=se_target, max_calls=max_calls, calls_made=calls_made,
                se_test=None, max_dollars=max_dollars, dollars_counted=dollars_counted,
                max_seconds=max_seconds, elapsed_seconds=None, model=model, cost_table=cost_table,
                started=started, clock=clock,
            )
            if limit_stop is not None:
                est = _estimate_or_stop(level, item_ratings, pack_id, cfg, ratings, calls_made)
                limit_stop["se_test"] = est["se_test"]
                item_stop = limit_stop
                break
            read_index = run.next_read_index(item_index, identity)
            category = run.read(
                rater, item_index, identity, read_index, model=model, text=text,
                sys_prompt=sys_prompt, user_template=user_template, key=key, surfaces=surfaces,
                transport=transport, out_of_time=lambda: time_limit_reached(started, clock(), max_seconds),
                **call_deadline(started, max_seconds),
            )
            calls_made += 1
            item_calls += 1
            if reserved is not None:
                dollars_counted += reserved
            if category is None:
                continue
            item_ratings.append(_rating(item_index, identity, read_index, category))
            billed.append(SQ.Read(judge_id=identity, category=category))
            item_stop = stop_after_read(item_ratings, billed)
        ratings.extend(item_ratings)
        last_stop = item_stop or last_stop
        last_stop["calls_made"] = calls_made
        if run.stop_reason is not None:
            break
        if max_calls is not None and calls_made >= max_calls:
            break
        if last_stop.get("stop_reason") in (REASON_DOLLAR_LIMIT, REASON_TIME_LIMIT, REASON_COST_UNKNOWN):
            break
    for later in range(item_index + 1, len(texts)):  # reads a resumed run already holds for items not reached
        ratings.extend(run.recorded(later))
    last_stop["calls_made"] = calls_made
    last_stop["max_calls"] = max_calls
    if max_dollars is not None:
        last_stop["dollars_counted"] = dollars_counted
        last_stop["max_dollars"] = max_dollars
    if max_seconds is not None:
        last_stop["elapsed_seconds"] = clock() - started
        last_stop["max_seconds"] = max_seconds
    return ratings, last_stop, calls_made


def collect_fixed_ratings(*, texts, judges, reads, routes, sys_prompt, user_template, key, surfaces,
                          max_dollars=None, max_seconds=None, cost_table=None, clock=None,
                          transport=None, rate_fn=None, run=None):
    """Fixed reads, with optional dollar and time stops. The stop record is None when neither limit is set.

    A failed read is missing, not fatal: that judge is set aside and the others carry on. When a planned read is
    missing at the end, or the run cannot go on, run.stop_reason (a JudgeRun) names the fault.
    """
    from aim.deploy import sequential_test as SQ

    run = JudgeRun(judges) if run is None else run
    clock = monotonic if clock is None else clock
    started = clock()
    rater = rate_one if rate_fn is None else rate_fn
    ratings = []
    calls_made = len(run.earlier)
    dollars_counted = run.earlier_dollars(routes, cost_table)
    stop = None
    for item_index, identity, read_index in planned_reads(len(texts), judges, reads):
        category = run.reads.get((item_index, identity, read_index))
        if category is not None:
            ratings.append(_rating(item_index, identity, read_index, category))
            continue
        if stop is not None or run.stop_reason is not None or identity in run.retired:
            continue
        model = model_id_for(identity, routes)
        stop, reserved = _limit_stop(
            mode=None, se_target=None, max_calls=None, calls_made=calls_made,
            se_test=None, max_dollars=max_dollars, dollars_counted=dollars_counted,
            max_seconds=max_seconds, elapsed_seconds=None, model=model, cost_table=cost_table,
            started=started, clock=clock,
        )
        if stop is not None:
            continue
        category = run.read(
            rater, item_index, identity, read_index, model=model, text=texts[item_index], sys_prompt=sys_prompt,
            user_template=user_template, key=key, surfaces=surfaces, transport=transport,
            out_of_time=lambda: time_limit_reached(started, clock(), max_seconds),
            **call_deadline(started, max_seconds),
        )
        calls_made += 1
        if reserved is not None:
            dollars_counted += reserved
        if category is not None:
            ratings.append(_rating(item_index, identity, read_index, category))
        elif identity not in run.retired:  # the time limit cut the call short, so it stops the run here
            stop, _reserved = _limit_stop(
                mode=None, se_target=None, max_calls=None, calls_made=calls_made,
                se_test=None, max_dollars=max_dollars, dollars_counted=dollars_counted,
                max_seconds=max_seconds, elapsed_seconds=None, model=model, cost_table=cost_table,
                started=started, clock=clock,
            )
    if stop is None and run.retired:
        run.missing_planned_read()
    if stop is None and (max_dollars is not None or max_seconds is not None):
        stop = _stop_record(
            mode=None, se_target=None, reason=run.stop_reason or SQ.REASON_READ_CAP, calls_made=calls_made,
            max_calls=None, se_test=None, decision_status=SQ.NOT_DECIDED_YET,
            outcome=SQ.NOT_DECIDED_YET, max_dollars=max_dollars, dollars_counted=dollars_counted,
            max_seconds=max_seconds, elapsed_seconds=clock() - started,
        )
    elif stop is not None:
        stop["calls_made"] = calls_made
        if max_dollars is not None:
            stop["dollars_counted"] = dollars_counted
        if max_seconds is not None:
            stop["elapsed_seconds"] = clock() - started
    return ratings, stop, calls_made


def _save_record(got, run: JudgeRun, *, level, started, inputs, ratings, result, pack_id, run_settings, stop_reason,
                 partial, key) -> bool:
    """Write the run record beside the order. False, with one line on standard error, when that fails."""
    path = record_path(got)
    if path is None or (partial and not ratings and "--record" not in got):
        return True  # no order was written either: a record beside an earlier order would not belong to it
    from aim.deploy import seat_data as sd
    from aim.deploy.pack_select import load_seat_data
    try:
        try:
            data = load_seat_data(pack_id=pack_id)
        except sd.SeatDataRefused:
            data = None  # reads can be collected without the scorer; the record then names no pack digest
        RR.write_record(path, RR.live_record(
            order=build_order(level, ratings), ratings=ratings, result=result, data=data, pack_id=got.get("--pack"),
            calls=run.calls, earlier_calls=len(run.earlier), inputs=inputs, started=started,
            stop_reason=run.stop_reason or stop_reason, partial=partial, run_settings=run_settings,
            ratings_source=RR.SOURCE_LIVE, keep_replies=run.keep_replies))
    except Exception as exc:
        sys.stderr.write(redact_key("live_judge: the run record was not written (%s). A file already at %s is from an "
                                    "earlier run.\n" % (_why(exc), path), key))
        return False
    return True


class _CallNeeded(Exception):
    """Raised in place of a judge call by adaptive_needs_a_call."""


def adaptive_needs_a_call(judges, earlier, **plan) -> bool:
    """True when an adaptive run that already holds the earlier reads would call a judge. Makes no call."""
    def no_call(**_call):
        raise _CallNeeded()

    try:
        collect_adaptive_ratings(judges=judges, run=JudgeRun(judges, earlier=earlier), rate_fn=no_call, **plan)
    except _CallNeeded:
        return True
    except ScoringStopped:
        return False
    return False


def _say_resume_changes(before, now: dict, left_out: int) -> None:
    """Name on standard error the settings a resumed run changes and the recorded ratings it leaves out."""
    changed = [] if before is None else [
        "%s was %s, now %s" % (name.replace("_", " "), before.get(name), value)
        for name, value in now.items() if before.get(name) != value]
    if changed:
        sys.stderr.write("live_judge warning: this command uses other settings than the journal records (%s). The "
                         "settings of this command apply.\n" % "; ".join(changed))
    if left_out:
        sys.stderr.write("live_judge warning: %s in the journal will not be in the order, because this command asks for "
                         "fewer reads. The journal keeps every rating. Raise --reads to use them.\n"
                         % _plural(left_out, "rating"))


def adaptive_result_document(level, ratings, stop, *, score_doc=None):
    out = {"order": build_order(level, ratings), "adaptive_stop": stop}
    if score_doc is not None:
        out["score"] = score_doc
    return out


def _refuse_before_calls(got, level: int, judges: list, pack_id: str):
    """Exit status when --out or the scorer would fail after the calls, else None. Runs before any call."""
    if "--out" in got:
        problem = out_path_problem(got["--out"])
        if problem:
            return _args(problem)
    problem = journal_problem(got) or record_problem(got)
    if problem:
        return _args(problem)
    needs_scorer = any(flag in got for flag in ("--mode", "--se-target", "--score"))
    if needs_scorer or "--dry-run" in got:
        from aim.deploy import seat_scoring
        doc = scoring_refusal(level, judges, pack_id)
        if doc is not None and not needs_scorer:
            sys.stderr.write("live_judge warning: these reads can be collected but not scored: %s %s\n"
                             % (doc["refusal"]["message"], doc["refusal"]["remedy"]))
        elif doc is not None:
            sys.stdout.write(seat_scoring.dumps_document(doc))
            sys.stderr.write("live_judge refused: %s %s %s\n"
                             % (doc["refusal"]["message"], NO_JUDGE_CALLED, doc["refusal"]["remedy"]))
            return seat_scoring.exit_status_of(doc)
    return None


def warn_text_flags(inputs) -> None:
    """Name on standard error the flagged lines of the texts to be sent. Changes nothing and refuses nothing."""
    lines = {}
    for text_index, entry in enumerate(inputs):
        for flag in entry["text_flags"]:
            lines.setdefault((text_index, flag["line"]), []).append(flag["code"])
    if not lines:
        return
    sys.stderr.write("Warning: the text holds lines that look like rating instructions (%d found). The text is sent "
                     "unchanged. See SECURITY.md.\n" % len(lines))
    for (text_index, line), codes in list(lines.items())[:MAX_FLAG_LINES]:
        sys.stderr.write("  text_index %d, line %d: %s\n" % (text_index, line, ", ".join(codes)))
    if len(lines) > MAX_FLAG_LINES:
        sys.stderr.write("  and %d more\n" % (len(lines) - MAX_FLAG_LINES))


def _plural(n: int, word: str) -> str:
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _end_run(run: JudgeRun, stop_reason: str, n_ratings: int, key: str) -> bool:
    """Close the journal and say on standard error what is missing. True when the order is partial."""
    partial = run.stop_reason is not None
    run.close(run.stop_reason or stop_reason, partial=partial)
    aside = ", ".join("%s (%s)" % row for row in run.retired.items())
    note = " Set aside for this run after a failed read: %s." % aside if aside else ""
    if partial:
        note = "live_judge ended with partial ratings (%s): %s %s in hand, %s.%s" % (
            run.stop_reason, run.message, _plural(n_ratings, "rating"),
            _plural(len(run.retired), "failed read"), note)
        if run.journal is not None:
            note += " To continue without repeating a paid call, run again with --resume %s" % run.journal.path
    elif note:
        note = "live_judge:" + note
    if note:
        sys.stderr.write(redact_key(note + "\n", key))
    return partial


def _collect(collector, run: JudgeRun, **call):
    """Run a collector. An unexpected error still ends the command, after saying where the ratings are."""
    try:
        return collector(run=run, judges=run.judges, **call)
    except ScoringStopped:
        raise
    except Exception:
        if run.journal is not None:
            run.journal.close()
            if run.reads:
                sys.stderr.write("live_judge: an unexpected error ended the run. %s in the journal. To continue "
                                 "without repeating a paid call, run again with --resume %s\n"
                                 % (_plural(len(run.reads), "rating"), run.journal.path))
        raise


def _run(argv) -> int:
    started = utc_now()
    got, err = parse(argv)
    if err:
        return _args(err)
    if got.get("--help"):
        if len(got) != 1:
            return _args("--help takes no other argument")
        sys.stdout.write(_help())
        return EXIT_OK
    live = bool(got.get("--live"))
    dry = bool(got.get("--dry-run"))
    if not live and not dry:
        return _refuse("live calls are off. Pass --live to call judges, or --dry-run to plan with no network.")
    if "--level" not in got:
        return _args("missing --level")
    level = _level(got["--level"])
    if level is None:
        return _args("--level must be one of 8, 9, 10, 11, 12")
    if "--judges" not in got:
        return _args("missing --judges")
    judges = [j for j in got["--judges"].split(",") if j]
    if not judges:
        return _args("--judges needs at least one identity")
    if "--disable-judges" in got:
        disabled = [j for j in got["--disable-judges"].split(",") if j]
        if not disabled:
            return _args("--disable-judges needs at least one identity")
        left_out = set(disabled)
        judges = [j for j in judges if j not in left_out]
        if not judges:
            return _refuse("every named judge is disabled. Re-enable at least one judge.")
    mode = None
    if "--mode" in got:
        mode = parse_mode(got["--mode"])
        if mode is None:
            return _args("--mode must be fast or full")
    se_target = None
    if "--se-target" in got:
        se_target = parse_se_target(got["--se-target"])
        if se_target is None:
            return _args("--se-target must be a positive finite float")
    adaptive = mode is not None or se_target is not None
    reads = 1
    if "--reads" in got:
        reads = _reads(got["--reads"])
        if reads is None:
            return _args("--reads must be a whole number of at least 1")
    max_calls = None
    if "--max-calls" in got:
        max_calls = _positive_int(got["--max-calls"])
        if max_calls is None:
            return _args("--max-calls must be a whole number")
    max_dollars = None
    if "--max-dollars" in got:
        max_dollars = parse_limit_number(got["--max-dollars"], allow_zero=True)
        if max_dollars is None:
            return _args("--max-dollars must be a finite number of at least 0")
    max_seconds = None
    if "--max-seconds" in got:
        max_seconds = parse_limit_number(got["--max-seconds"])
        if max_seconds is None:
            return _args("--max-seconds must be a positive finite float")
    if "--resume" in got and "--journal" in got:
        return _args("give --resume or --journal, not both")
    cost_table = None
    cost_table_path = got.get("--cost-table")
    if max_dollars is not None and not cost_table_path:
        return _args("--max-dollars needs --cost-table")
    try:
        texts, file_sha256 = _load_texts(got)
        sys_prompt, user_template = load_prompt(got.get("--prompt"))
        pack_id, manifest, _index = load_pack_manifest(got.get("--pack"))
        routes = load_routes(manifest)
        surfaces = load_surfaces(got.get("--surfaces"), manifest)
        known = set(list_level_identities(level, pack_id))
        rerouted = rerouted_judges(judges, routes, pack_id)
        if cost_table_path:
            cost_table = load_cost_table(cost_table_path)
    except LiveError as exc:
        return _refuse(exc.message)
    except CostTableError as exc:
        return _refuse(str(exc))
    except (OSError, ValueError, UnicodeDecodeError):
        return _refuse("an input file could not be read")
    missing = [j for j in judges if known and j not in known]
    if missing:
        return _refuse("a named judge is not a seat of this level")
    if rerouted:
        if not dry and "--accept-rerouted-judges" not in got:
            return _refuse("%s Pass --accept-rerouted-judges to call them. %s" % (rerouted_text(rerouted),
                                                                                  NO_JUDGE_CALLED))
        sys.stderr.write("live_judge warning: %s\n" % rerouted_text(rerouted))
    header = make_header(texts=texts, sys_prompt=sys_prompt, user_template=user_template, pack_id=pack_id,
                         level=level, judges=judges,
                         settings={"mode": mode, "se_target": se_target, "reads": None if adaptive else reads})
    about = dict(level=level, started=started, pack_id=pack_id, run_settings=header["settings"],
                 inputs=[{**RR.text_entry(text), "file_sha256": file_sha256} for text in texts])
    keep_replies = "--save-raw-replies" in got
    earlier = []
    if "--resume" in got:
        try:
            found = read_run(got["--resume"], header)
        except JournalError as exc:
            return _refuse("%s. %s" % (exc, NO_JUDGE_CALLED))
        earlier = found["attempts"]
    have = set(JudgeRun(judges, earlier=earlier).reads)
    if "--resume" in got:
        left_out = 0 if adaptive else len(have.difference(planned_reads(len(texts), judges, reads)))
        _say_resume_changes(found["settings"], header["settings"], left_out)
    if adaptive:
        try:
            cfg = load_adaptive_config(mode or "full")
            if mode:
                standard_logit_for(level)
        except Exception:
            return _refuse("the stop config or level cut could not be loaded")
        n_calls = adaptive_ceiling(len(texts), cfg.max_reads, max_calls)
        blocked = _refuse_before_calls(got, level, judges, pack_id)
        if blocked is not None:
            return blocked
        warn_text_flags(about["inputs"])
        if dry:
            sys.stdout.write(
                "dry-run: adaptive, ceiling %d calls, 0 network calls, pack %s, level %d\n"
                % (n_calls, pack_id, level)
            )
            return EXIT_OK
        key = os.environ.get(KEY_NAME) or ""
        plan = dict(texts=texts, level=level, routes=routes, sys_prompt=sys_prompt, user_template=user_template,
                    key=key, surfaces=surfaces, pack_id=pack_id, mode=mode, se_target=se_target,
                    max_calls=max_calls, max_dollars=max_dollars, max_seconds=max_seconds, cost_table=cost_table)
        if not key and not (earlier and not adaptive_needs_a_call(judges, earlier, **plan)):
            return _refuse("no key is set in VENICE_API_KEY")
        try:
            run = JudgeRun(judges, _open_journal(got, header), keep_replies=keep_replies)
        except (JournalError, OSError) as exc:
            return _args(str(exc) if isinstance(exc, JournalError) else "the journal could not be created")
        partial = False
        try:
            ratings, stop, _calls = _collect(collect_adaptive_ratings, run, **plan)
        except ScoringStopped as exc:
            ratings, stop, score_doc = exc.ratings, None, exc.document
            about.update(stop_reason=score_doc["refusal"]["code"], partial=True, key=key)
            run.close(score_doc["refusal"]["code"], partial=True)
            sys.stderr.write("live_judge stopped after %d calls: %s %s\n"
                             % (exc.calls_made, score_doc["refusal"]["message"], score_doc["refusal"]["remedy"]))
        else:
            score_doc = None
            partial = _end_run(run, stop["stop_reason"], len(ratings), key)
            about.update(stop_reason=stop["stop_reason"], partial=partial, key=key)
            if partial and not ratings:
                _save_record(got, run, ratings=ratings, result=None, **about)
                return EXIT_PARTIAL
        blob = dumps_order(build_order(level, ratings))
        saved = "--out" not in got or _save_order(got["--out"], blob)
        if got.get("--score") and score_doc is None:
            score_doc = score_with_pack(blob, pack_id)
        saved = _save_record(got, run, ratings=ratings, result=score_doc, **about) and saved
        payload = adaptive_result_document(level, ratings, stop, score_doc=score_doc)
        from aim.deploy.calibration_age import attach, emit_notice
        payload = attach(payload, pack_id)
        emit_notice(payload["calibration_age"])
        sys.stdout.write(json.dumps(payload, indent=1, ensure_ascii=True) + "\n")
        status = EXIT_OK
        if score_doc is not None:
            from aim.deploy import seat_scoring
            status = seat_scoring.exit_status_of(score_doc)
        if partial:
            return EXIT_PARTIAL
        return status if saved or status else EXIT_UNEXPECTED
    n_calls = plan_calls(len(texts), len(judges), reads)
    if earlier:
        n_calls = sum(1 for read in planned_reads(len(texts), judges, reads) if read not in have)
    if max_calls is not None and n_calls + len(earlier) > max_calls:
        return _refuse("planned calls %d exceed --max-calls %d" % (n_calls + len(earlier), max_calls))
    blocked = _refuse_before_calls(got, level, judges, pack_id)
    if blocked is not None:
        return blocked
    warn_text_flags(about["inputs"])
    if dry:
        sys.stdout.write("dry-run: %d calls, 0 network calls, pack %s, level %d\n" % (n_calls, pack_id, level))
        return EXIT_OK
    key = os.environ.get(KEY_NAME) or ""
    if not key and n_calls:
        return _refuse("no key is set in VENICE_API_KEY")
    try:
        run = JudgeRun(judges, _open_journal(got, header), keep_replies=keep_replies)
    except (JournalError, OSError) as exc:
        return _args(str(exc) if isinstance(exc, JournalError) else "the journal could not be created")
    ratings, stop, _calls = _collect(
        collect_fixed_ratings, run,
        texts=texts, reads=reads, routes=routes, sys_prompt=sys_prompt,
        user_template=user_template, key=key, surfaces=surfaces, max_dollars=max_dollars,
        max_seconds=max_seconds, cost_table=cost_table,
    )
    stop_reason = stop["stop_reason"] if stop is not None else COMPLETED
    partial = _end_run(run, stop_reason, len(ratings), key)
    about.update(stop_reason=stop_reason, partial=partial, key=key)
    if partial and not ratings:
        _save_record(got, run, ratings=ratings, result=None, **about)
        return EXIT_PARTIAL
    blob = dumps_order(build_order(level, ratings))
    saved = "--out" not in got or _save_order(got["--out"], blob)
    if stop is None and ("--out" not in got or not saved):
        sys.stdout.write(blob)  # before scoring: an error there must not lose ratings already paid for
    doc = score_with_pack(blob, pack_id) if got.get("--score") and stop is None else None
    saved = _save_record(got, run, ratings=ratings, result=doc, **about) and saved
    from aim.deploy.calibration_age import attach, emit_notice
    if stop is not None:
        payload = attach(adaptive_result_document(level, ratings, stop), pack_id)
        emit_notice(payload["calibration_age"])
        sys.stdout.write(json.dumps(payload, indent=1, ensure_ascii=True) + "\n")
        if partial:
            return EXIT_PARTIAL
        return EXIT_OK if saved else EXIT_UNEXPECTED
    status = EXIT_OK
    if doc is not None:
        from aim.deploy import seat_scoring
        sys.stdout.write(seat_scoring.dumps_document(doc))
        status = seat_scoring.exit_status_of(doc)
    emit_notice(pack_id=pack_id)
    if partial:
        return EXIT_PARTIAL
    return status if saved or status else EXIT_UNEXPECTED


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        from aim.deploy import telemetry
        if not any(a in ("--help", "-h") for a in argv):
            telemetry.before_cli_score()  # asks once, on a terminal only; never changes the result
    except Exception:
        pass
    try:
        status = _run(argv)
    except Exception as exc:
        sys.stderr.write(type(exc).__name__ + "\n")
        return EXIT_UNEXPECTED
    try:
        from aim.deploy import telemetry
        if status == EXIT_OK and "--score" in argv and "--dry-run" not in argv:
            telemetry.after_cli_score(True)  # opt-in count, at most once; silent on any failure
    except Exception:
        pass
    return status


if __name__ == "__main__":
    sys.exit(main())

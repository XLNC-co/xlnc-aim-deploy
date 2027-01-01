# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Active MHC pack helpers for the local Measure UI.

Elicitation against an OpenAI-compatible target is off unless a URL is
configured. Mock, offline, and test runs make zero network calls.
"""
from __future__ import annotations

import json
import threading
from time import monotonic
from typing import Mapping, Optional
from urllib.parse import urlsplit, urlunsplit

from aim.deploy.mhc_active_tasks import (
    export_prompts,
    load_active_task_pack,
    public_pack_view,
)
from aim.deploy.multi_item_adaptive import load_cut_table
from aim.deploy.portfolio_pooling import parse_active_import, score_active_portfolio, task_order
from aim.deploy.pack_select import load_seat_data

from .adapter import MockProvider, ProviderError, classify_unusable_reply, parse_category
from .freshness import UNSIGNED_STAMP, _escape, ratings_source_fields, ratings_source_lines, with_mock_banner
from .keystore import TARGET_KEY_KEYS
from .labels import LABELS, REFUSALS, codes_in_words
from .report_origin import how_chosen, pack_lines
from .run_facts import NOT_SENT, RecordedRun, active_record
from .runner import JUDGES_UNAVAILABLE, PROVIDER_CREDIT_EXHAUSTED, _ui_limit_stop, _ui_reserved
from .text_check import LEVEL_SOURCE, flag_responses


TARGET_URL_KEYS = ("AIM_ACTIVE_TARGET_URL", "AIM_ACTIVE_TARGET_BASE_URL")
TARGET_MODEL_KEYS = ("AIM_ACTIVE_TARGET_MODEL",)

# A judge is left out of the rest of an active scoring at once for these codes, and after this many failures in a row.
JUDGE_LOST_CODES = ("HTTP_401", "HTTP_403", "NO_ROUTE", "NO_KEY")
JUDGE_FAILURES_IN_A_ROW = 3
STOP_WORDS = {
    "DOLLAR_LIMIT_REACHED": "The cost limit was reached, so no more calls were made.",
    "ELAPSED_TIME_LIMIT_REACHED": "The time limit was reached, so no more calls were made.",
    "COST_UNKNOWN": "The price of the next call is not in the local cost table, so no more calls were made.",
    PROVIDER_CREDIT_EXHAUSTED: REFUSALS["PROVIDER_NO_CREDIT"],
    JUDGES_UNAVAILABLE: "Every judge was left out after failed calls, so no more calls were made.",
    "CANCELED": "You stopped the scoring. The reads made before that are kept.",
    "RUN_INTERRUPTED": "The app stopped before the scoring finished. The reads in its journal are kept.",
}


class UnknownJudge(ValueError):
    """A requested judge is not a scored seat of the pack at this level, or is named twice."""


def _env_first(environ, keys):
    env = environ or {}
    for key in keys:
        value = env.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _without_user_info(url):
    """The URL with no user:password part, or None when what is left could still hold one."""
    if "@" not in url:
        return url
    try:
        parts = urlsplit(url)
        shown = urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2]))
    except ValueError:
        return None
    return None if "@" in shown or not parts.hostname else shown


def elicitation_config(environ=None, *, mock=True) -> dict:
    url = _env_first(environ, TARGET_URL_KEYS)
    model = _env_first(environ, TARGET_MODEL_KEYS)
    enabled = bool(url) and not mock
    return {
        "enabled": enabled,
        "configured": bool(url),
        "mock": bool(mock),
        "base_url": _without_user_info(url) if enabled else None,  # this answer goes to the browser
        "model": model,
        "network": False if (mock or not url) else True,
        "note": (
            "Target elicitation is off by default. Offline, mock, and test runs make zero network calls."
        ),
    }


def active_pack_payload(*, include_prompts=True) -> dict:
    pack = load_active_task_pack()
    view = public_pack_view(pack, include_prompts=include_prompts)
    view["exports"] = {
        "json": export_prompts(pack, "json"),
        "markdown": export_prompts(pack, "markdown"),
        "text": export_prompts(pack, "text"),
    }
    view["elicitation"] = {"enabled": False, "default": "off"}
    try:
        from aim.deploy.calibration_age import calibration_age
        view["calibration_age"] = calibration_age()
    except Exception:
        view["calibration_age"] = None
    return view


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def default_lsl(level):
    try:
        row = load_cut_table().get(str(int(level)))
        if isinstance(row, dict) and isinstance(row.get("cut"), (int, float)):
            return float(row["cut"])
    except Exception:
        return None
    return None


def _default_judges(level, pack_id=None, requested=None):
    data = load_seat_data(pack_id=pack_id)
    seats = [
        seat for (ident, lv), seat in data.seats.items()
        if lv == int(level) and seat.seat_scoring == "SCORED" and seat.severity_se is not None
    ]
    if requested is not None:
        known = {seat.identity for seat in seats}
        if not isinstance(requested, list) or not requested or len(requested) > len(known):
            raise UnknownJudge
        if not all(isinstance(j, str) and j in known for j in requested) or len(set(requested)) != len(requested):
            raise UnknownJudge
        return list(requested), data
    seats.sort(key=lambda s: (s.rank_within_order, s.identity))
    judges = [seat.identity for seat in seats[:3]]
    return judges, data


def _normalize_ratings(rows, pack):
    known = {task["task_id"] for task in pack.get("tasks") or []}
    out = []
    for raw in rows or []:
        if not isinstance(raw, Mapping):
            continue
        task_id = raw.get("task_id") or raw.get("item_id")
        judge = raw.get("judge")
        category = raw.get("category")
        if task_id not in known or not isinstance(judge, str) or not judge:
            continue
        if isinstance(category, bool) or not isinstance(category, int) or category < 0 or category > 8:
            continue
        out.append({"task_id": task_id, "judge": judge, "category": int(category)})
    return out


def _responses_from_body(body, pack):
    responses = {}
    raw = body.get("responses")
    if isinstance(raw, Mapping):
        for task in pack.get("tasks") or []:
            value = raw.get(task["task_id"])
            if isinstance(value, str) and value.strip():
                responses[task["task_id"]] = value
    imported = body.get("import_json")
    if imported not in (None, ""):
        parsed = parse_active_import(imported, pack)
        responses.update(parsed.get("responses") or {})
        return responses, parsed.get("ratings") or []
    return responses, []


def _brings_mock_ratings(body):
    """True when the given ratings come from an export labeled made up. Bringing it back in keeps the label."""
    imported = body.get("import_json")
    if isinstance(imported, str):
        try:
            imported = json.loads(imported)
        except ValueError:
            imported = None
    return any(
        isinstance(doc, Mapping)
        and (doc.get("ratings_source") == "mock" or doc.get("banner") == LABELS["mock_banner"])
        for doc in (body, imported)
    )


def _calibration_age(pack_id):
    try:
        from aim.deploy.calibration_age import calibration_age
        return calibration_age(pack_id)
    except Exception:
        return None


def _mock_rate(responses, judges, provider, job):
    ratings = []
    read_index = 0
    text_index = -1
    for task in task_order(job.request["pack"]):
        text = responses.get(task["task_id"])
        if not isinstance(text, str) or not text.strip():
            continue
        text_index += 1
        for judge in judges:
            facts = {}
            reply = provider.complete(judge=judge, text=text, key="mock", read_index=read_index, facts=facts,
                                      keep_reply=job.keep_replies)
            category = parse_category(reply)
            job.add_call(judge, read_index, facts, text_index=text_index, item_id=task["task_id"], category=category,
                         error_code=classify_unusable_reply(reply) if category is None else None)
            read_index += 1
            if category is None:
                continue
            ratings.append({"task_id": task["task_id"], "judge": judge, "category": category})
    return ratings


class ActiveJob(RecordedRun):
    """One live scoring of the active tasks: one call for each pair of a task that has a response and a judge. It has
    the limits, the status and the Stop of a run. A failed call costs that read only. A scoring in one step uses this
    class for its run record only."""
    live = True
    certainty = None
    budget = None

    def __init__(self, request, *, prompt=None, surfaces=None, models=None, max_dollars=None, max_seconds=None,
                 cost_table=None, keep_replies=False):
        self.begin_record(keep_replies)
        self.pack_chosen = request["pack_how_chosen"]
        self.source = "live"
        self.facts = {}  # of the call now made; the read of JobManager.start_active hands it to the provider
        self.id = None
        self.request = request
        self.prompt = prompt
        self.surfaces = surfaces
        self.models = models or {}
        self.max_dollars = max_dollars
        self.max_seconds = max_seconds
        self.cost_table = cost_table
        self.provider = None  # set by JobManager.start_active
        self.journal = None  # set by JobManager.start_active
        self.routed_via_non_venice = False
        self.non_venice_host_note = None
        self.cancel_event = threading.Event()
        self.lock = threading.Lock()
        self.status = "queued"
        self.error = None
        self.report = None
        self.stop_reason = None
        self.calls_planned = len(request["responses"]) * len(request["judges"])  # no pair is called twice
        self.calls_made = 0
        self.dollars_counted = 0.0
        self.elapsed_seconds = None
        self.ratings = []
        self.failures = []

    @property
    def ended_early(self):
        return self.stop_reason in (PROVIDER_CREDIT_EXHAUSTED, JUDGES_UNAVAILABLE, "CANCELED")

    def _build_record(self):
        return active_record(self)

    def snapshot(self):
        with self.lock:
            return {
                "job": self.id, "run_id": self.run_id, "status": self.status, "calls_planned": self.calls_planned,
                "calls_made": self.calls_made, "reads_ok": len(self.ratings), "reads_failed": len(self.failures),
                "error": self.error, "report": self.report,
                "routed_via_non_venice": self.routed_via_non_venice,
                "non_venice_host_note": self.non_venice_host_note,
                "journal": self.journal.status() if self.journal else None,
            }

    def run(self, read):
        """read(judge, text, read_index) returns the reply of one judge call or raises."""
        with self.lock:
            self.status = "running"
        started = monotonic()
        status, error, report = "done", None, None
        try:
            self.stop_reason = self._read_all(read, started)
            self.elapsed_seconds = monotonic() - started
            if self.stop_reason == "CANCELED":
                status = "canceled"
            if self.failures and not self.ratings and status == "done":
                status = "failed"
                error = "No judge returned a usable read after %d %s. Failed calls: %s." % (
                    self.calls_made, "call" if self.calls_made == 1 else "calls", codes_in_words(self._codes()))
            elif self.ratings or status == "done":
                report = active_report(self.request, self.ratings, "live", live_run=self.live_run(),
                                       run_id=self.run_id)
        except Exception as exc:
            status, report = "failed", None
            error = "The scoring stopped because of a local error (%s) after %d judge call(s)." % (
                type(exc).__name__, self.calls_made)
        if self.journal is not None:
            self.journal.close("RUN_FAILED" if status == "failed" else self.stop_reason or "COMPLETED",
                               partial=status != "done" or len(self.ratings) < self.calls_planned)
        with self.lock:
            self.end_record()
            self.status, self.error, self.report = status, error, report

    def _read_all(self, read, started):
        """Call each judge on each task. Returns why the calls ended early, or None."""
        in_a_row = dict.fromkeys(self.request["judges"], 0)
        read_index = 0
        text_index = -1
        for task in task_order(self.request["pack"]):
            text = self.request["responses"].get(task["task_id"])
            if text is None:
                continue
            text_index += 1
            for judge in self.request["judges"]:
                if judge not in in_a_row:
                    continue
                if self.cancel_event.is_set():
                    return "CANCELED"
                stop = _ui_limit_stop(self, judge, started, self.dollars_counted)
                if stop is not None:
                    return stop["stop_reason"]
                category, code = None, None
                self.facts = facts = {}
                try:
                    reply = read(judge, text, read_index)
                    category = parse_category(reply)
                    if category is None:
                        code = classify_unusable_reply(reply)
                except ProviderError as exc:
                    code = exc.code or "UNPARSEABLE"
                except TimeoutError:
                    code = "TIMED_OUT"
                except ConnectionError:
                    code = "NETWORK"
                except Exception:
                    code = "JUDGE_ERROR"
                if code in ("NO_ROUTE", "NO_KEY"):
                    facts.update(NOT_SENT, model_requested=self.models.get(judge, judge))
                self.add_call(judge, read_index, facts, text_index=text_index, item_id=task["task_id"],
                              category=category, error_code=code)
                read_index += 1
                if self.journal is not None:
                    self.journal.read(judge, 0, category, code, item_id=task["task_id"],
                                      model=self.models.get(judge, judge))
                with self.lock:
                    if code not in ("NO_ROUTE", "NO_KEY"):  # these two are found before anything is sent
                        self.calls_made += 1
                        self.dollars_counted += _ui_reserved(self, judge) or 0.0
                    if code is None:
                        self.ratings.append({"task_id": task["task_id"], "judge": judge, "category": category})
                        in_a_row[judge] = 0
                        continue
                    self.failures.append({"task_id": task["task_id"], "judge": judge, "code": code})
                if code == "HTTP_402":
                    return PROVIDER_CREDIT_EXHAUSTED
                in_a_row[judge] += 1
                if code in JUDGE_LOST_CODES or in_a_row[judge] >= JUDGE_FAILURES_IN_A_ROW:
                    del in_a_row[judge]
        return JUDGES_UNAVAILABLE if not in_a_row and self.calls_made < self.calls_planned else None

    def _codes(self):
        counts = {}
        for row in self.failures:
            counts[row["code"]] = counts.get(row["code"], 0) + 1
        return dict(sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])))

    def live_run(self):
        """What the judge calls did, for the report. It holds no reply and no provider message."""
        read = {row["task_id"] for row in self.ratings}
        missing = [t["task_id"] for t in task_order(self.request["pack"])
                   if t["task_id"] in self.request["responses"] and t["task_id"] not in read]
        codes = self._codes()
        calls = "Judge calls: %d of %d made, %d usable, %d failed%s." % (
            self.calls_made, self.calls_planned, len(self.ratings), len(self.failures),
            " (%s)" % codes_in_words(codes) if codes else "")
        note = STOP_WORDS.get(self.stop_reason)
        lines = [calls] + ([note] if note else [])
        if missing:
            lines.append("Tasks with no reads: " + ", ".join(missing))
        return {
            "calls_planned": self.calls_planned, "calls_made": self.calls_made,
            "reads_ok": len(self.ratings), "reads_failed": len(self.failures),
            "stop_reason": self.stop_reason, "note": note,
            "failures_by_code": codes, "failures": [dict(row) for row in self.failures],
            "tasks_without_reads": missing,
            "max_dollars": self.max_dollars, "max_seconds": self.max_seconds,
            "dollars_counted": self.dollars_counted if self.max_dollars is not None else None,
            "elapsed_seconds": self.elapsed_seconds,
            "lines": lines,
        }


def prepare_request(body, *, pack_id=None) -> dict:
    """What one active scoring request asks for. Raises UnknownJudge. No judge is called."""
    pack = load_active_task_pack()
    level = body.get("level", 10)
    if isinstance(level, str) and level[:1] in ("L", "l"):
        level = level[1:]
    try:
        level_num = int(level)
    except (TypeError, ValueError):
        level_num = 10
    lsl = _finite(body.get("lsl"))
    if lsl is None:
        lsl = default_lsl(level_num)
    target = _finite(body.get("capability_target") if body.get("capability_target") not in (None, "") else body.get("target"))
    responses, imported_ratings = _responses_from_body(body, pack)
    responses = {task_id: text for task_id, text in responses.items() if text.strip()}
    ratings = _normalize_ratings(body.get("ratings"), pack)
    ratings.extend(_normalize_ratings(imported_ratings, pack))
    judges, data = _default_judges(level_num, pack_id=pack_id, requested=body.get("judges"))
    return {"pack": pack, "level": level_num, "lsl": lsl, "target": target, "responses": responses,
            "ratings": ratings, "judges": judges, "data": data, "pack_how_chosen": how_chosen(pack_id)}


def _routed_models(request):
    """{judge: model id} from the routes of the calibration pack, as a passive run sends them."""
    from aim.deploy.live.rating import load_pack_manifest, load_routes, model_id_for
    _pack_id, manifest, _index = load_pack_manifest(request["data"].pack_id)
    routes = load_routes(manifest)
    return {judge: model_id_for(judge, routes) for judge in request["judges"]}


def score_active_request(body, *, provider=None, mock=True, pack_id=None, keep=None) -> dict:
    """Score in one step. The server uses this in demo mode and for ratings that are given; live judge calls go
    through ActiveJob in the job manager, which adds the limits and Stop. keep(job) gets the ended scoring, whose run
    record can then be saved."""
    request = prepare_request(body, pack_id=pack_id)
    ratings, responses, judges = request["ratings"], request["responses"], request["judges"]
    job = ActiveJob(request, keep_replies=body.get("save_raw_replies") is True)
    if ratings:
        source = "mock" if _brings_mock_ratings(body) else "supplied"
    else:
        source = "live"
        if mock or (provider is not None and getattr(provider, "is_mock", False)):
            source = "mock"
            ratings = _mock_rate(responses, judges, provider if getattr(provider, "is_mock", False) else MockProvider(), job)
        elif provider is not None and responses:
            job.models = _routed_models(request)
            job.run(lambda judge, text, i: provider.complete(judge=judge, text=text, key="live", read_index=i,
                                                             model=job.models[judge]))
            ratings = job.ratings
    job.source, job.ratings = source, ratings
    job.report = active_report(request, ratings, source, run_id=job.run_id)
    job.end_record()
    job.status = "done"
    if keep is not None:
        keep(job)
    if job.report is not None:
        try:
            from aim.deploy import telemetry
            telemetry.note_ui_score_completed()  # opt-in count, at most once; background, silent
        except Exception:
            pass
    return job.report


def active_report(request, ratings, source, live_run=None, run_id=None) -> dict:
    pack, data, responses = request["pack"], request["data"], request["responses"]
    level_num, lsl = request["level"], request["lsl"]
    doc = score_active_portfolio(
        pack, ratings, data=data, judges=request["judges"],
        rho_cal_by_level=data.rho_cal_by_level, cuts=load_cut_table(),
        lsl=lsl, target=request["target"], fallback_level=level_num,
    )
    report = {
        **ratings_source_fields(source),
        "run_id": run_id,
        "ok": True,
        "scale_mode": "active",
        "scale_id": pack["scale_id"],
        "pack_sha256": pack.get("sha256"),
        "task_pack_sha256": pack.get("sha256"),
        "calibration_pack_id": data.pack_id,
        "pack": {"pack_id": data.pack_id, "how_chosen": request["pack_how_chosen"]},
        "calibration_manifest_sha256": data.manifest_sha256,
        "calibration_age": _calibration_age(data.pack_id),
        "license": pack.get("license"),
        "level": level_num,
        "level_source": LEVEL_SOURCE,
        "lsl": lsl,
        "text_flags": flag_responses(responses),
        "n_responses": len(responses),
        "n_ratings": len(ratings),
        "responses": responses,
        "ratings": ratings,
        "active": doc,
        "theta_hat": doc.get("theta_hat"),
        "se": doc.get("se"),
        "ci_80": doc.get("ci_80"),
        "ci_95": doc.get("ci_95"),
        "ci_99": doc.get("ci_99"),
        "ci_99_combined_oct25": doc.get("ci_99_combined_oct25"),
        "ci_99_combined_r5": doc.get("ci_99_combined_r5"),
        "se_combined_oct25": doc.get("se_combined_oct25"),
        "se_combined_r5": doc.get("se_combined_r5"),
        "boundary_se_r5": doc.get("boundary_se_r5"),
        "upper_tail_disclosure_12_13": doc.get("upper_tail_disclosure_12_13"),
        "capability": doc.get("capability"),
        "per_task": doc.get("per_task"),
        "unsigned_stamp": UNSIGNED_STAMP,
        "note": doc.get("note"),
    }
    if live_run is not None:
        report["live_run"] = live_run
    report["exports"] = active_exports(report)
    return report


def active_exports(report) -> dict:
    cap = report.get("capability") if isinstance(report.get("capability"), dict) else {}
    age = report.get("calibration_age") if isinstance(report.get("calibration_age"), dict) else {}
    lines = [
        "Active MHC task pack",
        *ratings_source_lines(report),
        *(report.get("live_run") or {}).get("lines", ()),
        "Scale: %s" % report.get("scale_id"),
        "Task pack SHA256: %s" % report.get("task_pack_sha256"),
        *pack_lines(report),
        "Calibration pack manifest SHA256: %s" % report.get("calibration_manifest_sha256"),
        "Calibration age (days): %s" % ("not available" if age.get("age_days") is None else age.get("age_days")),
        UNSIGNED_STAMP,
        "Pooled location theta_hat: %s" % report.get("theta_hat"),
        "SE: %s" % report.get("se"),
    ]
    for key, label in (("ci_80", "80% CI"), ("ci_95", "95% CI"), ("ci_99", "99% CI")):
        pair = report.get(key)
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            lines.append("%s: %s to %s" % (label, pair[0], pair[1]))
    r5 = report.get("boundary_se_r5") if isinstance(report.get("boundary_se_r5"), dict) else {}
    if r5.get("se_combined_oct25") is not None:
        lines.append("Oct 25 frozen ruler combined boundary SE: %s" % r5.get("se_combined_oct25"))
    if r5.get("se_combined_r5") is not None:
        lines.append("Cal-2027.01 r5 matched-panel combined boundary SE: %s" % r5.get("se_combined_r5"))
    if r5.get("ci99_half_width_r5") is not None:
        lines.append("Cal-2027.01 r5 99%% CI half-width: %s" % r5.get("ci99_half_width_r5"))
    disclosure = report.get("upper_tail_disclosure_12_13") or r5.get("upper_tail_disclosure")
    if isinstance(disclosure, dict) and disclosure.get("note"):
        lines.append(disclosure.get("note"))
    lines.append("Scored tasks: %s" % ((report.get("active") or {}).get("n_scored_tasks")))
    for row in report.get("per_task") or []:
        if not row.get("n_reads"):
            continue
        lines.append(
            "Task %s: theta %s, SE_engine %s, reads %s"
            % (row.get("task_id"), row.get("theta_t"), row.get("se_engine_t"), row.get("n_reads"))
        )
    lines.append("Process Capability (Taguchi Cpk)")
    if cap.get("available"):
        lines.append("LSL (business goal lower limit): %s" % cap.get("lsl"))
        lines.append("theta_bar: %s" % cap.get("theta_bar"))
        lines.append("Cpl: %s" % cap.get("cpl"))
        ci = cap.get("cpl_ci_95")
        if isinstance(ci, (list, tuple)) and len(ci) == 2:
            lines.append("Cpl 95%% CI: %s to %s" % (ci[0], ci[1]))
        lines.append("Cpl_adj: %s" % cap.get("cpl_measurement_adjusted"))
        lines.append("Taguchi Cpm: %s" % cap.get("cpm"))
        lines.append("Lower-tail Taguchi loss: %s" % cap.get("taguchi_shortfall_loss"))
        if cap.get("note"):
            lines.append(cap.get("note"))
    elif cap.get("reason"):
        lines.append(cap.get("reason"))
    text = "\n".join(lines) + "\n"
    markdown = "\n".join("- " + line for line in lines) + "\n"
    html = "<section class=\"active-export\">" + "".join("<p>%s</p>" % _escape(line) for line in lines) + "</section>"
    payload = dict(report)
    payload.pop("exports", None)
    return with_mock_banner(report, {
        "text": text,
        "markdown": markdown,
        "html": html,
        "json": json.dumps(payload, indent=2, ensure_ascii=False, default=str),
    })


def elicit_active_responses(body, *, environ=None, mock=True, opener=None) -> dict:
    """Optional OpenAI-compatible elicitation. Off by default. Mock/offline make zero network calls."""
    cfg = elicitation_config(environ, mock=mock)
    pack = load_active_task_pack()
    if mock or not cfg["configured"]:
        return {
            "ok": False,
            "enabled": False,
            "network": False,
            "reason": "Target elicitation is off. Paste or import performer responses instead.",
            "responses": {},
        }
    url = _env_first(environ, TARGET_URL_KEYS)
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        return {
            "ok": False,
            "enabled": False,
            "network": False,
            "reason": "The target endpoint URL is not usable.",
            "responses": {},
        }
    if opener is None:
        return {
            "ok": False,
            "enabled": True,
            "network": False,
            "reason": "Target elicitation is configured but this run does not open a network connection.",
            "responses": {},
        }
    model = cfg.get("model") or body.get("model") or "local-target"
    key = _env_first(environ, TARGET_KEY_KEYS)
    responses = {}
    wanted = body.get("task_ids")
    tasks = pack.get("tasks") or []
    if isinstance(wanted, list) and wanted:
        tasks = [task for task in tasks if task["task_id"] in set(wanted)]
    for task in tasks:
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": task["prompt_text"]}],
        }
        raw = opener(url, payload, key)
        text = _extract_completion(raw)
        if text:
            responses[task["task_id"]] = text
    return {
        "ok": True,
        "enabled": True,
        "network": True,
        "responses": responses,
    }


def _extract_completion(raw) -> Optional[str]:
    if isinstance(raw, str):
        return raw
    if not isinstance(raw, Mapping):
        return None
    choices = raw.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], Mapping) else None
        if isinstance(message, Mapping) and isinstance(message.get("content"), str):
            return message.get("content")
        if isinstance(choices[0], Mapping) and isinstance(choices[0].get("text"), str):
            return choices[0].get("text")
    if isinstance(raw.get("content"), str):
        return raw.get("content")
    return None

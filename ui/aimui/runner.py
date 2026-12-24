# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Run loop: start, poll, cancel, report. Fixed read count is the default. Optional adaptive
certainty, dollar, and elapsed-time limits use the live-judge loop."""
import sys
import threading
from pathlib import Path
from time import monotonic

from .adapter import ProviderError, classify_unusable_reply, parse_category
from .labels import LABELS, LEVEL_HELD, REFUSALS
from .scoring import calibrated_score, placeholder_score

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

READS_DEFAULT = 4
READS_MAX = 40


def clamp_reads(value):
    """Return (reads, clamped). Missing means the default. Raises ValueError for a non-integer."""
    if value is None:
        return READS_DEFAULT, False
    if isinstance(value, bool):
        raise ValueError("reads")
    if isinstance(value, str):
        if not (value.isascii() and value.isdigit()):
            raise ValueError("reads")
        value = int(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")) or value != int(value):
            raise ValueError("reads")
        value = int(value)
    if not isinstance(value, int):
        raise ValueError("reads")
    clamped = min(max(value, 1), READS_MAX)
    return clamped, clamped != value


class Job:
    def __init__(self, job_id, level, judge, text_len, severity, reads, clamped, judges=None, live=False,
                 prompt=None, models=None, surfaces=None, certainty=None, max_dollars=None,
                 max_seconds=None, cost_table=None, pack_id=None, routes=None, panel=None):
        self.id = job_id
        self.level = level
        self.judge = judge
        self.judges = list(judges) if judges else [judge]
        self.text_len = text_len
        self.severity = severity
        self.reads_requested = reads
        self.reads_clamped = clamped
        self.live = live
        self.prompt = prompt
        self.models = models or {}
        self.surfaces = surfaces
        self.certainty = certainty
        self.max_dollars = max_dollars
        self.max_seconds = max_seconds
        self.cost_table = cost_table
        self.pack_id = pack_id
        self.routes = routes or {}
        self.panel = [dict(row) for row in (panel or [])]
        self.iterations = []
        self.judge_progress = []
        self.retired = set()
        self.adaptive_stop = None
        self.status = "queued"
        self.calls_made = 0
        self.reads_ok = 0
        self.reads_failed = 0
        self.categories = []
        self.ratings = []
        self.failure_notes = []
        self.error = None
        self.report = None
        self.cancel_event = threading.Event()
        self.thread = None
        self.lock = threading.Lock()
        self._init_progress()

    def _init_progress(self):
        by_id = {row["identity"]: row for row in self.panel}
        progress = []
        for ident in self.judges:
            meta = by_id.get(ident) or {}
            progress.append({
                "judge": ident,
                "provider": meta.get("provider"),
                "mcpk": meta.get("mcpk"),
                "rank": meta.get("rank"),
                "state": "PENDING",
                "calls": 0,
                "ok": 0,
                "failed": 0,
                "last_outcome": None,
                "error_code": None,
            })
        self.judge_progress = progress

    def snapshot(self):
        with self.lock:
            return {
                "job": self.id,
                "status": self.status,
                "reads_requested": self.reads_requested,
                "reads_clamped": self.reads_clamped,
                "calls_made": self.calls_made,
                "reads_ok": self.reads_ok,
                "reads_failed": self.reads_failed,
                "error": self.error,
                "report": self.report,
                "panel": [dict(row) for row in self.panel],
                "iterations": [dict(row) for row in self.iterations],
                "judge_progress": [dict(row) for row in self.judge_progress],
            }


class JobManager:
    def __init__(self, provider, keyholder, redactor, seat_pipe=None):
        self._provider = provider
        self._keys = keyholder
        self._redactor = redactor
        self._seat_pipe = seat_pipe
        self._jobs = {}
        self._counter = 0
        self._lock = threading.Lock()

    def set_provider(self, provider):
        self._provider = provider

    def start(self, *, level, judge, text, severity, reads, clamped, judges=None, live=False,
              prompt=None, models=None, surfaces=None, certainty=None, max_dollars=None,
              max_seconds=None, cost_table=None, pack_id=None, routes=None, panel=None):
        with self._lock:
            self._counter += 1
            job_id = "job-%d" % self._counter
            job = Job(job_id, level, judge, len(text), severity, reads, clamped, judges=judges, live=live,
                      prompt=prompt, models=models, surfaces=surfaces, certainty=certainty,
                      max_dollars=max_dollars, max_seconds=max_seconds, cost_table=cost_table,
                      pack_id=pack_id, routes=routes, panel=panel)
            self._jobs[job_id] = job
        job.thread = threading.Thread(target=self._run, args=(job, text), daemon=True)
        job.thread.start()
        return job

    def get(self, job_id):
        with self._lock:
            return self._jobs.get(job_id)

    def cancel(self, job_id):
        job = self.get(job_id)
        if job is None:
            return False
        job.cancel_event.set()
        return True

    def _panel_active(self, job):
        return len(job.judges) > 1

    def _meta(self, job, identity):
        for row in job.panel:
            if row.get("identity") == identity:
                return row
        return {"identity": identity, "provider": None, "mcpk": None, "rank": None, "severity": None}

    def _progress(self, job, identity):
        for row in job.judge_progress:
            if row["judge"] == identity:
                return row
        return None

    def _usable(self, job):
        if not self._panel_active(job):
            return list(job.judges)
        return [ident for ident in job.judges if ident not in job.retired]

    def _next_judge(self, job, cursor):
        usable = self._usable(job)
        if not usable:
            return None
        if not self._panel_active(job):
            return usable[0]
        return usable[cursor % len(usable)]

    def _mark_running(self, job, identity):
        with job.lock:
            row = self._progress(job, identity)
            if row is not None:
                row["state"] = "RUNNING"
                row["error_code"] = None

    def _running_score(self, job):
        if job.live:
            if not job.ratings:
                return None, None
            scored = calibrated_score(_level_number(job.level), list(job.ratings), self._seat_pipe)
            doc = scored.get("document") if isinstance(scored, dict) else None
            if not isinstance(doc, dict) or not doc.get("scored"):
                return None, None
            theta = doc.get("location")
            se = doc.get("se")
            if not isinstance(theta, (int, float)) or isinstance(theta, bool):
                theta = None
            if not isinstance(se, (int, float)) or isinstance(se, bool):
                se = None
            return theta, se
        scored = placeholder_score(list(job.categories))
        return scored.get("location"), scored.get("standard_error")

    def _record_iteration(self, job, identity, *, rating, ok, error, latency_ms, error_code=None):
        meta = self._meta(job, identity)
        redacted = None if error is None else self._redactor(str(error))
        code = None if ok else error_code
        with job.lock:
            theta, se = self._running_score(job)
            prev_se = None
            for prior in reversed(job.iterations):
                if prior.get("se") is not None:
                    prev_se = prior.get("se")
                    break
            se_delta = None
            if se is not None and prev_se is not None:
                se_delta = round(se - prev_se, 6)
            step = len(job.iterations) + 1
            job.iterations.append({
                "step": step,
                "judge": identity,
                "provider": meta.get("provider"),
                "mcpk": meta.get("mcpk"),
                "rank": meta.get("rank"),
                "severity": meta.get("severity"),
                "rating": rating,
                "ok": bool(ok),
                "error": redacted,
                "error_code": code,
                "theta": theta,
                "se": se,
                "se_delta": se_delta,
                "latency_ms": int(max(0, latency_ms)),
                "level": job.level,
                "is_placeholder": (not job.live),
            })
            row = self._progress(job, identity)
            if row is not None:
                row["calls"] += 1
                if ok:
                    row["ok"] += 1
                    row["state"] = "OK"
                    row["last_outcome"] = "OK"
                    row["error_code"] = None
                else:
                    row["failed"] += 1
                    row["state"] = "ERROR"
                    row["last_outcome"] = redacted or "no usable category"
                    row["error_code"] = code
                    if self._panel_active(job):
                        job.retired.add(identity)

    def _call_provider(self, job, identity, text, key, read_index):
        kwargs = dict(judge=identity, text=text, key=key, read_index=read_index)
        if job.live:
            kwargs["prompt"] = job.prompt
            kwargs["model"] = job.models.get(identity, identity)
            kwargs["surfaces"] = job.surfaces
        started = monotonic()
        try:
            reply = self._provider.complete(**kwargs)
        except TypeError:
            reply = self._provider.complete(judge=identity, text=text, key=key, read_index=read_index)
        latency_ms = int(max(0, round((monotonic() - started) * 1000.0)))
        return reply, latency_ms

    def _one_read(self, job, identity, text, read_index, dollars_counted):
        key = self._keys.get()
        if not key:
            return "failed", dollars_counted, REFUSALS["NO_KEY"]
        self._mark_running(job, identity)
        started = monotonic()
        try:
            reply, latency_ms = self._call_provider(job, identity, text, key, read_index)
            cat = parse_category(reply)
            with job.lock:
                job.calls_made += 1
                reserved = _ui_reserved(job, identity)
                if reserved is not None:
                    dollars_counted += reserved
                if cat is None:
                    job.reads_failed += 1
                    job.failure_notes.append("no usable category")
                else:
                    job.reads_ok += 1
                    job.categories.append(cat)
                    job.ratings.append((identity, cat))
            if cat is None:
                self._record_iteration(job, identity, rating=None, ok=False, error="no usable category",
                                       latency_ms=latency_ms, error_code=classify_unusable_reply(reply))
            else:
                self._record_iteration(job, identity, rating=cat, ok=True, error=None, latency_ms=latency_ms)
            return None, dollars_counted, None
        except ProviderError as exc:
            latency_ms = int(max(0, round((monotonic() - started) * 1000.0)))
            note = self._redactor(str(exc))
            with job.lock:
                job.calls_made += 1
                reserved = _ui_reserved(job, identity)
                if reserved is not None:
                    dollars_counted += reserved
                job.reads_failed += 1
                job.failure_notes.append(note)
            self._record_iteration(job, identity, rating=None, ok=False, error=note, latency_ms=latency_ms,
                                   error_code=getattr(exc, "code", None) or "UNPARSEABLE")
            return None, dollars_counted, None
        except NotImplementedError:
            return "failed", dollars_counted, REFUSALS["LIVE_NOT_BUILT"]
        except Exception:
            return "failed", dollars_counted, REFUSALS["RUN_FAILED"]

    def _finish(self, job, stopped, limit_stop, started, dollars_counted):
        with job.lock:
            if stopped == "limited":
                job.adaptive_stop = limit_stop
                if job.adaptive_stop is not None:
                    job.adaptive_stop["calls_made"] = job.calls_made
                    job.adaptive_stop["dollars_counted"] = dollars_counted
                    job.adaptive_stop["elapsed_seconds"] = monotonic() - started
                job.status = "done"
                job.report = build_report(job, self._seat_pipe)
            elif stopped is None:
                job.status = "done"
                job.report = build_report(job, self._seat_pipe)
            else:
                job.status = stopped
                if stopped == "failed" and job.error is None:
                    job.error = REFUSALS["RUN_FAILED"]

    def _run(self, job, text):
        with job.lock:
            job.status = "running"
        if job.certainty:
            self._run_adaptive(job, text)
            return
        stopped = None
        judges = job.judges if (job.live or self._panel_active(job)) else [job.judge]
        job.judges = list(judges)
        total = job.reads_requested * len(judges)
        started = monotonic()
        dollars_counted = 0.0
        limit_stop = None
        cursor = 0
        made = 0
        while made < total:
            identity = self._next_judge(job, cursor)
            if identity is None:
                break
            limit_stop = _ui_limit_stop(job, identity, started, dollars_counted)
            if limit_stop is not None:
                stopped = "limited"
                break
            if job.cancel_event.is_set():
                stopped = "canceled"
                break
            outcome, dollars_counted, err = self._one_read(job, identity, text, made, dollars_counted)
            made += 1
            cursor += 1
            if outcome == "failed":
                stopped = "failed"
                job.error = err
                break
        self._finish(job, stopped, limit_stop, started, dollars_counted)

    def _run_adaptive(self, job, text):
        if self._panel_active(job):
            self._run_adaptive_panel(job, text)
            return
        from aim.deploy.live.call_limits import load_cost_table
        from aim.deploy.tools.live_judge import AdaptiveCanceled, collect_adaptive_ratings

        judges = job.judges if job.live else [job.judge]
        key = self._keys.get()
        if not key:
            with job.lock:
                job.status = "failed"
                job.error = REFUSALS["NO_KEY"]
            return
        cost_table = None
        if job.max_dollars is not None:
            try:
                cost_table = job.cost_table if isinstance(job.cost_table, dict) else load_cost_table(job.cost_table)
            except Exception:
                with job.lock:
                    job.status = "failed"
                    job.error = REFUSALS["COST_TABLE"]
                return
        pack_id = job.pack_id
        if not pack_id:
            from aim.deploy.live.rating import load_pack_manifest
            pack_id, _manifest, _index = load_pack_manifest(None)
        prompt = job.prompt
        if not prompt:
            from aim.deploy.live.rating import load_prompt
            prompt = load_prompt(None)
        sys_prompt, user_template = prompt
        routes = job.routes or {ident: job.models.get(ident, ident) for ident in judges}

        def rate_fn(*, identity, model, text, sys_prompt, user_template, key, surfaces, transport=None):
            self._mark_running(job, identity)
            started = monotonic()
            kwargs = dict(judge=identity, text=text, key=key, read_index=job.calls_made)
            if job.live:
                kwargs["prompt"] = job.prompt
                kwargs["model"] = model
                kwargs["surfaces"] = job.surfaces
            try:
                reply = self._provider.complete(**kwargs)
            except TypeError:
                reply = self._provider.complete(judge=identity, text=text, key=key, read_index=job.calls_made)
            except ProviderError as exc:
                latency_ms = int(max(0, round((monotonic() - started) * 1000.0)))
                note = self._redactor(str(exc))
                with job.lock:
                    job.calls_made += 1
                    job.reads_failed += 1
                    job.failure_notes.append(note)
                self._record_iteration(job, identity, rating=None, ok=False, error=note, latency_ms=latency_ms,
                                       error_code=getattr(exc, "code", None) or "UNPARSEABLE")
                return {"identity": identity, "category": None}
            latency_ms = int(max(0, round((monotonic() - started) * 1000.0)))
            cat = parse_category(reply)
            with job.lock:
                job.calls_made += 1
                if cat is None:
                    job.reads_failed += 1
                    job.failure_notes.append("no usable category")
                else:
                    job.reads_ok += 1
                    job.categories.append(cat)
                    job.ratings.append((identity, cat))
            if cat is None:
                self._record_iteration(job, identity, rating=None, ok=False, error="no usable category",
                                       latency_ms=latency_ms, error_code=classify_unusable_reply(reply))
                return {"identity": identity, "category": None}
            self._record_iteration(job, identity, rating=cat, ok=True, error=None, latency_ms=latency_ms)
            return {"identity": identity, "category": cat}

        try:
            ratings, stop, _calls = collect_adaptive_ratings(
                texts=[text], judges=judges, level=_level_number(job.level), routes=routes,
                sys_prompt=sys_prompt, user_template=user_template, key=key,
                surfaces=job.surfaces or {}, pack_id=pack_id, mode=job.certainty, se_target=None,
                max_calls=None, max_dollars=job.max_dollars, max_seconds=job.max_seconds,
                cost_table=cost_table, rate_fn=rate_fn, should_stop=job.cancel_event.is_set,
            )
        except AdaptiveCanceled:
            with job.lock:
                job.status = "canceled"
            return
        except Exception:
            with job.lock:
                job.status = "failed"
                job.error = REFUSALS["RUN_FAILED"]
            return
        with job.lock:
            if job.cancel_event.is_set():
                job.status = "canceled"
                return
            if not job.ratings:
                job.ratings = [(row["identity"], row["category"]) for row in ratings]
                job.categories = [row["category"] for row in ratings]
                job.reads_ok = len(job.ratings)
                job.calls_made = stop.get("calls_made") or job.calls_made
            job.adaptive_stop = stop
            job.status = "done"
            job.report = build_report(job, self._seat_pipe)

    def _run_adaptive_panel(self, job, text):
        from aim.deploy.live.call_limits import load_cost_table
        from aim.deploy.tools.live_judge import canonical_estimate, load_adaptive_config
        from aim.deploy import sequential_test as SQ

        key = self._keys.get()
        if not key:
            with job.lock:
                job.status = "failed"
                job.error = REFUSALS["NO_KEY"]
            return
        if job.max_dollars is not None:
            try:
                if not isinstance(job.cost_table, dict):
                    job.cost_table = load_cost_table(job.cost_table)
            except Exception:
                with job.lock:
                    job.status = "failed"
                    job.error = REFUSALS["COST_TABLE"]
                return
        pack_id = job.pack_id
        if not pack_id:
            try:
                from aim.deploy.live.rating import load_pack_manifest
                pack_id, _manifest, _index = load_pack_manifest(None)
            except Exception:
                pack_id = None
        try:
            cfg = load_adaptive_config(job.certainty or "full")
        except Exception:
            with job.lock:
                job.status = "failed"
                job.error = REFUSALS["RUN_FAILED"]
            return
        standard = 0.0
        if job.live and job.certainty:
            try:
                from aim.deploy.tools.live_judge import standard_logit_for
                standard = standard_logit_for(_level_number(job.level))
            except Exception:
                standard = 0.0
        started = monotonic()
        dollars_counted = 0.0
        cursor = 0
        billed = []
        item_ratings = []
        stop = None
        while True:
            if job.cancel_event.is_set():
                with job.lock:
                    job.status = "canceled"
                return
            if len(billed) >= cfg.max_reads or job.calls_made >= cfg.max_reads:
                stop = {
                    "mode": job.certainty, "stop_reason": SQ.REASON_READ_CAP,
                    "decision_status": SQ.NOT_DECIDED_YET, "outcome": SQ.NOT_DECIDED_YET,
                    "calls_made": job.calls_made, "max_calls": None, "se_test": None, "se_target": None,
                }
                break
            identity = self._next_judge(job, cursor)
            if identity is None:
                stop = {
                    "mode": job.certainty, "stop_reason": SQ.REASON_READ_CAP,
                    "decision_status": SQ.NOT_DECIDED_YET, "outcome": SQ.NOT_DECIDED_YET,
                    "calls_made": job.calls_made, "max_calls": None, "se_test": None, "se_target": None,
                }
                break
            limit_stop = _ui_limit_stop(job, identity, started, dollars_counted)
            if limit_stop is not None:
                stop = limit_stop
                break
            before_ok = job.reads_ok
            outcome, dollars_counted, err = self._one_read(job, identity, text, job.calls_made, dollars_counted)
            cursor += 1
            if outcome == "failed":
                with job.lock:
                    job.status = "failed"
                    job.error = err
                return
            if job.reads_ok > before_ok:
                cat = job.categories[-1]
                billed.append(SQ.Read(judge_id=identity, category=cat))
                item_ratings.append({"identity": identity, "category": cat})
            if job.live and pack_id and item_ratings and job.certainty:
                try:
                    est = canonical_estimate(_level_number(job.level), item_ratings, pack_id, cfg)
                    decision = SQ.decide_on_reads(
                        est.get("theta"), None, standard, billed, cfg, level=_level_number(job.level),
                        finite_estimate=est.get("finite"), se_test=est.get("se_test"),
                    )
                except Exception:
                    decision = None
                    est = {"se_test": None}
                if decision is not None and decision.stopped:
                    stop = {
                        "mode": job.certainty, "stop_reason": decision.reason,
                        "decision_status": decision.outcome, "outcome": decision.outcome,
                        "calls_made": job.calls_made, "max_calls": None,
                        "se_test": est.get("se_test"), "se_target": None,
                    }
                    break
        if job.cancel_event.is_set():
            with job.lock:
                job.status = "canceled"
            return
        if stop is None:
            stop = {
                "mode": job.certainty, "stop_reason": SQ.REASON_READ_CAP,
                "decision_status": SQ.NOT_DECIDED_YET, "outcome": SQ.NOT_DECIDED_YET,
                "calls_made": job.calls_made, "max_calls": None, "se_test": None, "se_target": None,
            }
        stop["calls_made"] = job.calls_made
        if job.max_dollars is not None:
            stop["max_dollars"] = job.max_dollars
            stop["dollars_counted"] = dollars_counted
        if job.max_seconds is not None:
            stop["max_seconds"] = job.max_seconds
            stop["elapsed_seconds"] = monotonic() - started
        with job.lock:
            job.adaptive_stop = stop
            job.status = "done"
            job.report = build_report(job, self._seat_pipe)


def _ui_model(job, identity):
    return job.models.get(identity, identity)


def _ui_table(job):
    if job.max_dollars is None:
        return None
    if isinstance(job.cost_table, dict):
        return job.cost_table
    if not job.cost_table:
        return {}
    from aim.deploy.live.call_limits import load_cost_table
    try:
        table = load_cost_table(job.cost_table)
    except Exception:
        return {}
    job.cost_table = table
    return table


def _ui_reserved(job, identity):
    if job.max_dollars is None:
        return None
    from aim.deploy.live.call_limits import reserved_call_cost
    return reserved_call_cost(_ui_table(job) or {}, _ui_model(job, identity))


def _ui_limit_stop(job, identity, started, dollars_counted):
    from aim.deploy.live.call_limits import (
        COST_UNKNOWN_NOTE, REASON_COST_UNKNOWN, REASON_DOLLAR_LIMIT, REASON_TIME_LIMIT,
        dollar_limit_would_exceed, reserved_call_cost, time_limit_reached,
    )
    now = monotonic()
    elapsed = now - started
    if time_limit_reached(started, now, job.max_seconds):
        return {
            "mode": job.certainty,
            "stop_reason": REASON_TIME_LIMIT,
            "decision_status": "NOT_DECIDED_YET",
            "outcome": "NOT_DECIDED_YET",
            "calls_made": job.calls_made,
            "max_seconds": job.max_seconds,
            "elapsed_seconds": elapsed,
        }
    if job.max_dollars is None:
        return None
    reserved = reserved_call_cost(_ui_table(job) or {}, _ui_model(job, identity))
    if reserved is None:
        return {
            "mode": job.certainty,
            "stop_reason": REASON_COST_UNKNOWN,
            "decision_status": "NOT_DECIDED_YET",
            "outcome": "NOT_DECIDED_YET",
            "calls_made": job.calls_made,
            "max_dollars": job.max_dollars,
            "dollars_counted": dollars_counted,
            "cost_note": COST_UNKNOWN_NOTE,
        }
    if dollar_limit_would_exceed(dollars_counted, reserved, job.max_dollars):
        return {
            "mode": job.certainty,
            "stop_reason": REASON_DOLLAR_LIMIT,
            "decision_status": "NOT_DECIDED_YET",
            "outcome": "NOT_DECIDED_YET",
            "calls_made": job.calls_made,
            "max_dollars": job.max_dollars,
            "dollars_counted": dollars_counted,
        }
    return None


def _level_number(level):
    if isinstance(level, int):
        return level
    text = str(level)
    if text[:1] in ("L", "l"):
        text = text[1:]
    return int(text)


def _stopping_rules(job):
    return {
        "certainty": job.certainty,
        "max_dollars": job.max_dollars,
        "max_seconds": job.max_seconds,
        "reads_requested": job.reads_requested,
    }


def _attach_trace(report, job):
    report["panel"] = [dict(row) for row in job.panel]
    report["iterations"] = [dict(row) for row in job.iterations]
    report["judge_progress"] = [dict(row) for row in job.judge_progress]
    report["stopping_rules"] = _stopping_rules(job)
    return report


def build_report(job, seat_pipe=None):
    if job.live:
        scored = calibrated_score(_level_number(job.level), list(job.ratings), seat_pipe)
        report = {
            "labels": {
                "trial": LABELS["trial"],
                "coverage": LABELS["coverage"],
                "l12_state": LABELS["l12_state"],
                "plug_in": LABELS["plug_in"],
                "picker": LABELS["picker"],
                "stop_status": LABELS["stop_status"],
                "se_note": LABELS["se_note"],
                "example_severity": LABELS["example_severity"],
                "one_judge": LABELS["one_judge"],
                "stub": LABELS["stub_live"],
                "scoring_placeholder": LABELS["scoring_live"],
            },
            "level": job.level,
            "judge": job.judge,
            "judges": list(job.judges),
            "severity_entered": job.severity,
            "severity_sign": "Live seat scoring uses the calibrated seats. No caller severity is applied.",
            "reads": {
                "requested": job.reads_requested,
                "clamped": job.reads_clamped,
                "calls_made": job.calls_made,
                "ok": job.reads_ok,
                "failed": job.reads_failed,
                "cap": READS_MAX,
                "note": "Live reads that fail are shown here and counted toward the cap.",
            },
            "score": scored,
            "order": scored.get("order"),
            "level_claim": {"status": "held", "label": LABELS["level_claim_status"], "message": LEVEL_HELD},
        }
        _attach_stop(report, job)
        return _attach_trace(report, job)
    score = placeholder_score(list(job.categories))
    report = {
        "labels": {
            "trial": LABELS["trial"],
            "coverage": LABELS["coverage"],
            "l12_state": LABELS["l12_state"],
            "plug_in": LABELS["plug_in"],
            "picker": LABELS["picker"],
            "stop_status": LABELS["stop_status"],
            "se_note": LABELS["se_note"],
            "example_severity": LABELS["example_severity"],
            "one_judge": LABELS["one_judge"],
            "stub": LABELS["stub"],
            "scoring_placeholder": LABELS["scoring_placeholder"],
        },
        "level": job.level,
        "judge": job.judge,
        "severity_entered": job.severity,
        "severity_sign": "Positive means a harsh judge. The scorer takes the negative of this value; this preview's placeholder score does not use severities.",
        "reads": {
            "requested": job.reads_requested,
            "clamped": job.reads_clamped,
            "calls_made": job.calls_made,
            "ok": job.reads_ok,
            "failed": job.reads_failed,
            "cap": READS_MAX,
            "note": "Mock reads that fail are shown here and counted toward the cap.",
        },
        "score": score,
        "level_claim": {"status": "held", "label": LABELS["level_claim_status"], "message": LEVEL_HELD},
    }
    _attach_stop(report, job)
    return _attach_trace(report, job)


def _attach_stop(report, job):
    stop = job.adaptive_stop
    if not stop:
        return
    report["adaptive_stop"] = stop
    reason = stop.get("stop_reason")
    status = stop.get("decision_status")
    report["labels"] = dict(report["labels"])
    report["labels"]["stop_status"] = (
        "Stop reason: %s. Decision status: %s." % (reason, status)
    )
    if not job.live and stop.get("dollars_counted") is not None:
        report["cost_note"] = (
            "Simulated dollar cost for this mock demo: counted from the local table. "
            "This is not a Venice bill."
        )
        report["dollars_counted"] = stop.get("dollars_counted")
        report["dollars_simulated"] = True
    elif stop.get("cost_note"):
        report["cost_note"] = stop.get("cost_note")

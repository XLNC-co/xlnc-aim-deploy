# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Run loop: start, poll, cancel, report. Fixed read count is the default. Optional adaptive
certainty, dollar, and elapsed-time limits use the live-judge loop."""
import sys
import threading
from pathlib import Path
from time import monotonic

from .adapter import ProviderError, parse_category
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
                 max_seconds=None, cost_table=None, pack_id=None, routes=None):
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
              max_seconds=None, cost_table=None, pack_id=None, routes=None):
        with self._lock:
            self._counter += 1
            job_id = "job-%d" % self._counter
            job = Job(job_id, level, judge, len(text), severity, reads, clamped, judges=judges, live=live,
                      prompt=prompt, models=models, surfaces=surfaces, certainty=certainty,
                      max_dollars=max_dollars, max_seconds=max_seconds, cost_table=cost_table,
                      pack_id=pack_id, routes=routes)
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

    def _run(self, job, text):
        with job.lock:
            job.status = "running"
        if job.certainty:
            self._run_adaptive(job, text)
            return
        stopped = None
        judges = job.judges if job.live else [job.judge]
        total = job.reads_requested * len(judges)
        done = 0
        started = monotonic()
        dollars_counted = 0.0
        limit_stop = None
        for identity in judges:
            for i in range(job.reads_requested):
                limit_stop = _ui_limit_stop(job, identity, started, dollars_counted)
                if limit_stop is not None:
                    stopped = "limited"
                    break
                if job.cancel_event.is_set():
                    stopped = "canceled"
                    break
                key = self._keys.get()
                if not key:
                    stopped = "failed"
                    job.error = REFUSALS["NO_KEY"]
                    break
                try:
                    kwargs = dict(judge=identity, text=text, key=key, read_index=i)
                    if job.live:
                        kwargs["prompt"] = job.prompt
                        kwargs["model"] = job.models.get(identity, identity)
                        kwargs["surfaces"] = job.surfaces
                    reply = self._provider.complete(**kwargs)
                    cat = parse_category(reply)
                    with job.lock:
                        job.calls_made += 1
                        done += 1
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
                except ProviderError as exc:
                    with job.lock:
                        job.calls_made += 1
                        done += 1
                        reserved = _ui_reserved(job, identity)
                        if reserved is not None:
                            dollars_counted += reserved
                        job.reads_failed += 1
                        job.failure_notes.append(self._redactor(str(exc)))
                except NotImplementedError:
                    stopped = "failed"
                    job.error = REFUSALS["LIVE_NOT_BUILT"]
                    break
                except TypeError:
                    # Mock complete() does not take live kwargs.
                    try:
                        reply = self._provider.complete(judge=identity, text=text, key=key, read_index=i)
                        cat = parse_category(reply)
                        with job.lock:
                            job.calls_made += 1
                            done += 1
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
                    except Exception:
                        stopped = "failed"
                        job.error = REFUSALS["RUN_FAILED"]
                        break
                except Exception:
                    stopped = "failed"
                    job.error = REFUSALS["RUN_FAILED"]
                    break
            if stopped is not None:
                break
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
        del total, done

    def _run_adaptive(self, job, text):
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
            kwargs = dict(judge=identity, text=text, key=key, read_index=job.calls_made)
            if job.live:
                kwargs["prompt"] = job.prompt
                kwargs["model"] = model
                kwargs["surfaces"] = job.surfaces
            try:
                reply = self._provider.complete(**kwargs)
            except TypeError:
                reply = self._provider.complete(judge=identity, text=text, key=key, read_index=job.calls_made)
            except ProviderError:
                with job.lock:
                    job.calls_made += 1
                    job.reads_failed += 1
                    job.failure_notes.append("no usable category")
                return {"identity": identity, "category": None}
            cat = parse_category(reply)
            with job.lock:
                job.calls_made += 1
                if cat is None:
                    job.reads_failed += 1
                    job.failure_notes.append("no usable category")
                    return {"identity": identity, "category": None}
                job.reads_ok += 1
                job.categories.append(cat)
                job.ratings.append((identity, cat))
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
        return report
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
    return report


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


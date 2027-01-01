# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Run loop: start, poll, cancel, report. Fixed read count is the default. Optional adaptive
certainty, dollar, and elapsed-time limits use the live-judge loop."""
import inspect
import json
import secrets
import sys
import threading
from pathlib import Path
from time import monotonic

from .adapter import ProviderError, classify_unusable_reply, parse_category
from .evidence import evidence_block
from .labels import LABELS, LEVEL_HELD, REFUSALS
from .report_origin import how_chosen, items_asked, multi_item_fields, multi_item_order
from .run_facts import NOT_SENT, RecordedRun, passive_record
from .scoring import calibrated_score, placeholder_score, refuse_other_pack
from .text_check import LEVEL_SOURCE, flag_texts

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

READS_DEFAULT = 30
READS_MAX_FALLBACK = 100
MIN_READS = 1
CERTAINTY_Z = {"fast": 1.2816, "full": 1.96, "strict": 2.5758}
CERTAINTY_ALIASES = {
    "fast": "fast", "80": "fast", "80%": "fast",
    "full": "full", "95": "full", "95%": "full",
    "strict": "strict", "99": "strict", "99%": "strict",
}
STAGE_ISOLATED = "STAGE_ISOLATED"
POOL_EXHAUSTED = "POOL_EXHAUSTED"
POOL_EXHAUSTED_NOTE = (
    "Every distinct calibrated judge in this pack has been queried. "
    "Repeating a judge on the same sample adds less than 0.003 logits of standard-error reduction "
    "under local dependence, so the run stopped at the single-sample floor."
)
PROVIDER_CREDIT_EXHAUSTED = "PROVIDER_CREDIT_EXHAUSTED"
JUDGES_UNAVAILABLE = "JUDGES_UNAVAILABLE"
CANCELED = "CANCELED"
RUN_FAILED = "RUN_FAILED"
ENDED = ("done", "failed", "canceled")
SINGLE_SAMPLE_FLOOR = "SINGLE_SAMPLE_FLOOR"
SINGLE_SAMPLE_FLOOR_NOTE = (
    "This run reached the single-sample floor: the precision limit of one work sample, "
    "before the selected certainty could place it within one MHC stage. Further reads of "
    "this sample would reduce the standard error by less than 0.003 logits. The reported "
    "standard error leaves out some sources of uncertainty, so the true uncertainty can be "
    "larger. See docs/CERTAINTY.md, section Limits. For tighter certainty, average multiple independent work samples "
    "(2–4 samples) or use Active MHC evaluation. For single-sample triage, select 80% certainty."
)
CERTAINTY_99_NOTE = (
    "99% is an uncertified stopping and display setting on the unsigned open pack."
)
CALL_TIMEOUT_DEFAULT = 60.0
# A live provider ends its own call at the deadline. Its sockets can need up to one more timeout to do so, and the worker
# is waited for that long and this much more: the wait only guards against a transport that never returns.
CALL_GRACE_SECONDS = 5.0
USABLE_NOTE = (
    "Failed, truncated, timed-out, or unavailable reads are logged transparently "
    "and do not count toward the usable-reads cap."
)
NOT_NEEDED_NOTE = "Skipped: not needed"
NON_VENICE_NOTE = (
    "This judge was calibrated on Venice.ai and routed through another host. "
    "The location is not a Venice-hosted reading."
)
# What a mock run hands the mock provider in place of a key. It is never sent anywhere.
MOCK_KEY = "mock"
# The prompt_kind of a read whose prompt is the rubric of its item: neither the built-in prompt nor one the user gave.
ITEM_PROMPT = "item rubric of the item bank"


def normalize_certainty(value):
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        return None
    return CERTAINTY_ALIASES.get(value.strip().lower())


def certainty_z(mode):
    return CERTAINTY_Z.get(mode, 1.96)


def attempts_cap_for(reads_requested):
    reads_requested = int(reads_requested)
    return max(3 * reads_requested, reads_requested + 6)


def max_usable_reads(item_count, distinct_judge_count, n_texts=1):
    """Usable-reads cap: n_texts times item_count times distinct credentialed judges."""
    items = item_count if isinstance(item_count, int) and not isinstance(item_count, bool) and item_count >= 1 else 1
    judges = distinct_judge_count if isinstance(distinct_judge_count, int) and not isinstance(distinct_judge_count, bool) else 0
    texts = n_texts if isinstance(n_texts, int) and not isinstance(n_texts, bool) and n_texts >= 1 else 1
    if judges < MIN_READS:
        return items * texts
    return items * judges * texts


def reads_max_for_pack(pack_id=None, mock=False):
    """Usable-reads cap: item_count × distinct calibrated judges in the active pack.

    Holistic packs default item_count to 1, so the cap stays the distinct judge
    count. Simulation/mock mode uses the same pack count when it can be read, and
    falls back to READS_MAX_FALLBACK when the pack count is unavailable.
    """
    try:
        from .panel import pack_calibrated_summary
        summary = pack_calibrated_summary(pack_id)
        cap = summary.get("max_usable_reads")
        if isinstance(cap, int) and not isinstance(cap, bool) and cap >= MIN_READS:
            return cap
        total = summary.get("calibrated_identities_total")
        items = summary.get("item_count")
        computed = max_usable_reads(items, total)
        if computed >= MIN_READS:
            return computed
    except Exception:
        pass
    return READS_MAX_FALLBACK


def reads_default_for_cap(max_reads):
    cap = int(max_reads) if isinstance(max_reads, int) and not isinstance(max_reads, bool) else READS_MAX_FALLBACK
    if cap < MIN_READS:
        cap = MIN_READS
    return min(READS_DEFAULT, cap)


def clamp_reads(value, max_reads=None):
    """Return (reads, clamped). Missing means the default. Raises ValueError for a non-integer."""
    cap = reads_max_for_pack() if max_reads is None else int(max_reads)
    if cap < MIN_READS:
        cap = MIN_READS
    default = reads_default_for_cap(cap)
    if value is None:
        return default, default != READS_DEFAULT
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
    clamped = min(max(value, MIN_READS), cap)
    return clamped, clamped != value


MAX_BUDGETS = 100  # shared budgets the app remembers. The one unused for longest is dropped first.


class SpendBudget:
    """One dollar and time limit shared by several runs, such as the samples of a comparison. The first run sets it
    and its clock starts then. The next call of every run is held under the lock before it is made, so runs that are
    started together cannot spend more than the limit either."""

    def __init__(self, max_dollars=None, max_seconds=None, cost_table=None):
        self.max_dollars = max_dollars
        self.max_seconds = max_seconds
        self.cost_table = cost_table
        self.started = monotonic()
        self.dollars_counted = 0.0
        self.held = {}
        self.lock = threading.Lock()

    def count(self, job_id, amount):
        with self.lock:
            self.held.pop(job_id, None)
            self.dollars_counted += amount or 0.0

    def limit_stop(self, job, identity):
        """The stop record when the next call would pass the shared limit, else None with that call held."""
        with self.lock:
            self.held.pop(job.id, None)
            stop = _limit_stop(job, identity, self.started, self.dollars_counted + sum(self.held.values()))
            if stop is None:
                self.held[job.id] = _ui_reserved(job, identity) or 0.0
                return None
            return dict(stop, shared_dollars_counted=self.dollars_counted,
                        shared_elapsed_seconds=monotonic() - self.started)


class Job(RecordedRun):
    def __init__(self, job_id, level, judge, text_len, severity, reads, clamped, judges=None, live=False,
                 prompt=None, models=None, surfaces=None, certainty=None, max_dollars=None,
                 max_seconds=None, cost_table=None, pack_id=None, routes=None, panel=None,
                 scale_id="mhc", has_target=False, auto_pool=False, reads_cap=None,
                 texts=None, lsl=None, capability_target=None, disabled_judges=None, keep_replies=False):
        self.begin_record(keep_replies)
        self.id = job_id
        self.level = level
        self.judge = judge
        self.judges = list(judges) if judges else [judge]
        self.text_len = text_len
        self.severity = severity
        self.reads_requested = reads
        self.reads_clamped = clamped
        self.reads_cap = reads_cap if isinstance(reads_cap, int) and not isinstance(reads_cap, bool) else reads_max_for_pack(pack_id)
        self.live = live
        self.prompt = prompt
        self.models = models or {}
        self.surfaces = surfaces
        self.certainty = certainty
        # With certainty Off each judge makes reads_requested reads. Fixed here, because failover can add judges.
        self.judges_planned = len(self.judges)
        self.reads_planned = reads if certainty else reads * self.judges_planned
        self.max_dollars = max_dollars
        self.max_seconds = max_seconds
        self.cost_table = cost_table
        self.pack_id = pack_id
        self.routes = routes or {}
        self.panel = [dict(row) for row in (panel or [])]
        self.scale_id = scale_id or "mhc"
        self.has_target = bool(has_target)
        self.auto_pool = bool(auto_pool)
        self.disabled_judges = set(disabled_judges or ())
        self.pool_total = 0
        self.scoring_level = _level_number(level) if str(level).lstrip("Ll").isdigit() else 10
        self.scoring_levels_seen = {self.scoring_level}
        self.iterations = []
        self.judge_progress = []
        self.retired = set()
        self.failed_judges = set()
        self.failover_pending = False
        self.auth_failed_judges = []
        self.scoring_failures = 0
        self.adaptive_stop = None
        self.status = "queued"
        self.calls_made = 0
        self.reads_ok = 0
        self.reads_failed = 0
        self.calls_failed = 0
        self.attempts_cap = attempts_cap_for(reads)
        self.categories = []
        self.ratings = []
        self.item_reads = []
        self.used_pairs = set()
        self.used_triples = set()
        self.pending_item_id = None
        self.pending_text_idx = 0
        samples = [t for t in (texts or []) if isinstance(t, str)]
        self.texts = samples if samples else [""]
        self.n_texts = max(1, len(self.texts))
        self.text_flags = flag_texts(self.texts)  # before any call; the texts stay as they are
        self.lsl = lsl
        self.capability_target = capability_target
        self.item_bank = None
        self.failure_notes = []
        self.error = None
        self.report = None
        self.routed_via_non_venice = False
        self.non_venice_host_note = None
        self.cancel_event = threading.Event()
        self.provider = None  # set by JobManager.start
        self.budget = None  # the SpendBudget this run shares with others; set by JobManager.start
        self.journal = None  # the LiveJournal of a live run; set by JobManager.start
        self.thread = None
        self.lock = threading.Lock()
        self._init_progress()

    def _init_progress(self):
        if self.certainty:
            self.judge_progress = []
            return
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
                "stage": None,
                "stage_ci": None,
            })
        self.judge_progress = progress

    def _build_record(self):
        return passive_record(self)

    def snapshot(self):
        with self.lock:
            return {
                "job": self.id,
                "run_id": self.run_id,
                "status": self.status,
                "reads_requested": self.reads_requested,
                "reads_planned": self.reads_planned,
                "reads_clamped": self.reads_clamped,
                "calls_made": self.calls_made,
                "calls_failed": self.calls_failed,
                "reads_ok": self.reads_ok,
                "reads_failed": self.reads_failed,
                "attempts_cap": self.attempts_cap,
                "error": self.error,
                "report": self.report,
                "panel": [dict(row) for row in self.panel],
                "iterations": [dict(row) for row in self.iterations],
                "judge_progress": [dict(row) for row in self.judge_progress],
                "pool_total": self.pool_total,
                "judges_used": sum(1 for row in self.judge_progress if row.get("calls")),
                "has_target": bool(self.has_target),
                "disabled_judges": sorted(self.disabled_judges),
                "n_texts": int(getattr(self, "n_texts", 1) or 1),
                "text_flags": [dict(row) for row in self.text_flags],
                "routed_via_non_venice": bool(self.routed_via_non_venice),
                "non_venice_host_note": self.non_venice_host_note,
                "journal": self.journal.status() if self.journal else None,
                **_job_domain_fields(self),
            }


def new_job_id():
    """A random id, so no one can find a run by counting."""
    return "job-" + secrets.token_hex(16)


class JobManager:
    def __init__(self, provider, keyholder, redactor, seat_pipe=None, call_timeout=CALL_TIMEOUT_DEFAULT,
                 runs_dir=None):
        self._runs_dir = runs_dir  # where live runs keep their journal: a folder or a function. None keeps none.
        self._provider = provider
        self._keys = keyholder
        self._redactor = redactor
        self._seat_pipe = seat_pipe
        self._call_timeout = CALL_TIMEOUT_DEFAULT if call_timeout is None else float(call_timeout)
        self._jobs = {}
        self._by_run_id = {}
        self._budgets = {}
        self._lock = threading.Lock()

    def set_provider(self, provider):
        """The provider of the runs started from now on. A run in progress keeps the one it started with."""
        self._provider = provider

    def _provider_of(self, job):
        """The provider the run started with, so that a mode switch never moves a demo run to a live provider or
        mixes made-up ratings into a live run."""
        return self._provider if job.provider is None else job.provider

    def set_call_timeout(self, timeout):
        self._call_timeout = float(timeout)

    def start(self, *, level, judge, text, severity, reads, clamped, judges=None, live=False,
              prompt=None, models=None, surfaces=None, certainty=None, max_dollars=None,
              max_seconds=None, cost_table=None, pack_id=None, routes=None, panel=None,
              scale_id="mhc", has_target=False, auto_pool=False, reads_cap=None,
              texts=None, lsl=None, capability_target=None, item_bank=None, domain_audit=None,
              disabled_judges=None, budget=None, pack_how_chosen=None, journal_text=False, keep_replies=False):
        samples = [row for row in (texts or []) if isinstance(row, str) and row.strip()]
        if not samples:
            samples = [text]
        with self._lock:
            job_id = new_job_id()
            shared = None
            if budget is not None:
                # The limits come from the first run with this name, so a later run cannot raise them.
                shared = self._budgets.pop(budget, None) or SpendBudget(max_dollars, max_seconds, cost_table)
                self._budgets[budget] = shared  # last in the dict: used most recently
                while len(self._budgets) > MAX_BUDGETS:
                    del self._budgets[next(iter(self._budgets))]
                max_dollars, max_seconds, cost_table = shared.max_dollars, shared.max_seconds, shared.cost_table
            job = Job(job_id, level, judge, sum(len(row) for row in samples), severity, reads, clamped, judges=judges, live=live,
                      prompt=prompt, models=models, surfaces=surfaces, certainty=certainty,
                      max_dollars=max_dollars, max_seconds=max_seconds, cost_table=cost_table,
                      pack_id=pack_id, routes=routes, panel=panel, scale_id=scale_id,
                      has_target=has_target, auto_pool=auto_pool, reads_cap=reads_cap,
                      texts=samples, lsl=lsl, capability_target=capability_target,
                      disabled_judges=disabled_judges, keep_replies=keep_replies)
            job.provider = self._provider
            job.budget = shared
            job.pack_chosen = pack_how_chosen or how_chosen(None)
            if item_bank is not None:
                job.item_bank = item_bank
            if domain_audit is not None:
                import copy
                job.domain_audit = copy.deepcopy(domain_audit)
            self._jobs[job_id] = job
            self._by_run_id[job.run_id] = job
        if self._keeps_journal(job):
            from .journal import open_run_journal
            job.journal = open_run_journal(self._runs_dir, job, keep_text=journal_text)

        def run():
            self._run(job, samples[0])
            self._write_record(job)

        job.thread = threading.Thread(target=run, daemon=True)
        job.thread.start()
        return job

    def start_active(self, job):
        """Run one live active scoring (active.ActiveJob) with the status and Stop of every other run."""
        with self._lock:
            job.id = new_job_id()
            job.provider = self._provider
            self._jobs[job.id] = job
            self._by_run_id[job.run_id] = job
        if self._keeps_journal(job):
            from .journal import open_active_journal
            job.journal = open_active_journal(self._runs_dir, job)

        def read(judge, text, read_index):
            route, key = self._route_key(job, judge)
            if isinstance(route, dict) and route.get("skip"):
                raise ProviderError("no route on the configured provider", code="NO_ROUTE")
            if not key and hasattr(self._keys, "get"):
                key = self._keys.get()
            if not key:
                raise ProviderError(REFUSALS["NO_KEY"], code="NO_KEY")
            return self._call_provider(job, judge, text, key, read_index, job.facts)[0]

        def run():
            job.run(read)
            self._write_record(job)

        threading.Thread(target=run, daemon=True).start()
        return job

    def keep_run(self, job):
        """Keep a scoring that ran in one step and has ended, so that its record can be saved."""
        with self._lock:
            self._by_run_id[job.run_id] = job

    def by_run_id(self, run_id):
        with self._lock:
            return self._by_run_id.get(run_id)

    def _write_record(self, job):
        """Build the record as soon as the run has ended, while its pack and date are still those of the run. A failure
        changes nothing in the run: it is met again, and said, when the record is asked for."""
        try:
            job.run_record()
        except Exception:
            pass

    def get(self, job_id):
        with self._lock:
            return self._jobs.get(job_id)

    def running(self):
        """True while any run, an active scoring included, has not ended."""
        with self._lock:
            return any(job.status not in ENDED for job in self._jobs.values())

    def _keeps_journal(self, job):
        """Only live ratings are kept. A run on the mock provider writes nothing."""
        return self._runs_dir is not None and bool(job.live) and not getattr(job.provider, "is_mock", False)

    def listing(self):
        """Every run of this app in the order they were started: ids, status and counts. No text and no key."""
        with self._lock:
            jobs = list(self._jobs.values())
        rows = []
        for job in jobs:
            snap = job.snapshot()
            row = {key: snap[key] for key in ("job", "status", "calls_made", "reads_ok", "reads_failed")}
            row.update(kind="run" if isinstance(job, Job) else "active", live=bool(job.live), certainty=job.certainty,
                       planned=snap.get("reads_planned", snap.get("calls_planned")),
                       journal=(snap["journal"] or {}).get("file"))
            rows.append(row)
        return rows

    def cancel(self, job_id):
        job = self.get(job_id)
        if job is None:
            return False
        job.cancel_event.set()
        return True

    def _panel_active(self, job):
        return len(job.judges) > 1

    def _usable_target(self, job):
        if job.certainty:
            return job.reads_requested
        n = max(1, len(job.judges))
        return job.reads_requested * n if self._panel_active(job) else job.reads_requested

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

    def _disabled(self, job):
        got = getattr(job, "disabled_judges", None)
        if isinstance(got, (set, frozenset, list, tuple)):
            return set(got)
        return set()

    def _usable(self, job):
        disabled = self._disabled(job)
        if not self._panel_active(job):
            ident = job.judges[0] if job.judges else job.judge
            return [] if ident in job.retired or ident in disabled else [ident]
        return [ident for ident in job.judges if ident not in job.retired and ident not in disabled]

    def _rank_key(self, meta, identity, index=0):
        rank = meta.get("rank")
        mcpk = meta.get("mcpk")
        has_mcpk = isinstance(mcpk, (int, float)) and not isinstance(mcpk, bool)
        has_rank = isinstance(rank, int) and not isinstance(rank, bool)
        return (
            0 if has_mcpk else 1,
            -float(mcpk) if has_mcpk else 0.0,
            rank if has_rank else 10 ** 9,
            index,
        )

    def _next_judge(self, job, cursor):
        usable = self._usable(job)
        if not usable:
            return None
        if job.failover_pending and (job.live or self._panel_active(job)):
            ranked = sorted(
                enumerate(usable),
                key=lambda pair: self._rank_key(self._meta(job, pair[1]), pair[1], pair[0]),
            )
            return ranked[0][1]
        if not self._panel_active(job):
            return usable[0]
        return usable[cursor % len(usable)]

    def _score_bits(self, job):
        theta, se = None, None
        range_low, range_high = None, None
        if job.live:
            if getattr(job, "item_bank", None) and job.item_reads:
                from .scoring import multi_item_score, portfolio_score
                level = int(getattr(job, "scoring_level", _level_number(job.level)) or _level_number(job.level))
                if int(getattr(job, "n_texts", 1) or 1) > 1:
                    scored = portfolio_score(
                        level, job.item_reads, job.pack_id, n_texts=job.n_texts,
                        lsl=getattr(job, "lsl", None), target=getattr(job, "capability_target", None), bank=job.item_bank)
                else:
                    scored = multi_item_score(level, job.item_reads, job.pack_id, bank=job.item_bank)
                doc = scored.get("document") if isinstance(scored, dict) else None
                if not isinstance(doc, dict) or not doc.get("scored"):
                    return None, None, None, None
                theta = doc.get("location")
                se = doc.get("se")
                z = certainty_z(job.certainty) if job.certainty else 1.96
                if isinstance(theta, (int, float)) and not isinstance(theta, bool) and isinstance(se, (int, float)) and not isinstance(se, bool):
                    return theta, se, theta - z * se, theta + z * se
                return None, None, None, None
            if not job.ratings:
                return None, None, None, None
            level, ratings = self._scoring_ratings(job)
            if not ratings:
                return None, None, None, None
            scored = refuse_other_pack(
                calibrated_score(level, ratings, self._seat_pipe, pack_id=job.pack_id), job.pack_id)
            doc = scored.get("document") if isinstance(scored, dict) else None
            if not isinstance(doc, dict) or not doc.get("scored"):
                return None, None, None, None
            theta = doc.get("location")
            se = doc.get("se")
            range_low = doc.get("range_low")
            range_high = doc.get("range_high")
            if not isinstance(theta, (int, float)) or isinstance(theta, bool):
                theta = None
            if not isinstance(se, (int, float)) or isinstance(se, bool):
                se = None
            z = certainty_z(job.certainty) if job.certainty else 1.96
            if theta is not None and se is not None:
                range_low = theta - z * se
                range_high = theta + z * se
            else:
                range_low = None
                range_high = None
            return theta, se, range_low, range_high
        scored = placeholder_score(list(job.categories))
        return scored.get("location"), scored.get("standard_error"), None, None

    def _stage_pair(self, job, theta, range_low, range_high):
        if job.scale_id != "mhc" or not job.live:
            return None, None
        from .stages import stage_ci_for_range, stage_for_logit
        stage = stage_for_logit(theta) if theta is not None else None
        stage_ci = None
        if range_low is not None and range_high is not None:
            stage_ci = stage_ci_for_range(range_low, range_high)
        return stage, stage_ci

    def _running_score(self, job):
        theta, se, _lo, _hi = self._score_bits(job)
        return theta, se

    def _mark_running(self, job, identity):
        with job.lock:
            row = self._progress(job, identity)
            if row is None:
                meta = self._meta(job, identity)
                row = {
                    "judge": identity,
                    "provider": meta.get("provider"),
                    "mcpk": meta.get("mcpk"),
                    "rank": meta.get("rank"),
                    "state": "RUNNING",
                    "calls": 0,
                    "ok": 0,
                    "failed": 0,
                    "last_outcome": None,
                    "error_code": None,
                    "stage": None,
                    "stage_ci": None,
                }
                job.judge_progress.append(row)
            else:
                row["state"] = "RUNNING"
                row["error_code"] = None

    def _record_iteration(self, job, identity, *, rating, ok, error, latency_ms, error_code=None,
                          state=None):
        meta = self._meta(job, identity)
        redacted = None if error is None else self._redactor(str(error))
        code = None if ok else error_code
        with job.lock:
            theta, se, range_low, range_high = self._score_bits(job)
            stage, stage_ci = self._stage_pair(job, theta, range_low, range_high)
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
                "item_id": getattr(job, "pending_item_id", None),
                "item": getattr(job, "pending_item_id", None),
                "text_idx": getattr(job, "pending_text_idx", 0),
                "sample": (int(getattr(job, "pending_text_idx", 0) or 0) + 1),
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
                "stage": stage,
                "stage_ci": stage_ci,
            })
            row = self._progress(job, identity)
            if row is None:
                row = {
                    "judge": identity,
                    "provider": meta.get("provider"),
                    "mcpk": meta.get("mcpk"),
                    "rank": meta.get("rank"),
                    "state": "RUNNING",
                    "calls": 0,
                    "ok": 0,
                    "failed": 0,
                    "last_outcome": None,
                    "error_code": None,
                    "stage": None,
                    "stage_ci": None,
                }
                job.judge_progress.append(row)
            if row is not None:
                row["calls"] += 1
                row["stage"] = stage
                row["stage_ci"] = stage_ci
                if ok:
                    row["ok"] += 1
                    row["state"] = "OK"
                    row["last_outcome"] = "OK"
                    row["error_code"] = None
                else:
                    row["failed"] += 1
                    row["state"] = state or "ERROR"
                    row["last_outcome"] = redacted or "no usable category"
                    row["error_code"] = code
                    job.failed_judges.add(identity)
                    if self._panel_active(job) or job.live:
                        job.retired.add(identity)

    def _call_with_timeout(self, fn, timeout):
        box = {}

        def worker():
            try:
                box["value"] = fn()
            except Exception as exc:
                box["error"] = exc
            except BaseException as exc:
                # A worker exiting must not look like an empty successful reply.
                box["error"] = RuntimeError("The judge call ended unexpectedly (%s)." % type(exc).__name__)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        thread.join(timeout)
        if thread.is_alive():
            return "timeout", None
        if "error" in box:
            raise box["error"]
        return "ok", box.get("value")

    def _mock_only(self, job):
        """True for a mock run on the mock provider. It needs no key, so it is not handed one."""
        return not job.live and bool(getattr(self._provider_of(job), "is_mock", False))

    def _route_key(self, job, identity):
        if self._mock_only(job):
            return None, MOCK_KEY
        keys = self._keys
        provider = self._provider_of(job)
        if hasattr(provider, "route_for"):
            route = provider.route_for(identity)
            if route is None:
                return None, None
            if route.get("skip"):
                return route, None
            return route, route.get("key")
        if hasattr(keys, "get"):
            try:
                return None, keys.get()
            except TypeError:
                return None, keys.get()
        return None, None

    def _call_provider(self, job, identity, text, key, read_index, facts):
        """(reply, milliseconds) of one call. facts is filled with what is known of the call, also when it fails."""
        kwargs = dict(judge=identity, text=text, key=key, read_index=read_index)
        item_prompt = False
        if job.live:
            kwargs["prompt"] = job.prompt
            bank = getattr(job, "item_bank", None)
            item_id = getattr(job, "pending_item_id", None)
            if bank and item_id:
                for item in bank.get("items") or []:
                    if item.get("item_id") == item_id and item.get("public_rubric_prompt"):
                        template = item.get("user_template")
                        if not isinstance(template, str) or "{text}" not in template:
                            existing = job.prompt
                            template = existing[1] if isinstance(existing, (list, tuple)) and len(existing) == 2 else "{text}"
                        kwargs["prompt"] = (item["public_rubric_prompt"], template)
                        item_prompt = True
                        break
            kwargs["model"] = job.models.get(identity, identity)
            kwargs["surfaces"] = job.surfaces
        provider = self._provider_of(job)
        started = monotonic()
        wait = self._call_timeout
        try:
            accepted = inspect.signature(provider.complete).parameters
        except (TypeError, ValueError):
            accepted = ()
        if "facts" in accepted:
            kwargs.update(facts=facts, keep_reply=job.keep_replies)
        takes = accepted if job.live else ()
        if "sleep" in takes:
            kwargs["sleep"] = job.cancel_event.wait  # Stop ends a rate-limit wait: nothing is sent again
        if "deadline" in takes:
            limit = getattr(job, "time_limit_at", None)
            kwargs["deadline"] = started + wait if limit is None else min(started + wait, limit)
            wait = 2 * wait + CALL_GRACE_SECONDS

        def invoke():
            complete = provider.complete
            try:
                inspect.signature(complete).bind(**kwargs)
            except TypeError:
                # Legacy provider: it does not accept the live keyword arguments.
                return complete(judge=identity, text=text, key=key, read_index=read_index)
            except ValueError:
                pass
            # A TypeError raised inside the provider is a judge error, not a reason to call twice.
            return complete(**kwargs)

        try:
            status, reply = self._call_with_timeout(invoke, wait)
        finally:
            if item_prompt and facts.get("prompt_kind"):
                facts["prompt_kind"] = ITEM_PROMPT
            self._name_host(job, identity, facts.get("host"))
        latency_ms = int(max(0, round((monotonic() - started) * 1000.0)))
        if status == "timeout":
            raise TimeoutError("TIMED_OUT")
        route = getattr(provider, "last_route", None)
        if isinstance(route, dict) and route.get("non_venice"):
            job.routed_via_non_venice = True
            job.non_venice_host_note = NON_VENICE_NOTE
        return reply, latency_ms

    def _name_host(self, job, identity, host):
        """Put the host that was called in the place of "hosted", the word that stood for it before the call."""
        if not host:
            return
        with job.lock:
            for row in list(getattr(job, "panel", ())) + list(getattr(job, "judge_progress", ())):
                if identity in (row.get("identity"), row.get("judge")) and row.get("provider") in (None, "hosted"):
                    row["provider"] = host

    def _safe_error(self, exc, key=None):
        try:
            text = str(exc)
        except Exception:
            text = ""
        if key:
            text = text.replace(str(key), "[redacted]")
        try:
            text = self._redactor(text)
        except Exception:
            text = ""
        return str(text)

    def _diagnostic(self, exc):
        name = type(exc).__name__
        if isinstance(exc, ModuleNotFoundError) and exc.name:
            return "A required Python module is missing: %s." % exc.name
        return name

    def _record_failure(self, job, identity, note, latency_ms, code, state=None):
        """Record a failed attempt without scoring, so a scoring error cannot hide it."""
        meta = self._meta(job, identity)
        with job.lock:
            prev = job.iterations[-1] if job.iterations else {}
            theta = prev.get("theta")
            se = prev.get("se")
            step = len(job.iterations) + 1
            job.iterations.append({
                "step": step,
                "judge": identity,
                "item_id": getattr(job, "pending_item_id", None),
                "item": getattr(job, "pending_item_id", None),
                "text_idx": getattr(job, "pending_text_idx", 0),
                "sample": (int(getattr(job, "pending_text_idx", 0) or 0) + 1),
                "provider": meta.get("provider"),
                "mcpk": meta.get("mcpk"),
                "rank": meta.get("rank"),
                "severity": meta.get("severity"),
                "rating": None,
                "ok": False,
                "error": note,
                "error_code": code,
                "theta": theta,
                "se": se,
                "se_delta": None,
                "latency_ms": int(max(0, latency_ms)),
                "level": job.level,
                "is_placeholder": (not job.live),
                "stage": prev.get("stage"),
                "stage_ci": prev.get("stage_ci"),
            })
            row = self._progress(job, identity)
            if row is None:
                row = {
                    "judge": identity, "provider": meta.get("provider"), "mcpk": meta.get("mcpk"),
                    "rank": meta.get("rank"), "state": "RUNNING", "calls": 0, "ok": 0, "failed": 0,
                    "last_outcome": None, "error_code": None, "stage": None, "stage_ci": None,
                }
                job.judge_progress.append(row)
            row["calls"] += 1
            row["failed"] += 1
            row["state"] = state or "ERROR"
            row["last_outcome"] = note or "no usable category"
            row["error_code"] = code
            job.failed_judges.add(identity)
            if self._panel_active(job) or job.live:
                job.retired.add(identity)

    def _journal_read(self, job, identity, category, code, latency_ms, **more):
        if job.journal is not None:
            job.journal.read(identity, int(job.pending_text_idx or 0), category, code, item_id=job.pending_item_id,
                             model=job.models.get(identity, identity), latency_ms=int(latency_ms), **more)

    def _one_read(self, job, identity, text, read_index, dollars_counted):
        if identity in self._disabled(job):
            return "failed", dollars_counted, "A disabled judge was selected. The run stopped without calling it."
        job.failover_pending = False
        key = None
        routing_error = None
        route = None
        try:
            route, key = self._route_key(job, identity)
        except Exception as exc:
            routing_error = exc
        if route is not None and isinstance(route, dict) and route.get("skip"):
            with job.lock:
                job.calls_made += 1
                job.calls_failed += 1
                job.reads_failed += 1
                job.failure_notes.append("no route on the configured provider")
            self._record_failure(job, identity, "no route on the configured provider", 0, "NO_ROUTE")
            self._journal_read(job, identity, None, "NO_ROUTE", 0)
            self._add_call(job, identity, read_index, NOT_SENT, None, "NO_ROUTE")
            return None, dollars_counted, None
        if not key and routing_error is None:
            if hasattr(self._keys, "get"):
                try:
                    key = self._keys.get()
                except Exception:
                    key = None
        if not key and routing_error is None:
            if job.live and (self._panel_active(job) or job.auto_pool):
                routing_error = ProviderError(REFUSALS["NO_KEY"], code="NO_KEY")
            else:
                return "failed", dollars_counted, REFUSALS["NO_KEY"]
        self._mark_running(job, identity)
        started = monotonic()
        latency_ms = 0
        failure = None
        cat = None
        facts = {}
        try:
            if routing_error is not None:
                facts.update(NOT_SENT)
                raise routing_error
            reply, latency_ms = self._call_provider(job, identity, text, key, read_index, facts)
            cat = parse_category(reply)
            if cat is None:
                failure = ("no usable category", classify_unusable_reply(reply), None)
        except TimeoutError:
            failure = ("The judge call timed out.", "TIMED_OUT", "TIMED_OUT")
        except ProviderError as exc:
            code = getattr(exc, "code", None) or "UNPARSEABLE"
            failure = (self._safe_error(exc, key), code, "TIMED_OUT" if code == "TIMED_OUT" else None)
        except json.JSONDecodeError:
            failure = ("The judge reply could not be parsed.", "UNPARSEABLE", None)
        except ConnectionError:
            failure = ("The connection to the judge was interrupted.", "NETWORK", None)
        except NotImplementedError:
            failure = (REFUSALS["LIVE_NOT_BUILT"], "NOT_IMPLEMENTED", None)
        except Exception as exc:
            http_code = getattr(exc, "code", None)
            from urllib.error import HTTPError
            if isinstance(exc, HTTPError):
                failure = ("The live call failed with status %d." % int(exc.code), "HTTP_%d" % int(exc.code), None)
            elif isinstance(http_code, str) and http_code and exc.__class__.__name__ == "LiveError":
                failure = (self._safe_error(exc, key), http_code, None)
            else:
                failure = ("The judge call failed (%s)." % self._diagnostic(exc), "JUDGE_ERROR", None)
        if failure is not None and not latency_ms:
            latency_ms = int(max(0, round((monotonic() - started) * 1000.0)))

        cost_error = None
        try:
            reserved = _ui_reserved(job, identity)
        except Exception as exc:
            reserved = None
            cost_error = exc
        with job.lock:
            job.calls_made += 1
            if reserved is not None:
                dollars_counted += reserved
        if job.budget is not None:
            job.budget.count(job.id, reserved)

        if failure is None:
            with job.lock:
                before = (
                    list(job.categories), list(job.ratings), list(job.item_reads),
                    set(job.used_pairs), set(job.used_triples), job.reads_ok,
                    len(job.iterations), [dict(row) for row in job.judge_progress],
                )
                job.reads_ok += 1
                job.categories.append(cat)
                job.ratings.append((identity, cat))
                item_id = getattr(job, "pending_item_id", None)
                if item_id:
                    text_idx = int(getattr(job, "pending_text_idx", 0) or 0)
                    item_read = {
                        "item_id": item_id, "judge": identity, "category": cat, "text_idx": text_idx,
                    }
                    active_bank = getattr(job, "item_bank", None) or {}
                    if active_bank.get("pair_correlations_v3") is not None:
                        item_read["bank_id"] = active_bank["bank_id"]
                    job.item_reads.append(item_read)
                    job.used_pairs.add((item_id, identity))
                    job.used_triples.add((text_idx, item_id, identity))
            try:
                self._record_iteration(job, identity, rating=cat, ok=True, error=None, latency_ms=latency_ms)
            except Exception as exc:
                with job.lock:
                    (job.categories, job.ratings, job.item_reads, job.used_pairs, job.used_triples,
                     job.reads_ok, n_iter, job.judge_progress) = before
                    del job.iterations[n_iter:]
                detail = self._diagnostic(exc)
                failure = ("The judge reply could not be scored (%s)." % detail, "SCORING_ERROR", None)
                job.scoring_failures += 1
            else:
                job.scoring_failures = 0
                self._journal_read(job, identity, cat, None, latency_ms)
        self._add_call(job, identity, read_index, facts, cat if failure is None else None,
                       None if failure is None else failure[1])

        if failure is None:
            job.auth_failed_judges = []
            if cost_error is not None:
                return "failed", dollars_counted, REFUSALS["COST_TABLE"]
            return None, dollars_counted, None

        note, code, state = failure
        if code != "SCORING_ERROR":
            job.scoring_failures = 0
        with job.lock:
            job.reads_failed += 1
            job.calls_failed += 1
            job.failure_notes.append(note)
        self._record_failure(job, identity, note, latency_ms, code, state=state)
        # The rating of a read that could not be scored is kept beside the error, because it was paid for.
        self._journal_read(job, identity, None, code, latency_ms, **({} if cat is None else {"unscored_category": cat}))
        job.failover_pending = True

        if code == "HTTP_402":
            # The account is out of credit, so every other judge would be refused too. The reads already
            # collected are kept: the caller ends the run and builds the report from them.
            if job.reads_ok:
                return "no_credit", dollars_counted, None
            return "failed", dollars_counted, REFUSALS["PROVIDER_NO_CREDIT"]
        if code in ("HTTP_401", "HTTP_403"):
            if identity not in job.auth_failed_judges:
                job.auth_failed_judges.append(identity)
        else:
            job.auth_failed_judges = []
        auth_n = len(job.auth_failed_judges)
        single = not self._panel_active(job) and not job.auto_pool
        if auth_n >= 2 or (auth_n >= 1 and single and not job.live):
            return "failed", dollars_counted, (
                "The provider refused access (%s) for %d judge(s). Check the API key and its permissions, then start a new run."
                % (code.replace("HTTP_", "HTTP "), auth_n)
            )
        if job.scoring_failures >= 2:
            return "failed", dollars_counted, (
                "Local scoring failed for two consecutive judge replies. %s The run stopped without making more judge calls."
                % note
            )
        if cost_error is not None:
            return "failed", dollars_counted, REFUSALS["COST_TABLE"]
        return None, dollars_counted, None

    def _add_call(self, job, identity, read_index, facts, category, error_code):
        """Keep one judge call for the run record."""
        if facts.get("attempts") == 0:
            facts = {"model_requested": job.models.get(identity, identity), **facts}
        job.add_call(identity, read_index, facts, category=category, error_code=error_code,
                     text_index=int(getattr(job, "pending_text_idx", 0) or 0), item_id=job.pending_item_id)

    def _append_fallback(self, job):
        if not job.live:
            return False
        from .panel import fallback_pool
        theta, se, range_low, range_high = self._score_bits(job)
        disabled = self._disabled(job)
        already = set(job.judges) | set(job.retired) | disabled
        pool = fallback_pool(job.level, already=already, ci_low=range_low, ci_high=range_high,
                             pack_id=job.pack_id, disabled=disabled)
        if not pool:
            return False
        row = pool[0]
        ident = row["identity"]
        with job.lock:
            job.judges.append(ident)
            job.panel.append(row)
            job.judge_progress.append({
                "judge": ident,
                "provider": row.get("provider"),
                "mcpk": row.get("mcpk"),
                "rank": row.get("rank"),
                "state": "PENDING",
                "calls": 0,
                "ok": 0,
                "failed": 0,
                "last_outcome": None,
                "error_code": None,
                "stage": None,
                "stage_ci": None,
            })
            if ident not in job.models:
                from aim.deploy.live.rating import model_id_for
                job.models[ident] = model_id_for(ident, job.routes) if job.routes else ident
        return True

    def _maybe_fallback(self, job):
        failed_n = len(job.failed_judges)
        exhausted = self._next_judge(job, 0) is None
        if failed_n > 1 or exhausted:
            return self._append_fallback(job)
        return False

    def _relabel_pending(self, job):
        with job.lock:
            if job.certainty:
                job.judge_progress = [row for row in job.judge_progress if row.get("state") != "PENDING"]
                return
            for row in job.judge_progress:
                if row.get("state") == "PENDING":
                    row["state"] = "NOT_NEEDED"
                    row["last_outcome"] = NOT_NEEDED_NOTE

    def _publish(self, job, status, *, error=None, stop=None, target=None):
        """The one place where a run ends. The status, the stop, the message and the report are settled before the
        final status can be read, and a run that has ended is never changed (RT-G-07)."""
        if job.status in ENDED:  # only the thread of the run gets here
            return
        self._relabel_pending(job)
        if job.budget is not None:
            job.budget.count(job.id, None)  # gives back a call that was held and not made
        with job.lock:
            report = None
            if status == "done":
                _explain_failed_calls(job, stop, job.reads_requested if target is None else target)
                job.adaptive_stop = stop
                report = build_report(job, self._seat_pipe)
                if job.live and job.calls_failed and job.reads_ok == 0:
                    status, error = "failed", _no_usable_read(job)
            elif status == "failed" and error is None:
                error = REFUSALS["RUN_FAILED"]
            if status in ("failed", "canceled") and job.reads_ok:
                stop = job.adaptive_stop = stop_of_partial_run(
                    job, CANCELED if status == "canceled" else RUN_FAILED, error)
                try:
                    report = build_report(job, self._seat_pipe)
                except Exception:
                    report = None  # the run must still end; its journal holds the ratings
            if job.journal is not None:
                ended = {"done": "COMPLETED", "canceled": CANCELED}.get(status, RUN_FAILED)
                job.journal.close((stop or {}).get("stop_reason") or ended,
                                  partial=status != "done" or bool((report or {}).get("partial")))
            job.report = report
            job.error = error
            job.end_record()
            job.status = status
            if status == "done" and report is not None:
                try:
                    from aim.deploy import telemetry
                    telemetry.note_ui_score_completed()  # opt-in count, at most once; background, silent
                except Exception:
                    pass

    def _finish(self, job, stopped, stop, error, target, started, dollars_counted):
        """End a run with a fixed number of reads."""
        if stopped in ("failed", "canceled"):
            self._publish(job, stopped, error=error)
            return
        if stop is not None:
            stop["calls_made"] = job.calls_made
            if stopped == "limited" or job.max_dollars is not None:
                stop["dollars_counted"] = dollars_counted
            if stopped == "limited" or job.max_seconds is not None:
                stop["elapsed_seconds"] = monotonic() - started
        self._publish(job, "done", stop=stop, target=target)

    def _run(self, job, text):
        try:
            self._run_job(job, text)
        except Exception as exc:
            detail = self._diagnostic(exc)
            with job.lock:
                if job.status not in ENDED:
                    for row in job.judge_progress:
                        if row.get("state") == "RUNNING":
                            row["state"] = "ERROR"
                            row["error_code"] = "RUN_ERROR"
                            row["last_outcome"] = "The run stopped because of a local error (%s)." % detail
            self._publish(job, "failed", error=(
                "The run stopped because of a local error (%s) after %d attempt(s) and %d usable read(s)."
                % (detail, job.calls_made, job.reads_ok)
            ))
            return
        # Does nothing when the run has ended, as every path of _run_job should do.
        self._publish(job, "failed",
                      error="The run ended without a final result after %d attempt(s)." % job.calls_made)

    def _run_job(self, job, text):
        with job.lock:
            job.status = "running"
            job.attempts_cap = attempts_cap_for(self._usable_target(job) if self._panel_active(job) or job.certainty
                                                else job.reads_requested)
        if job.certainty:
            self._run_adaptive(job, text)
            return
        stopped = None
        judges = job.judges if (job.live or self._panel_active(job)) else [job.judge]
        job.judges = list(judges)
        usable_target = self._usable_target(job)
        started = monotonic()
        dollars_counted = 0.0
        stop = None
        error = None
        cursor = 0
        while job.reads_ok < usable_target and job.calls_made < job.attempts_cap:
            if self._portfolio_active(job) and self._ensure_item_bank(job):
                picked = self._mode_a_pick_pair(job)
                identity = picked[0] if picked else None
            else:
                identity = self._next_judge(job, cursor)
            if identity is None:
                if self._maybe_fallback(job):
                    continue
                if job.retired:
                    stop = _stop_record(job, JUDGES_UNAVAILABLE)
                break
            limit_stop = _ui_limit_stop(job, identity, started, dollars_counted)
            if limit_stop is not None:
                stopped = "limited"
                stop = limit_stop
                break
            if job.cancel_event.is_set():
                stopped = "canceled"
                break
            outcome, dollars_counted, err = self._one_read(job, identity, self._current_text(job, text), job.calls_made, dollars_counted)
            cursor += 1
            if outcome == "failed":
                stopped = "failed"
                error = err
                break
            if outcome == "no_credit":
                stopped = "limited"
                stop = _no_credit_stop(job)
                break
            if job.reads_ok < usable_target:
                self._maybe_fallback(job)
        if stopped is None and stop is None and job.calls_failed and job.reads_ok < usable_target:
            stop = _stop_record(job, "READ_CAP_REACHED")  # the attempt limit ended the run
        self._finish(job, stopped, stop, error, usable_target, started, dollars_counted)

    def _adaptive_cfg(self, job):
        from dataclasses import replace
        from aim.deploy.tools.live_judge import load_adaptive_config
        mode = job.certainty or "full"
        base = "full" if mode == "strict" else mode
        cfg = load_adaptive_config(base)
        updates = {"max_reads": int(job.reads_requested)}
        if mode == "strict":
            updates["boundary_z"] = certainty_z("strict")
        return replace(cfg, **updates)

    def _routable(self, job, identity):
        provider = self._provider_of(job)
        if hasattr(provider, "route_for"):
            route = provider.route_for(identity)
            if not isinstance(route, dict) or route.get("skip"):
                return False
            return True
        routes = job.routes or {}
        if routes and identity not in routes:
            return False
        row = routes.get(identity)
        if isinstance(row, dict) and row.get("skip"):
            return False
        return True

    def _queryable_at(self, job, level):
        from .panel import _row_meta, _scored_seatable, level_rows
        rows, routes = level_rows(level, job.pack_id)
        out = []
        seen = set()
        for row in rows:
            ident = row.get("identity")
            if not isinstance(ident, str) or ident in seen or not _scored_seatable(row):
                continue
            if ident in self._disabled(job):
                continue
            if job.live and not self._routable(job, ident):
                continue
            seen.add(ident)
            meta = _row_meta(row, routes, live=bool(job.live))
            meta["level"] = level
            out.append(meta)
        out.sort(key=lambda m: (m.get("rank") is None, m.get("rank") if m.get("rank") is not None else 10 ** 9, m["identity"]))
        return out

    def _refresh_pool_total(self, job):
        seen = set()
        for level in sorted(job.scoring_levels_seen):
            for meta in self._queryable_at(job, level):
                seen.add(meta["identity"])
        job.pool_total = len(seen)

    def _scoring_ratings(self, job):
        from .panel import scored_seatable_identities
        start = _level_number(job.level)
        level = int(getattr(job, "scoring_level", start) or start)
        allowed = set(scored_seatable_identities(level, job.pack_id))
        ratings = [(ident, cat) for ident, cat in job.ratings if ident in allowed]
        if ratings:
            return level, ratings
        best_level = start
        best = []
        from .seats import LEVEL_TEXTS
        for candidate in (int(text) for text in LEVEL_TEXTS):
            allowed_c = set(scored_seatable_identities(candidate, job.pack_id))
            picked = [(ident, cat) for ident, cat in job.ratings if ident in allowed_c]
            if len(picked) > len(best) or (len(picked) == len(best) and candidate == start and picked):
                best = picked
                best_level = candidate
        if best:
            job.scoring_level = best_level
            job.scoring_levels_seen.add(best_level)
            return best_level, best
        return level, []

    def _refresh_scoring_level(self, job):
        from .panel import scored_seatable_identities
        from .stages import stage_for_logit
        theta, _se, _lo, _hi = self._score_bits(job)
        start = _level_number(job.level)
        mapped = None
        if theta is not None and job.scale_id == "mhc":
            stage = stage_for_logit(theta)
            if stage and stage.get("level") is not None:
                mapped = max(8, min(12, int(stage["level"])))
        counts = {}
        from .seats import LEVEL_TEXTS
        for candidate in (int(text) for text in LEVEL_TEXTS):
            allowed = set(scored_seatable_identities(candidate, job.pack_id))
            counts[candidate] = sum(1 for ident, _cat in job.ratings if ident in allowed)
        if mapped is not None and counts.get(mapped, 0) > 0:
            job.scoring_level = mapped
        else:
            best = start
            from .seats import LEVEL_TEXTS
            for candidate in (int(text) for text in LEVEL_TEXTS):
                if counts[candidate] > counts[best] or (counts[candidate] == counts[best] and candidate == start):
                    best = candidate
            job.scoring_level = best if counts.get(best, 0) else start
        job.scoring_levels_seen.add(int(job.scoring_level))
        self._refresh_pool_total(job)

    def _ensure_item_bank(self, job):
        if getattr(job, "item_bank", None) is not None:
            return job.item_bank
        try:
            from aim.deploy.passive_runtime_bank import select_runtime_bank
            job.item_bank = select_runtime_bank(
                pack_id=getattr(job, "pack_id", None),
                scale_id=getattr(job, "scale_id", "mhc") or "mhc",
            )
        except Exception:
            job.item_bank = None
        return job.item_bank

    def _current_text(self, job, fallback):
        texts = getattr(job, "texts", None) or []
        idx = int(getattr(job, "pending_text_idx", 0) or 0)
        if texts and 0 <= idx < len(texts) and texts[idx]:
            return texts[idx]
        return fallback

    def _portfolio_active(self, job):
        return int(getattr(job, "n_texts", 1) or 1) > 1

    def _mode_a_pick_pair(self, job):
        from aim.deploy.multi_item_adaptive import select_next_pair
        from aim.deploy.pack_select import load_seat_data
        bank = self._ensure_item_bank(job)
        if not bank:
            return None
        self._refresh_scoring_level(job)
        level = int(job.scoring_level)
        data = load_seat_data(pack_id=job.pack_id)
        judges = []
        seats = {}
        meta = {}
        allowed = None
        if (not job.live) or (not job.auto_pool):
            allowed = set(job.judges or [])
        excluded = set(job.retired)
        if job.live:
            excluded |= set(job.failed_judges)
        rows = list(self._queryable_at(job, level))
        use_whole_pack = bank.get("pair_correlations_v3") is not None and job.live
        if use_whole_pack:
            # Passive v3.0 uses the whole calibrated r5 pack. Prefer each judge's
            # seat at the current level; otherwise use its nearest calibrated seat.
            seen = {row.get("identity") for row in rows}
            for other in sorted(range(8, 13), key=lambda n: (abs(n - level), n)):
                if other == level:
                    continue
                for row in self._queryable_at(job, other):
                    ident = row.get("identity")
                    if ident and ident not in seen:
                        seen.add(ident)
                        rows.append(row)
        for row in rows:
            ident = row.get("identity")
            if not ident:
                continue
            seat = data.seats.get((ident, level))
            if seat is None and use_whole_pack:
                from aim.deploy.passive_runtime_bank import nearest_seat
                seat = nearest_seat(data, ident, level)
            if seat is None:
                continue
            if ident in excluded or ident in self._disabled(job):
                continue
            if allowed is not None and ident not in allowed:
                continue
            judges.append(ident)
            seats[ident] = seat
            meta[ident] = row
        for raw in job.item_reads:
            ident = raw.get("judge")
            if ident and ident not in seats:
                seat = data.seats.get((ident, level))
                if seat is None and use_whole_pack:
                    from aim.deploy.passive_runtime_bank import nearest_seat
                    seat = nearest_seat(data, ident, level)
                elif seat is None:
                    for (name, _lv), candidate in data.seats.items():
                        if name == ident:
                            seat = candidate
                            break
                if seat is not None:
                    seats[ident] = seat
        if not judges and job.live and job.failed_judges:
            # The current level or the selected judges may have no remaining judges.
            # Use the canonical calibrated fallback pool.
            from .panel import fallback_pool
            for row in fallback_pool(level, already=excluded, pack_id=job.pack_id, disabled=self._disabled(job)):
                ident = row.get("identity")
                if not ident or ident in judges or ident in excluded or ident in self._disabled(job):
                    continue
                if not self._routable(job, ident):
                    continue
                seat = data.seats.get((ident, row.get("level")))
                if seat is None:
                    continue
                judges.append(ident)
                seats[ident] = seat
                meta[ident] = row
        if not judges:
            return None
        from aim.deploy.multi_item_adaptive import FLOOR_MIN_READS, _rank_candidates, floor_reached
        check_floor = (
            bool(job.certainty)
            and not self._portfolio_active(job)
            and job.reads_ok >= FLOOR_MIN_READS
        )
        job.floor_stop = None
        if check_floor and job.failover_pending:
            _pair, details, _current = _rank_candidates(
                bank, level, judges, seats, job.used_pairs, job.item_reads,
                target_level=_level_number(job.level), judge_meta=meta,
                rho_cal_by_level=data.rho_cal_by_level,
            )
            if floor_reached(details):
                job.floor_stop = details
                return None

        if job.failover_pending:
            ranked = sorted(
                enumerate(judges),
                key=lambda pair: self._rank_key(meta.get(pair[1]) or {}, pair[1], pair[0]),
            )
            items = [it.get("item_id") for it in (bank.get("items") or []) if it.get("item_id")]
            preferred = getattr(job, "pending_item_id", None)
            if preferred in items:
                items = [preferred] + [it for it in items if it != preferred]
            if self._portfolio_active(job):
                start_idx = int(getattr(job, "pending_text_idx", 0) or 0)
                text_order = [start_idx] + [i for i in range(job.n_texts) if i != start_idx]
            else:
                text_order = [0]
            from aim.deploy.multi_item_adaptive import dependent_pair_conflict
            fallback = None
            for text_idx in text_order:
                for item_id in items:
                    for _index, ident in ranked:
                        used = ((text_idx, item_id, ident) in job.used_triples) if self._portfolio_active(job) else ((item_id, ident) in job.used_pairs)
                        if not used:
                            if dependent_pair_conflict(bank, item_id, ident, job.item_reads, text_idx):
                                if fallback is None:
                                    fallback = (text_idx, item_id, ident)
                                continue
                            job.pending_item_id = item_id
                            job.pending_text_idx = text_idx
                            return ident, meta.get(ident) or self._meta(job, ident)
            if fallback is not None:
                text_idx, item_id, ident = fallback
                job.pending_item_id = item_id
                job.pending_text_idx = text_idx
                return ident, meta.get(ident) or self._meta(job, ident)
            return None
        if self._portfolio_active(job):
            from aim.deploy.portfolio_pooling import select_next_triple
            triple = select_next_triple(
                bank, level, judges, seats, job.used_triples, job.item_reads,
                n_texts=job.n_texts, target_level=_level_number(job.level), judge_meta=meta,
            )
            if not triple:
                return None
            text_idx, item_id, identity = triple
            job.pending_text_idx = int(text_idx)
            job.pending_item_id = item_id
            return identity, meta.get(identity) or self._meta(job, identity)
        if check_floor:
            pair, details, _current = _rank_candidates(
                bank, level, judges, seats, job.used_pairs, job.item_reads,
                target_level=_level_number(job.level), judge_meta=meta,
                rho_cal_by_level=data.rho_cal_by_level,
            )
            if floor_reached(details):
                job.floor_stop = details
                return None
        else:
            pair = select_next_pair(
                bank, level, judges, seats, job.used_pairs, job.item_reads,
                target_level=_level_number(job.level), judge_meta=meta,
                rho_cal_by_level=data.rho_cal_by_level,
            )
        if not pair:
            return None
        item_id, identity = pair
        job.pending_item_id = item_id
        job.pending_text_idx = 0
        return identity, meta.get(identity) or self._meta(job, identity)

    def _mode_a_pick(self, job, queried):
        if self._ensure_item_bank(job):
            picked = self._mode_a_pick_pair(job)
            if picked is None:
                return None, None
            return picked
        from .panel import resolve_calibrated_panel
        self._refresh_scoring_level(job)
        scoring = int(job.scoring_level)
        allowed = {meta["identity"]: meta for meta in self._queryable_at(job, scoring)}
        theta, _se = self._running_score(job)
        stage = scoring
        if theta is not None and job.scale_id == "mhc":
            from .stages import stage_for_logit
            mapped = stage_for_logit(theta)
            if mapped and mapped.get("level") is not None:
                stage = max(8, min(12, int(mapped["level"])))
        if job.live and job.auto_pool:
            if job.failover_pending:
                ranked = sorted(
                    enumerate(allowed.values()),
                    key=lambda pair: self._rank_key(pair[1], pair[1]["identity"], pair[0]),
                )
                for _index, row in ranked:
                    ident = row["identity"]
                    if ident not in queried and ident not in job.retired and ident not in self._disabled(job):
                        return ident, row
            for row in resolve_calibrated_panel(stage, job.pack_id):
                ident = row.get("identity")
                if (ident and ident in allowed and ident not in queried and ident not in job.retired
                        and ident not in self._disabled(job)):
                    return ident, allowed[ident]
            for meta in self._queryable_at(job, scoring):
                ident = meta["identity"]
                if ident not in queried and ident not in job.retired and ident not in self._disabled(job):
                    return ident, meta
            return None, None
        for ident in job.judges:
            if ident in job.retired or ident in self._disabled(job):
                continue
            if ident not in queried and (not job.live or ident in allowed or not allowed):
                return ident, self._meta(job, ident)
        return None, None

    def _mode_a_isolated(self, job):
        if not job.live or job.scale_id != "mhc":
            return False
        theta, se, low, high = self._score_bits(job)
        if theta is None or se is None or low is None or high is None:
            return False
        from .stages import interval_within_single_stage
        z = certainty_z(job.certainty) if job.certainty else 1.96
        return interval_within_single_stage(theta, se, z)

    def _run_mode_a(self, job, text):
        from aim.deploy.live.call_limits import load_cost_table

        key = MOCK_KEY if self._mock_only(job) else None
        if key is None and hasattr(self._keys, "get"):
            try:
                key = self._keys.get()
            except TypeError:
                key = None
        if not key:
            self._publish(job, "failed", error=REFUSALS["NO_KEY"])
            return
        if job.max_dollars is not None:
            try:
                if not isinstance(job.cost_table, dict):
                    job.cost_table = load_cost_table(job.cost_table)
            except Exception:
                self._publish(job, "failed", error=REFUSALS["COST_TABLE"])
                return
        job.scoring_level = _level_number(job.level)
        job.scoring_levels_seen = {job.scoring_level}
        if job.live and job.auto_pool:
            self._refresh_pool_total(job)
        else:
            job.pool_total = len(set(job.judges))
        job.attempts_cap = attempts_cap_for(job.reads_requested)
        started = monotonic()
        dollars_counted = 0.0
        queried = set()
        stop = None
        while True:
            if job.cancel_event.is_set():
                self._publish(job, "canceled")
                return
            if job.reads_ok >= job.reads_requested or job.calls_made >= job.attempts_cap:
                stop = {
                    "mode": job.certainty, "stop_reason": "READ_CAP_REACHED",
                    "decision_status": "NOT_DECIDED_YET", "outcome": "NOT_DECIDED_YET",
                    "calls_made": job.calls_made,
                }
                break
            job.floor_stop = None
            identity, meta = self._mode_a_pick(job, queried)
            if identity is None and getattr(job, "floor_stop", None):
                details = job.floor_stop
                stop = {
                    "mode": job.certainty, "stop_reason": SINGLE_SAMPLE_FLOOR,
                    "decision_status": "NOT_DECIDED_YET", "outcome": "NOT_DECIDED_YET",
                    "calls_made": job.calls_made, "note": SINGLE_SAMPLE_FLOOR_NOTE,
                    "expected_se_drop": max(0.0, float(details["expected_se_drop"])),
                    "se_total": details.get("se_before"),
                    "certainty_z": certainty_z(job.certainty) if job.certainty else 1.96,
                }
                break
            if identity is None:
                if job.retired and (job.live or self._ensure_item_bank(job) or set(job.judges) <= job.retired):
                    stop = _stop_record(job, JUDGES_UNAVAILABLE)
                    break
                if job.live or self._ensure_item_bank(job):
                    stop = _stop_record(job, POOL_EXHAUSTED, note=POOL_EXHAUSTED_NOTE)
                    break
                if not job.judges:
                    break
                queried.clear()
                continue
            limit_stop = _ui_limit_stop(job, identity, started, dollars_counted)
            if limit_stop is not None:
                stop = limit_stop
                break
            if identity not in job.models:
                job.models[identity] = identity
            if meta and identity not in {row.get("identity") for row in job.panel}:
                job.panel.append(dict(meta))
            if identity not in job.judges:
                job.judges.append(identity)
            before_ok = job.reads_ok
            before_calls = job.calls_made
            outcome, dollars_counted, err = self._one_read(job, identity, self._current_text(job, text), job.calls_made, dollars_counted)
            queried.add(identity)
            if outcome != "failed" and job.calls_made == before_calls:
                self._publish(job, "failed", error="The run stopped because a judge attempt was not recorded.")
                return
            if outcome == "failed":
                self._publish(job, "failed", error=err)
                return
            if outcome == "no_credit":
                stop = _no_credit_stop(job)
                break
            if job.reads_ok > before_ok:
                self._refresh_scoring_level(job)
            if job.reads_ok > before_ok and getattr(job, "item_bank", None) and job.item_reads:
                from .scoring import multi_item_score, portfolio_score
                if self._portfolio_active(job):
                    scored = portfolio_score(
                        int(job.scoring_level), job.item_reads, job.pack_id, n_texts=job.n_texts,
                        lsl=getattr(job, "lsl", None), target=getattr(job, "capability_target", None), bank=job.item_bank)
                else:
                    scored = multi_item_score(int(job.scoring_level), job.item_reads, job.pack_id, bank=job.item_bank)
                doc = scored.get("document") if isinstance(scored, dict) else None
                # MHC location stops only when the selected interval is inside one
                # stage. Clearing the nearest boundary alone is not sufficient.
                if job.scale_id != "mhc" and isinstance(doc, dict) and doc.get("ci_clears_boundary"):
                    stop = {
                        "mode": job.certainty, "stop_reason": "BOUNDARY_CLEARED",
                        "decision_status": "DECIDED", "outcome": "DECIDED",
                        "calls_made": job.calls_made,
                        "certainty_z": certainty_z(job.certainty) if job.certainty else 1.96,
                    }
                    break
            if job.reads_ok > before_ok and self._mode_a_isolated(job):
                stop = {
                    "mode": job.certainty, "stop_reason": STAGE_ISOLATED,
                    "decision_status": "DECIDED", "outcome": "DECIDED",
                    "calls_made": job.calls_made,
                    "certainty_z": certainty_z(job.certainty),
                }
                break
        if job.cancel_event.is_set():
            self._publish(job, "canceled")
            return
        if stop is None:
            stop = {
                "mode": job.certainty, "stop_reason": "READ_CAP_REACHED",
                "decision_status": "NOT_DECIDED_YET", "outcome": "NOT_DECIDED_YET",
                "calls_made": job.calls_made,
            }
        stop["calls_made"] = job.calls_made
        if job.certainty == "strict":
            stop["certainty_note"] = CERTAINTY_99_NOTE
        if job.max_dollars is not None:
            stop["max_dollars"] = job.max_dollars
            stop["dollars_counted"] = dollars_counted
        if job.max_seconds is not None:
            stop["max_seconds"] = job.max_seconds
            stop["elapsed_seconds"] = monotonic() - started
        self._publish(job, "done", stop=stop)

    def _run_adaptive(self, job, text):
        if not job.has_target:
            self._run_mode_a(job, text)
            return
        if self._panel_active(job):
            self._run_adaptive_panel(job, text)
            return
        from aim.deploy.live.call_limits import load_cost_table
        from aim.deploy.tools.live_judge import canonical_estimate, load_adaptive_config
        from aim.deploy import sequential_test as SQ

        judges = job.judges if job.live else [job.judge]
        job.judges = list(judges)
        key = MOCK_KEY if self._mock_only(job) else None
        if key is None and hasattr(self._keys, "get"):
            try:
                key = self._keys.get()
            except TypeError:
                key = None
        if not key:
            self._publish(job, "failed", error=REFUSALS["NO_KEY"])
            return
        if job.max_dollars is not None:
            try:
                if not isinstance(job.cost_table, dict):
                    job.cost_table = load_cost_table(job.cost_table)
            except Exception:
                self._publish(job, "failed", error=REFUSALS["COST_TABLE"])
                return
        pack_id = job.pack_id
        if not pack_id:
            try:
                from aim.deploy.live.rating import load_pack_manifest
                pack_id, _manifest, _index = load_pack_manifest(None)
            except Exception:
                pack_id = None
        try:
            cfg = self._adaptive_cfg(job)
        except Exception:
            self._publish(job, "failed", error=REFUSALS["RUN_FAILED"])
            return
        standard = 0.0
        if job.certainty:
            try:
                from aim.deploy.tools.live_judge import standard_logit_for
                standard = standard_logit_for(_level_number(job.level))
            except Exception:
                standard = 0.0
        started = monotonic()
        dollars_counted = 0.0
        billed = []
        item_ratings = []
        stop = None
        job.attempts_cap = attempts_cap_for(cfg.max_reads)
        identity = judges[0]
        while True:
            if job.cancel_event.is_set():
                self._publish(job, "canceled")
                return
            if len(billed) >= cfg.max_reads:
                stop = {
                    "mode": job.certainty, "stop_reason": SQ.REASON_READ_CAP,
                    "decision_status": SQ.NOT_DECIDED_YET, "outcome": SQ.NOT_DECIDED_YET,
                    "calls_made": job.calls_made, "max_calls": None, "se_test": None, "se_target": None,
                }
                break
            if job.calls_made >= job.attempts_cap:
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
            if job.live and identity in job.retired:
                if self._next_judge(job, 0) is None:
                    self._append_fallback(job)
                replacement = self._next_judge(job, 0)
                if replacement is None:
                    stop = _stop_record(job, JUDGES_UNAVAILABLE, max_calls=None, se_test=None, se_target=None)
                    break
                identity = replacement
            before_ok = job.reads_ok
            outcome, dollars_counted, err = self._one_read(job, identity, self._current_text(job, text), job.calls_made, dollars_counted)
            if outcome == "failed":
                self._publish(job, "failed", error=err)
                return
            if outcome == "no_credit":
                stop = _no_credit_stop(job)
                break
            if job.reads_ok > before_ok:
                cat = job.categories[-1]
                billed.append(SQ.Read(judge_id=identity, category=cat))
                item_ratings.append({"identity": identity, "category": cat})
            if pack_id and item_ratings and job.certainty:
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
            self._publish(job, "canceled")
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
        self._publish(job, "done", stop=stop)

    def _run_adaptive_panel(self, job, text):
        from aim.deploy.live.call_limits import load_cost_table
        from aim.deploy.tools.live_judge import canonical_estimate, load_adaptive_config
        from aim.deploy import sequential_test as SQ

        key = None
        if hasattr(self._keys, "get"):
            try:
                key = self._keys.get()
            except TypeError:
                key = None
        if not key:
            self._publish(job, "failed", error=REFUSALS["NO_KEY"])
            return
        if job.max_dollars is not None:
            try:
                if not isinstance(job.cost_table, dict):
                    job.cost_table = load_cost_table(job.cost_table)
            except Exception:
                self._publish(job, "failed", error=REFUSALS["COST_TABLE"])
                return
        pack_id = job.pack_id
        if not pack_id:
            try:
                from aim.deploy.live.rating import load_pack_manifest
                pack_id, _manifest, _index = load_pack_manifest(None)
            except Exception:
                pack_id = None
        try:
            cfg = self._adaptive_cfg(job)
        except Exception:
            self._publish(job, "failed", error=REFUSALS["RUN_FAILED"])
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
        job.attempts_cap = attempts_cap_for(cfg.max_reads)
        while True:
            if job.cancel_event.is_set():
                self._publish(job, "canceled")
                return
            if len(billed) >= cfg.max_reads:
                stop = {
                    "mode": job.certainty, "stop_reason": SQ.REASON_READ_CAP,
                    "decision_status": SQ.NOT_DECIDED_YET, "outcome": SQ.NOT_DECIDED_YET,
                    "calls_made": job.calls_made, "max_calls": None, "se_test": None, "se_target": None,
                }
                break
            if job.calls_made >= job.attempts_cap:
                stop = {
                    "mode": job.certainty, "stop_reason": SQ.REASON_READ_CAP,
                    "decision_status": SQ.NOT_DECIDED_YET, "outcome": SQ.NOT_DECIDED_YET,
                    "calls_made": job.calls_made, "max_calls": None, "se_test": None, "se_target": None,
                }
                break
            identity = self._next_judge(job, cursor)
            if identity is None:
                if self._maybe_fallback(job):
                    continue
                stop = _stop_record(job, JUDGES_UNAVAILABLE if job.retired else SQ.REASON_READ_CAP,
                                    max_calls=None, se_test=None, se_target=None)
                break
            limit_stop = _ui_limit_stop(job, identity, started, dollars_counted)
            if limit_stop is not None:
                stop = limit_stop
                break
            before_ok = job.reads_ok
            outcome, dollars_counted, err = self._one_read(job, identity, self._current_text(job, text), job.calls_made, dollars_counted)
            cursor += 1
            if outcome == "failed":
                self._publish(job, "failed", error=err)
                return
            if outcome == "no_credit":
                stop = _no_credit_stop(job)
                break
            if job.reads_ok > before_ok:
                cat = job.categories[-1]
                billed.append(SQ.Read(judge_id=identity, category=cat))
                item_ratings.append({"identity": identity, "category": cat})
            else:
                self._maybe_fallback(job)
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
            self._publish(job, "canceled")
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
        self._publish(job, "done", stop=stop)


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


def _stop_record(job, reason, **more):
    return {
        "mode": job.certainty, "stop_reason": reason,
        "decision_status": "NOT_DECIDED_YET", "outcome": "NOT_DECIDED_YET",
        "calls_made": job.calls_made, **more,
    }


def _failures_by_code(job):
    """The failed calls of a run by error code, the most frequent code first."""
    from collections import Counter
    counts = Counter(str(row.get("error_code") or "JUDGE_ERROR") for row in job.iterations if not row.get("ok"))
    return dict(sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])))


def _explain_failed_calls(job, stop, target):
    """Say in the stop record that failed judge calls ended the run early (RT-G-04). The headline and the note are
    words only: no location, standard error or interval depends on them."""
    if stop is None or not job.calls_failed:
        return
    reason = stop.get("stop_reason")
    if reason == JUDGES_UNAVAILABLE:
        ending = None
    elif reason == "READ_CAP_REACHED" and job.calls_made >= job.attempts_cap and job.reads_ok < target:
        ending = "The run reached its limit of %d attempts." % job.calls_made
    else:
        return
    from .labels import failed_calls_words
    codes = _failures_by_code(job)
    located = bool(job.iterations) and job.iterations[-1].get("theta") is not None
    stop["failures_by_code"] = codes
    stop["headline"], stop["note"] = failed_calls_words(codes, job.calls_failed, job.calls_made, job.reads_ok,
                                                        located, ending)


def stop_of_partial_run(job, reason, error=None):
    """The stop record of a run that ended early with usable reads (RT-G-03). Its words change no number."""
    if reason == PROVIDER_CREDIT_EXHAUSTED:
        return _no_credit_stop(job)
    stop = _stop_record(job, reason)
    _explain_failed_calls(job, stop, float("inf"))
    if stop.get("headline"):
        return stop
    from .labels import codes_in_words, ended_early_words
    cause = {CANCELED: "You stopped the run.", "RUN_INTERRUPTED": "The app stopped before the run finished."}.get(
        reason, "The run failed before it finished.")
    codes = _failures_by_code(job)
    ending = error or ("Failed calls: %s." % codes_in_words(codes) if codes else "")
    located = bool(job.iterations) and job.iterations[-1].get("theta") is not None
    if codes:
        stop["failures_by_code"] = codes
    if error:
        stop["error"] = error
    stop["headline"], stop["note"] = ended_early_words(cause, job.reads_ok, located, ending)
    return stop


def _no_usable_read(job):
    from .labels import codes_in_words
    codes = codes_in_words(_failures_by_code(job))
    if job.calls_made >= job.attempts_cap:
        return ("The attempt limit was reached (%d attempts) and no judge returned a usable read. Failed calls: %s."
                % (job.calls_made, codes))
    return ("No available calibrated judge returned a usable read after %d attempt(s). Failed calls: %s."
            % (job.calls_made, codes))


def _no_credit_stop(job):
    return {
        "mode": job.certainty,
        "stop_reason": PROVIDER_CREDIT_EXHAUSTED,
        "decision_status": "NOT_DECIDED_YET",
        "outcome": "NOT_DECIDED_YET",
        "calls_made": job.calls_made,
        "note": REFUSALS["PROVIDER_NO_CREDIT"],
    }


def _ui_limit_stop(job, identity, started, dollars_counted):
    if job.budget is not None:
        return job.budget.limit_stop(job, identity)
    return _limit_stop(job, identity, started, dollars_counted)


def _limit_stop(job, identity, started, dollars_counted):
    from aim.deploy.live.call_limits import (
        COST_UNKNOWN_NOTE, REASON_COST_UNKNOWN, REASON_DOLLAR_LIMIT, REASON_TIME_LIMIT,
        dollar_limit_would_exceed, reserved_call_cost, time_limit_reached,
    )
    now = monotonic()
    elapsed = now - started
    job.time_limit_at = None if job.max_seconds is None else started + float(job.max_seconds)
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
        "has_target": bool(job.has_target),
        "certainty_z": certainty_z(job.certainty) if job.certainty else None,
        **({"limits_shared": True} if job.budget is not None else {}),
    }


def _job_domain_fields(job):
    import copy
    return copy.deepcopy(getattr(job, "domain_audit", None) or {})


def _attach_trace(report, job):
    report["pack"] = {"pack_id": job.pack_id, "how_chosen": job.pack_chosen}
    report["panel"] = [dict(row) for row in job.panel]
    report["iterations"] = [dict(row) for row in job.iterations]
    report["judge_progress"] = [dict(row) for row in job.judge_progress]
    report["stopping_rules"] = _stopping_rules(job)
    report["pool_total"] = job.pool_total
    report["judges_used"] = sum(1 for row in job.judge_progress if row.get("calls"))
    report["has_target"] = bool(job.has_target)
    report["scoring_level"] = int(getattr(job, "scoring_level", _level_number(job.level)))
    report["scoring_levels_seen"] = sorted(int(n) for n in getattr(job, "scoring_levels_seen", []) or [])
    if job.certainty == "strict":
        report["certainty_note"] = CERTAINTY_99_NOTE
    report["reads_requested"] = job.reads_requested
    report["reads_ok"] = job.reads_ok
    report["calls_made"] = job.calls_made
    report["calls_failed"] = job.calls_failed
    report["attempts_cap"] = job.attempts_cap
    if job.routed_via_non_venice:
        report["routed_via_non_venice"] = True
        report["non_venice_host_note"] = job.non_venice_host_note or NON_VENICE_NOTE
    try:
        from .panel import pack_calibrated_summary
        summary = pack_calibrated_summary(job.pack_id)
        report["item_count"] = summary.get("item_count")
        report["distinct_judge_count"] = summary.get("distinct_judge_count")
        report["max_usable_reads"] = summary.get("max_usable_reads")
    except Exception:
        report["item_count"] = 1
        report["distinct_judge_count"] = job.pool_total
        report["max_usable_reads"] = job.reads_cap
    domain_fields = _job_domain_fields(job)
    if domain_fields:
        report.update(domain_fields)
        bank = getattr(job, "item_bank", None)
        if bank and bank.get("pair_correlations_v3") is not None:
            report["item_count"] = len(domain_fields["items_active"])
            judges = report.get("distinct_judge_count") or job.pool_total or 0
            report["max_usable_reads"] = max_usable_reads(
                report["item_count"], judges, int(getattr(job, "n_texts", 1) or 1)
            )
    report["n_texts"] = int(getattr(job, "n_texts", 1) or 1)
    report["level_source"] = LEVEL_SOURCE
    report["text_flags"] = [dict(row) for row in job.text_flags]
    if report.get("n_texts", 1) > 1:
        items = report.get("item_count") or 1
        judges = report.get("distinct_judge_count") or job.pool_total or 0
        report["max_usable_reads"] = max_usable_reads(items, judges, report["n_texts"])
    try:
        from .freshness import attach_audit
        attach_audit(report, job.pack_id)
    except Exception:
        pass
    return report


def _attach_score_stage(report, job):
    score = report.get("score")
    if not isinstance(score, dict):
        report["stage"] = None
        report["stage_ci"] = None
        return
    location = None
    range_low = None
    range_high = None
    if job.live:
        doc = score.get("document") if isinstance(score.get("document"), dict) else {}
        location = doc.get("location")
        range_low = doc.get("range_low")
        range_high = doc.get("range_high")
        se = doc.get("se")
        z = certainty_z(job.certainty) if job.certainty else 1.96
        if location is not None and isinstance(se, (int, float)) and not isinstance(se, bool):
            range_low = location - z * se
            range_high = location + z * se
    if job.scale_id != "mhc" or not job.live or location is None:
        score["stage"] = None
        score["stage_ci"] = None
        score["stage_range"] = None
        report["stage"] = None
        report["stage_ci"] = None
        report["stage_range"] = None
        return
    from .stages import stage_ci_for_range, stage_for_logit
    score["stage"] = stage_for_logit(location)
    score["stage_ci"] = stage_ci_for_range(range_low, range_high) if range_low is not None else None
    report["stage"] = score["stage"]
    report["stage_ci"] = score["stage_ci"]
    report["stage_range"] = score["stage_ci"]
    score["stage_range"] = score["stage_ci"]


def _ratings_source(job):
    """Live only when the run was live and its provider calls real judges. Canned replies are always mock."""
    return "live" if job.live and not getattr(job.provider, "is_mock", False) else "mock"


def _planned_reads(job):
    """The usable reads the whole run asked for, and how that total was made when certainty was Off."""
    out = {"requested": job.reads_planned}
    if not job.certainty:
        out.update(per_judge=job.reads_requested, judges_planned=job.judges_planned)
    return out


def build_report(job, seat_pipe=None):
    from .freshness import ratings_source_fields
    source = ratings_source_fields(_ratings_source(job))
    if job.live:
        from .panel import scored_seatable_identities
        level = int(getattr(job, "scoring_level", _level_number(job.level)) or _level_number(job.level))
        allowed = set(scored_seatable_identities(level, job.pack_id))
        ratings = [(ident, cat) for ident, cat in job.ratings if ident in allowed]
        if not ratings and job.ratings:
            start = _level_number(job.level)
            best_level, best = start, []
            from .seats import LEVEL_TEXTS
            for candidate in (int(text) for text in LEVEL_TEXTS):
                allowed_c = set(scored_seatable_identities(candidate, job.pack_id))
                picked = [(ident, cat) for ident, cat in job.ratings if ident in allowed_c]
                if len(picked) > len(best) or (len(picked) == len(best) and candidate == start and picked):
                    best, best_level = picked, candidate
            if best:
                level, ratings = best_level, best
        if getattr(job, "item_bank", None) and job.item_reads:
            from .scoring import multi_item_score, portfolio_score
            if int(getattr(job, "n_texts", 1) or 1) > 1:
                scored_multi = portfolio_score(
                    level, job.item_reads, job.pack_id, n_texts=job.n_texts,
                    lsl=getattr(job, "lsl", None), target=getattr(job, "capability_target", None), bank=job.item_bank)
            else:
                scored_multi = multi_item_score(level, job.item_reads, job.pack_id, bank=job.item_bank)
            doc = scored_multi.get("document") if isinstance(scored_multi, dict) else None
            seat_levels = scored_multi.get("seat_levels") or {}
            scored = {
                "state": (
                    "PORTFOLIO" if int(getattr(job, "n_texts", 1) or 1) > 1 and isinstance(doc, dict) and doc.get("scored")
                    else ("MULTI_ITEM" if isinstance(doc, dict) and doc.get("scored") else "OUT_OF_GRID")
                ),
                "document": doc,
                "order": multi_item_order(level, job, scored_multi.get("seat_data")),
            }
            multi_item = multi_item_fields(scored["order"], scored_multi.get("seat_data"))
        else:
            multi_item = {}
            seat_levels = {ident: level for ident, _cat in ratings}
            scored = refuse_other_pack(
                calibrated_score(level, ratings, seat_pipe, pack_id=job.pack_id), job.pack_id)
        report = {
            **source,
            "run_id": job.run_id,
            "labels": {
                "trial": LABELS["trial"],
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
                **_planned_reads(job),
                "clamped": job.reads_clamped,
                "calls_made": job.calls_made,
                "ok": job.reads_ok,
                "failed": job.reads_failed,
                "calls_failed": job.calls_failed,
                "attempts_cap": job.attempts_cap,
                "cap": job.reads_cap,
                "note": USABLE_NOTE,
            },
            "score": scored,
            "order": scored.get("order"),
            **multi_item,
            "level_claim": {"status": "held", "label": LABELS["level_claim_status"], "message": LEVEL_HELD},
        }
        _attach_stop(report, job)
        _attach_score_stage(report, job)
        _attach_multi_item(report, job)
        _attach_portfolio(report, job)
        report["evidence"] = evidence_block(job, report, seat_levels)
        traced = _attach_trace(report, job)
        return _extend_portfolio_exports(traced)
    score = placeholder_score(list(job.categories))
    report = {
        **source,
        "run_id": job.run_id,
        "labels": {
            "trial": LABELS["trial"],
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
            **_planned_reads(job),
            "clamped": job.reads_clamped,
            "calls_made": job.calls_made,
            "ok": job.reads_ok,
            "failed": job.reads_failed,
            "calls_failed": job.calls_failed,
            "attempts_cap": job.attempts_cap,
            "cap": job.reads_cap,
            "note": USABLE_NOTE,
        },
        "score": score,
        "level_claim": {"status": "held", "label": LABELS["level_claim_status"], "message": LEVEL_HELD},
        "stage": None,
        "stage_ci": None,
    }
    score["stage"] = None
    score["stage_ci"] = None
    _attach_stop(report, job)
    _attach_multi_item(report, job)
    report["evidence"] = evidence_block(job, report, _attach_portfolio(report, job))
    traced = _attach_trace(report, job)
    return _extend_portfolio_exports(traced)


def _attach_multi_item(report, job):
    bank = getattr(job, "item_bank", None)
    report["items_asked"] = items_asked(job)
    if not bank:
        report["scoring_mode"] = "holistic"
        report["item_count"] = report.get("item_count") or 1
        return
    # Every run is given an item bank, but a run with fixed reads of one text asks the overall prompt.
    by_item = report["items_asked"] > 0
    report["scoring_mode"] = "multi_item" if by_item else "holistic"
    report["item_count"] = bank.get("item_count")
    if by_item:
        if bank.get("bank_id"):
            report["item_bank_id"] = bank["bank_id"]
            report["item_bank_domain"] = bank.get("domain")
        report["item_bank_status"] = bank.get("calibration_status")
    report["uncalibrated_item_caveat"] = by_item and bool(bank.get("uncalibrated"))
    doc = None
    score = report.get("score")
    if isinstance(score, dict):
        doc = score.get("document") if isinstance(score.get("document"), dict) else score
    if isinstance(doc, dict):
        report["p_theta_gt_cut"] = doc.get("p_theta_gt_cut")
        report["se_combined"] = doc.get("se_combined")
        report["k_eff"] = doc.get("k_eff")
        report["boundary"] = doc.get("boundary")
        report["ci_clears_boundary"] = doc.get("ci_clears_boundary")
        if doc.get("location") is not None:
            report.setdefault("score", {})
            if isinstance(report["score"], dict) and report["score"].get("location") is None:
                report["score"]["location"] = doc.get("location")
                report["score"]["standard_error"] = doc.get("se")


def _portfolio_lines(report):
    lines = []
    n_texts = int(report.get("n_texts") or 1)
    portfolio = report.get("portfolio") if isinstance(report.get("portfolio"), dict) else None
    if n_texts <= 1 and not portfolio:
        return lines
    lines.append("Multi-sample portfolio")
    lines.append("Portfolio texts: %s" % n_texts)
    if portfolio:
        if portfolio.get("theta_hat") is not None:
            lines.append("Pooled portfolio location: %s" % portfolio.get("theta_hat"))
        for key, label in (("ci_80", "80% CI"), ("ci_95", "95% CI"), ("ci_99", "99% CI")):
            pair = portfolio.get(key)
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                lines.append("%s: %s to %s" % (label, pair[0], pair[1]))
        if portfolio.get("between_text_sd") is not None:
            lines.append("Between-text SD: %s" % portfolio.get("between_text_sd"))
        r5 = portfolio.get("boundary_se_r5") if isinstance(portfolio.get("boundary_se_r5"), dict) else {}
        if r5.get("se_combined_oct25") is not None:
            lines.append("Oct 25 frozen ruler combined boundary SE: %s" % r5.get("se_combined_oct25"))
        if r5.get("se_combined_r5") is not None:
            lines.append("Cal-2027.01 r5 matched-panel combined boundary SE: %s" % r5.get("se_combined_r5"))
        if r5.get("ci99_half_width_r5") is not None:
            lines.append("Cal-2027.01 r5 99%% CI half-width: %s" % r5.get("ci99_half_width_r5"))
        disclosure = portfolio.get("upper_tail_disclosure_12_13") or r5.get("upper_tail_disclosure")
        if isinstance(disclosure, dict) and disclosure.get("note"):
            lines.append(disclosure.get("note"))
        elif r5.get("disclosure"):
            lines.append(r5.get("disclosure"))
        for row in portfolio.get("per_text") or []:
            lines.append(
                "Sample %s: theta %s, SE_engine %s, reads %s"
                % (
                    int(row.get("text_idx", 0)) + 1,
                    row.get("theta_t"),
                    row.get("se_engine_t"),
                    row.get("n_reads"),
                )
            )
    cap = report.get("capability")
    if not isinstance(cap, dict) and portfolio:
        cap = portfolio.get("capability")
    if isinstance(cap, dict):
        lines.append("Process Capability (Taguchi Cpk)")
        if cap.get("available"):
            lines.append("LSL (business goal lower limit): %s" % cap.get("lsl"))
            lines.append("theta_bar: %s" % cap.get("theta_bar"))
            lines.append("Between-text SD s: %s" % cap.get("s_between"))
            lines.append("Taguchi tau: %s" % cap.get("tau"))
            lines.append("Cpl: %s" % cap.get("cpl"))
            ci = cap.get("cpl_ci_95")
            if isinstance(ci, (list, tuple)) and len(ci) == 2:
                lines.append("Cpl 95%% CI: %s to %s" % (ci[0], ci[1]))
            lines.append("Taguchi Cpm: %s" % cap.get("cpm"))
            lines.append("Lower-tail Taguchi loss: %s" % cap.get("taguchi_shortfall_loss"))
            if cap.get("note"):
                lines.append(cap.get("note"))
        elif cap.get("reason"):
            lines.append(cap.get("reason"))
    return lines


def _extend_portfolio_exports(report):
    if not isinstance(report, dict):
        return report
    extra = _portfolio_lines(report)
    exports = report.get("exports")
    if not extra or not isinstance(exports, dict):
        return report
    text = exports.get("text") or ""
    markdown = exports.get("markdown") or ""
    html = exports.get("html") or ""
    exports["text"] = text + ("\n" if text else "") + "\n".join(extra)
    exports["markdown"] = markdown + ("\n" if markdown else "") + "\n".join("- " + line for line in extra)
    from .freshness import _escape
    exports["html"] = html + "<section class=\"portfolio-export\">" + "".join(
        "<p>%s</p>" % _escape(line) for line in extra
    ) + "</section>"
    try:
        import json
        payload = dict(report)
        payload["exports"] = {k: v for k, v in exports.items() if k != "json"}
        exports["json"] = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
    except Exception:
        pass
    report["exports"] = exports
    return report


def _attach_portfolio(report, job):
    """Add the portfolio fields. Returns the seat level of each judge when the portfolio was scored here."""
    seat_levels = None
    n_texts = int(getattr(job, "n_texts", 1) or 1)
    report["n_texts"] = n_texts
    report["sample_mode"] = "portfolio" if n_texts > 1 else "single"
    if n_texts <= 1:
        report["capability"] = {
            "available": False,
            "reason": "Needs a business goal lower limit and at least 2 scored texts.",
        }
        return seat_levels
    doc = None
    score = report.get("score")
    if isinstance(score, dict):
        doc = score.get("document") if isinstance(score.get("document"), dict) else None
    if (not isinstance(doc, dict) or doc.get("n_texts") is None) and getattr(job, "item_bank", None) and job.item_reads:
        try:
            from .scoring import portfolio_score
            level = int(getattr(job, "scoring_level", _level_number(job.level)) or _level_number(job.level))
            scored = portfolio_score(
                level, job.item_reads, job.pack_id, n_texts=n_texts,
                lsl=getattr(job, "lsl", None), target=getattr(job, "capability_target", None), bank=job.item_bank)
            doc = scored.get("document") if isinstance(scored, dict) else None
            if isinstance(score, dict) and isinstance(doc, dict) and not job.live:
                score["portfolio"] = doc
                seat_levels = scored.get("seat_levels")
        except Exception:
            doc = None
    if isinstance(doc, dict):
        report["portfolio"] = {
            "n_texts": n_texts,
            "theta_hat": doc.get("theta_hat"),
            "se_engine": doc.get("se_engine"),
            "se_judge_cal": doc.get("se_judge_cal"),
            "se_item_cal": doc.get("se_item_cal"),
            "se_target": doc.get("se_target"),
            "se_combined": doc.get("se_combined"),
            "se_combined_oct25": doc.get("se_combined_oct25"),
            "se_combined_r5": doc.get("se_combined_r5"),
            "ci_80": doc.get("ci_80"),
            "ci_95": doc.get("ci_95"),
            "ci_99": doc.get("ci_99"),
            "ci_99_combined_oct25": doc.get("ci_99_combined_oct25"),
            "ci_99_combined_r5": doc.get("ci_99_combined_r5"),
            "boundary_se_r5": doc.get("boundary_se_r5"),
            "upper_tail_disclosure_12_13": doc.get("upper_tail_disclosure_12_13"),
            "p_theta_gt_cut": doc.get("p_theta_gt_cut"),
            "per_text": doc.get("per_text"),
            "between_text_sd": doc.get("between_text_sd"),
            "capability": doc.get("capability"),
        }
        report["capability"] = doc.get("capability")
        report["per_text"] = doc.get("per_text")
        report["between_text_sd"] = doc.get("between_text_sd")
        if doc.get("location") is not None:
            report["p_theta_gt_cut"] = doc.get("p_theta_gt_cut")
            report["se_combined"] = doc.get("se_combined")
    else:
        report["portfolio"] = {"n_texts": n_texts, "per_text": [], "capability": None}
        report["capability"] = {
            "available": False,
            "reason": "Needs a business goal lower limit and at least 2 scored texts.",
        }
    return seat_levels


def _attach_stop(report, job):
    stop = job.adaptive_stop
    if not stop:
        return
    report["adaptive_stop"] = stop
    reason = stop.get("stop_reason")
    if stop.get("headline") or reason == PROVIDER_CREDIT_EXHAUSTED:
        report["result_label"] = LABELS["partial_result"] if job.reads_ok else LABELS["no_result"]
        report["partial"] = bool(job.reads_ok)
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

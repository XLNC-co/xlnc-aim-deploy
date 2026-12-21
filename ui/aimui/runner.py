# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Run loop: start, poll, cancel, report. Fixed read count (no adaptive loop in release 1)."""
import threading

from .adapter import ProviderError, parse_category
from .labels import LABELS, LEVEL_HELD, REFUSALS
from .scoring import placeholder_score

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
    def __init__(self, job_id, level, judge, text_len, severity, reads, clamped):
        self.id = job_id
        self.level = level
        self.judge = judge
        self.text_len = text_len
        self.severity = severity
        self.reads_requested = reads
        self.reads_clamped = clamped
        self.status = "queued"
        self.calls_made = 0
        self.reads_ok = 0
        self.reads_failed = 0
        self.categories = []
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
    def __init__(self, provider, keyholder, redactor):
        self._provider = provider
        self._keys = keyholder
        self._redactor = redactor
        self._jobs = {}
        self._counter = 0
        self._lock = threading.Lock()

    def start(self, *, level, judge, text, severity, reads, clamped):
        with self._lock:
            self._counter += 1
            job_id = "job-%d" % self._counter
            job = Job(job_id, level, judge, len(text), severity, reads, clamped)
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
        stopped = None
        for i in range(job.reads_requested):
            if job.cancel_event.is_set():
                stopped = "canceled"
                break
            key = self._keys.get()
            if not key:
                stopped = "failed"
                job.error = REFUSALS["NO_KEY"]
                break
            try:
                reply = self._provider.complete(judge=job.judge, text=text, key=key, read_index=i)
                cat = parse_category(reply)
                with job.lock:
                    job.calls_made += 1
                    if cat is None:
                        job.reads_failed += 1
                        job.failure_notes.append("no usable category")
                    else:
                        job.reads_ok += 1
                        job.categories.append(cat)
            except ProviderError as exc:
                with job.lock:
                    job.calls_made += 1
                    job.reads_failed += 1
                    job.failure_notes.append(self._redactor(str(exc)))
            except NotImplementedError:
                stopped = "failed"
                job.error = REFUSALS["LIVE_NOT_BUILT"]
                break
            except Exception:
                stopped = "failed"
                job.error = REFUSALS["RUN_FAILED"]
                break
        with job.lock:
            if stopped is None:
                job.status = "done"
                job.report = build_report(job)
            else:
                job.status = stopped


def build_report(job):
    score = placeholder_score(list(job.categories))
    return {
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

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The run record (aim.deploy.run_record.v1) of one run of this app.

A run keeps each judge call with its facts: judge, text, category or error code, and what was asked of which model on
which host. The record is built once, when the run ends, and stays the same however often it is saved. It never holds
the rated text or a key: a text is named by its sha256 and length. The text of a judge reply is kept only when the user
asked for it before the run.

The record of a scored run holds the order that was scored, so aim.deploy.tools.verify_record can score it again: a seat
order, or the multi-item order (aim.deploy.multi_item_order.v1) of a run whose judges rated single items. The record of
an active scoring, and of a run by item that has no result, holds none. Its ratings are in "judges", or in
"run_settings" when they were supplied.
"""
import json
import threading
import uuid

from .labels import LABELS

# The facts of a judge call that this app refused before anything was sent.
NOT_SENT = {"attempts": 0, "warnings": ["no request was sent"]}
NO_ORDER = ("The ratings of this run belong to separate items or tasks and this record holds no order of them, so "
            "verify_record cannot score them again. Each rating is in judges, or in run_settings when it was supplied.")
PARTIAL_NOTE = ("This run ended early. A record of a run that ended early holds no result, also when the report shows a "
                "partial one.")
DEMO_NOTE = "A demo run has a placeholder score only. It is not a result of the scorer, so it is not in this record."


class RecordedRun:
    """What a run keeps for its record. A subclass has _build_record."""

    def begin_record(self, keep_replies=False):
        from aim.deploy.calibration_age import utc_now
        self.run_id = str(uuid.uuid4())
        self.keep_replies = keep_replies is True
        self.pack_chosen = None  # how the pack was chosen, read when the run starts; None leaves it to the record
        self.started_at = utc_now()
        self.finished_at = None
        self.calls = []
        self._record = None
        self._record_lock = threading.Lock()

    def end_record(self):
        from aim.deploy.calibration_age import utc_now
        self.finished_at = utc_now()

    def add_call(self, identity, read_index, facts, *, text_index=0, item_id=None, category=None, error_code=None):
        self.calls.append({"item_index": text_index, "identity": identity, "read_index": read_index,
                           "category": category, "error_code": error_code, "provenance": dict(facts),
                           "item_id": item_id})

    def run_record(self):
        """The record of a run that has ended, as the bytes of the file to save."""
        with self._record_lock:
            if self._record is None:
                self._record = (json.dumps(self._build_record(), indent=1, ensure_ascii=True, allow_nan=False)
                                + "\n").encode("ascii")
            return self._record


def _plain(document):
    """The document as JSON gives it back, so that the digest is the same after the file is read again."""
    return None if document is None else json.loads(json.dumps(document), parse_constant=str)


def _judges(run, order):
    """The judge calls of the record, each with its item or task."""
    from aim.deploy import run_record as RR
    from aim.deploy.multi_item_order import is_multi_item_order
    by_item = is_multi_item_order(order)  # it has every rating of an item, in call order
    seated = {r["identity"] for r in order["ratings"]} if order and not by_item else set()
    ratings = [{"text_index": c["item_index"], "identity": c["identity"], "read_index": c["read_index"]}
               for c in run.calls if c["category"] is not None
               and (c["item_id"] is not None if by_item else c["identity"] in seated)]
    entries = RR.judge_entries(run.calls, ratings, run.keep_replies)
    for entry, call in zip(entries, run.calls):
        if call["item_id"] is not None:
            entry["item_id"] = call["item_id"]
    return entries


def _record(run, *, source, pack_id, order=None, result=None, status=None, stop_reason=None, settings, inputs,
            warnings):
    from aim.deploy import run_record as RR
    from aim.deploy.pack_select import load_seat_data
    try:
        data = load_seat_data(pack_id=pack_id)
    except Exception:
        data = None  # the record then names no pack digest
    record = RR.build_record(
        order=order, result=_plain(result), data=data, pack_id=pack_id, ratings_source=source, inputs=inputs,
        started=run.started_at, finished=run.finished_at, judges=_judges(run, order), status=status, warnings=warnings,
        stop_reason=stop_reason, run_settings=_plain(settings))
    record["run_id"] = run.run_id  # the id the report has
    if run.pack_chosen is not None:
        record["pack"]["how_chosen"] = run.pack_chosen
    record[RR.DIGEST_KEY] = RR.record_digest(record)
    return record


def passive_record(job):
    """The record of a run of one or more texts (runner.Job)."""
    from aim.deploy import run_record as RR
    from .runner import _job_domain_fields, _level_number, _ratings_source
    from .scoring import order_document
    report = job.report or {}
    stop_reason = (job.adaptive_stop or {}).get("stop_reason")
    by_item = bool(job.item_bank and any(c["item_id"] for c in job.calls))
    in_hand = [(c["identity"], c["category"]) for c in job.calls if c["category"] is not None]
    order = order_document(job.scoring_level, in_hand) if in_hand and not by_item else None
    result, status, warnings = None, RR.STATUS_INCOMPLETE, []
    if job.status == "canceled":
        stop_reason = "CANCELED"
    elif job.status != "done":
        stop_reason = stop_reason or "RUN_FAILED"
        warnings.append(str(job.error))
    elif report.get("result_label") in (LABELS["partial_result"], LABELS["no_result"]):
        warnings.append(PARTIAL_NOTE)
    elif not job.live:
        status, stop_reason = RR.STATUS_COMPLETE, stop_reason or "COMPLETED"
        warnings.append(DEMO_NOTE)
    else:
        score = report.get("score") or {}
        result = score.get("document")
        if result is None:
            stop_reason = score.get("state")
        else:
            status, stop_reason = None, stop_reason or "COMPLETED"  # the scorer's own document gives the status
        if result is not None or not by_item:
            order = score.get("order")
    if by_item and (order is None or RR.readable_order(order) is None):
        order = None
        warnings.append(NO_ORDER)
    bank, domain = job.item_bank or {}, _job_domain_fields(job)
    return _record(
        job, source=_ratings_source(job), pack_id=job.pack_id, order=order, result=result, status=status,
        stop_reason=stop_reason, warnings=warnings,
        inputs=[{"text_index": i, **RR.text_entry(text)} for i, text in enumerate(job.texts)],
        settings={
            "mode": job.certainty or "fixed", "level": _level_number(job.level), "scoring_level": job.scoring_level,
            "scale_id": job.scale_id, "reads": job.reads_requested, "judges": list(job.judges),
            "disabled_judges": sorted(job.disabled_judges), "max_dollars": job.max_dollars,
            "max_seconds": job.max_seconds, "limits_shared": job.budget is not None,
            "item_bank_id": bank.get("bank_id") if by_item else None,
            "domain_mode": domain.get("domain_mode"), "domain": domain.get("domain_active"),
            "lsl": job.lsl, "capability_target": job.capability_target})


def active_record(job):
    """The record of an active scoring (active.ActiveJob): live calls, demo ratings, or ratings that were given."""
    from aim.deploy import run_record as RR
    from aim.deploy.portfolio_pooling import task_order
    request = job.request
    stopped = job.stop_reason or "COMPLETED"
    result, status, warnings = None, RR.STATUS_INCOMPLETE, [NO_ORDER]
    if job.status == "failed":
        stopped = job.stop_reason or "RUN_FAILED"
        warnings.append(str(job.error))
    elif job.ended_early:
        warnings.append(PARTIAL_NOTE)
    elif job.report is not None:
        result, status = job.report["active"], None
    texts = [(t["task_id"], request["responses"][t["task_id"]]) for t in task_order(request["pack"])
             if t["task_id"] in request["responses"]]
    return _record(
        job, source=job.source, pack_id=request["data"].pack_id, result=result, status=status, stop_reason=stopped,
        warnings=warnings,
        inputs=[{"text_index": i, "task_id": task_id, **RR.text_entry(text)}
                for i, (task_id, text) in enumerate(texts)],
        settings={
            "mode": "active", "level": request["level"], "judges": list(request["judges"]),
            "task_pack_sha256": request["pack"].get("sha256"), "max_dollars": job.max_dollars,
            "max_seconds": job.max_seconds, "lsl": request["lsl"], "capability_target": request["target"],
            "ratings": None if job.calls else [dict(row) for row in job.ratings]})

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The local journal of a live run: one append-only file for each run, so that a stop never loses a paid rating.

The file is an aim.deploy.run_journal in ~/.aim-deploy/runs, or in the folder named by AIM_RUNS_DIR. It never holds
the key. It holds the sha256 of the text; the text itself goes to a second file, and only when the user asks for it.
A journal that cannot be written never stops a run: the run goes on and says that its journal is not complete.
"""
import json
import os
import re
import secrets
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from aim.deploy.run_journal import SUFFIX, JournalError, RunJournal, make_header, read_journal

from .adapter import ProviderError
from .labels import CODE_WORDS, REFUSALS
from .text_check import flag_responses

RUNS_ENV = "AIM_RUNS_DIR"
TEXT_SUFFIX = ".text.json"
SOURCE = "aim_deploy_ui"
INTERRUPTED = "RUN_INTERRUPTED"
UNFINISHED_SHOWN = 5
UNFINISHED_READ = 50
_NAME = re.compile(r"[\w-]+" + re.escape(SUFFIX), re.ASCII)


class JournalUnusable(Exception):
    """No result can be made from this journal. code is a key of REFUSALS."""

    def __init__(self, code="JOURNAL_NOT_USABLE"):
        super().__init__(REFUSALS[code])
        self.code = code


def runs_dir():
    named = os.environ.get(RUNS_ENV, "").strip()
    return Path(named).expanduser() if named else Path.home() / ".aim-deploy" / "runs"


class LiveJournal:
    """The open journal of one run. No method raises: problem says in one sentence what is missing."""

    def __init__(self, folder, job_id, *, texts, prompt, pack_id, level, judges, settings, keep_text=False):
        self.name, self.problem, self._file, self._reads = None, None, None, Counter()
        sys_prompt, template = prompt or ("", "")
        stem = "%s-%s-%s" % (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), job_id, secrets.token_hex(4))
        try:
            folder = Path(folder() if callable(folder) else folder)
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._file = RunJournal.create(folder / (stem + SUFFIX), make_header(
                texts=texts, sys_prompt=sys_prompt, user_template=template, pack_id=pack_id, level=level,
                judges=judges, settings=dict(settings, source=SOURCE)))
            self.name = stem + SUFFIX
            if keep_text:
                fd = os.open(str(folder / (stem + TEXT_SUFFIX)), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump({"texts": list(texts)}, handle, ensure_ascii=False)
        except Exception as exc:
            self._lost(exc)

    def _lost(self, exc):
        why = str(exc) if isinstance(exc, JournalError) else "the folder for run journals could not be used"
        self.problem = ("There is no complete local journal of this run: %s. Keep this page open until you have saved "
                        "the result." % why)
        if self._file is not None:
            self._file.close()
            self._file = None

    def read(self, identity, item_index, category, error_code, **facts):
        """Record one judge call. It returns after the line is on disk."""
        if self._file is None:
            return
        place = (item_index, identity)
        try:
            self._file.attempt(identity=identity, item_index=item_index, read_index=self._reads[place],
                               category=category, error_code=error_code, provenance=facts)
        except Exception as exc:
            self._lost(exc)
        if category is not None:
            self._reads[place] += 1

    def close(self, stop_reason, partial):
        if self._file is None:
            return
        try:
            self._file.stopped(stop_reason, partial=partial)
        except Exception as exc:
            self._lost(exc)
        self._file = None

    def status(self):
        return {"file": self.name, "problem": self.problem}


def _manifest_sha256(pack_id):
    from aim.deploy.pack_select import load_seat_data
    return load_seat_data(pack_id=pack_id).manifest_sha256


def _every_judge(job):
    """The judges the run starts with, then every other one that it may move to when a judge fails."""
    from .panel import scored_seatable_identities
    from .seats import LEVEL_TEXTS
    names = list(job.judges)
    for text in LEVEL_TEXTS:
        names.extend(scored_seatable_identities(int(text), job.pack_id))
    return list(dict.fromkeys(names))


def open_run_journal(folder, job, keep_text=False):
    """The journal of a live run of the measure page or of one sample of a comparison."""
    from .runner import _level_number
    bank = job.item_bank or None
    try:
        judges, manifest = _every_judge(job), _manifest_sha256(job.pack_id)
    except Exception:
        judges, manifest = list(job.judges), None
    return LiveJournal(
        folder, job.id, texts=job.texts, prompt=job.prompt, pack_id=job.pack_id, level=_level_number(job.level),
        judges=judges, keep_text=keep_text, settings={
            "kind": "run", "mode": job.certainty, "se_target": None, "reads": job.reads_requested,
            "judges": list(job.judges), "disabled_judges": sorted(job.disabled_judges),
            "auto_pool": job.auto_pool, "has_target": job.has_target, "scale_id": job.scale_id, "n_texts": job.n_texts,
            "lsl": job.lsl, "capability_target": job.capability_target, "reads_cap": job.reads_cap,
            "max_dollars": job.max_dollars, "max_seconds": job.max_seconds,
            "run_id": job.run_id, "pack_how_chosen": job.pack_chosen, "text_flags": job.text_flags,
            "pack_manifest_sha256": manifest, "domain_audit": getattr(job, "domain_audit", None),
            "item_bank": {"bank_id": bank.get("bank_id"), "domain": bank.get("domain")} if bank else None,
        })


def open_active_journal(folder, job):
    """The journal of one live scoring of the active tasks."""
    request = job.request
    return LiveJournal(
        folder, job.id, texts=list(request["responses"].values()), prompt=job.prompt,
        pack_id=request["data"].pack_id, level=request["level"], judges=request["judges"], settings={
            "kind": "active", "mode": None, "se_target": None, "reads": job.calls_planned,
            "tasks": list(request["responses"]), "lsl": request["lsl"], "capability_target": request["target"],
            "max_dollars": job.max_dollars, "max_seconds": job.max_seconds,
            "run_id": job.run_id, "pack_how_chosen": job.pack_chosen,
            "text_flags": flag_responses(request["responses"]),
            "pack_manifest_sha256": request["data"].manifest_sha256, "task_pack_sha256": request["pack"].get("sha256"),
        })


def _is_partial(found):
    return found["stopped"] is None or bool(found["stopped"].get("partial"))


def _of_this_app(found):
    return (found["settings"] or {}).get("source") == SOURCE


def _usable(found):
    return sum(1 for row in found["attempts"] if row["category"] is not None)


def unfinished_runs(folder, running=()):
    """The newest journals whose run did not finish and that hold a rating. No text, no key and no judge name."""
    out = []
    try:
        paths = sorted(Path(folder).glob("*" + SUFFIX), reverse=True)[:UNFINISHED_READ]
    except OSError:
        return out
    for path in paths:
        if path.name in running or not _NAME.fullmatch(path.name):
            continue
        try:
            found = read_journal(path)
        except JournalError:
            continue
        if not _of_this_app(found) or not _is_partial(found) or not _usable(found):
            continue
        out.append({"journal": path.name, "kind": found["settings"].get("kind"),
                    "started_utc": found["header"]["started_utc"], "level": found["header"]["level"],
                    "reads_ok": _usable(found), "reads_failed": len(found["attempts"]) - _usable(found)})
        if len(out) == UNFINISHED_SHOWN:
            break
    return out


class _Recorded:
    """Gives the recorded outcome of each call again. It calls no judge and opens no connection."""
    is_mock = False

    def __init__(self, rows):
        self.rows = rows

    def complete(self, *, read_index, **_call):
        row = self.rows[read_index]
        if row["category"] is not None:
            return str(row["category"])
        code = row["error_code"]
        if code == "TIMED_OUT":
            raise TimeoutError(code)
        raise ProviderError("The judge call failed: %s." % (CODE_WORDS.get(code) or code.replace("_", " ")), code=code)


class _NoKey:
    """The runner asks for a key before each call. The recorded outcomes need none."""

    def get(self):
        return "-recorded-"


def result_from_journal(folder, name, seat_pipe=None):
    """{"kind", "journal", "report"}: the partial result of the ratings in one journal. No judge is called.

    The recorded calls pass through the same runner and the same scoring as the run did. Raises JournalUnusable.
    """
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise JournalUnusable()
    try:
        found = read_journal(Path(folder) / name)
    except JournalError as exc:
        raise JournalUnusable() from exc
    if not _of_this_app(found) or not _usable(found):
        raise JournalUnusable()
    settings = found["settings"]
    try:
        same = _manifest_sha256(found["header"]["pack_id"]) == settings.get("pack_manifest_sha256")
    except Exception:
        same = False
    if not same:
        raise JournalUnusable("JOURNAL_PACK_CHANGED")
    build = _active_report if settings.get("kind") == "active" else _run_report
    try:
        report = build(found, settings, seat_pipe)
    except (KeyError, TypeError, ValueError) as exc:
        raise JournalUnusable() from exc
    return {"kind": settings.get("kind"), "journal": name, "report": report}


def _stop_reason(found):
    return found["stopped"]["stop_reason"] if found["stopped"] else INTERRUPTED


def _run_report(found, settings, seat_pipe):
    from .panel import metadata_for_identities
    from .runner import Job, JobManager, attempts_cap_for, build_report, stop_of_partial_run
    header, rows, started = found["header"], found["attempts"], settings["judges"]
    pack_id, level = header["pack_id"], header["level"]
    named = settings.get("item_bank")
    bank = None
    if named:
        from aim.deploy.passive_runtime_bank import select_runtime_bank
        bank = select_runtime_bank(named["bank_id"], pack_id=pack_id, domain=named["domain"],
                                   scale_id=settings["scale_id"])
    job = Job("journal", "L%d" % level, started[0], 0, None, settings["reads"], False, judges=started, live=True,
              certainty=settings["mode"], max_dollars=settings["max_dollars"], max_seconds=settings["max_seconds"],
              pack_id=pack_id, panel=metadata_for_identities(started, level, live=True, pack_id=pack_id),
              scale_id=settings["scale_id"], has_target=settings["has_target"], auto_pool=settings["auto_pool"],
              reads_cap=settings["reads_cap"], texts=[""] * settings["n_texts"], lsl=settings["lsl"],
              capability_target=settings["capability_target"], disabled_judges=settings["disabled_judges"])
    job.item_bank = bank
    # Facts of the run itself. The journal holds no text, so they cannot be found again.
    job.run_id, job.pack_chosen, job.text_flags = (settings[k] for k in ("run_id", "pack_how_chosen", "text_flags"))
    if settings.get("domain_audit"):
        job.domain_audit = settings["domain_audit"]
    job.provider = _Recorded(rows)
    manager = JobManager(job.provider, _NoKey(), str, seat_pipe=seat_pipe)
    job.attempts_cap = attempts_cap_for(manager._usable_target(job) if manager._panel_active(job) or job.certainty
                                        else job.reads_requested)
    # The two kinds of run that move the scoring level with the running location.
    adaptive = bool(job.certainty) and not job.has_target
    follows = adaptive or manager._portfolio_active(job)
    known = {}
    for index, row in enumerate(rows):
        facts = row.get("provenance") or {}
        job.pending_item_id, job.pending_text_idx = facts.get("item_id"), row["item_index"]
        if job.pending_item_id and job.item_bank is None:
            manager._ensure_item_bank(job)
        if follows:
            manager._refresh_scoring_level(job)
        if row["identity"] not in job.judges:
            if not known:
                for number in (12, 11, 10, 9, 8, level):
                    known.update((meta["identity"], meta) for meta in manager._queryable_at(job, number))
            job.judges.append(row["identity"])
            job.panel.append(dict(known.get(row["identity"]) or manager._meta(job, row["identity"])))
        manager._one_read(job, row["identity"], "", index, 0.0)
        job.iterations[-1]["latency_ms"] = facts.get("latency_ms")
        if adaptive and row["category"] is not None:
            manager._refresh_scoring_level(job)
    manager._relabel_pending(job)
    job.adaptive_stop = stop_of_partial_run(job, _stop_reason(found))
    return build_report(job, seat_pipe)


def _active_report(found, settings, _seat_pipe):
    from .active import ActiveJob, active_report, prepare_request
    header = found["header"]
    request = prepare_request({"level": header["level"], "lsl": settings["lsl"], "judges": header["judges"],
                               "capability_target": settings["capability_target"]}, pack_id=header["pack_id"])
    if request["pack"].get("sha256") != settings["task_pack_sha256"]:
        raise JournalUnusable("JOURNAL_PACK_CHANGED")
    request["responses"] = dict.fromkeys(settings["tasks"], "")  # the journal holds no text
    request["pack_how_chosen"] = settings["pack_how_chosen"]
    job = ActiveJob(request, max_dollars=settings["max_dollars"], max_seconds=settings["max_seconds"])
    for row in found["attempts"]:
        place = {"task_id": row["provenance"]["item_id"], "judge": row["identity"]}
        if row["category"] is None:
            job.failures.append(dict(place, code=row["error_code"]))
        else:
            job.ratings.append(dict(place, category=row["category"]))
        job.calls_made += row["error_code"] not in ("NO_ROUTE", "NO_KEY")  # these two are found before a call
    job.stop_reason = _stop_reason(found)
    report = active_report(request, job.ratings, "live", live_run=job.live_run(), run_id=settings["run_id"])
    report["text_flags"] = settings["text_flags"]
    return report

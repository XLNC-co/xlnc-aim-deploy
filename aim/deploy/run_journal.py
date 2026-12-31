# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Append-only journal of the judge calls of one live run, so that a failure never loses a paid rating.

The file holds JSON lines, schema aim.deploy.run_journal.v1:

  first line     schema, run_key, started_utc, level, pack_id, judges, text_sha256, prompt_sha256,
                 settings (mode, se_target, reads)
  one per call   seq, identity, item_index, read_index, category (or null), error_code (or null), utc,
                 and provenance (model, host, settings, prompt and reply sha256) when the caller has it
  on a resume    event "resumed", settings, utc
  last line      event "stopped", stop_reason, partial, reads_ok, reads_failed, utc

Each line is flushed and synced to disk before the next call is made. A missing read has a null category and an
error code; it is never written as a rating. The error code LATE marks a reply that came after the time
limit of the run: it was not used, and provenance has its sha256. partial is true when a fault ended the run or left a planned read
missing. The journal never holds the key, the text or the prompt: only their digests identify the run. A judge reply
is held as its sha256; its text is there only when the operator asked for raw replies (--save-raw-replies).
settings is not part of run_key, because a resumed run may use others. A journal without it is still read.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "aim.deploy.run_journal.v1"
SUFFIX = ".journal.jsonl"
PREVIOUS_SUFFIX = ".previous"
HEADER_KEYS = ("schema", "run_key", "started_utc", "level", "pack_id", "judges", "text_sha256", "prompt_sha256",
               "settings")


class JournalError(Exception):
    """The journal could not be read or written. The message is one plain sentence with no key and no text."""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def prompt_sha256(sys_prompt: str, user_template: str) -> str:
    """sha256 of the JSON list [system prompt, user template], as json.dumps writes it with its default settings."""
    return _sha256(json.dumps([sys_prompt, user_template]))


def texts_sha256(texts: list) -> str:
    """sha256 of one text. Several texts: sha256 of their own digests, one per line, in order."""
    digests = [_sha256(text) for text in texts]
    return digests[0] if len(digests) == 1 else _sha256("\n".join(digests))


def make_header(*, texts: list, sys_prompt: str, user_template: str, pack_id: str, level: int, judges: list,
                settings=None) -> dict:
    """The first line of a journal. run_key is the same for two runs of the same texts, prompt, pack, level, judges."""
    identity = {
        "text_sha256": texts_sha256(texts),
        "prompt_sha256": prompt_sha256(sys_prompt, user_template),
        "pack_id": pack_id,
        "level": int(level),
        "judges": list(judges),
    }
    run_key = _sha256(json.dumps(identity, sort_keys=True))
    doc = {"schema": SCHEMA, "run_key": run_key, "started_utc": _utc(), **identity, "settings": settings}
    return {name: doc[name] for name in HEADER_KEYS}


def _is_index(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _check_line(doc, header) -> bool:
    if not isinstance(doc, dict):
        return False
    if header is None:
        return (doc.get("schema") == SCHEMA and isinstance(doc.get("run_key"), str)
                and isinstance(doc.get("judges"), list))
    if "event" in doc:
        return True
    category = doc.get("category")
    if not (category is None or (_is_index(category) and category <= 8)):
        return False
    return (doc.get("identity") in header["judges"] and _is_index(doc.get("item_index"))
            and _is_index(doc.get("read_index")) and _is_index(doc.get("seq"))
            and (category is None) == isinstance(doc.get("error_code"), str))


def read_journal(path) -> dict:
    """{"header", "attempts", "stopped", "size", "settings"} of a journal. size counts the bytes of its whole lines.

    settings holds the last ones recorded, or None when the journal records none.

    A last line cut short by a kill is ignored. Any other line that does not fit the schema raises JournalError.
    """
    try:
        raw = Path(path).read_bytes()
    except (OSError, ValueError) as exc:
        raise JournalError("the journal could not be read") from exc
    header, attempts, stopped, size, settings = None, [], None, 0, None
    for line in raw.splitlines(keepends=True):
        if not line.endswith(b"\n"):
            break
        try:
            doc = json.loads(line.decode("utf-8"))
        except ValueError:
            doc = None
        if not _check_line(doc, header):
            raise JournalError("the file is not a readable %s journal" % SCHEMA)
        size += len(line)
        if isinstance(doc.get("settings"), dict):
            settings = doc["settings"]
        if header is None:
            header = doc
        elif "event" not in doc:
            attempts.append(doc)
            stopped = None
        else:
            stopped = doc if doc["event"] == "stopped" else None
    if header is None:
        raise JournalError("the file is not a readable %s journal" % SCHEMA)
    return {"header": header, "attempts": attempts, "stopped": stopped, "size": size, "settings": settings}


def read_run(path, header: dict) -> dict:
    """read_journal, but a journal whose run_key is not the one in header raises JournalError."""
    found = read_journal(path)
    if found["header"]["run_key"] != header["run_key"]:
        raise JournalError("the journal belongs to a different run: the text, prompt, pack, level and judges must "
                           "be the same")
    return found


class RunJournal:
    """One open journal. Use create for a new run and resume to continue one."""

    def __init__(self, path, handle, attempts=()):
        self.path = str(path)
        self.attempts = list(attempts)
        self._handle = handle

    @classmethod
    def create(cls, path, header: dict) -> "RunJournal":
        """Start a new file. An existing file is never written over: the caller moves it first."""
        try:
            fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
        except (OSError, ValueError) as exc:
            raise JournalError("the journal could not be created") from exc
        journal = cls(path, os.fdopen(fd, "ab", buffering=0))
        journal._append(header)
        return journal

    @classmethod
    def resume(cls, path, header: dict) -> "RunJournal":
        """Open a journal of the same run. A journal of another run is refused."""
        found = read_run(path, header)
        try:
            handle = open(path, "ab", buffering=0)
            handle.truncate(found["size"])
        except OSError as exc:
            raise JournalError("the journal could not be opened for writing") from exc
        journal = cls(path, handle, found["attempts"])
        journal._append({"event": "resumed", "settings": header["settings"], "utc": _utc()})
        return journal

    def _append(self, doc: dict) -> None:
        line = json.dumps(doc, ensure_ascii=True).encode("ascii") + b"\n"
        try:
            size = os.fstat(self._handle.fileno()).st_size
            try:
                while line:
                    line = line[self._handle.write(line):]
                os.fsync(self._handle.fileno())
            except OSError:
                self._handle.truncate(size)  # leave whole lines only
                raise
        except (OSError, ValueError) as exc:
            raise JournalError("the journal could not be written") from exc

    def completed(self) -> list:
        """The reads that hold a rating, in the order they were made."""
        return [row for row in self.attempts if row["category"] is not None]

    def attempt(self, *, identity: str, item_index: int, read_index: int, category=None, error_code=None,
                provenance=None) -> None:
        """Record one judge call. Returns only after the line is on disk."""
        row = {"seq": len(self.attempts), "identity": identity, "item_index": item_index, "read_index": read_index,
               "category": category, "error_code": error_code, "utc": _utc()}
        if provenance is not None:
            row["provenance"] = provenance
        self.attempts.append(row)
        self._append(row)

    def stopped(self, stop_reason: str, *, partial: bool) -> None:
        """Write the closing line and close the file."""
        reads_ok = len(self.completed())
        try:
            self._append({"event": "stopped", "stop_reason": stop_reason, "partial": bool(partial),
                          "reads_ok": reads_ok, "reads_failed": len(self.attempts) - reads_ok, "utc": _utc()})
        finally:
            self.close()

    def close(self) -> None:
        try:
            self._handle.close()
        except OSError:
            pass


def _finished(found: dict) -> bool:
    return found["stopped"] is not None and not found["stopped"].get("partial")


def _may_replace(path: str) -> bool:
    """True when nothing is at path, or only the journal of a finished run."""
    try:
        return not os.path.lexists(path) or _finished(read_journal(path))
    except JournalError:
        return False


def keep_earlier(path):
    """Move an earlier journal at path out of the way. Returns (new path, unfinished or partial), or None.

    The journal of a finished run becomes PATH.previous and replaces the one before it, so one earlier copy stays.
    An unfinished or partial one is never replaced: it becomes PATH.1, PATH.2, ... An empty file is removed. Any other file that is not a journal raises JournalError and stays where it is.
    """
    if not os.path.lexists(path):
        return None
    if os.path.isfile(path) and os.path.getsize(path) == 0:
        os.unlink(path)
        return None
    found = read_journal(path)
    kept = str(path) + PREVIOUS_SUFFIX
    if not _finished(found) or not _may_replace(kept):
        number = 1
        while os.path.lexists("%s.%d" % (path, number)):
            number += 1
        kept = "%s.%d" % (path, number)
    try:
        os.replace(path, kept)
    except OSError as exc:
        raise JournalError("the earlier journal could not be moved") from exc
    return kept, not _finished(found)

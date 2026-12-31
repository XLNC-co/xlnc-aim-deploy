"""Score one seat order with the seats of a calibration pack, check one, or list the seats of one level. Local files
only.

Usage (each flag once):
  python3 -B -m aim.deploy.tools.score_order --order PATH [--format json|text] [--pack PACK_ID] [--strict]
  python3 -B -m aim.deploy.tools.score_order --order PATH --dry-run [--format json|text] [--pack PACK_ID] [--strict]
  python3 -B -m aim.deploy.tools.score_order --list-level L [--pack PACK_ID]
  python3 -B -m aim.deploy.tools.score_order --help
--pack names a shipped seat pack of packs/INDEX.json or an installed local pack; without it the selected pack is used
(the shipped default when no local pack is selected). --order - reads the order from standard input. The json format prints one JSON document on standard output for a
result and for a refusal alike. The scoring document keeps its existing keys. When the pack is stale or its age is
unknown, a notice is printed on standard error. --strict still prints the full result, then exits 6 when the pack is
stale or its age is unknown. Existing refusal exit codes take precedence. The exit status is 0 for a result, the
refusal's exit_status for a refusal (3, 4, 5 or 70), 6 for --strict on a stale or unknown pack, and 64 for refused
arguments, in which case nothing is printed on standard output and nothing is read. --help and -h print this usage
and exit 0.

Calibration updates: Open-source AIM Deploy receives a free baseline calibration snapshot once a year. XLNC makes an
out-of-cycle swap only if a provider shuts down an included judge endpoint, so the repository still runs out of the box.
The separate paid subscription, Annual Public LLM Judge Calibration Updates, costs US$3,600 per organization per year.
It covers signed public judge calibration packs for the Model of Hierarchical Complexity (MHC) scale. For this
subscription, XLNC checks monthly for quiet provider drift and weekly for new models that are better, faster, or
cheaper, and updates the calibration only when useful. The subscription renews automatically every year until canceled,
and XLNC sends a renewal reminder email 30 days before renewal. The 100-day calibration-age notice applies to every
pack, free or paid. A pack is stale when its manifest created date is more than 100 UTC calendar days old; exactly 100
days is not stale. Because the free baseline snapshot is released once a year, it is normal to see this notice from day
101 until you switch to the next annual free snapshot or install and select a newer signed paid update. The notice does
not mean that another free snapshot is due. Scoring continues with the selected pack, and --strict still prints the full
result and then exits 6.
"""
from __future__ import annotations

import sys

EXIT_SC_ARGS = 64
_VALUE_FLAGS = ("--order", "--format", "--list-level", "--pack")
_SWITCHES = ("--dry-run", "--strict")
_HELP_FLAGS = ("--help", "-h")
_FORMATS = ("json", "text")


def _refuse(msg: str) -> int:
    sys.stderr.write(f"score_order refused (SC-ARGS): {msg}. Exit {EXIT_SC_ARGS}; nothing was read.\n")
    return EXIT_SC_ARGS


def parse(argv):
    """Returns (dict, None) or (None, refusal message)."""
    from aim.deploy.seat_data import LEVELS
    if any(a in _HELP_FLAGS for a in argv):
        return {"--help": True}, None
    got, i = {}, 0
    while i < len(argv):
        a = argv[i]
        if a not in _VALUE_FLAGS + _SWITCHES:
            return None, f"unknown argument {a!r} (see --help)"
        if a in got:
            return None, f"{a} given twice"
        if a in _SWITCHES:
            got[a] = True
            i += 1
            continue
        if i + 1 >= len(argv) or argv[i + 1].startswith("--") or argv[i + 1] == "":
            return None, f"{a} needs exactly one value"
        got[a] = argv[i + 1]
        i += 2
    if "--list-level" in got:
        for other in ("--order", "--dry-run", "--format"):
            if other in got:
                return None, f"--list-level cannot be combined with {other}"
        if got["--list-level"] not in [str(level) for level in LEVELS]:
            return None, "--list-level must be one of " + ", ".join(str(level) for level in LEVELS)
        got["--list-level"] = int(got["--list-level"])
        return got, None
    if "--order" not in got:
        return None, "missing ['--order']"
    got.setdefault("--format", "json")
    if got["--format"] not in _FORMATS:
        return None, "--format must be json or text"
    return got, None


def _read_order(path: str):
    """The bytes of the order, or None when the file cannot be opened."""
    if path == "-":
        return sys.stdin.buffer.read()
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def _text_lines(document) -> list:
    from aim.deploy import messages
    if document.get("scored"):
        return [messages.WARNING_PREFIX + w["text"] for w in document["warnings"]] + list(document["block_lines"])
    refusal = document["refusal"]
    return [refusal["message"], messages.REMEDY_PREFIX + refusal["remedy"]]


def _check_lines(document) -> list:
    from aim.deploy import messages
    from aim.deploy import seat_scoring
    if document.get("schema") != seat_scoring.CHECK_SCHEMA:
        return _text_lines(document)
    lines = [document["summary"]]
    for entry in document["ratings"]:
        if entry["refusal"] is not None:
            lines += [entry["refusal"]["message"], messages.REMEDY_PREFIX + entry["refusal"]["remedy"]]
    for refusal in document["order_checks"]:
        lines += [refusal["message"], messages.REMEDY_PREFIX + refusal["remedy"]]
    lines.append(document["note"])
    return lines


def _write_text(lines) -> None:
    """Writes the lines on standard output; a character the output cannot encode is written as a backslash escape."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    sys.stdout.write(("\n".join(lines) + "\n").encode(encoding, "backslashreplace").decode(encoding))


def _check_exit(document) -> int:
    from aim.deploy import seat_scoring
    if document.get("schema") == seat_scoring.CHECK_SCHEMA:
        return 3 if document["would_be_refused"] else 0
    return seat_scoring.exit_status_of(document)


def _load(pack_id):
    """The seat data of the pack the command names, or of the selected pack. Raises SeatDataRefused."""
    from aim.deploy.pack_select import load_seat_data
    return load_seat_data(pack_id=pack_id)


def _resolved_pack_id(pack_id):
    try:
        from aim.deploy.pack_select import resolve
        _root, resolved = resolve(pack_id)
        return resolved
    except Exception:
        return pack_id


def _age_and_notice(pack_id):
    from aim.deploy.calibration_age import calibration_age, emit_notice
    resolved = _resolved_pack_id(pack_id)
    age = calibration_age(resolved)
    emit_notice(age)
    return age


def _finish(status, got, pack_id):
    from aim.deploy.calibration_age import strict_status
    if status != 0:
        return status
    age = _age_and_notice(pack_id)
    if got.get("--strict"):
        return strict_status(status, age)
    return status


def _list_level(level: int, pack_id=None):
    from aim.deploy import seat_data as sd
    from aim.deploy import seat_scoring
    try:
        data = _load(pack_id)
    except sd.SeatDataRefused as e:
        doc = seat_scoring.refusal_document(e.code, detail=e.detail, file=e.file)
        return seat_scoring.dumps_document(doc), seat_scoring.exit_status_of(doc)
    seats = sorted((s for (_i, lv), s in data.seats.items() if lv == level), key=lambda s: s.rank_within_order)
    doc = {
        "schema": "aim.deploy.seat_list.v1",
        "calibration_version": data.calibration_version,
        "order_schema": seat_scoring.ORDER_SCHEMA,
        "level": level,
        "mcpk_note": data.mcpk_note,
        "tag_glosses": dict(data.tag_glosses),
        "seats": [{"identity": s.identity, "mcpk": s.mcpk, "mcpk_se": s.mcpk_se,
                   "rank_within_order": s.rank_within_order, "rank_after_hosting_cutoffs": s.rank_after_hosting_cutoffs,
                   "tags": list(s.tags), "seat_scoring": s.seat_scoring, "seat_refusal": s.seat_refusal,
                   "seat_se": s.severity_se, "not_pickable_after_utc": s.not_pickable_after_utc,
                   "family_group": s.family_group} for s in seats],
    }
    return seat_scoring.dumps_document(doc), 0


def _run(got) -> int:
    from aim.deploy import seat_scoring
    pack_id = got.get("--pack")
    if "--list-level" in got:
        out, status = _list_level(got["--list-level"], pack_id)
        sys.stdout.write(out)
        return _finish(status, got, pack_id)
    raw = _read_order(got["--order"])
    dry = got.get("--dry-run", False)
    if raw is None:
        from aim.deploy import seat_data as sd
        try:
            version = _load(pack_id).calibration_version
        except sd.SeatDataRefused as e:
            doc = seat_scoring.refusal_document(e.code, detail=e.detail, file=e.file)
        else:
            doc = seat_scoring.refusal_document("ORDER_UNREADABLE", calibration_version=version)
    else:
        from aim.deploy import seat_data as sd
        try:
            data = _load(pack_id)
        except sd.SeatDataRefused as e:
            doc = seat_scoring.refusal_document(e.code, detail=e.detail, file=e.file)
        else:
            doc = (seat_scoring.check_order_document(raw, data=data) if dry
                   else seat_scoring.score_order_document(raw, data=data))
    if got["--format"] == "text":
        _write_text(_check_lines(doc) if dry else _text_lines(doc))
    else:
        sys.stdout.write(seat_scoring.dumps_document(doc))
    status = _check_exit(doc) if dry else seat_scoring.exit_status_of(doc)
    return _finish(status, got, pack_id)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    got, err = parse(argv)
    if err:
        return _refuse(err)
    if got.get("--help"):
        sys.stdout.write(__doc__)
        return 0
    try:
        return _run(got)
    except Exception as e:  # no traceback: the fixed INTERNAL_ERROR document, and one line on standard error
        from aim.deploy import seat_scoring
        doc = seat_scoring.refusal_document("INTERNAL_ERROR")
        try:
            from aim.deploy import seat_data as sd
            doc["calibration_version"] = _load(got.get("--pack")).calibration_version
        except Exception:
            pass
        sys.stderr.write(type(e).__name__ + ": " + " ".join(str(e).split()) + "\n")
        if got.get("--format") == "text":
            _write_text(_text_lines(doc))
        else:
            sys.stdout.write(seat_scoring.dumps_document(doc))
        return seat_scoring.exit_status_of(doc)


if __name__ == "__main__":
    sys.exit(main())

"""Score one seat order with the seats of a calibration pack, check one, or list the seats of one level. Local files
only.

Usage (each flag once):
  python3 -B -m aim.deploy.tools.score_order --order PATH [--format json|text] [--pack PACK_ID] [--strict]
                                                [--record PATH]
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
--record PATH also writes a run record (aim.deploy.run_record.v1) to PATH: run id, times, build, environment, pack and
its age, input sha256, the order and the result. A file already at PATH is replaced. Standard output does not change.
Check a record later with python3 -B -m aim.deploy.tools.verify_record PATH. If the record cannot be written after a
result was printed, one line on standard error says so and the exit status is 70. For an order that declares
distinct_items, one line on standard error says that the repeat-call correlation is set to 0.

The level of an order is named by the caller. A result holds only if the caller names the right level, and there is no
rule for a text whose level is not known; the cut values in this repository belong to the Oct 25 pack and were not set
for seat results, so a seat location is not a level claim. (docs/CERTAINTY.md)

The order of a multi-item export (aim.deploy.multi_item_order.v1) is refused here, because it is scored in another way.
Check such an export with python3 -B -m aim.deploy.tools.verify_record EXPORT.json.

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

Optional anonymous count: AIM Deploy can send one anonymous count after the first score is completed on this install.
It is off unless you say yes. The first time you score from a terminal, it asks and shows exactly what would be sent:
{"event": "first_score_completed", "version": "<AIM Deploy version>"}. Nothing else is sent. No is the default:
pressing Enter, any other answer, a run that is not interactive, and continuous integration all mean no. Turn it on or
off, or see its status, with python3 -B -m aim.deploy.tools.telemetry on | off | status. AIM_DEPLOY_TELEMETRY=0 or
DO_NOT_TRACK=1 always keeps it off. See docs/PRIVACY.md.
"""
from __future__ import annotations

import json
import sys

EXIT_SC_ARGS = 64
_VALUE_FLAGS = ("--order", "--format", "--list-level", "--pack", "--record")
_SWITCHES = ("--dry-run", "--strict")
_HELP_FLAGS = ("--help", "-h")
_FORMATS = ("json", "text")
EXIT_RECORD_NOT_WRITTEN = 70
DISTINCT_ITEMS_LINE = "This order declares distinct items; the repeat-call correlation is set to 0.\n"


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
        for other in ("--order", "--dry-run", "--format", "--record"):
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
    if "--record" in got:
        if "--dry-run" in got:
            return None, "--record cannot be combined with --dry-run"
        from aim.deploy.run_record import path_problem
        problem = path_problem(got["--record"], inputs=[] if got["--order"] == "-" else [got["--order"]])
        if problem:
            return None, problem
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


def _say_distinct_items(raw, doc) -> None:
    """One line on standard error when a declaration of the order changed the reported standard error."""
    if not (doc.get("scored") or doc.get("would_be_refused") is False):
        return
    if json.loads(raw).get("ratings_are") == "distinct_items":
        sys.stderr.write(DISTINCT_ITEMS_LINE)


def _record(path, started, raw, doc, data, pack_id) -> bool:
    """Write the run record beside the printed result. False, with one line on standard error, when that fails."""
    try:
        from aim.deploy import run_record as RR
        record = RR.build_record(
            order=raw, result=doc, data=data, pack_id=pack_id, ratings_source=RR.SOURCE_SUPPLIED, started=started,
            inputs=[] if raw is None else [RR.input_entry(raw, RR.KIND_ORDER)])
        RR.write_record(path, record)
        return True
    except Exception as e:
        sys.stderr.write("score_order: the run record was not written (%s: %s).\n"
                         % (type(e).__name__, " ".join(str(e).split())))
        return False


def _name_verify_record(raw, doc) -> None:
    """A multi-item order stays refused; its "What to do" text also names the command that can check it."""
    refusal = doc.get("refusal")
    if not isinstance(refusal, dict) or refusal["code"] != "ORDER_MALFORMED":
        return
    from aim.deploy.multi_item_order import is_multi_item_order
    try:
        given = json.loads(raw)
    except (ValueError, RecursionError):
        return
    if is_multi_item_order(given) or isinstance(given, dict) and is_multi_item_order(given.get("order")):
        refusal["remedy"] += (" Or check a multi-item order with python3 -B -m aim.deploy.tools.verify_record and the "
                              "export that holds it.")


def _run(got) -> int:
    from aim.deploy import seat_scoring
    from aim.deploy.calibration_age import utc_now
    started, data = utc_now(), None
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
            data = _load(pack_id)
        except sd.SeatDataRefused as e:
            doc = seat_scoring.refusal_document(e.code, detail=e.detail, file=e.file)
        else:
            doc = seat_scoring.refusal_document("ORDER_UNREADABLE", calibration_version=data.calibration_version)
    else:
        from aim.deploy import seat_data as sd
        try:
            data = _load(pack_id)
        except sd.SeatDataRefused as e:
            doc = seat_scoring.refusal_document(e.code, detail=e.detail, file=e.file)
        else:
            doc = (seat_scoring.check_order_document(raw, data=data) if dry
                   else seat_scoring.score_order_document(raw, data=data))
            _name_verify_record(raw, doc)
    if got["--format"] == "text":
        _write_text(_check_lines(doc) if dry else _text_lines(doc))
    else:
        sys.stdout.write(seat_scoring.dumps_document(doc))
    status = _check_exit(doc) if dry else seat_scoring.exit_status_of(doc)
    if raw is not None:
        _say_distinct_items(raw, doc)
    status = _finish(status, got, pack_id)
    if not dry and isinstance(doc, dict) and doc.get("scored"):
        try:
            from aim.deploy import telemetry
            telemetry.after_cli_score(True)  # opt-in count, at most once; silent on any failure
        except Exception:
            pass
    if "--record" in got and not _record(got["--record"], started, raw, doc, data, pack_id) and status in (0, 6):
        return EXIT_RECORD_NOT_WRITTEN
    return status


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    got, err = parse(argv)
    if err:
        return _refuse(err)
    if got.get("--help"):
        sys.stdout.write(__doc__)
        return 0
    try:
        from aim.deploy import telemetry
        telemetry.before_cli_score()  # asks once, on a terminal only; never changes the result
    except Exception:
        pass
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

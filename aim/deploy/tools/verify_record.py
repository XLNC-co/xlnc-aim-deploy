# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Check a run record: does it match its own digest, and does scoring its order again give the same result?

Usage (local files only; no network, no key):
  python3 -B -m aim.deploy.tools.verify_record RECORD.json
  python3 -B -m aim.deploy.tools.verify_record EXPORT.json
  python3 -B -m aim.deploy.tools.verify_record --help

The command checks the record's sha256 values, checks that the calibration pack installed here is the pack of the
record (same manifest sha256), scores the seat order in the record again, and compares the two results: numbers within
1e-9, everything else exactly. It prints one of three answers:

  MATCH         exit 0   the record matches its own digest and scoring again gives the same result
  MISMATCH      exit 1   the record or its result differs; the first differences are listed
  CANNOT CHECK  exit 2   the check could not be made; the reason is given

Exit 64: the arguments were refused.

EXPORT.json is a report export of the local app whose order is a multi-item order (aim.deploy.multi_item_order.v1).
Its ratings are scored again with the multi-item calculation of the app, the pack and the item bank it names, and are
compared with the result in the export. An export has no sha256 of its own, so the answer covers its order and its
result (with the location, standard error and portfolio figures it repeats) and no other part of the file.

MATCH says that these ratings give this result with this pack. It does not say that the ratings are true, who made the
record, or who holds it: the sha256 values are not a signature. A result is a location and a range, not a pass or a
fail.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

EXIT_MATCH, EXIT_MISMATCH, EXIT_CANNOT, EXIT_ARGS = 0, 1, 2, 64
WORDS = {EXIT_MATCH: "MATCH", EXIT_MISMATCH: "MISMATCH", EXIT_CANNOT: "CANNOT CHECK"}
TOLERANCE = 1e-9
MAX_DIFFERENCES = 5
_NOT_SCORED_HERE = ("SCORER_UNAVAILABLE", "INTERNAL_ERROR")


def _pairs(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a key is given twice")
    return out


def _no_constant(name):
    raise ValueError(name)


def _shown(value) -> str:
    text = json.dumps(value, ensure_ascii=True)
    return text if len(text) <= 80 else text[:77] + "..."


def differences(recorded, rescored, where: str = "result") -> list:
    """Every place where two JSON values differ: floats within 1e-9 at any depth, everything else exactly."""
    if isinstance(recorded, float) and isinstance(rescored, float):
        same = abs(recorded - rescored) <= TOLERANCE
    elif isinstance(recorded, dict) and isinstance(rescored, dict):
        out = []
        for key in sorted(set(recorded) | set(rescored)):
            place = where + "." + key
            if key not in rescored:
                out.append("%s is only in the record" % place)
            elif key not in recorded:
                out.append("%s is missing from the record" % place)
            else:
                out += differences(recorded[key], rescored[key], place)
        return out
    elif isinstance(recorded, list) and isinstance(rescored, list) and len(recorded) == len(rescored):
        return [d for i, (a, b) in enumerate(zip(recorded, rescored)) for d in differences(a, b, "%s[%d]" % (where, i))]
    else:
        same = type(recorded) is type(rescored) and recorded == rescored
    return [] if same else ["%s: record %s, scored again %s" % (where, _shown(recorded), _shown(rescored))]


def _as_recorded(data, recorded_status):
    """data with the signature line of the record. For a signed pack that line changes with the date alone, when the
    freshness window ends; the calibration does not."""
    from dataclasses import replace
    from aim.deploy.pack_signature import STATUS_SIGNED_CURRENT, STATUS_SIGNED_UPDATE, result_label_for
    dated = (STATUS_SIGNED_CURRENT, STATUS_SIGNED_UPDATE)
    now = data.pack_commercial_status
    if now == recorded_status or now not in dated or recorded_status not in dated:
        return data, []
    return (replace(data, pack_status_notice=result_label_for({"status": recorded_status})),
            ["The pack was %s at the time of the run and is %s now." % (recorded_status, now)])


def _seat_data(pack_id, manifest_sha256, of: str = "record") -> tuple:
    """(seat data, None) of the pack the document names, or (None, reason)."""
    from aim.deploy import seat_data as sd
    from aim.deploy.pack_select import load_seat_data
    try:
        data = load_seat_data(pack_id=pack_id)
    except sd.SeatDataRefused as exc:
        if exc.code == "PACK_UNKNOWN":
            return None, "the calibration pack %s is not installed here" % _shown(pack_id)
        return None, "the calibration pack %s could not be read (%s)" % (_shown(pack_id), exc.code)
    if data.manifest_sha256 != manifest_sha256:
        return None, ("the pack %s installed here is not the pack of the %s: its manifest sha256 differs"
                      % (_shown(pack_id), of))
    return data, None


def _as_floats(value):
    """The value with whole numbers as floats: a browser writes 1.0 as 1."""
    if isinstance(value, dict):
        return {key: _as_floats(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_as_floats(item) for item in value]
    return float(value) if isinstance(value, int) and not isinstance(value, bool) else value


def _not_the_same(found, notes=()) -> tuple:
    more = len(found) - MAX_DIFFERENCES
    return EXIT_MISMATCH, (["scoring the order again gives another result"] + found[:MAX_DIFFERENCES]
                           + (["and %d more" % more] if more > 0 else []) + list(notes))


def _rescore_multi_item(order, result) -> tuple:
    """(differences, None) between the recorded and the new result of a multi-item order, or (None, reason)."""
    from aim.deploy import multi_item_order as MO
    wrong = MO.problem(order)
    if wrong:
        return None, "the file does not hold a readable multi-item order: " + wrong
    if not isinstance(result, dict):
        return None, "the file holds no result to compare; give the whole export"
    data, reason = _seat_data(order["pack_id"], order["manifest_sha256"], "order")
    if data is None:
        return None, reason
    try:
        again = MO.rescore(order, data, result)
    except MO.CannotRescore as exc:
        return None, str(exc)
    return differences(_as_floats(result), _as_floats(again)), None


def _repeated_figures(report, score, document) -> list:
    """Differences between the result document of an export and the places of the export that repeat it."""
    found = []
    for key, name in (("location", "location"), ("standard_error", "se")):
        if score.get(key) is not None:
            found += differences(_as_floats(document.get(name)), _as_floats(score[key]), "score." + key)
    portfolio = report.get("portfolio")
    if isinstance(portfolio, dict):
        for key in sorted(set(portfolio) & set(document)):
            found += differences(_as_floats(document[key]), _as_floats(portfolio[key]), "portfolio." + key)
    return found


def _check_export(report) -> tuple:
    """The check of a report export, or of a bare order, that holds a multi-item order."""
    from aim.deploy.multi_item_order import is_multi_item_order
    order = report if is_multi_item_order(report) else report["order"]
    score = report.get("score") if isinstance(report.get("score"), dict) else {}
    document = score.get("document")
    found, reason = _rescore_multi_item(order, document)
    if found is None:
        return EXIT_CANNOT, [reason]
    if found:
        return _not_the_same(found)
    if report.get("pack_id") not in (None, order["pack_id"]):
        found.append("pack_id: the export says %s, its order says %s"
                     % (_shown(report["pack_id"]), _shown(order["pack_id"])))
    if score.get("order") not in (None, order):
        found.append("the export holds two orders that differ")
    found += _repeated_figures(report, score, document)
    if found:
        return EXIT_MISMATCH, ["the parts of the export disagree"] + found[:MAX_DIFFERENCES]
    return EXIT_MATCH, ["scoring the multi-item order again gives the same result",
                        "The export has no sha256 of its own: only its order and its result were checked."]


def _check(record) -> tuple:
    from aim.deploy import _build
    from aim.deploy import run_record as RR
    from aim.deploy import seat_scoring
    from aim.deploy.multi_item_order import is_multi_item_order

    if isinstance(record, dict) and record.get("schema") != RR.SCHEMA and (
            is_multi_item_order(record) or is_multi_item_order(record.get("order"))):
        return _check_export(record)
    if not isinstance(record, dict) or record.get("schema") != RR.SCHEMA:
        return EXIT_CANNOT, ["the file is not an %s document" % RR.SCHEMA]
    if record.get(RR.DIGEST_KEY) != RR.record_digest(record):
        return EXIT_MISMATCH, ["record_sha256 does not match: the record was changed after it was written"]
    order, result, pack = record["order"], record["result"], record["pack"]
    if order is None:
        return EXIT_CANNOT, ["the record holds no seat order to score again"]
    if record["order_sha256"] != RR.sha256_of(order):
        return EXIT_MISMATCH, ["order_sha256 does not match the order in the record"]
    if record["status"] == RR.STATUS_INCOMPLETE:
        return EXIT_CANNOT, ["the run did not finish, so the record holds no result to compare"]
    if result is None:
        return EXIT_CANNOT, ["the ratings were not scored in this run, so the record holds no result to compare"]
    stated = {"level": record["level"], "ratings_are": record["ratings_are"]}
    multi_item = is_multi_item_order(order)
    given = {"level": order["level"], "ratings_are": None if multi_item
             else order.get("ratings_are", seat_scoring.RATINGS_ARE_REPEAT_CALLS)}
    if multi_item:
        stated.update({key: pack[key] for key in ("pack_id", "manifest_sha256")})
        given.update({key: order[key] for key in ("pack_id", "manifest_sha256")})
    found = differences(stated, given, "record")
    if found:
        return EXIT_MISMATCH, ["the record and the order in it disagree"] + found
    if (result.get("refusal") or {}).get("code") in _NOT_SCORED_HERE or pack["manifest_sha256"] is None:
        return EXIT_CANNOT, ["the run stopped before the order could be scored"]
    data, reason = _seat_data(pack["pack_id"], pack["manifest_sha256"])
    if data is None:
        return EXIT_CANNOT, [reason]
    data, notes = _as_recorded(data, pack["signature_status"])
    here = _build.build_info()["build_id"]
    if record["build"]["build_id"] != here:
        notes.append("The record was made by build %s; this is build %s." % (_shown(record["build"]["build_id"]), here))
    if multi_item:
        found, reason = _rescore_multi_item(order, result)
        if found is None:
            return EXIT_CANNOT, [reason] + notes
        return (_not_the_same(found, notes) if found else
                (EXIT_MATCH, ["the record matches its own digest, and scoring its order again gives the same result"] + notes))
    again = json.loads(seat_scoring.dumps_document(seat_scoring.score_order_document(order, data=data)))
    if (again["refusal"] or {}).get("code") in _NOT_SCORED_HERE:
        return EXIT_CANNOT, ["the scorer could not run here: " + again["refusal"]["message"]] + notes
    found = differences(result, again)
    if found:
        return _not_the_same(found, notes)
    return EXIT_MATCH, ["the record matches its own digest, and scoring its order again gives the same result"] + notes


def verify(path) -> tuple:
    """(exit status, [reason, detail...], record or None) of one file. Never raises for a file it cannot use."""
    try:
        raw = Path(path).read_bytes()
    except (OSError, ValueError):
        return EXIT_CANNOT, ["the file could not be read"], None
    try:
        record = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_no_constant)
        status, lines = _check(record)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return EXIT_CANNOT, ["the file is not a readable run record"], None
    return status, lines, record


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if any(a in ("--help", "-h") for a in args):
        sys.stdout.write(__doc__)
        return 0
    if len(args) != 1 or args[0] == "" or args[0].startswith("-"):
        sys.stderr.write("verify_record refused: name one record file (see --help). Exit 64; nothing was read.\n")
        return EXIT_ARGS
    status, lines, record = verify(args[0])
    from aim.deploy.run_record import MOCK_BANNER, SOURCE_MOCK
    if isinstance(record, dict) and record.get("ratings_source") == SOURCE_MOCK:
        sys.stdout.write(MOCK_BANNER + "\n")
    sys.stdout.write("%s: %s.\n" % (WORDS[status], lines[0].rstrip(".")))
    for line in lines[1:]:
        sys.stdout.write("  " + line + "\n")
    return status


if __name__ == "__main__":
    sys.exit(main())

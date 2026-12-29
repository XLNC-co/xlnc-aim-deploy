"""Seat judges for one level from the Cal-2027.01 pack and print the seating as JSON. Local files only, no network,
writes nothing.

Usage (from the repo root, each flag once, each with one value):
  python3 -B -m aim.deploy.tools.seat_picker --pack PATH --routes PATH --listing PATH --level L
      --run-end ISO_INSTANT [--seats N] [--drop MODEL_ID,MODEL_ID] [--pack-id PACK_ID]
--pack-id names a shipped or installed local seat pack whose seats are read (default: the selected pack); a seat that
pack marks as retired is never seated. --pack is the calibration pack file, --routes names each judge's provider, model id and optional removes_at, --listing is
a saved provider listing ({"data": [{"id": ...}]}); --drop removes model ids from it. --run-end is the latest instant
the run could still read, with a zone. One judge is seated per level unless --seats says otherwise.
Any other argument (including --help / -h), a repeated flag, a missing value, an `=` form or a positional argument is
refused with exit 64, nothing on stdout, and nothing read.
The --listing file is checked last among the arguments, with the standard library, before a data file, the pack or the
routes file is opened and before a picker module is imported: a file that cannot be opened or read, is not UTF-8 JSON,
or is not an object whose "data" is a list of objects each with a string "id" is refused as arguments, exit 64, with
one fixed message that repeats nothing of the path or of the file.
Exit statuses, decided in this order: 64 when the arguments are refused (the --listing file included); 4 with the
refusal document when a data file is refused; 5 with the refusal document SCORER_UNAVAILABLE on a Python without
numpy, which the picker modules need; 3 with a pause (a pack or routes file that is missing or cannot be used
included); 0 with the seating. A file named on the command line never ends the command in exit 1. A file that is
changed, removed or replaced while the command runs, a FIFO or other special file, and a file too large for memory
are outside this rule.
"""
from __future__ import annotations

import re
import sys

EXIT_SC_ARGS = 64
EXIT_PAUSED = 3
SCHEMA = "aim.deploy.seat_picker.v1"
REQUIRED = ("--pack", "--routes", "--listing", "--level", "--run-end")
OPTIONAL = ("--seats", "--drop", "--pack-id")
DEFAULT_SEATS = 1
SEAT_NOTE = ("This seating is a location-and-range seat order from a calibration pack. It makes no level claim.")
SEATS_NOTE_TEXT = ("<asked> seats were asked for at L<level> and <seated> were seated. No other judge of the level can "
                   "be seated under the family rule, the cutoffs and the listing.")
ARGS_REFUSED_TEXT = "seat_picker refused (SC-ARGS): {msg}. Exit 64; nothing was read."
LEVEL_TEXT = "--level must be one integer"
LISTING_TEXT = '--listing must name a readable JSON file of the form {"data": [{"id": "MODEL_ID"}]}'


def _refuse(msg: str) -> int:
    sys.stderr.write(ARGS_REFUSED_TEXT.replace("{msg}", msg) + "\n")
    return EXIT_SC_ARGS


def _listing_usable(path: str) -> bool:
    """True when the file is a saved listing: UTF-8 text that is one JSON document, an object whose "data" is a list,
    and each entry of it an object whose "id" is a string. Other keys are allowed and the list may be empty. Standard
    library only; nothing of the file is kept or printed."""
    import json
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return False
    if not isinstance(doc, dict) or not isinstance(doc.get("data"), list):
        return False
    return all(isinstance(entry, dict) and isinstance(entry.get("id"), str) for entry in doc["data"])


def parse(argv):
    """Returns (dict, None) or (None, refusal message)."""
    got, i = {}, 0
    while i < len(argv):
        a = argv[i]
        if a not in REQUIRED + OPTIONAL:
            return None, f"unknown argument {a!r} (no --help; see the module docstring)"
        if a in got:
            return None, f"{a} given twice"
        if i + 1 >= len(argv) or argv[i + 1].startswith("--") or argv[i + 1] == "":
            return None, f"{a} needs exactly one value"
        got[a] = argv[i + 1]
        i += 2
    missing = [r for r in REQUIRED if r not in got]
    if missing:
        return None, f"missing {missing}"
    # an integer is written in ASCII digits only, with a leading minus allowed for a level
    levels = got["--level"].split(",")
    if not all(re.fullmatch(r"-?[0-9]+", x) for x in levels):
        return None, LEVEL_TEXT
    try:
        levels = [int(x) for x in levels]
    except ValueError:
        return None, LEVEL_TEXT
    got["--level"] = levels
    if "--seats" in got:
        try:
            seats = int(got["--seats"]) if re.fullmatch(r"[0-9]+", got["--seats"]) else 0
        except ValueError:
            seats = 0
        if seats < 1:
            return None, "--seats must be an integer >= 1"
        got["--seats"] = seats
    else:
        got["--seats"] = DEFAULT_SEATS
    from datetime import datetime
    try:
        if datetime.fromisoformat(got["--run-end"].replace("Z", "+00:00")).tzinfo is None:
            return None, "--run-end needs a zone"
    except ValueError:
        return None, "--run-end must be an ISO instant"
    got["--drop"] = [x for x in got.get("--drop", "").split(",") if x]
    if not _listing_usable(got["--listing"]):
        return None, LISTING_TEXT
    return got, None


def _write(document) -> None:
    from aim.deploy import seat_scoring
    if isinstance(document, dict) and document.get("schema") == SCHEMA:
        from aim.deploy.calibration_age import calibration_age, emit_notice
        emit_notice(calibration_age())
    sys.stdout.write(seat_scoring.dumps_document(document))


def _without_code(exc):
    """The pause as the unchanged order status takes it. That function writes the code and a colon before the
    detail, and a detail of seat_pack_check starts with its code already, so the code is taken off the front once
    here. The pause document keeps the whole sentence."""
    from types import SimpleNamespace
    from aim.deploy import seat_pack_check as SPC
    head = exc.code + ": "
    if isinstance(exc, SPC.SeatPackError) and exc.detail.startswith(head):
        return SimpleNamespace(code=exc.code, detail=exc.detail[len(head):])
    return exc


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    got, err = parse(argv)
    if err:
        return _refuse(err)
    from aim.deploy import seat_data as sd
    from aim.deploy import seat_scoring
    try:
        from aim.deploy.pack_select import load_seat_data
        data = load_seat_data(pack_id=got.get("--pack-id"))
    except sd.SeatDataRefused as e:
        doc = seat_scoring.refusal_document(e.code, detail=e.detail, file=e.file)
        _write(doc)
        return seat_scoring.exit_status_of(doc)
    try:
        from aim.deploy import pool_pack as PP
        from aim.deploy import pool_picker as JP
        from aim.deploy import pool_wiring as PF
        from aim.deploy import seat_pack_check as SPC
    except ImportError as exc:
        if (exc.name or "").split(".")[0] != "numpy":
            raise
        doc = seat_scoring.refusal_document("SCORER_UNAVAILABLE", calibration_version=data.calibration_version)
        _write(doc)
        return seat_scoring.exit_status_of(doc)
    levels, seats, run_end = got["--level"], got["--seats"], got["--run-end"]
    out = {"schema": SCHEMA, "calibration_version": data.calibration_version, "status": PF.STATUS,
           "rule_id": JP.POOL_RULE_ID, "levels": levels, "seats_per_order": seats,
           "dropped_model_ids": got["--drop"], "run_end": run_end, "seat_note": SEAT_NOTE,
           "mcpk_note": data.mcpk_note}
    # every error the unchanged loaders raise on a file of the wrong form is this pause; nothing else is caught here
    try:
        pack = PP.load_pack(got["--pack"])
        routes = PF.load_routes(got["--routes"])
        rules = PP.rules_from_pack(pack)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError):
        exc = SPC.SeatPackError(SPC.SEAT_PACK_INVALID, SPC.PACK_INVALID_TEXT)
        _write(dict(out, pause=exc.code, detail=exc.detail))
        return EXIT_PAUSED
    try:
        SPC.check_pack(pack, routes, data)
        if len(levels) != 1:
            raise SPC.one_level_only(len(levels))
    except JP.PoolError as exc:
        _write(dict(out, pause=exc.code, detail=exc.detail,
                    order_status=PF.paused_order_status(levels, _without_code(exc), rules, run_end=run_end)))
        return EXIT_PAUSED
    (level,) = levels
    if level not in rules["offered_levels"]:
        _write(dict(out, pause=PF.LEVEL_NOT_OFFERED,
                    detail=f"{PF.LEVEL_NOT_OFFERED}: L{levels} not in offered_levels {rules['offered_levels']}",
                    order_status=PF.order_status({str(level): []}, rules, run_end=run_end)))
        return EXIT_PAUSED
    members = sorted((s for s in data.seats.values() if s.level == level), key=lambda s: s.rank_within_order)
    out["level_members"] = [{"identity": s.identity, "mcpk": s.mcpk, "mcpk_se": s.mcpk_se,
                             "rank": s.rank_within_order, "seat_scoring": s.seat_scoring} for s in members]
    retired = [routes[s.identity]["model_id"] for s in members
               if getattr(s, "status", "active") == "retired" and s.identity in routes]
    try:
        got_seats = SPC.seat_one_level(pack, routes,
                                       PF.listing_from_file(got["--listing"], drop=got["--drop"] + retired),
                                       data, level=level, seats=seats, run_end=run_end)
    except JP.PoolError as exc:
        _write(dict(out, pause=exc.code, detail=exc.detail,
                    order_status=PF.paused_order_status(levels, _without_code(exc), rules, run_end=run_end)))
        return EXIT_PAUSED
    seated = got_seats["orders"]["L%d" % level]["seated"]
    out["seats_asked"] = seats
    out["seats_seated"] = len(seated)
    out["seats_note"] = (SPC.render(SEATS_NOTE_TEXT, asked=seats, level=level, seated=len(seated))
                         if len(seated) < seats else "")
    out["orders"] = got_seats["orders"]
    out["order_status"] = PF.order_status(got_seats["seating"]["seated"], rules, seating=got_seats["seating"],
                                          run_end=run_end)
    _write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Show which judges of one level the keys you have would reach, from the lists you give. Local files only: it makes
no call, reads no key value and scores nothing.

Usage (each flag once, each with one value):
  python3 -B -m aim.deploy.tools.judge_access --level L --as-of INSTANT [--rows PATH] [--keys env|none|N,N]
      [--pack PATH --routes PATH] [--format json|text]
  python3 -B -m aim.deploy.tools.judge_access --help
Exit statuses: 0 for every reach document, also when no judge would be reached; 3 for a pause of the pack check; 4 for
a refused data file; 5 on a Python without numpy; 64 for refused arguments and for a refused rows file; 70 for an
unexpected error, with the class name of the error on standard error and nothing else.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

from aim.deploy import judge_access as ja
from aim.deploy import messages
from aim.deploy import seat_data as sd
from aim.deploy import seat_scoring

EXIT_ARGS = 64
EXIT_PAUSED = 3
EXIT_NO_NUMPY = 5
EXIT_UNEXPECTED = 70
VALUE_FLAGS = ("--level", "--as-of", "--rows", "--keys", "--pack", "--routes", "--format")
HELP_FLAG = "--help"
FORMATS = ("json", "text")
PACK_FILE = "packs/cal_2027_01_b9offset_only_r5/PACK.json"
ROUTES_FILE = "packs/cal_2027_01_b9offset_only_r5/ROUTES_HOSTED.json"

ARGS_REFUSED_TEXT = "judge_access refused (ACCESS-ARGS): {msg}. Exit 64; nothing was read."
ROWS_REFUSED_TEXT = "judge_access refused (ACCESS-ROWS): {detail}. Exit 64; no judge was looked up."
NO_NUMPY_TEXT = ("judge_access refused (ACCESS-PYTHON): this command needs a Python that has numpy. Exit 5; no judge "
                 "was looked up.")
# The messages of refused arguments. Each is fixed; a flag is named by the command's own name for it, and nothing
# that was given is repeated.
AS_OF_TEXT = "--as-of must be an instant with a zone"
UNKNOWN_TEXT = "an unknown argument was given (see --help)"
TWICE_TEXT = "{flag} given twice"
NO_VALUE_TEXT = "{flag} needs exactly one value"
HELP_ALONE_TEXT = "--help takes no other argument"
MISSING_LEVEL_TEXT = "missing ['--level']"
LEVEL_TEXT = "--level must be one of " + ", ".join(str(level) for level in sd.LEVELS)
KEYS_TEXT = "--keys must be env, none or row numbers joined by commas"
KEYS_ROW_TEXT = "judge_access refused (ACCESS-ARGS): --keys names a row number that no row of --rows has. Exit 64; no judge was looked up."
FORMAT_TEXT = "--format must be json or text"
FILES_TEXT = "give all of ['--pack', '--routes']"
JUDGE_LINE = "{rank}. {identity}: {text}"

# The pause document is the one the seat picker command prints for the same pause.
PICKER_SCHEMA = "aim.deploy.seat_picker.v1"
SEAT_NOTE = "This seating is a location-and-range seat order from a calibration pack. It makes no level claim."

HELP_LINES = (
    "Shows which judges of one level the keys you have would reach, from the lists you give. It makes no call, reads no key value and scores nothing.",
    "For live judge calls, the simplest setup is one key from venice.ai. Live calls are opt-in BYOK with a key in the environment or pasted in the local wizard. Default offline scoring remains $0. This command makes no live judge call.",
    "python3 -B -m aim.deploy.tools.judge_access --level 10 --as-of 2026-12-19T00:00:00Z --rows ROWS.json",
    "--rows names a JSON file with up to 6 rows, one for each key: a name, the name of the environment variable that holds the key, and a list of judges or a saved listing file. With no rows the command reports that no judge would be reached. It assumes nothing about what a key would reach.",
    'A rows file has this form, here with one row: {"schema": "aim.deploy.judge_access_rows.v1", "rows": [{"name": "first", "key_variable": "AIM_EXAMPLE_API_KEY", "judges": ["JUDGE"]}]}. JUDGE stands for the identity of a judge, as python3 -B -m aim.deploy.tools.score_order --list-level 10 prints it.',
    'In place of "judges" a row may have "listing", the path of a saved listing file of this form: {"data": [{"id": "MODEL_ID"}]}, where MODEL_ID is the identity of a judge without the date after "@", if it has one. A relative path is taken from the folder of the rows file, or from the working directory when the rows come from standard input.',
    "A variable name must be " + ja.RELEASE_1_KEY_NAME + " or have the form AIM_<NAME>_API_KEY. The command is told only whether that variable is set, and it never reads the value.",
    "--as-of is required and needs a zone, for example a time that ends in Z. A judge whose not pickable from instant is at or before it is not counted. --keys env, the default, looks for each variable in the environment; --keys none counts no key as set; --keys 1,3 counts the keys of rows 1 and 3 as set.",
    "--format json, the default, prints one JSON document; --format text prints the same lines as plain text. The exit status is 0 for every reach result, also when no judge would be reached.",
)


def _refuse_args(msg: str) -> int:
    sys.stderr.write(ARGS_REFUSED_TEXT.replace("{msg}", msg) + "\n")
    return EXIT_ARGS


def _refuse_rows(detail: str) -> int:
    sys.stderr.write(ROWS_REFUSED_TEXT.replace("{detail}", detail) + "\n")
    return EXIT_ARGS


def parse(argv):
    """Returns (dict, None) or (None, the message of the refusal). Only the texts of the arguments are checked here,
    so a refusal of this step works on any Python."""
    got, i = {}, 0
    while i < len(argv):
        flag = argv[i]
        if flag not in VALUE_FLAGS + (HELP_FLAG,):
            return None, UNKNOWN_TEXT
        if flag in got:
            return None, TWICE_TEXT.replace("{flag}", flag)
        if flag == HELP_FLAG:
            got[flag] = True
            i += 1
            continue
        if i + 1 >= len(argv) or argv[i + 1].startswith("--") or argv[i + 1] == "":
            return None, NO_VALUE_TEXT.replace("{flag}", flag)
        got[flag] = argv[i + 1]
        i += 2
    if HELP_FLAG in got:
        return (got, None) if len(got) == 1 else (None, HELP_ALONE_TEXT)
    if "--level" not in got:
        return None, MISSING_LEVEL_TEXT
    if "--as-of" not in got:
        return None, AS_OF_TEXT
    if got["--level"] not in [str(level) for level in sd.LEVELS]:
        return None, LEVEL_TEXT
    got["--level"] = int(got["--level"])
    got.setdefault("--keys", "env")
    if got["--keys"] not in ("env", "none") and re.fullmatch(r"[0-9]+(?:,[0-9]+)*", got["--keys"]) is None:
        return None, KEYS_TEXT
    got.setdefault("--format", "json")
    if got["--format"] not in FORMATS:
        return None, FORMAT_TEXT
    if ("--pack" in got) != ("--routes" in got):
        return None, FILES_TEXT
    return got, None


def _read_rows(value: str) -> tuple:
    """The rows of --rows; "-" reads standard input, and a relative listing path is then taken from the working
    directory. Raises judge_access.RowsRefused."""
    try:
        if value == "-":
            raw, folder = sys.stdin.buffer.read(), Path.cwd()
        else:
            raw, folder = Path(value).read_bytes(), Path(value).absolute().parent
        text = raw.decode("utf-8")
    except (OSError, ValueError, AttributeError):
        raise ja.RowsRefused(ja.ROWS_UNREADABLE) from None
    return ja.parse_rows(text, folder=folder)


def _key_set(value: str, rows: tuple):
    """(key_set, None) or (None, the message of the refusal)."""
    if value == "env":
        return ja.key_presence(rows, os.environ), None
    if value == "none":
        return tuple(False for _row in rows), None
    numbers = [str(row.number) for row in rows]
    parts = value.split(",")
    if not all(part in numbers for part in parts):
        return None, KEYS_ROW_TEXT
    return tuple(str(row.number) in parts for row in rows), None


def text_lines(document) -> list:
    """The lines of --format text: the document's lines, each row's text, one line for each judge, the MCpk note."""
    out = [(messages.WARNING_PREFIX if entry["warning"] else "") + entry["text"]
           for entry in list(document["lines"]) + list(document["rows"])]
    out += [JUDGE_LINE.format(rank=judge["rank_within_order"], identity=judge["identity"], text=judge["text"])
            for judge in document["judges"]]
    out.append(document["mcpk_note"])
    return out


def _without_code(exc, spc):
    """The pause as the unchanged order status takes it: a detail of the pack check starts with its code, which that
    function writes again, so it is taken off the front once here."""
    head = exc.code + ": "
    if isinstance(exc, spc.SeatPackError) and exc.detail.startswith(head):
        return SimpleNamespace(code=exc.code, detail=exc.detail[len(head):])
    return exc


def _write(document) -> None:
    sys.stdout.write(seat_scoring.dumps_document(document))


def _run(argv) -> int:
    got, err = parse(argv)
    if err:
        return _refuse_args(err)
    if HELP_FLAG in got:
        sys.stdout.write("\n".join(HELP_LINES) + "\n")
        return 0
    try:
        from aim.deploy import pool_pack as PP
        from aim.deploy import pool_picker as JP
        from aim.deploy import pool_wiring as PF
        from aim.deploy import seat_pack_check as SPC
    except ImportError as exc:
        if (exc.name or "").split(".")[0] != "numpy":
            raise
        sys.stderr.write(NO_NUMPY_TEXT + "\n")
        return EXIT_NO_NUMPY
    level, as_of = got["--level"], got["--as-of"]
    if PF.instant_problem(as_of):
        return _refuse_args(AS_OF_TEXT)
    rows = ()
    if "--rows" in got:
        try:
            rows = _read_rows(got["--rows"])
        except ja.RowsRefused as exc:
            return _refuse_rows(exc.detail)
    key_set, err = _key_set(got["--keys"], rows)
    if err:
        sys.stderr.write(err + "\n")
        return EXIT_ARGS
    try:
        from aim.deploy.pack_select import load_seat_data
        data = load_seat_data()
    except sd.SeatDataRefused as exc:
        document = seat_scoring.refusal_document(exc.code, detail=exc.detail, file=exc.file)
        _write(document)
        return seat_scoring.exit_status_of(document)
    head = {"schema": PICKER_SCHEMA, "calibration_version": data.calibration_version, "status": PF.STATUS,
            "rule_id": JP.POOL_RULE_ID, "levels": [level], "seats_per_order": 1, "dropped_model_ids": [],
            "run_end": as_of, "seat_note": SEAT_NOTE, "mcpk_note": data.mcpk_note}
    root = sd.repo_root()
    pack_path = got.get("--pack")
    routes_path = got.get("--routes")
    if pack_path is None and routes_path is None:
        from aim.deploy.pack_select import PackSelectError, is_shipped_root, resolve
        try:
            resolved_root, resolved_id = resolve()
        except PackSelectError:
            document = seat_scoring.refusal_document("SEAT_DATA_INVALID")
            _write(document)
            return seat_scoring.exit_status_of(document)
        if not is_shipped_root(resolved_root):
            from aim.deploy import pack_index as pi
            try:
                _index, _entry, manifest, _sha = pi.load_chain(resolved_root, resolved_id)
            except pi.PackChainError:
                document = seat_scoring.refusal_document("SEAT_DATA_INVALID")
                _write(document)
                return seat_scoring.exit_status_of(document)
            pack_path = str(Path(resolved_root) / manifest["files"]["pack"]["path"])
            routes_path = str(Path(resolved_root) / manifest["files"]["routes"]["path"])
            root = Path(resolved_root)
    # every error the unchanged loaders raise on a file of the wrong form is this pause; nothing else is caught here
    try:
        pack = PP.load_pack(pack_path or root / PACK_FILE)
        routes = PF.load_routes(routes_path or root / ROUTES_FILE)
        rules = PP.rules_from_pack(pack)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError):
        _write(dict(head, pause=SPC.SEAT_PACK_INVALID, detail=SPC.PACK_INVALID_TEXT))
        return EXIT_PAUSED
    try:
        document = ja.reach(pack, routes, rows, key_set, data, level=level, as_of=as_of)
    except JP.PoolError as exc:
        _write(dict(head, pause=exc.code, detail=exc.detail,
                    order_status=PF.paused_order_status([level], _without_code(exc, SPC), rules, run_end=as_of)))
        return EXIT_PAUSED
    if got["--format"] == "text":
        sys.stdout.write("\n".join(text_lines(document)) + "\n")
    else:
        _write(document)
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        return _run(argv)
    except Exception as exc:  # one line with the class name only: no traceback and no text of the error
        sys.stderr.write(type(exc).__name__ + "\n")
        return EXIT_UNEXPECTED


if __name__ == "__main__":
    sys.exit(main())

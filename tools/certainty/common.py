"""Shared parts of the scripts in tools/certainty: the paths, the published files, the pattern set P27, the call of the
seat scorer, the number format of docs/CERTAINTY.md and the comparison with expected_numbers.json.

The scripts score ratings only through aim.deploy.seat_scoring.score_order or score_order_document.
None of them computes a location itself.
They read the files of this repository only, and no clock, no network and no environment variable.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aim.deploy import pack_index  # noqa: E402
from aim.deploy import seat_data  # noqa: E402
from aim.deploy import seat_scoring  # noqa: E402

SEED = 20261219
TOLERANCE = 1e-9
NUMBERS_SCHEMA = "aim.deploy.certainty_numbers.v1"
EXPECTED_FILE = Path(__file__).resolve().parent / "expected_numbers.json"
DOCUMENT_FILE = ROOT / "docs" / "CERTAINTY.md"
SCRIPT_NAMES = ("limits_counts", "fixed_row_compare", "rank_one_two", "se_share", "self_check_simulation")
FIXED_PATTERNS = ((0, 1, 2, 3), (4, 4, 4, 4), (4, 5, 4, 5), (2, 6, 3, 5, 4, 4), (8, 7, 8, 6), (0, 0, 0, 1),
                  (8, 8, 8, 7))
REFUSED_SEAT = "SEAT_SE_MISSING"
NO_ESTIMATE = ("EXTREME_PATTERN", "OUT_OF_GRID")
NO_NUMPY = "This script needs a Python that has numpy. Nothing was computed."
MISSING_FILE = "A file this script reads is missing: "
NOT_JSON = "A file this script reads is not JSON: "
NOT_HELD = "A file this script reads does not hold what the script reads. Nothing was computed."
EXIT_DIFFERS = 1
EXIT_DATA = seat_data.EXIT_BY_KIND["data"]
EXIT_ENVIRONMENT = seat_data.EXIT_BY_KIND["environment"]


class SetupError(ValueError):
    """A file this script reads is missing, is not JSON or does not hold what the script reads."""


def relative(path) -> str:
    """path relative to the repository root when it is inside it."""
    full = Path(path).resolve()
    try:
        return full.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise SetupError(MISSING_FILE + relative(path)) from None


def read_file_json(path: Path):
    try:
        return json.loads(read_text(path))
    except json.JSONDecodeError:
        raise SetupError(NOT_JSON + relative(path)) from None


def numpy_missing() -> bool:
    try:
        importlib.import_module("numpy")
    except ImportError:
        return True
    return False


def drawn_patterns() -> list:
    """The 20 patterns of four ratings drawn with random.Random(SEED), one randint(0, 8) for each rating."""
    rng = random.Random(SEED)
    return [tuple(rng.randint(0, 8) for _ in range(4)) for _ in range(20)]


def p27() -> list:
    """The pattern set P27: the seven fixed patterns, then the 20 drawn ones."""
    return list(FIXED_PATTERNS) + drawn_patterns()


def pattern_text(pattern) -> str:
    return "(" + ",".join(str(k) for k in pattern) + ")"


def p27_line() -> str:
    """The line of docs/CERTAINTY.md that names the pattern set P27 and its seed."""
    fixed = [pattern_text(p) for p in FIXED_PATTERNS]
    drawn = [pattern_text(p) for p in drawn_patterns()]
    return ("Pattern set P27, seed " + str(SEED) + ": " + ", ".join(fixed[:-1]) + " and " + fixed[-1]
            + ", and 20 patterns of four ratings drawn with `random.Random(" + str(SEED) + ")`, one `randint(0, 8)`"
            + " for each rating: " + ", ".join(drawn[:-1]) + " and " + drawn[-1] + ".")


def read_json(rel: str):
    return read_file_json(ROOT / rel)


def table() -> dict:
    return read_json(seat_data.TABLE_FILE)


def records(tab=None) -> list:
    """The records of the default pack's release of the published table."""
    tab = table() if tab is None else tab
    release_no = pack_index.load_chain(seat_data.repo_root())[2]["files"]["table"]["release_no"]
    found = [r for r in tab["calibrations"]["releases"] if r.get("release_no") == release_no]
    if len(found) != 1:
        raise SetupError(NOT_HELD)
    return found[0]["rows"]


def seatable(tab=None) -> list:
    """The seatable records, in level order and then rank order."""
    return sorted((r for r in records(tab) if r["seatable"]), key=lambda r: (r["order"], r["rank_within_order"]))


def data():
    return seat_data.load_seat_data()


def score(level: int, ratings, seats=None) -> dict:
    """Score [(identity, category), ...] at one level with seat_scoring.score_order. seats, when given, is the data
    object the scorer reads. Returns {"scored": True, "result": SeatResult} or {"scored": False, "code": code}."""
    try:
        result = seat_scoring.score_order(level, list(ratings), data=data() if seats is None else seats)
    except seat_scoring.SeatRefusal as e:
        return {"scored": False, "code": e.code}
    return {"scored": True, "result": result}


def left_out_reason(a: dict, b: dict):
    """None when both sides score; else the reason a pattern is left out of a comparison of two sides."""
    if a["scored"] and b["scored"]:
        return None
    codes = [s["code"] for s in (a, b) if not s["scored"]]
    for code in codes:
        if code not in NO_ESTIMATE and code != REFUSED_SEAT:
            raise SetupError("unexpected refusal " + code)
    if REFUSED_SEAT in codes:
        return REFUSED_SEAT
    if "EXTREME_PATTERN" in codes:
        return "EXTREME_PATTERN"
    return "OUT_OF_GRID"


def fmt(x) -> str:
    """How docs/CERTAINTY.md prints a number: a whole number as it is, any other number to three decimals."""
    if isinstance(x, bool):
        raise TypeError("a flag is not a number of this file")
    if isinstance(x, int):
        return str(x)
    return "%.3f" % x


def fmt_signed(x: float) -> str:
    return "%+.3f" % x


def _differences(path: str, got, want, out: list) -> None:
    if isinstance(want, dict):
        if not isinstance(got, dict) or list(got) != list(want):
            out.append(path + ": the keys differ")
            return
        for key in want:
            _differences(path + "." + key, got[key], want[key], out)
    elif isinstance(want, list):
        if not isinstance(got, list) or len(got) != len(want):
            out.append(path + ": the length differs")
            return
        for i, (g, w) in enumerate(zip(got, want)):
            _differences(path + "[" + str(i) + "]", g, w, out)
    elif isinstance(want, int) and not isinstance(want, bool):
        if not (isinstance(got, int) and not isinstance(got, bool) and got == want):
            out.append(path + ": " + repr(got) + " is not " + repr(want))
    elif isinstance(want, float):
        if not (isinstance(got, (int, float)) and math.isfinite(got) and abs(got - want) <= TOLERANCE):
            out.append(path + ": " + repr(got) + " is not " + repr(want))
    elif got != want:
        out.append(path + ": " + repr(got) + " is not " + repr(want))


def differences(name: str, numbers: dict, expected=None) -> list:
    """Every place where numbers differ from the entry of name in expected_numbers.json by more than TOLERANCE."""
    if expected is None:
        expected = read_file_json(EXPECTED_FILE)
    out = []
    if expected.get("schema") != NUMBERS_SCHEMA or expected.get("seed") != SEED:
        out.append("the schema or the seed of expected_numbers.json differs")
    pins = []
    for rel in (seat_data.TABLE_FILE, seat_data.STEP_FILE):
        try:
            pins.append(hashlib.sha256((ROOT / rel).read_bytes()).hexdigest())
        except FileNotFoundError:
            raise SetupError(MISSING_FILE + rel) from None
    if [expected.get("table_sha256"), expected.get("step_values_sha256")] != pins:
        out.append("the sha256 of the table or of the step file it reads differs from the pins of "
                   "expected_numbers.json")
    if name not in expected.get("scripts", {}):
        out.append(name + " is not in expected_numbers.json")
        return out
    _differences(name, numbers, expected["scripts"][name], out)
    return out


def run(name: str, compute, needs_numpy: bool = False) -> int:
    """Compute, print the numbers, compare them with expected_numbers.json; 0 when equal within TOLERANCE, 1 when they
    differ. With no numpy where the script needs it, or a file that is missing or refused, one line and no number is
    printed, and the exit status is that of the scorer for the environment or for the data.
    A file that is JSON but does not hold what the script reads gives the line NOT_HELD and the status for the data."""
    if needs_numpy and numpy_missing():
        print(NO_NUMPY, file=sys.stderr)
        return EXIT_ENVIRONMENT
    try:
        expected = read_file_json(EXPECTED_FILE)
        numbers = compute()
        shown = json.dumps({name: numbers}, indent=1, ensure_ascii=True, allow_nan=False)
        found = differences(name, numbers, expected)
    except SetupError as e:
        print(str(e), file=sys.stderr)
        return EXIT_DATA
    except seat_data.SeatDataRefused as e:
        print(e.message, file=sys.stderr)
        return EXIT_DATA
    except (LookupError, TypeError, AttributeError, ValueError, ArithmeticError, StopIteration):
        print(NOT_HELD, file=sys.stderr)
        return EXIT_DATA
    print(shown)
    for line in found:
        print("differs from expected_numbers.json: " + line)
    if found:
        return EXIT_DIFFERS
    print("equal to expected_numbers.json within " + repr(TOLERANCE))
    return 0

"""The published judge severities, shipped with this app (stdlib only).

The table file holds two parts:
  - "rows": the scoring rows r3, unchanged: the Oct 25, 2026 L10/L11 severities and standard errors of the three open
    judges, value for value the six rows of the earlier table r3 (sha256 1e54a8f2...). These are the only rows
    this app scores with.
  - "calibrations": the Cal-2027.01 calibration records, each with its release label and its OVERFIT and EXPLORATORY
    tags; the section's own "c7" sentence states their status (single-family certified, which is not an external
    validity claim). They are published data. This module and the release 1 path of the add-on do not score with
    them: load_table() reads "rows" only, and calibration_records() returns the records for reading and tests only.
    The seat path (aim_harbor/seat_score.py) scores with the seatable records through the seat scorer of the release,
    which reads the table itself; nothing in this module is used for it.

Where the files are: in this repository, ui/severity_table/. Each file is pinned by its full sha256 and refused if it
differs. The note's sha256 is NOTE_SHA256 below. The table's sha256 (TABLE_SHA256) is not held in this code: it is the
sha256 that the calibration pack manifests give for ui/severity_table/PUBLISHED_SEVERITY_TABLE.json, each manifest
checked against packs/INDEX.json (aim/deploy/pack_index.py), so the add-on and the seat loader read one pin:
  ui/severity_table/PUBLISHED_SEVERITY_TABLE.json  the scoring rows r3 plus the Cal-2027.01 records
  ui/severity_table/TABLE_NOTE.txt                 the note shown under the table, verbatim
A fallback the code supports, not used in this repository: a tree that ships no ui/ table can carry the same two
pinned files in aim_harbor/severity_table/ (the table named PUBLISHED_SEVERITY_TABLE_r3.json there), and when that
folder holds the table the code reads it. The same sha256 pins apply to either location.

Rules for published severities:
  - sign: positive = harsh (POSITIVE_SEVERE). release_score.release_lambda is still the one sign flip (lambda = -s).
  - scoring uses the table's full-precision value; the screen rounds to 2 decimals.
  - buyer-visible text from the table is only: the units string, verbatim; per row the judge, level, severity (signed)
    and standard error, 2 decimals; the help line; the note. The status, schema, source, cross_check and calibrations
    fields are never printed by this app.
  - a judge or level the scoring rows have no row for is refused (NO_PUBLISHED_SEVERITY), never defaulted or borrowed
    from another level or from a calibration record. The scoring rows cover L10 and L11 only.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Iterable, Optional

from aim_harbor import contract as C

# One copy only: this repository ships the table at ui/severity_table/ and no aim_harbor/severity_table/ folder, so the
# add-on reads ui/severity_table/. The aim_harbor/severity_table/ branch is a fallback for a tree that ships no ui/
# table; it is not used in this repository. Either copy is checked against the same pinned sha256 below.
_OWN_DIR = Path(__file__).resolve().parent / "severity_table"
_RELEASE_DIR = Path(__file__).resolve().parents[1] / "ui" / "severity_table"
if (_OWN_DIR / "PUBLISHED_SEVERITY_TABLE_r3.json").exists() or not (_RELEASE_DIR / "PUBLISHED_SEVERITY_TABLE.json").exists():
    TABLE_DIR = _OWN_DIR
    TABLE_FILE = TABLE_DIR / "PUBLISHED_SEVERITY_TABLE_r3.json"
else:
    TABLE_DIR = _RELEASE_DIR
    TABLE_FILE = TABLE_DIR / "PUBLISHED_SEVERITY_TABLE.json"
NOTE_FILE = TABLE_DIR / "TABLE_NOTE.txt"
RELEASE_TABLE_REL = "ui/severity_table/PUBLISHED_SEVERITY_TABLE.json"
NOTE_SHA256 = "0fb849256b570e5fd2cda5971d358102763eef4fcb1f9c7283f9428317d43e65"
TABLE_SCHEMA = "xlnc.aim_deploy.published_severity_table.v3"
TABLE_ID = "r3"                           # names the six scoring rows, unchanged since table r3 (in result text)
SOURCE_NAME = "published_table_r3"        # the verifier kwarg value that selects this table (in job configs and row keys)
UNITS = "logits on the Oct 25, 2026 linked calibration scale"     # verbatim; checked against the file


class SeverityTableError(C.AimPreflightError):
    """The pinned table is missing, changed, or has no scoring row for a judge and level. Always an error, never a 0."""


def _table_sha256() -> str:
    """The pinned sha256 of the published table: the one value every pack manifest that lists
    ui/severity_table/PUBLISHED_SEVERITY_TABLE.json gives for it, each manifest checked against packs/INDEX.json."""
    from aim.deploy import pack_index as PI
    root = Path(__file__).resolve().parents[1]
    found = set()
    try:
        index = PI.read_index(root)
        for entry in index["packs"]:
            manifest, _sha = PI.read_manifest(root, entry)
            for f in manifest["files"].values():
                if f["path"] == RELEASE_TABLE_REL:
                    found.add(f["sha256"])
    except PI.PackChainError as e:
        raise SeverityTableError(f"SEVERITY_TABLE_MISSING: {e.code}: {e.file}") from None
    if len(found) != 1:
        raise SeverityTableError("SEVERITY_TABLE_MISSING: no single pinned sha256 for the published table in the "
                                 "pack manifests")
    return found.pop()


def __getattr__(name: str):
    if name == "TABLE_SHA256":
        return _table_sha256()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _read_pinned(path: Path, sha: str) -> bytes:
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise SeverityTableError(f"SEVERITY_TABLE_MISSING: {path.name}: {type(e).__name__}") from None
    got = hashlib.sha256(raw).hexdigest()
    if got != sha:
        raise SeverityTableError(f"SEVERITY_TABLE_CHANGED: {path.name} sha256 {got[:16]} is not the pinned "
                                 f"{sha[:16]}; refusing to score with it")
    return raw


def load_table() -> dict:
    """-> {"rows": {(judge, level): {"severity", "standard_error"}}, "units", "sha256"}. Refuses a changed file.
    Only the scoring rows ("rows") are read; the "calibrations" section is never used for scoring."""
    table_sha = _table_sha256()
    doc = json.loads(_read_pinned(TABLE_FILE, table_sha))
    if doc.get("schema") != TABLE_SCHEMA or doc.get("units") != UNITS:
        raise SeverityTableError("SEVERITY_TABLE_SCHEMA: the table is not the published table schema")
    rows = {}
    for r in doc.get("rows") or []:
        key = (str(r["judge"]), int(r["level"]))
        s, se = float(r["severity"]), float(r["standard_error"])
        if key in rows or not (math.isfinite(s) and math.isfinite(se) and se > 0):
            raise SeverityTableError(f"SEVERITY_TABLE_SCHEMA: bad or repeated row {key}")
        rows[key] = {"severity": s, "standard_error": se}
    return {"rows": rows, "units": doc["units"], "sha256": table_sha}


def calibration_records(release_label: str = "Cal-2027.01") -> dict:
    """Read-only view of one published calibration release in the pinned file (for display and tests). Never used for
    scoring: severities_for(), row() and display_rows() read the scoring rows only. -> a deep copy of the release record
    as the file has it (its "summary" and "rows", and whatever other keys the release carries, for example the
    upstream file hashes and their note), or SeverityTableError if the file has no release with that label. Field names
    inside the records are not interpreted here."""
    doc = json.loads(_read_pinned(TABLE_FILE, _table_sha256()))
    rel = [r for r in (doc.get("calibrations") or {}).get("releases") or [] if r.get("release_label") == release_label]
    if len(rel) != 1:
        raise SeverityTableError(f"NO_CALIBRATION_RELEASE: {release_label!r} is not in the published table")
    return json.loads(json.dumps(rel[0]))


def note_text() -> str:
    """The note under the table, verbatim (one line; the trailing newline is not shown)."""
    return _read_pinned(NOTE_FILE, NOTE_SHA256).decode("utf-8").rstrip("\n")


def levels() -> list:
    return sorted({lv for (_, lv) in load_table()["rows"]})


def parse_level(level) -> int:
    """'L10', 10 or '10' -> 10."""
    try:
        return int(str(level).strip().upper().lstrip("L"))
    except ValueError:
        raise SeverityTableError(f"NO_PUBLISHED_SEVERITY: {level!r} is not a level") from None


def severities_for(judges: Iterable[str], level) -> dict:
    """{judge: full-precision severity} at one level for every judge, or SeverityTableError naming what is missing."""
    lv = parse_level(level)
    rows = load_table()["rows"]
    judges = list(dict.fromkeys(str(j) for j in judges))
    missing = [j for j in judges if (j, lv) not in rows]
    if missing:
        have = ", ".join(f"L{v}" for v in sorted({l for (_, l) in rows}))
        raise SeverityTableError(f"NO_PUBLISHED_SEVERITY: the published table r3 has no severity for "
                                 f"{', '.join(missing)} at L{lv} (it covers {have}); nothing is defaulted")
    return {j: rows[(j, lv)]["severity"] for j in judges}


def row(judge: str, level) -> Optional[dict]:
    return load_table()["rows"].get((str(judge), parse_level(level)))


def display_rows() -> list:
    """The rows as the screen shows them: judge, level, severity (signed, 2 decimals), standard error (2 decimals)."""
    t = load_table()
    return [{"judge": j, "level": f"L{lv}", "severity": f"{v['severity']:+.2f}",
             "standard_error": f"{v['standard_error']:.2f}"} for (j, lv), v in t["rows"].items()]


def source_line(judge: str, level) -> str:
    """The judge row's 'Severity source' cell for a result scored with this table."""
    r = row(judge, level)
    if r is None:
        raise SeverityTableError(f"NO_PUBLISHED_SEVERITY: {judge} at L{parse_level(level)}")
    return (f"Severity: published table {TABLE_ID}, L{parse_level(level)} ({r['severity']:+.2f} logits, standard "
            f"error {r['standard_error']:.2f}; {UNITS}; positive means a harsh judge)")

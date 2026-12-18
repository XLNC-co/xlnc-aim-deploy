"""Score a work product with the OPEN-SOURCE AIM Deploy release scorer in this repo, using FAKE JUDGES ($0). Stdlib only.

Only the open-source AIM Deploy is involved. Track B (the Harbor host-side verifier) and Mode 1 of the local
UI score through the release in this repo (aim/deploy, data/), not through a hosted service.
This module is imported by the Harbor verifier (it runs inside .venv-harbor, which has no numpy), so it imports no
third-party package and no aim.deploy module: the release is called in a child process,
    .venv/bin/python -B -m aim_harbor.release_child      (see that file for every release function it calls)
and nothing here computes a measure, a standard error, a level or a gate.

Flow for one work product:
  1. live judges refused (an OpenAI-compatible endpoint configured -> LiveJudgeNotAuthorized, no call made)
  2. fake judges: the ratings of the deterministic local fixture _judges/fake/FAKE_JUDGES.json for this text
     (FAKE JUDGES, test data, not a calibration); a text with no fixture -> AimJudgeError
  3. severities, in the stored convention positive = harsh, from one of two sources:
     - the PUBLISHED table's scoring rows r3 (sha-pinned; in this repository the file
       ui/severity_table/PUBLISHED_SEVERITY_TABLE.json; aim_harbor/severity_table.py also supports a fallback copy
       under aim_harbor/severity_table/ for a tree that ships no ui/ table, not used in this repository): job config
       `severities: published_table_r3` or the UI's default choice. Its scoring rows r3 cover L10 and L11 only (the
       file's Cal-2027.01 calibration records are never used), so a level is
       required (the Harbor verifier uses its waypoint); any other level, or a judge without a row, is refused with
       NO_PUBLISHED_SEVERITY, never defaulted. Results show "Severity: published table r3, L<n> (...)".
     - a value the caller entered for each judge (a mapping in the job config, or the UI field), -3 to +3; a missing
       or blank value is refused, never defaulted. Results show "Severity: a value you entered" (UI) or "Severity: a
       value set in the job config" (Harbor).
     release_lambda() is the ONE function that flips it to the release's lambda (positive = lenient,
     aim.deploy.severity.shifted_steps; the pack states its sign as POSITIVE_SEVERE in the field "severity_sign" of
     packs/rc-frozen-20261025-l8l12/RC_FROZEN_20261025_L8L12.json). The release's own files (README.md "Score a real
     text", data/README.md) describe the release scorer, which takes caller severities; the add-on reads the
     table's scoring rows and feeds them to that same call.
  4. the child calls the release: preflight (cut file certification gate, engine pins, step-file schema), the score,
     the stop reason, the cut-mapping level and band word. Refusals come back typed and are raised here as AimError
     subclasses, never as a 0.
  5. the result summary 'aim' block (aim_harbor/summary.py) is built from the child's answer (block_from_release).

Calibration version: "aim-deploy-r1:step_values_oct25.json@<16 hex>+cut_se_cert_r2.json@<16 hex>", the first 16 hex
of the sha256 of data/step_values_oct25.json and data/cut_se_cert_r2.json (calibration_version()). The child reports
the sha256 of the files it actually loaded and they must match (anchor check).

Error classes are aim_harbor.contract's (their names are pinned in the job configs' override_error_policy).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
from pathlib import Path
from typing import Any, Mapping, Optional

from aim_harbor import contract as C

REPO = Path(__file__).resolve().parent.parent
STEP_VALUES_FILE = REPO / "data" / "step_values_oct25.json"
CUT_SE_FILE = REPO / "data" / "cut_se_cert_r2.json"
FAKE_JUDGES_DIR = REPO / "harbor" / "datasets" / "aim-panel-fixture" / "_judges" / "fake"
FAKE_JUDGES_FILE = "FAKE_JUDGES.json"
FAKE_JUDGES_SCHEMA = "aim_harbor.fake_judges.v1"
STATE_ENV = C.STATE_ENV                      # AIM_HARBOR_AIM_STATE: where the row store lives (default below)
RELEASE_PYTHON_ENV = "AIM_HARBOR_RELEASE_PYTHON"
TRIAL_LABEL = C.TRIAL_LABEL                  # = aim/deploy/severity.py RESULT_LABEL (checked against the child)

SEVERITY_MIN, SEVERITY_MAX = -3.0, 3.0       # input rule for the stored convention
SEVERITY_REFUSAL = "Enter a severity from -3 to +3 logits."                       # the form's refusal sentence
SEVERITY_HELP = ("Positive means a harsh judge, one that rates texts lower than other judges. Negative means a "
                 "lenient judge. 0 means average. Enter a value from -3 to +3.")    # the form's help line
SEVERITY_SOURCE_ENTERED = "Severity: a value you entered"
# A severity that came from a job config, not from a person at the form. The shipped configs carry
# 0.0, which is a placeholder, not a calibration value (README.md "Score a real text": "a placeholder ... not a
# calibration value").
SEVERITY_SOURCE_CONFIG = "Severity: a value set in the job config"
SEVERITY_PLACEHOLDER_NOTE = "0.0 in the shipped job config is a placeholder, not a calibration value"
FAKE_PROVIDER = "FAKE JUDGES (local fixture, test data, not a calibration; no call made, $0)"
RELEASE_ENGINE = "AIM Deploy release scorer (aim.deploy.severity.estimate_theta_with_caller_severities)"

GATE_NAMES = ("intake", "estimate", "level_claim", "stopping", "mcpk", "fit", "point_measure", "multidimensionality")


# ------------------------------------------------------------------------------------------------- sign + severity
def release_lambda(severity: float) -> float:
    """THE one function that flips the severity sign. A stored or entered severity uses positive =
    harsh (the pack's severity_sign POSITIVE_SEVERE, field "severity_sign" of RC_FROZEN_20261025_L8L12.json); the
    release scorer takes lambda with positive = lenient (aim.deploy.severity.shifted_steps, steps - lambda).
    lambda = -severity."""
    return -float(severity)


def caller_severity(value: Any) -> float:
    """A severity the caller entered (stored convention): a finite number from -3 to +3, else refused with the form's
    sentence. An empty value is refused too: no default is invented here (the UI field and the job configs
    carry 0.0 explicitly)."""
    if isinstance(value, bool):
        raise C.AimPreflightError(f"BAD_SEVERITY: {SEVERITY_REFUSAL}")
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise C.AimPreflightError(f"BAD_SEVERITY: {SEVERITY_REFUSAL}") from None
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not (
            SEVERITY_MIN <= float(value) <= SEVERITY_MAX):
        raise C.AimPreflightError(f"BAD_SEVERITY: {SEVERITY_REFUSAL}")
    return float(value)


def caller_severities(value: Any) -> dict:
    """{judge id: severity} from a job config kwarg (a mapping, or its JSON text from `--verifier-kwarg`)."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise C.AimPreflightError("BAD_SEVERITIES: severities must be a JSON object {judge id: number}") from None
    if not isinstance(value, Mapping):
        raise C.AimPreflightError("SEVERITIES_UNSET: the job config carries no `severities` mapping {judge id: "
                                  "number}; this release publishes no judge severities and uses no default")
    return {str(k): caller_severity(v) for k, v in value.items()}


# ------------------------------------------------------------------------------------------------- calibration
def _sha(path: Path) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError as e:
        raise C.AimPreflightError(f"RELEASE_FILE_MISSING: {Path(path).name}: {type(e).__name__}") from None


def file_shas() -> dict:
    return {"step_values_sha256": _sha(STEP_VALUES_FILE), "cut_se_sha256": _sha(CUT_SE_FILE)}


def calibration_version(shas: Optional[dict] = None) -> str:
    s = shas or file_shas()
    return (f"aim-deploy-r1:{STEP_VALUES_FILE.name}@{s['step_values_sha256'][:16]}"
            f"+{CUT_SE_FILE.name}@{s['cut_se_sha256'][:16]}")


# ------------------------------------------------------------------------------------------------- judges
def refuse_live_judges(environ: Optional[Mapping] = None) -> None:
    """An OpenAI-compatible judge configured in the environment is refused before any call, with the contract's
    LiveJudgeNotAuthorized sentence (aim_harbor.contract.LIVE_JUDGE_REFUSAL)."""
    C.refuse_live_judges(environ)


def fake_ratings(text: bytes, fixtures_dir: Optional[Path] = None) -> dict:
    """The FAKE JUDGES ratings for a work product: {"ratings": [[judge, category], ...], "fixture_id", "task",
    "fixture_sha256"}. A text with no fixture, or a fixture file that is not the fake-judge schema, is AimJudgeError."""
    d = Path(fixtures_dir) if fixtures_dir is not None else FAKE_JUDGES_DIR
    p = d / FAKE_JUDGES_FILE
    try:
        raw = p.read_bytes()
        doc = json.loads(raw)
    except (OSError, ValueError) as e:
        raise C.AimJudgeError(f"FAKE_JUDGES_UNREADABLE: {p.name}: {type(e).__name__}") from None
    if not isinstance(doc, dict) or doc.get("schema") != FAKE_JUDGES_SCHEMA or "FAKE JUDGES" not in str(
            doc.get("label")):
        raise C.AimJudgeError(f"FAKE_JUDGES_SCHEMA: {p.name} is not a labeled {FAKE_JUDGES_SCHEMA} file")
    fid = C.fixture_id_for_text(text)
    fx = (doc.get("fixtures") or {}).get(fid)
    if not isinstance(fx, dict):
        raise C.AimJudgeError(f"FAKE_JUDGE_FIXTURE_UNKNOWN: the fake judges hold no ratings for this text (fixture "
                              f"id {fid}); any other text needs real judges, which are refused today")
    rows = fx.get("ratings")
    if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("judge"), str) and "category"
                                             in r for r in rows):
        raise C.AimJudgeError(f"FAKE_JUDGES_SCHEMA: fixture {fid} has no well-formed ratings")
    return {"ratings": [[r["judge"], r["category"]] for r in rows], "fixture_id": fid, "task": fx.get("task"),
            "fixture_sha256": hashlib.sha256(raw).hexdigest()}


# ------------------------------------------------------------------------------------------------- the release call
def release_python() -> Path:
    return Path(os.environ.get(RELEASE_PYTHON_ENV, REPO / ".venv" / "bin" / "python"))


def _child_env() -> dict:
    """A minimal environment for the child: no key, no token, no judge setting ever reaches it."""
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR") if k in os.environ}
    env.update({"PYTHONPATH": str(REPO), "PYTHONDONTWRITEBYTECODE": "1"})
    return env


def run_release(ratings: list, severities: Mapping[str, float], *, timeout_s: float = 120.0) -> dict:
    """Call the release in the child with lambdas = release_lambda(severity) per judge. -> the child's "ok" dict.
    Raises: AimPreflightError (release files, cut certification gate, engine pins, a judge with no severity entered:
    CALLER_SEVERITIES_REQUIRED), AimJudgeError (a judge without step values), AimGateFailed (the release refused
    the ratings, e.g. RATING_CATEGORY_OUT_OF_RANGE), AimNoEstimate (EXTREME /
    OUT_OF_CALIBRATED_RANGE), AimResultInvalid / AimUnexpectedError (anything else). Never returns a 0 for an error."""
    lambdas = {str(j): release_lambda(s) for j, s in severities.items()}
    req = json.dumps({"ratings": ratings, "lambdas": lambdas})
    try:
        r = subprocess.run([str(release_python()), "-B", "-m", "aim_harbor.release_child"], input=req, text=True,
                           capture_output=True, timeout=timeout_s, cwd=str(REPO), env=_child_env())
    except (OSError, subprocess.TimeoutExpired) as e:
        raise C.AimPreflightError(f"RELEASE_SCORER_UNAVAILABLE: {type(e).__name__}") from None
    lines = (r.stdout or "").strip().splitlines()
    if r.returncode != 0 or not lines:
        tail = (r.stderr or "").strip().splitlines()[-1:] or ["no output"]
        raise C.AimPreflightError(f"RELEASE_SCORER_FAILED: {tail[0][:300]}")
    try:
        doc = json.loads(lines[-1])
    except ValueError:
        raise C.AimResultInvalid("the release child answered with something that is not JSON") from None
    if "error" in doc:
        e = doc["error"]
        msg = f"{e.get('code')}: {e.get('message')}"
        kind = e.get("kind")
        if kind == "preflight":
            raise C.AimPreflightError(msg)
        if kind == "judge":
            raise C.AimJudgeError(msg)
        if kind == "gate":
            raise C.AimGateFailed(str(e.get("code")), str(e.get("message")))
        if kind == "request":
            raise C.AimResultInvalid(msg)
        raise C.AimUnexpectedError(msg)
    if "no_estimate" in doc:
        ne = doc["no_estimate"]
        raise C.AimNoEstimate(f"the release scorer gives no estimate (stop_reason {ne.get('stop_reason')}, estimator "
                              f"flag {ne.get('method')!r}; aim/deploy/severity.py _stop_reason): an error, never a 0")
    ok = doc.get("ok")
    if not isinstance(ok, dict) or not all(isinstance(ok.get(k), (int, float)) and math.isfinite(ok[k])
                                           for k in ("theta", "se")):
        raise C.AimResultInvalid("the release child answered without a finite theta and SE")
    if ok.get("result_label") != TRIAL_LABEL:
        raise C.AimResultInvalid("the release's result label is not the trial label line")
    return ok


# ------------------------------------------------------------------------------------------------- the 'aim' block
def gates_from_release(ok: dict) -> list:
    """What the release reports, mapped honestly. The release's public scorer returns no gate verdict at all, so every
    gate is NOT REPORTED (never shown as passed). The 'estimate' row keeps, as its detail, the fact that
    the estimate is finite (estimator flag, no stop reason); it is not shown as a pass."""
    lvl = f"L{ok['level_order']}"
    held = ("level claim held in release 1: the ladder test does not run (aim/deploy/ladder.py, "
            "require_results_released: the release's level-claim switch is off)" if ok.get("ladder_held") else
            "the release's ladder test was not run by this route")
    return [
        {"name": "intake", "status": "not_reported",
         "detail": "the release's input refusals ran and did not refuse (no ratings or a missing severity: "
                   "severity.require_caller_severities; a category outside 0 to 8: severity.require_valid_rating_categories); the release returns no "
                   "intake verdict, so none is shown as passed"},
        {"name": "estimate", "status": "not_reported",
         "detail": f"the release returns no estimate verdict; the estimate is finite: estimator flag "
                   f"{ok.get('method')!r}, no stop reason (severity._stop_reason); SE is the scorer's plain standard error, 1/sqrt(test information); it "
                   f"treats every read as independent and is not the standard error the stopping test uses "
                   f"(data/README.md)"},
        {"name": "level_claim", "status": "not_reported",
         "detail": f"{held}. The level shown, {lvl}, is the band of the release's cut mapping that holds the "
                   f"measure (cut_se.load_cut_se().order_of), zone: {ok.get('zone')}; "
                   f"cut file scope: {ok.get('scope_label')}"},
        {"name": "stopping", "status": "not_reported",
         "detail": "no stopping test was run: the release's stopping test needs SE_test, not the scorer's plain SE "
                   "(data/README.md)"},
        {"name": "mcpk", "status": "not_reported", "detail": "the release scorer reports no MCpk"},
        {"name": "fit", "status": "not_reported", "detail": "the release scorer reports no infit or outfit"},
        {"name": "point_measure", "status": "not_reported",
         "detail": "the release scorer reports no point-measure correlation"},
        {"name": "multidimensionality", "status": "not_reported",
         "detail": "the release scorer reports no dimensionality check"},
    ]


SEVERITY_SOURCES = ("entered", "job_config", "published_table")


def _severity_source(value: float, source: str, judge: str = "", level=None) -> str:
    if source == "published_table":
        from aim_harbor import severity_table as ST
        return ST.source_line(judge, level)
    if source == "job_config":
        note = f"; {SEVERITY_PLACEHOLDER_NOTE}" if value == 0.0 else ""
        return f"{SEVERITY_SOURCE_CONFIG} ({value:+.2f} logits; positive means a harsh judge{note})"
    return f"{SEVERITY_SOURCE_ENTERED} ({value:+.2f} logits; positive means a harsh judge)"


def judges_block(judges: list, severities: Mapping[str, float], source: str = "entered", level=None) -> list:
    if source not in SEVERITY_SOURCES:
        raise C.AimResultInvalid(f"unknown severity source {source!r}")
    return [{"id": j, "provider": FAKE_PROVIDER, "severity_source": _severity_source(severities[j], source, j, level)}
            for j in judges]


def block_from_release(ok: dict, *, severities: Mapping[str, float], calibration_version: str,
                       key: Optional[str], severity_source: str = "entered", severity_level=None) -> dict:
    return {"measure": float(ok["theta"]), "se": float(ok["se"]), "level": f"L{int(ok['level_order'])}",
            "level_status_word": ok.get("band_label"), "gates": gates_from_release(ok),
            "judges": judges_block(list(ok.get("judges") or []), severities, severity_source, severity_level),
            "calibration_version": calibration_version, "row_key": key, "trial_label": TRIAL_LABEL, "error": None}


def error_block(exc: BaseException, *, calibration_version: Optional[str] = None, key: Optional[str] = None) -> dict:
    return {"measure": None, "se": None, "level": None, "level_status_word": None,
            "gates": [{"name": g, "status": "not_reported", "detail": None} for g in GATE_NAMES], "judges": [],
            "calibration_version": calibration_version, "row_key": key, "trial_label": TRIAL_LABEL,
            "error": {"type": type(exc).__name__, "message": str(exc)}}


# ------------------------------------------------------------------------------------------------- waypoint reward
def waypoint_reward(level_order: int, waypoint: Optional[str], ladder_levels) -> int:
    """Harbor reward at a waypoint L_X: 1 when the cut-mapping level of the measure is L_X or higher, else 0.
    LOCATION ONLY: the release's confidence test at a level (the ladder) is held (ladder.py, require_results_released), so this is
    not a confident decision and the level_claim gate says NOT REPORTED. A waypoint the release makes no claim at
    (outside cut_se.LADDER_LEVELS) or no waypoint at all is undecided: an error, never 0."""
    if not waypoint:
        raise C.AimUndecided("no waypoint configured (verifier kwarg waypoint, e.g. L10)")
    x = C._order(waypoint)
    if x not in set(int(v) for v in ladder_levels):
        raise C.AimUndecided(f"waypoint L{x} is not one of the release's standard-setting levels "
                             f"{', '.join('L%d' % v for v in ladder_levels)} (aim/deploy/cut_se.py LADDER_LEVELS): undecided, "
                             f"an error, never 0")
    return 1 if int(level_order) >= x else 0


# ------------------------------------------------------------------------------------------------- row store
def state_dir(environ: Optional[Mapping] = None) -> Path:
    env = os.environ if environ is None else environ
    from aim_harbor import paths
    return Path(env.get(STATE_ENV) or (paths.WORK_DIR / "aim-release-state"))


def _row_path(store: Path, key: str) -> Path:
    return Path(store) / "release_rows" / f"{C.row_key_sha(key)}.json"


def _input_sha(ratings: list, severities: Mapping[str, float]) -> str:
    return hashlib.sha256(json.dumps({"ratings": ratings, "severities": dict(sorted(severities.items()))},
                                     sort_keys=True).encode()).hexdigest()


ROW_FIELDS = ("theta", "se", "method", "level_order", "band_label", "zone", "judges", "files")


def score_row(*, key: str, ratings: list, severities: Mapping[str, float], store: Path,
              timeout_s: float = 120.0, check=None) -> dict:
    """One row per row key. The first verify stores the release's answer (create-only, O_EXCL). A later verify of the
    same row (a regrade, a regrade of a regrade) scores again and must get the identical answer from the same inputs;
    it never writes a second row. -> {"ok": answer, "reused": bool}.
    check(ok): run on the release's answer BEFORE any row is compared or written; if it raises, nothing is stored
    (a trial that errors after scoring, e.g. an undecided waypoint, leaves no row behind)."""
    isha = _input_sha(ratings, severities)
    p = _row_path(store, key)
    ok = run_release(ratings, severities, timeout_s=timeout_s)
    if check is not None:
        check(ok)
    mine = {k: ok.get(k) for k in ROW_FIELDS}
    if p.is_file():
        have = json.loads(p.read_text())
        if have.get("row_key") != key:
            raise C.AimResultInvalid(f"row store entry {p.name} does not name this row")
        if have.get("input_sha256") != isha:
            raise C.AimResultInvalid("this row was scored from other ratings or severities; refusing to mix them")
        if have.get("result") != mine:
            raise C.AimResultInvalid("the release scorer gave a different result for the same row and inputs")
        return {"ok": ok, "reused": True}
    p.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps({"row_key": key, "input_sha256": isha, "result": mine}, sort_keys=True) + "\n"
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:                     # a concurrent writer won: its entry must be the same
        have = json.loads(p.read_text())
        if have.get("input_sha256") != isha or have.get("result") != mine:
            raise C.AimResultInvalid("this row already holds another result") from None
        return {"ok": ok, "reused": True}
    with os.fdopen(fd, "w") as f:
        f.write(data)
    return {"ok": ok, "reused": False}


# ------------------------------------------------------------------------------------------------- one work product
def preflight(expected_calibration_version: Optional[str] = None, environ: Optional[Mapping] = None) -> dict:
    """Checks that run before a work product is read: live judges refused (no call made), both release data files
    present, and the calibration version equal to a pinned one when the job pins it. -> the file sha256 values.
    (The cut file's certification gate and the engine pins are checked by the release itself in the child.)"""
    refuse_live_judges(environ)
    shas = file_shas()
    cal = calibration_version(shas)
    if expected_calibration_version and cal != expected_calibration_version:
        raise C.AimPreflightError(f"CALIBRATION_MISMATCH: calibration {cal} differs from the pinned "
                                  f"{expected_calibration_version}")
    return shas


def score_work_product(data: bytes, *, key_for, severities: Optional[Mapping[str, float]] = None,
                       default_severity: Optional[float] = None, fixtures_dir: Optional[Path] = None,
                       expected_calibration_version: Optional[str] = None, environ: Optional[Mapping] = None,
                       timeout_s: float = 120.0, check=None, severity_source: str = "entered",
                       severity_level=None) -> dict:
    """The whole flow for one work product. key_for(calibration_version) -> row key. -> {"block", "ok", "reused",
    "fixture", "severities", "calibration_version", "key"}. Raises AimError subclasses (never returns a 0).

    severities: {judge: entered severity}; default_severity: one entered value used for every fake judge of this text
    (the UI's single field). One of them is required: the release has no default severity.
    check(ok): an extra caller check (the verifier's waypoint) run with the file check before the row is stored.
    severity_source: "entered" (a person at the form) or "job_config" (a Harbor job config's kwarg).
    severities == "published_table_r3" (severity_table.SOURCE_NAME): every fake judge of this text takes its
    full-precision severity from the scoring rows r3 of the published table at severity_level (L10 or L11); a judge or level the
    table has no row for is refused (NO_PUBLISHED_SEVERITY), never defaulted. The source then reads
    "published_table"."""
    shas = preflight(expected_calibration_version, environ)
    cal = calibration_version(shas)
    key = key_for(cal)
    if not data.strip():
        raise C.AimEmptyArtifact("the work product is empty")
    fx = fake_ratings(data, fixtures_dir)
    judges = list(dict.fromkeys(r[0] for r in fx["ratings"]))
    if is_published(severities):
        from aim_harbor import severity_table as ST
        if severity_level is None:
            raise C.AimPreflightError("NO_PUBLISHED_SEVERITY: the published table needs a level (L10 or L11)")
        sev = {j: caller_severity(v) for j, v in ST.severities_for(judges, severity_level).items()}
        severity_source = "published_table"
    elif severities is not None:
        sev = caller_severities(severities)
    elif default_severity is not None:
        v = caller_severity(default_severity)
        sev = {j: v for j in judges}
    else:
        raise C.AimPreflightError("SEVERITIES_UNSET: no judge severity was entered; this release publishes none "
                                  "and uses no default")
    def _check(answer: dict) -> None:
        if answer.get("files") != shas:
            raise C.AimPreflightError("RELEASE_FILES_CHANGED: the release loaded other step or cut files than the "
                                      "calibration version names")
        if check is not None:
            check(answer)

    out = score_row(key=key, ratings=fx["ratings"], severities=sev, store=state_dir(environ), timeout_s=timeout_s,
                    check=_check)
    ok = out["ok"]
    used = {j: sev[j] for j in ok.get("judges") or [] if j in sev}
    block = block_from_release(ok, severities=used, calibration_version=cal, key=key, severity_source=severity_source,
                               severity_level=severity_level)
    return {"block": block, "ok": ok, "reused": out["reused"], "fixture": {k: fx[k] for k in
            ("fixture_id", "task", "fixture_sha256")}, "severities": used, "calibration_version": cal, "key": key}


def is_published(value: Any) -> bool:
    """True when a severities value names the published table (severity_table.SOURCE_NAME)."""
    from aim_harbor import severity_table as ST
    return isinstance(value, str) and value.strip() == ST.SOURCE_NAME


def ui_row_key(data: bytes, severity, cal: str) -> str:
    """Mode 1 row key: the text, the ONE entered severity and the calibration version. The severity
    is in the key so the same text can be scored again at another entered value (its own row) instead of being
    refused as a mixed row; the same text at the same value still re-scores the same row and must match it."""
    tag = severity if isinstance(severity, str) else repr(float(severity))
    return f"ui:text:{hashlib.sha256(data).hexdigest()}|severity:{tag}|{cal}"


def score_text(text, scale_id: str = "mhc-l713", *, fixtures_dir: Optional[Path] = None, severity: Any = None,
               environ: Optional[Mapping] = None, key: Optional[str] = None, raise_errors: bool = False,
               severity_level=None, **_ignored) -> dict:
    """Mode 1 of the UI: one text, the fake judges, one entered severity for each of them. -> the 'aim'
    block of the result summary (errors come back as an error block with null numbers, or raise with raise_errors). scale_id is accepted for
    the UI's call signature; the release has one scale. severity has no default: a missing or blank value is refused
    with the form's sentence (the release has no default severity)."""
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    cal, k = None, key
    try:
        cal = calibration_version()
        refuse_live_judges(environ)              # live judges refused before the entered value is even read
        if is_published(severity):               # the published table's scoring rows r3
            from aim_harbor import severity_table as ST
            lv = ST.parse_level(severity_level)
            tag = f"{ST.SOURCE_NAME}:L{lv}"
            k = key or ui_row_key(data, tag, cal)
            out = score_work_product(data, key_for=lambda c: key or ui_row_key(data, tag, c),
                                     severities=ST.SOURCE_NAME, severity_level=lv, fixtures_dir=fixtures_dir,
                                     environ=environ)
            return out["block"]
        sev = caller_severity(severity)          # refused with SEVERITY_REFUSAL when missing, blank or out of range
        k = key or ui_row_key(data, sev, cal)
        out = score_work_product(data, key_for=lambda c: key or ui_row_key(data, sev, c), default_severity=sev,
                                 fixtures_dir=fixtures_dir, environ=environ)
        return out["block"]
    except C.AimError as e:
        if raise_errors:
            raise
        return error_block(e, calibration_version=cal, key=k)

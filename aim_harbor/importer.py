"""Track C: a Harbor job folder as xlnc.ingest.evidence.v1 rows. Standalone: it imports no AIM ingest code.

This module reads the job folder itself and checks every row with a small local validator that follows the
evidence.v1 rules exactly for the fields it emits. The rules are those of the xlnc.ingest.evidence.v1 schema, written
out here, not imported:

- schema id ``xlnc.ingest.evidence.v1`` and required fields performer_id, item_id, rater_id (non-blank strings) and
  raw_score (a finite number);
- score_scheme in (dichotomous, polytomous_k, rubric_mhc) and modality in (text, audio, image, video, multimodal);
- batch checks: one score_scheme per performer, and no (performer, item, rater, condition tags) cell with two different
  scores;
- row dict shape and field order (required, then scale_id, dimension_hint, score_scheme, response_ref, response_hash,
  modality, then condition_tags);
- report keys and wording (a mapping report with its summary, drop notes, and the row error text
  "row N, field 'f': msg"); ``ok`` is no errors and at least one row.

What it reads from a Harbor 0.28.0 job folder:
- ``<job>/result.json`` (job id) and ``<job>/config.json`` (detection);
- each ``<job>/<trial>/result.json`` through ``aim_harbor.sweep.read_trial``: the SAME status rule the sweep uses, so an
  errored trial is dropped here exactly as it is excluded from the sweep (a drop note names it; it is never a 0);
- ``<trial>/artifacts/manifest.json`` (harbor/models/trial/artifact_manifest.py:6-18): the first ``ok`` file artifact
  becomes ``response_ref`` and its sha256 ``response_hash``;
- ``<trial>/agent/trajectory.json`` (ATIF, harbor/models/trajectories/trajectory.py) when present: schema version and step
  count go into condition tags. The oracle writes no trajectory (harbor/agents/oracle.py:23), so tests use the synthetic
  fixture tests_harbor/fixtures/atif_trajectory.json, validated against Harbor's own model.

Its summary (kind ``import``) carries the same Track A Rasch measure as the sweep (aim_harbor/icat.py).

CLI:
    python -B -m aim_harbor.importer JOB_DIR [--evidence OUT.jsonl|OUT.csv] [--summary OUT.json] [--json]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import sys
from pathlib import Path
from typing import Any, Optional

from aim_harbor import summary, sweep

ADAPTER_NAME = "harbor"
NATIVE_FORMAT = "Harbor job folder (harbor 0.28.0: result.json, trial result.json, manifest, ATIF)"

# evidence.v1 vocabulary (see the module docstring)
SCHEMA_ID = "xlnc.ingest.evidence.v1"
REQUIRED_FIELDS = ("performer_id", "item_id", "rater_id", "raw_score")
SCORE_SCHEMES = ("dichotomous", "polytomous_k", "rubric_mhc")
MODALITIES = ("text", "audio", "image", "video", "multimodal")
OPTIONAL_FIELDS = ("scale_id", "dimension_hint", "score_scheme", "response_ref", "response_hash", "modality")


# ---------------------------------------------------------------------------------------------------------------------
# Local evidence.v1 validator (exactly the rules of the fields this importer emits)
# ---------------------------------------------------------------------------------------------------------------------

def row_error(row: Optional[int], field: Optional[str], message: str) -> str:
    """The evidence.v1 row error text: ``row N, field 'f': message`` or ``batch: message``."""
    loc = f"row {row}" if row is not None else "batch"
    if field:
        loc = f"{loc}, field '{field}'"
    return f"{loc}: {message}"


def _str_or_none(v: Any) -> Optional[str]:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def validate_row(raw: dict, row_num: int, errors: list[str]) -> Optional[dict]:
    """One canonical evidence.v1 row dict, or None when its identity or score is unusable (errors appended)."""
    ids = {f: _str_or_none(raw.get(f)) for f in ("performer_id", "item_id", "rater_id")}
    for f, v in ids.items():
        if v is None:
            errors.append(row_error(row_num, f, f"{f} is missing or blank; it is required"))
    score = raw.get("raw_score")
    fscore: Optional[float] = None
    if score is None or (isinstance(score, str) and not score.strip()):
        errors.append(row_error(row_num, "raw_score", "value is empty; expected a numeric score"))
    else:
        try:
            fscore = float(score)
        except (TypeError, ValueError):
            errors.append(row_error(row_num, "raw_score", f"{score!r} is not numeric; expected a scalar score"))
        else:
            if not math.isfinite(fscore):
                errors.append(row_error(row_num, "raw_score", f"{score!r} is not a finite number; NaN and Infinity "
                                                              "are not valid scores"))
                fscore = None
    if None in ids.values() or fscore is None:
        return None
    out: dict = {**ids, "raw_score": fscore}
    scheme = _str_or_none(raw.get("score_scheme"))
    if scheme is not None and scheme not in SCORE_SCHEMES:
        errors.append(row_error(row_num, "score_scheme", f"{scheme!r} is not a recognized scheme; expected one of "
                                                         f"{', '.join(SCORE_SCHEMES)}"))
        scheme = None
    modality = _str_or_none(raw.get("modality"))
    if modality is not None and modality not in MODALITIES:
        errors.append(row_error(row_num, "modality", f"{modality!r} is not a recognized modality; expected one of "
                                                     f"{', '.join(MODALITIES)}"))
        modality = None
    vals = {"scale_id": None, "dimension_hint": None, "score_scheme": scheme,
            "response_ref": _str_or_none(raw.get("response_ref")),
            "response_hash": _str_or_none(raw.get("response_hash")), "modality": modality}
    for f in OPTIONAL_FIELDS:
        if vals[f] is not None:
            out[f] = vals[f]
    tags = raw.get("condition_tags")
    if isinstance(tags, dict) and tags:
        out["condition_tags"] = {str(k): v for k, v in tags.items()}
    return out


def check_batch(rows: list[tuple[int, dict]], errors: list[str]) -> None:
    """One score_scheme per performer; no conflicting duplicate cell."""
    schemes: dict[str, dict[str, list[int]]] = {}
    for n, r in rows:
        if r.get("score_scheme"):
            schemes.setdefault(r["performer_id"], {}).setdefault(r["score_scheme"], []).append(n)
    for perf, by in schemes.items():
        if len(by) > 1:
            detail = "; ".join(f"{s} on row(s) {', '.join(str(x) for x in ns)}" for s, ns in sorted(by.items()))
            errors.append(row_error(None, "score_scheme", f"performer_id {perf} appears with two different "
                                                          f"score_scheme values ({detail}); a performer must use one "
                                                          "scheme"))
    seen: dict[tuple, tuple[float, int]] = {}
    for n, r in rows:
        tag_key = tuple(sorted((str(k), str(v)) for k, v in (r.get("condition_tags") or {}).items()))
        key = (r["performer_id"], r["item_id"], r["rater_id"], tag_key)
        if key in seen:
            prev, prow = seen[key]
            if prev != r["raw_score"]:
                errors.append(row_error(n, "raw_score", f"duplicate (performer {r['performer_id']}, item "
                                                        f"{r['item_id']}, rater {r['rater_id']}) with a different "
                                                        f"score ({prev} on row {prow} vs {r['raw_score']} here); "
                                                        "resolve the conflicting judgment"))
        else:
            seen[key] = (r["raw_score"], n)


def new_report(source_path) -> dict:
    return {"adapter": ADAPTER_NAME, "source_format": NATIVE_FORMAT, "source_path": str(source_path),
            "n_source_rows": 0, "n_mapped_rows": 0, "n_records": 0, "n_dropped": 0, "field_map": {}, "constants": {},
            "score_handling": {}, "warnings": [], "dropped": []}


def report_summary(rep: dict) -> str:
    lines = [f"{rep['adapter']}: read {rep['n_source_rows']} source row(s) from {rep['source_format']}, produced "
             f"{rep['n_records']} evidence record(s), dropped {rep['n_dropped']}."]
    if rep["field_map"]:
        lines.append("  mapped: " + ", ".join(f"{k} <- {v}" for k, v in rep["field_map"].items()))
    if rep["constants"]:
        lines.append("  constants: " + ", ".join(f"{k} = {v!r}" for k, v in rep["constants"].items()))
    lines += [f"  warning: {w}" for w in rep["warnings"]]
    lines += [f"  dropped {d['source_ref']}: {d['reason']}" for d in rep["dropped"][:10]]
    if rep["n_dropped"] > 10:
        lines.append(f"  ... and {rep['n_dropped'] - 10} more dropped")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------------------------------
# Reading a Harbor job folder
# ---------------------------------------------------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest_response(trial_dir: Path) -> tuple[str | None, str | None]:
    mpath = trial_dir / "artifacts" / "manifest.json"
    if not mpath.is_file():
        return None, None
    try:
        entries = json.loads(mpath.read_text(encoding="utf-8"))
    except ValueError:
        return None, None
    base = trial_dir.resolve()
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict):
            continue
        if e.get("type") == "file" and e.get("status") == "ok" and isinstance(e.get("destination"), str):
            dest = e["destination"]
            # Path traversal guard: a manifest entry may only name a regular file INSIDE this trial folder (no absolute
            # path, no "..", no symlink anywhere on the way), so no file outside the job is ever read or hashed.
            if not dest or Path(dest).is_absolute() or ".." in Path(dest).parts:
                continue
            f = trial_dir / dest
            parts = [trial_dir / Path(*Path(dest).parts[:i]) for i in range(1, len(Path(dest).parts) + 1)]
            if any(p.is_symlink() for p in parts):
                continue
            if f.is_file() and base in f.resolve().parents:
                return f"{trial_dir.name}/{dest}", _sha256(f)
    return None, None


def read_atif(trial_dir: Path) -> dict | None:
    """Light ATIF read (the importer runs without Harbor installed): schema version, step count, sha256."""
    p = Path(trial_dir) / "agent" / "trajectory.json"
    if not p.is_file():
        return None
    try:
        t = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return {"error": "trajectory.json is not valid JSON"}
    ver = t.get("schema_version") if isinstance(t, dict) else None
    steps = t.get("steps") if isinstance(t, dict) else None
    if not (isinstance(ver, str) and ver.startswith("ATIF-v") and isinstance(steps, list) and steps):
        return {"error": "trajectory.json is not an ATIF document (schema_version ATIF-v*, non-empty steps)"}
    return {"schema_version": ver, "n_steps": len(steps), "sha256": _sha256(p),
            "agent": (t.get("agent") or {}).get("name")}


def _is_job_dir(path: Path) -> bool:
    p = Path(path)
    return (p.is_dir() and (p / "result.json").is_file() and (p / "config.json").is_file()
            and any(d.is_dir() and (d / "result.json").is_file() for d in p.iterdir()))


def detect(path) -> float:
    return 0.95 if _is_job_dir(Path(path)) else 0.0


def _fail_closed(path, message: str) -> tuple[list[dict], list[str], dict]:
    return [], [row_error(None, None, message)], new_report(Path(path).resolve())


def map_job(path) -> tuple[list[dict], list[str], dict]:
    """(evidence.v1 rows, error strings, report dict) for one Harbor job folder. Never raises on bad job data."""
    job = Path(path)
    if not _is_job_dir(job):
        return _fail_closed(path, "not a Harbor job folder (needs result.json, config.json and trial folders with "
                                  "result.json)")
    report = new_report(job.resolve())  # absolute path in the report
    try:
        jres = json.loads((job / "result.json").read_text(encoding="utf-8"))
        report["constants"]["harbor_job_id"] = jres.get("id") if isinstance(jres, dict) else None
    except ValueError:
        return _fail_closed(path, "the job result.json is not valid JSON")
    report["constants"]["rater_id"] = sweep.RATER_ID
    report["constants"]["score_scheme"] = "dichotomous"
    report["field_map"].update({"performer_id": "config.agent.kwargs.performer | config.agent.name[:model]",
                                "item_id": "<task_name>/<reward key item__*>",
                                "raw_score": "verifier_result.rewards.item__*"})
    report["score_handling"]["errored_trials"] = "dropped (never scored 0); same rule as aim_harbor.sweep"
    candidates: list[tuple[int, dict]] = []
    dirs = sweep.trial_dirs(job)
    report["n_source_rows"] = len(dirs)
    n = 0
    for d in dirs:
        t = sweep.read_trial(d)
        if t["status"] != "scored":
            report["dropped"].append({"source_ref": t["trial"], "reason": f"errored trial excluded "
                                      f"({t['error']['type']}: {t['error']['message'][:200]})"})
            continue
        ref, digest = _manifest_response(d)
        atif = read_atif(d)
        tags: dict = {"harbor_trial": t["trial"], "harbor_task": t["task"]}
        if atif and "error" in atif:
            report["warnings"].append(f"{t['trial']}: {atif['error']}")
        elif atif:
            tags.update({"atif_schema_version": atif["schema_version"], "atif_steps": atif["n_steps"],
                         "atif_sha256": atif["sha256"]})
        for item, score in sorted(t["items"].items()):
            n += 1
            row = {"performer_id": t["performer"], "item_id": item, "rater_id": sweep.RATER_ID, "raw_score": score,
                   "score_scheme": "dichotomous", "modality": "text", "condition_tags": dict(tags)}
            if ref:
                row["response_ref"] = ref
                row["response_hash"] = digest
            candidates.append((n, row))
    errors: list[str] = []
    checked = []
    for num, raw in candidates:
        r = validate_row(raw, num, errors)
        if r is not None:
            checked.append((num, r))
    check_batch(checked, errors)
    report["n_mapped_rows"] = len(candidates)
    report["n_records"] = len(checked)
    report["n_dropped"] = len(report["dropped"])
    return [r for _n, r in checked], errors, report


def result_payload(rows: list[dict], errors: list[str], report: dict, job_dir) -> dict:
    trials = sweep.read_job(Path(job_dir)) if _is_job_dir(Path(job_dir)) else []
    core = [(r["performer_id"], r["item_id"], r["rater_id"], int(r["raw_score"])) for r in rows]
    rasch = (sweep.rasch_from_rows(core, [t["performer"] for t in trials], sweep.item_levels(Path(job_dir), trials))
             if trials else None)
    s = summary.build_summary(kind="import", source="live", job_dir=str(Path(job_dir).resolve()), trials=trials,
                              rasch=rasch, aim=None)
    return {"ok": not errors and bool(rows), "adapter": ADAPTER_NAME, "schema": SCHEMA_ID, "report": report,
            "errors": list(errors), "rows": rows, "summary": s}


def import_job(job_dir, *, timeout: float | None = None) -> dict:
    """Import a Harbor job folder in-process (``timeout`` is accepted for older callers and unused).

    Returns {"ok", "adapter", "schema", "report", "errors", "rows" (evidence.v1 dicts), "summary" (kind "import")}."""
    rows, errors, report = map_job(job_dir)
    return result_payload(rows, errors, report, job_dir)


def evidence_jsonl_text(rows: list[dict]) -> str:
    return "".join(json.dumps(r) + "\n" for r in rows)


def evidence_csv_text(rows: list[dict]) -> str:
    """CSV with condition tags flattened to ``condition_<key>`` columns, the evidence.v1 CSV layout."""
    base_cols = list(REQUIRED_FIELDS) + list(OPTIONAL_FIELDS)
    cond: list[str] = []
    for r in rows:
        for k in (r.get("condition_tags") or {}):
            if k not in cond:
                cond.append(k)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=base_cols + [f"condition_{k}" for k in cond], extrasaction="ignore")
    w.writeheader()
    for r in rows:
        flat = {k: r.get(k, "") for k in base_cols}
        tags = r.get("condition_tags") or {}
        flat.update({f"condition_{k}": tags.get(k, "") for k in cond})
        w.writerow(flat)
    return buf.getvalue()


def write_evidence(rows: list[dict], path) -> Path:
    p = Path(path)
    text = evidence_jsonl_text(rows) if p.suffix.lower() in (".jsonl", ".ndjson") else evidence_csv_text(rows)
    p.write_text(text, encoding="utf-8")
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Import a Harbor job folder as xlnc.ingest.evidence.v1 rows.")
    ap.add_argument("job_dir")
    ap.add_argument("--evidence", help="write evidence.v1 rows here (.jsonl or .csv)")
    ap.add_argument("--summary", help="write the aim_harbor.summary.v1 JSON (kind import) here")
    ap.add_argument("--json", action="store_true", help="print the full payload as JSON on stdout")
    args = ap.parse_args(argv)
    payload = import_job(args.job_dir)
    if args.evidence and payload["ok"]:          # a refused import writes no evidence
        write_evidence(payload["rows"], args.evidence)
    if args.summary:
        Path(args.summary).parent.mkdir(parents=True, exist_ok=True)
        doc = payload["summary"] if payload["ok"] else {"error": summary.error_obj(
            "ImportFailed", "; ".join(payload["errors"]) or "the importer refused the job folder")}
        Path(args.summary).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload))
    else:
        print(report_summary(payload["report"]))
        if not payload["ok"]:
            print("\n".join(payload["errors"]) or "No validation errors.")
    return 0 if payload["ok"] else 1


def import_harbor_run(job_dir, *, timeout: float | None = None) -> dict:
    """UI entry point: import a Harbor job folder and return its ``kind: import`` summary.

    A failed import is returned as an error object (never an empty or zero summary)."""
    payload = import_job(job_dir, timeout=timeout)
    if not payload.get("ok"):
        return {"error": summary.error_obj("ImportFailed", "; ".join(payload.get("errors") or [])
                                           or "the importer refused the job folder")}
    return payload["summary"]


if __name__ == "__main__":
    sys.exit(main())

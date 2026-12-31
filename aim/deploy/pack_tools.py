"""Calibration pack tools: verify, diff, ingest, replay and the guarded severity update. Standard library only, except
that the pack order check and the replay score orders, which need numpy as the scorer does.

Every function takes the repository root to work in (the root of this tree when it is None). Nothing here makes a
network call, reads a key, reads the clock or spends anything. The functions that write (ingest, record_replay and
build_update) write only inside the root they are given, and ingest puts every file it changed back as it was when a
check after the write fails.

The severity update is the normal-normal update of one seat (identity x level), with the seat of the prior pack as
the prior and a new estimate on the same linked frame as the data:
    precision = a0 / se0**2 + 1 / se1**2
    severity  = (a0 * b0 / se0**2 + b1 / se1**2) / precision
    se        = 1 / sqrt(precision)
with these guards: (1) when |b1 - b0| is at or above the drift limit (0.5 logit) the seat is not pooled but replaced by
the new estimate, and the manifest records it; (2) a0, the weight of the prior, is in (0, 1] and is recorded; (3) the
new estimates must name the prior pack's step file sha256 and release label, else FRAME_MISMATCH; (4) step values are
never updated here, so a FIXED_ROW seat (whose severity is the mean of its steps) is refused, FIXED_ROW_NOT_UPDATED;
(5) when the estimates carry MCpk values, the order of each level is computed again under the tie rule and checked by
verify.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Optional, Sequence

from aim.deploy import pack_index as PI
from aim.deploy import seat_data as sd

ESTIMATES_SCHEMA = "aim.deploy.seat_estimates.v1"
REPLAY_SCHEMA = "aim.deploy.seat_replay.v1"
REPLAY_DIR = "tests/replay"
CHANGELOG_FILE = "packs/CHANGELOG.md"
CHANGELOG_HEAD = ("# Calibration pack changelog\n\nNewest first. One section for each pack that packs/INDEX.json "
                  "lists; each pack's MANIFEST.json holds the same lines under \"changelog\".\n")
DRIFT_LIMIT_LOGIT = 0.5
SUMS_NAME = "SHA256SUMS"
TABLE_NAME = "PUBLISHED_SEVERITY_TABLE.json"
PACK_NAME = "PACK.json"
ROUTES_NAME = "ROUTES_HOSTED.json"
TOL = 1e-9
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_PRIVATE = re.compile(r"(^/|[A-Za-z]:\\|\$|\bUSD\b|~/)")


class PackToolError(ValueError):
    """A refusal of a pack tool: code, then one sentence."""

    def __init__(self, code: str, text: str):
        self.code = code
        self.text = text
        super().__init__(code + ": " + text)


def _root(root) -> Path:
    return sd.repo_root() if root is None else Path(root)


def dumps(doc) -> str:
    """The one JSON form every file the tools write has: indent 1, ASCII, a newline at the end."""
    return json.dumps(doc, indent=1, ensure_ascii=True, allow_nan=False) + "\n"


def _chain_error(e: PI.PackChainError) -> PackToolError:
    return PackToolError(e.code, str(e.file))


def _load(root: Path, pack_id: str):
    try:
        return sd.load_seat_data(root, pack_id=pack_id)
    except sd.SeatDataRefused as e:
        raise PackToolError(e.code, e.message) from None


# ------------------------------------------------------------------------------------------------ the severity update

def posterior(b0: float, se0: float, b1: float, se1: float, *, a0: float = 1.0,
              drift_limit: float = DRIFT_LIMIT_LOGIT) -> dict:
    """{severity, se, method} of one seat. method is "pooled" or "replaced" (guard 1). Raises PackToolError for a value
    that is not finite or a standard error that is not positive, and for a0 outside (0, 1] (guard 2)."""
    for x in (b0, se0, b1, se1, a0):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            raise PackToolError("ESTIMATE_INVALID", "a severity, a standard error or a0 is not a finite number.")
    if se0 <= 0 or se1 <= 0:
        raise PackToolError("ESTIMATE_INVALID", "a standard error is not above zero.")
    if not (0.0 < a0 <= 1.0):
        raise PackToolError("PRIOR_WEIGHT_INVALID", "a0 must be above 0 and at most 1.")
    if abs(b1 - b0) >= drift_limit:
        return {"severity": float(b1), "se": float(se1), "method": "replaced"}
    w0, w1 = a0 / (se0 * se0), 1.0 / (se1 * se1)
    precision = w0 + w1
    return {"severity": (w0 * b0 + w1 * b1) / precision, "se": 1.0 / math.sqrt(precision), "method": "pooled"}


def _utc_z(instant: str) -> str:
    when = datetime.fromisoformat(instant.replace("Z", "+00:00"))
    if when.tzinfo is None:
        raise PackToolError("ARGUMENT_INVALID", "an instant needs a zone.")
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class _S:
    """A seat as expected_order reads it."""

    def __init__(self, identity, mcpk, mcpk_se):
        self.identity, self.mcpk, self.mcpk_se = identity, mcpk, mcpk_se


def _expected_order(members):
    from aim.deploy import seat_pack_check as SPC
    return SPC.expected_order(members)


def _rank_rows(rows: list, levels) -> None:
    """rank_within_order and rank_after_hosting_cutoffs of every seatable row, from MCpk under the tie rule."""
    for level in levels:
        recs = [r for r in rows if r["seatable"] and r["order"] == level]
        order = _expected_order([_S(r["identity"], r["mcpk"], r["mcpk_se"]) for r in recs])
        by_id = {r["identity"]: r for r in recs}
        n_open = 0
        for rank, (identity, _group) in enumerate(order, 1):
            r = by_id[identity]
            r["rank_within_order"] = rank
            if r["not_pickable_after"] is None:
                n_open += 1
                r["rank_after_hosting_cutoffs"] = n_open
            else:
                r["rank_after_hosting_cutoffs"] = None


def _pack_order(pack: dict, rows: list, levels) -> None:
    """The judge pool, tie groups, pool positions and MCpk numbers of the pack, from the rows."""
    judges = {j["id"]: j for j in pack["judges"]}
    for level in levels:
        k = str(level)
        recs = [r for r in rows if r["seatable"] and r["order"] == level]
        order = _expected_order([_S(r["identity"], r["mcpk"], r["mcpk_se"]) for r in recs])
        pack["judge_pool"][k] = [identity for identity, _g in order]
        by_id = {r["identity"]: r for r in recs}
        for position, (identity, group) in enumerate(order, 1):
            cell = judges[identity]["levels"][k]
            r = by_id[identity]
            cell.update({"pool_position": position, "tie_group": group, "mcpk": r["mcpk"], "mcpk_se": r["mcpk_se"],
                         "seat_scoring": r["seat_scoring"]})


def _read_json(path: Path, code: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        raise PackToolError(code, "%s cannot be read as JSON." % Path(path).name) from None


def _parse_retire(text: str) -> tuple:
    identity, sep, instant = text.rpartition("@")
    if not sep or not identity:
        raise PackToolError("ARGUMENT_INVALID", "--retire takes IDENTITY@ISO_INSTANT.")
    # an identity can itself end in @YYYY-MM-DD; the instant is what follows the last @ and must carry a time
    if "T" not in instant:
        raise PackToolError("ARGUMENT_INVALID", "--retire takes IDENTITY@ISO_INSTANT, with a time and a zone.")
    try:
        _utc_z(instant)
    except ValueError:
        raise PackToolError("ARGUMENT_INVALID", "--retire takes IDENTITY@ISO_INSTANT, with a time and a zone.") \
            from None
    return identity, instant


def build_update(root, *, prior: str, pack_id: str, label: str, created: str, estimates_path=None,
                 a0: float = 1.0, retire: Sequence[str] = (), deprecate: Sequence[str] = (),
                 reason: str = "", out=None) -> dict:
    """Write a candidate pack folder derived from the prior pack: a new release of the table with updated seats, the
    pack file and routes file to match, and a MANIFEST.json whose file sha256 values ingest fills in. Returns a
    summary. Nothing is added to packs/INDEX.json here; run ingest on the folder."""
    root = _root(root)
    if not PI.PACK_ID.match(pack_id or ""):
        raise PackToolError("ARGUMENT_INVALID", "--pack-id must be lower case letters, digits, '.', '_' or '-'.")
    if not isinstance(label, str) or not label.strip() or _PRIVATE.search(label):
        raise PackToolError("ARGUMENT_INVALID", "--label must be a plain release label.")
    if not _DATE.match(created or ""):
        raise PackToolError("ARGUMENT_INVALID", "--created must be a date, YYYY-MM-DD.")
    if not estimates_path and not retire and not deprecate:
        raise PackToolError("ARGUMENT_INVALID", "give --new-estimates, --retire or --deprecate.")
    if reason and _PRIVATE.search(reason):
        raise PackToolError("ARGUMENT_INVALID", "--reason must be plain text.")
    try:
        index, _entry, manifest, _msha = PI.load_chain(root, prior)
    except PI.PackChainError as e:
        raise _chain_error(e) from None
    if any(e["pack_id"] == pack_id for e in index["packs"]):
        raise PackToolError("PACK_EXISTS", "%s is already in packs/INDEX.json." % pack_id)
    data = _load(root, prior)
    out_dir = (root / "packs" / pack_id) if out is None else Path(out)
    if out_dir.exists():
        raise PackToolError("ARGUMENT_INVALID", "the output folder already exists.")
    files = manifest["files"]
    table = json.loads(PI.read_pack_file(root, manifest, "table").decode("utf-8"))
    pack = json.loads(PI.read_pack_file(root, manifest, "pack").decode("utf-8")) if "pack" in files else None
    routes = json.loads(PI.read_pack_file(root, manifest, "routes").decode("utf-8")) if "routes" in files else None
    releases = table["calibrations"]["releases"]
    old = [r for r in releases if r.get("release_no") == manifest["release_no"]][0]
    new = copy.deepcopy(old)
    new_no = max(r["release_no"] for r in releases) + 1
    rows = new["rows"]
    by_key = {(r["identity"], r["order"]): r for r in rows if r["seatable"]}
    changelog = []
    bayes = None
    methods = []
    if estimates_path:
        est = _read_json(estimates_path, "ESTIMATES_INVALID")
        if not isinstance(est, dict) or est.get("schema") != ESTIMATES_SCHEMA or not isinstance(est.get("estimates"), list):
            raise PackToolError("ESTIMATES_INVALID", "the estimates file is not %s." % ESTIMATES_SCHEMA)
        frame = est.get("frame") or {}
        if frame.get("step_values_sha256") != data.step_values_sha256 or frame.get("release_label") != data.release_label:
            raise PackToolError("FRAME_MISMATCH", "the estimates are not on the linked frame of %s (step file sha256 "
                                "%s, release %s); they cannot be pooled with it." % (prior, data.step_values_sha256[:16],
                                                                                    data.release_label))
        seats_out, seen = [], set()
        for e in est["estimates"]:
            try:
                key = (e["identity"], e["level"])
                b1, se1 = e["severity"], e["se"]
            except (KeyError, TypeError):
                raise PackToolError("ESTIMATES_INVALID", "each estimate needs identity, level, severity and se.") \
                    from None
            if key in seen:
                raise PackToolError("ESTIMATES_INVALID", "%s at L%s is given twice." % key)
            seen.add(key)
            seat = data.seats.get(key)
            if seat is None or key not in by_key:
                raise PackToolError("ESTIMATES_INVALID", "%s has no seat at L%s in %s." % (key[0], key[1], prior))
            if seat.role == "FIXED_ROW":
                raise PackToolError("FIXED_ROW_NOT_UPDATED", "%s at L%s is a FIXED_ROW seat: its severity is the mean "
                                    "of its step values, and step values are not updated here." % key)
            if seat.severity_se is None:
                raise PackToolError("ESTIMATES_INVALID", "%s at L%s has no seat standard error to pool with." % key)
            post = posterior(seat.severity, seat.severity_se, b1, se1, a0=a0)
            r = by_key[key]
            r["severity_logit"] = post["severity"]
            r["cal_2027_01_estimate_logit"] = post["severity"]
            r["severity_se_logit"] = post["se"]
            if "mcpk" in e or "mcpk_se" in e:
                m, mse = e.get("mcpk"), e.get("mcpk_se")
                if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
                           for x in (m, mse)) or mse <= 0:
                    raise PackToolError("ESTIMATES_INVALID", "mcpk and mcpk_se must be finite, mcpk_se above zero.")
                r["mcpk"], r["mcpk_se"] = float(m), float(mse)
            methods.append(post["method"])
            seats_out.append({"identity": key[0], "level": key[1], "method": post["method"],
                              "prior_severity": seat.severity, "prior_se": seat.severity_se,
                              "data_severity": float(b1), "data_se": float(se1),
                              "severity": post["severity"], "se": post["se"]})
        if not seats_out:
            raise PackToolError("ESTIMATES_INVALID", "the estimates file names no seat.")
        bayes = {"a0": float(a0), "drift_limit_logit": DRIFT_LIMIT_LOGIT,
                 "frame": {"step_values_sha256": data.step_values_sha256, "release_label": data.release_label},
                 "seats": seats_out}
        n_pool = methods.count("pooled")
        changelog.append("Severity update of %d seats on the %s frame (a0 %s): %d pooled, %d replaced because the new "
                         "estimate moved %s logit or more." % (len(seats_out), data.release_label, repr(float(a0)),
                                                              n_pool, len(methods) - n_pool, DRIFT_LIMIT_LOGIT))
    status = [dict(s) for s in manifest["seat_status"]]
    marked = {s["identity"] for s in status}
    for text in retire:
        identity, instant = _parse_retire(text)
        levels = sorted(lv for (i, lv) in data.seats if i == identity)
        if not levels or identity in marked:
            raise PackToolError("ARGUMENT_INVALID", "%s is not an active judge of %s." % (identity, prior))
        # the seat is not pickable from the earlier of its published cutoff and the retirement
        cutoff = instant
        for r in rows:
            if r["identity"] == identity and r["seatable"] and r["not_pickable_after"] is not None \
                    and _utc_z(r["not_pickable_after"]) < _utc_z(cutoff):
                cutoff = r["not_pickable_after"]
        for r in rows:
            if r["identity"] == identity and r["seatable"]:
                r["not_pickable_after"] = cutoff
        if routes is not None:
            routes["routes"][identity]["removes_at"] = _utc_z(cutoff)
        status.append({"identity": identity, "levels": levels, "status": "retired", "effective": instant,
                       "reason": reason or "retired from the seats", "replaced_by": None})
        marked.add(identity)
        changelog.append("Retired %s at L%s from %s." % (identity, ", L".join(str(x) for x in levels), instant))
    for identity in deprecate:
        levels = sorted(lv for (i, lv) in data.seats if i == identity)
        if not levels or identity in marked:
            raise PackToolError("ARGUMENT_INVALID", "%s is not an active judge of %s." % (identity, prior))
        status.append({"identity": identity, "levels": levels, "status": "deprecated", "effective": None,
                       "reason": reason or "deprecated; a later pack may retire it", "replaced_by": None})
        marked.add(identity)
        changelog.append("Deprecated %s at L%s." % (identity, ", L".join(str(x) for x in levels)))
    _rank_rows(rows, data.levels)
    for r in rows:
        r["release_label"] = label
    new.update({"release_no": new_no, "release_id": pack_id, "release_label": label, "prior_release_no": old["release_no"]})
    if isinstance(new.get("release_label_text"), str):
        new["release_label_text"] = new["release_label_text"].replace(old["release_label"], label)
    summary = new.get("summary")
    if isinstance(summary, dict):
        summary.update({"release_id": pack_id, "release_label": label, "prior_release_no": old["release_no"],
                        "n_entries": len(rows), "n_seatable": sum(1 for r in rows if r["seatable"]),
                        "n_seat_scored": sum(1 for r in rows if r["seat_scoring"] == "SCORED"),
                        "n_seat_refused": sum(1 for r in rows if r["seat_scoring"] == "REFUSED"),
                        "leaving_admitted": sum(1 for r in rows if r["seatable"] and r["not_pickable_after"])})
    releases.append(new)
    out_dir.mkdir(parents=True)
    rel_dir = "packs/" + pack_id
    table_text = dumps(table)
    (out_dir / TABLE_NAME).write_text(table_text, encoding="utf-8")
    new_files = {"step_values": dict(files["step_values"]),
                 "table": {"path": rel_dir + "/" + TABLE_NAME, "sha256": PI.sha256_bytes(table_text.encode("utf-8")),
                           "schema": table["schema"], "release_no": new_no}}
    if pack is not None:
        pack["pins"]["published_table_sha256"] = new_files["table"]["sha256"]
        pack["calibration"] = pack_id
        for key in ("labels", "scope", "vintage"):
            if isinstance(pack.get(key), str):
                pack[key] = pack[key].replace(old["release_label"], label)
        _pack_order(pack, rows, data.levels)
        text = dumps(pack)
        (out_dir / PACK_NAME).write_text(text, encoding="utf-8")
        new_files["pack"] = {"path": rel_dir + "/" + PACK_NAME, "sha256": PI.sha256_bytes(text.encode("utf-8"))}
    if routes is not None:
        text = dumps(routes)
        (out_dir / ROUTES_NAME).write_text(text, encoding="utf-8")
        new_files["routes"] = {"path": rel_dir + "/" + ROUTES_NAME, "sha256": PI.sha256_bytes(text.encode("utf-8"))}
    if not changelog:
        changelog.append("Derived from %s." % prior)
    method = ("refit" if methods and all(m == "replaced" for m in methods)
              else "bayes_severity_update" if methods else "retire_only")
    seatable = [r for r in rows if r["seatable"]]
    draft = {
        "schema": PI.MANIFEST_SCHEMA,
        "pack_id": pack_id,
        "kind": "seat",
        "release_label": label,
        "release_no": new_no,
        "created": created,
        "parent_pack_id": prior,
        "update_method": method,
        "levels": list(data.levels),
        "expected": {"n_entries": len(rows), "n_seatable": len(seatable),
                     "n_scored": sum(1 for r in rows if r["seat_scoring"] == "SCORED"),
                     "n_refused": sum(1 for r in rows if r["seat_scoring"] == "REFUSED"),
                     "n_identities": len({r["identity"] for r in seatable})},
        "files": new_files,
        "steps_from_allowed": list(manifest["steps_from_allowed"]),
        "seat_status": status,
        "bayes_update": bayes,
        "calibration_version_format": "2",
        "changelog": ["%s (release %d), derived from %s: %s" % (label, new_no, prior, changelog[0])] + changelog[1:],
        "single_family": manifest.get("single_family", True),
        "not_external_validity": manifest.get("not_external_validity", True),
        "unsigned": True,
        "not_a_credential": True,
    }
    (out_dir / PI.MANIFEST_NAME).write_text(dumps(draft), encoding="utf-8")
    return {"pack_id": pack_id, "folder": rel_dir, "update_method": method, "release_no": new_no,
            "seats_updated": len(methods), "retired": len(retire), "deprecated": len(deprecate)}


# ------------------------------------------------------------------------------------------------ verify and diff

def _hygiene(value, where="manifest") -> list:
    out = []
    if isinstance(value, str):
        if _PRIVATE.search(value):
            out.append("%s holds a path, a currency sign or a cost word" % where)
    elif isinstance(value, dict):
        for k, v in value.items():
            out += _hygiene(v, where)
    elif isinstance(value, list):
        for v in value:
            out += _hygiene(v, where)
    return out


def _changelog_sections(root: Path) -> list:
    try:
        text = (root / CHANGELOG_FILE).read_text(encoding="utf-8")
    except OSError:
        return []
    return [line[3:].split(" ")[0] for line in text.split("\n") if line.startswith("## ")]


def verify(root=None, pack_id: Optional[str] = None) -> dict:
    """{pack_id: [problems]} for one pack, or for every pack of the index when pack_id is None. An empty list is a
    pack that passes: its manifest matches the index, every file matches the manifest, its parent is in the index,
    the changelog has its section, a seat pack loads with its expected counts, and its pack file, routes file and
    table describe the same seats in MCpk order."""
    root = _root(root)
    try:
        index = PI.read_index(root)
    except PI.PackChainError as e:
        return {"index": ["%s: %s" % (e.code, e.file)]}
    ids = [e["pack_id"] for e in index["packs"]] if pack_id is None else [pack_id]
    sections = _changelog_sections(root)
    out = {}
    for pid in ids:
        problems = []
        try:
            entry = PI.index_entry(index, pid)
            manifest, _sha = PI.read_manifest(root, entry)
            PI.verify_all_files(root, manifest)
        except PI.PackChainError as e:
            out[pid] = ["%s: %s" % (e.code, e.file)]
            continue
        parent = manifest["parent_pack_id"]
        if parent is not None and parent not in [e["pack_id"] for e in index["packs"]]:
            problems.append("parent %s is not in the index" % parent)
        if pid not in sections:
            problems.append("%s has no section in %s" % (pid, CHANGELOG_FILE))
        problems += _hygiene(manifest)
        if manifest["kind"] == "seat":
            if manifest.get("single_family") is not True or manifest.get("not_external_validity") is not True:
                problems.append("the single-family label is not carried in the manifest")
            try:
                data = sd.load_seat_data(root, pack_id=pid)
            except sd.SeatDataRefused as e:
                out[pid] = problems + [e.message]
                continue
            problems += _check_pack_files(root, manifest, data)
        problems += _signature_problems(root, pid, manifest)
        out[pid] = problems
    return out


def _signature_problems(root: Path, pack_id: str, manifest: Mapping) -> list:
    """Invalid signatures are problems. Unsigned community packs and expired signed packs are not."""
    from aim.deploy.pack_signature import PackSignatureError, pack_status
    try:
        pack_status(root / "packs" / pack_id, manifest)
    except PackSignatureError as exc:
        return [exc.message]
    return []


def pack_commercial_status(root, pack_id: str) -> dict:
    """Status document of one pack, after the chain has been checked."""
    root = _root(root)
    from aim.deploy.pack_signature import pack_status
    entry = PI.index_entry(PI.read_index(root), pack_id)
    manifest, _sha = PI.read_manifest(root, entry)
    return pack_status(root / "packs" / pack_id, manifest)


def _check_pack_files(root: Path, manifest: Mapping, data) -> list:
    files = manifest["files"]
    if "pack" not in files or "routes" not in files:
        return []
    try:
        from aim.deploy import pool_wiring as PF
        from aim.deploy import seat_pack_check as SPC
    except ImportError:
        return ["the pack order check needs numpy"]
    try:
        pack = json.loads((root / files["pack"]["path"]).read_text(encoding="utf-8"))
        routes = PF.load_routes(root / files["routes"]["path"])
        SPC.check_pack(pack, routes, data)
    except SPC.SeatPackError as e:
        return [e.detail]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return ["the pack or routes file cannot be used: %s" % type(e).__name__]
    return []


def diff(root, a: str, b: str) -> dict:
    """Seats added, removed, retired or deprecated, and changed (severity, seat SE, MCpk, rank) from pack a to b."""
    root = _root(root)
    da, db = _load(root, a), _load(root, b)
    keys_a, keys_b = set(da.seats), set(db.seats)
    changed = []
    for key in sorted(keys_a & keys_b, key=lambda k: (k[1], k[0])):
        sa, sb = da.seats[key], db.seats[key]
        row = {"identity": key[0], "level": key[1]}
        if sa.severity != sb.severity:
            row.update(severity_a=sa.severity, severity_b=sb.severity, delta_severity=sb.severity - sa.severity)
        if sa.severity_se != sb.severity_se:
            row.update(se_a=sa.severity_se, se_b=sb.severity_se,
                       delta_se=None if None in (sa.severity_se, sb.severity_se) else sb.severity_se - sa.severity_se)
        if (sa.mcpk, sa.mcpk_se) != (sb.mcpk, sb.mcpk_se):
            row.update(mcpk_a=sa.mcpk, mcpk_b=sb.mcpk)
        if sa.rank_within_order != sb.rank_within_order:
            row.update(rank_a=sa.rank_within_order, rank_b=sb.rank_within_order)
        if sa.status != sb.status:
            row.update(status_a=sa.status, status_b=sb.status)
        if sa.not_pickable_after != sb.not_pickable_after:
            row.update(not_pickable_after_a=sa.not_pickable_after, not_pickable_after_b=sb.not_pickable_after)
        if len(row) > 2:
            changed.append(row)
    def cells(keys):
        return [{"identity": i, "level": lv} for i, lv in sorted(keys, key=lambda k: (k[1], k[0]))]
    return {"schema": "aim.deploy.seat_pack_diff.v1", "a": a, "b": b,
            "calibration_version_a": da.calibration_version, "calibration_version_b": db.calibration_version,
            "added": cells(keys_b - keys_a), "removed": cells(keys_a - keys_b),
            "retired": cells(k for k in keys_b if db.seats[k].status == "retired"
                             and (k not in da.seats or da.seats[k].status != "retired")),
            "deprecated": cells(k for k in keys_b if db.seats[k].status == "deprecated"
                                and (k not in da.seats or da.seats[k].status != "deprecated")),
            "changed": changed}


# ------------------------------------------------------------------------------------------------ replay

def _same(got, want, where, problems) -> None:
    """The comparison rule of the replay: floats within 1e-9 at any depth, everything else exactly."""
    if isinstance(want, bool) or want is None or isinstance(want, str):
        if got != want:
            problems.append(where)
    elif isinstance(want, float):
        if not isinstance(got, float) or abs(got - want) > TOL:
            problems.append(where)
    elif isinstance(want, int):
        if type(got) is not int or got != want:
            problems.append(where)
    elif isinstance(want, list):
        if not isinstance(got, list) or len(got) != len(want):
            problems.append(where)
            return
        for i, (g, w) in enumerate(zip(got, want)):
            _same(g, w, where + "/" + str(i), problems)
    elif isinstance(want, dict):
        if not isinstance(got, dict) or list(got) != list(want):
            problems.append(where)
            return
        for k in want:
            _same(got[k], want[k], where + "/" + k, problems)


def replay(root=None, pack_id: Optional[str] = None) -> dict:
    """{pack_id: [problems]}: each pair of the pack's replay file scored again with its own pack and compared with the
    stored result. A seat pack with no replay file is a problem."""
    from aim.deploy import seat_scoring as ss
    root = _root(root)
    index = PI.read_index(root)
    ids = [e["pack_id"] for e in index["packs"] if e["kind"] == "seat"] if pack_id is None else [pack_id]
    out = {}
    for pid in ids:
        entry = PI.index_entry(index, pid)
        if entry["replay"] is None:
            out[pid] = ["no replay file"]
            continue
        problems = []
        try:
            data = sd.load_seat_data(root, pack_id=pid)
        except sd.SeatDataRefused as e:
            out[pid] = [e.message]
            continue
        doc = _read_json(root / entry["replay"], "REPLAY_INVALID")
        if doc.get("schema") != REPLAY_SCHEMA or doc.get("calibration_version") != data.calibration_version \
                or doc.get("table_sha256") != data.table_sha256 \
                or doc.get("step_values_sha256") != data.step_values_sha256:
            problems.append("the replay file names another pack")
        for pair in doc.get("pairs", []):
            got = json.loads(ss.dumps_document(ss.score_order_document(pair["order_text"], data=data)))
            _same(got, pair["result"], pair["name"], problems)
        if not doc.get("pairs"):
            problems.append("the replay file has no pairs")
        out[pid] = problems
    return out


def record_replay(root, pack_id: str, source_pack_id: str) -> str:
    """Write tests/replay/<pack_id>.json: the orders of the source pack's replay file, scored with this pack. Returns
    its path relative to the root."""
    from aim.deploy import seat_scoring as ss
    root = _root(root)
    index = PI.read_index(root)
    src = PI.index_entry(index, source_pack_id)
    if src["replay"] is None:
        raise PackToolError("REPLAY_INVALID", "%s has no replay file to take the orders from." % source_pack_id)
    source = _read_json(root / src["replay"], "REPLAY_INVALID")
    data = _load(root, pack_id)
    pairs = [{"name": p["name"], "order_text": p["order_text"],
              "result": json.loads(ss.dumps_document(ss.score_order_document(p["order_text"], data=data)))}
             for p in source["pairs"]]
    doc = {"schema": REPLAY_SCHEMA, "table_sha256": data.table_sha256, "step_values_sha256": data.step_values_sha256,
           "calibration_version": data.calibration_version, "pairs": pairs}
    rel = REPLAY_DIR + "/" + pack_id + ".json"
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n",
                    encoding="utf-8")
    return rel


# ------------------------------------------------------------------------------------------------ ingest

def _changelog_section(manifest: Mapping) -> str:
    head = "## %s\n\n%s, release %s, created %s, parent %s, update method %s.\n\n" % (
        manifest["pack_id"], manifest["release_label"], manifest.get("release_no", "-"), manifest["created"],
        manifest["parent_pack_id"] or "none", manifest["update_method"])
    return head + "".join("- %s\n" % line for line in manifest["changelog"])


def changelog_text(manifests: Sequence[Mapping]) -> str:
    """The whole changelog for manifests given newest first."""
    return CHANGELOG_HEAD + "".join("\n" + _changelog_section(m) for m in manifests)


def ingest(root, folder, *, make_default: bool = False) -> dict:
    """Add the candidate pack in folder (packs/<pack_id>/ with a draft MANIFEST.json) to the index: fill in the file
    sha256 values, write MANIFEST.json and SHA256SUMS, add the changelog section and the index entry, record the
    pack's replay file from its parent's, then verify every pack and replay every seat pack. With make_default the new
    pack becomes the default and the old default is marked superseded. On any failure every file is put back."""
    root = _root(root)
    folder = Path(folder)
    if not folder.is_absolute():
        folder = root / folder
    draft = _read_json(folder / PI.MANIFEST_NAME, "MANIFEST_INVALID")
    pid = draft.get("pack_id") if isinstance(draft, dict) else None
    if not isinstance(pid, str) or not PI.PACK_ID.match(pid):
        raise PackToolError("MANIFEST_INVALID", "the draft manifest has no valid pack_id.")
    if folder.resolve() != (root / "packs" / pid).resolve():
        raise PackToolError("MANIFEST_INVALID", "a candidate pack must be in packs/%s/." % pid)
    index_path, log_path = root / PI.INDEX_FILE, root / CHANGELOG_FILE
    saved = {p: (p.read_bytes() if p.exists() else None)
             for p in (index_path, log_path, folder / PI.MANIFEST_NAME, folder / SUMS_NAME)}
    replay_rel = REPLAY_DIR + "/" + pid + ".json"
    saved[root / replay_rel] = (root / replay_rel).read_bytes() if (root / replay_rel).exists() else None
    try:
        return _ingest(root, folder, draft, pid, make_default, replay_rel)
    except Exception:
        for p, raw in saved.items():
            if raw is None:
                if p.exists():
                    p.unlink()
            else:
                p.write_bytes(raw)
        raise


def _ingest(root: Path, folder: Path, draft: dict, pid: str, make_default: bool, replay_rel: str) -> dict:
    index = PI.read_index(root)
    if any(e["pack_id"] == pid for e in index["packs"]):
        raise PackToolError("PACK_EXISTS", "%s is already in packs/INDEX.json." % pid)
    parent = draft.get("parent_pack_id")
    if parent is None or parent not in [e["pack_id"] for e in index["packs"]]:
        raise PackToolError("MANIFEST_INVALID", "the parent pack must be in packs/INDEX.json.")
    files = draft.get("files")
    if not isinstance(files, dict) or not files:
        raise PackToolError("MANIFEST_INVALID", "the draft manifest lists no files.")
    for f in files.values():
        if not isinstance(f, dict) or not PI.safe_rel(f.get("path")):
            raise PackToolError("MANIFEST_INVALID", "each file needs a relative path.")
        try:
            f["sha256"] = PI.sha256_bytes((root / f["path"]).read_bytes())
        except OSError:
            raise PackToolError("MANIFEST_INVALID", "%s is missing." % f["path"]) from None
    entry = {"pack_id": pid, "kind": draft.get("kind"), "manifest": "packs/%s/%s" % (pid, PI.MANIFEST_NAME),
             "manifest_sha256": "0" * 64, "status": "active", "replay": None}
    try:
        PI.check_manifest(draft, entry)
    except PI.PackChainError:
        raise PackToolError("MANIFEST_INVALID", "the draft manifest does not have the manifest form.") from None
    problems = _hygiene(draft)
    if problems:
        raise PackToolError("MANIFEST_INVALID", problems[0] + ".")
    text = dumps(draft)
    (folder / PI.MANIFEST_NAME).write_text(text, encoding="utf-8")
    entry["manifest_sha256"] = PI.sha256_bytes(text.encode("utf-8"))
    # the manifest and every file it lists, also those outside the folder, so that a signature of SHA256SUMS covers all
    sums = {Path(os.path.relpath(root / f["path"], root / "packs" / pid)).as_posix(): f["sha256"]
            for f in files.values()}
    sums[PI.MANIFEST_NAME] = entry["manifest_sha256"]
    (folder / SUMS_NAME).write_text("".join("%s  %s\n" % (sums[n], n) for n in sorted(sums)), encoding="utf-8")
    index["packs"].append(entry)
    _write_index(root, index)
    log = root / CHANGELOG_FILE
    old = log.read_text(encoding="utf-8") if log.exists() else CHANGELOG_HEAD
    head, sep, rest = old.partition("\n## ")
    section = _changelog_section(draft)
    log.write_text(head.rstrip("\n") + "\n\n" + section + (("\n## " + rest) if sep else ""), encoding="utf-8")
    first = verify(root, pid)
    if first[pid]:
        raise PackToolError("PACK_INVALID", "; ".join(first[pid]))
    if draft["kind"] == "seat":
        source = parent if PI.index_entry(index, parent)["kind"] == "seat" else index["default"]
        entry["replay"] = record_replay(root, pid, source)
        _write_index(root, index)
    if make_default:
        if draft["kind"] != "seat":
            raise PackToolError("ARGUMENT_INVALID", "only a seat pack can be the default.")
        for e in index["packs"]:
            if e["pack_id"] == index["default"]:
                e["status"] = "superseded"
        index["default"] = pid
        _write_index(root, index)
    problems = {k: v for k, v in verify(root).items() if v}
    problems.update({k: v for k, v in replay(root).items() if v})
    if problems:
        raise PackToolError("PACK_INVALID", json.dumps(problems, sort_keys=True))
    data = _load(root, pid) if draft["kind"] == "seat" else None
    return {"pack_id": pid, "manifest_sha256": entry["manifest_sha256"],
            "index_sha256": PI.sha256_bytes((root / PI.INDEX_FILE).read_bytes()),
            "calibration_version": None if data is None else data.calibration_version,
            "default": index["default"], "replay": entry["replay"]}


def _write_index(root: Path, index: Mapping) -> None:
    PI.check_index(index)
    (root / PI.INDEX_FILE).write_text(dumps(index), encoding="utf-8")


def set_status(root, pack_id: str, status: str) -> dict:
    """Mark a pack superseded or withdrawn (or active again) in the index. The default pack stays active."""
    root = _root(root)
    index = PI.read_index(root)
    entry = PI.index_entry(index, pack_id)
    if status not in PI.PACK_STATUSES:
        raise PackToolError("ARGUMENT_INVALID", "status must be one of " + ", ".join(PI.PACK_STATUSES) + ".")
    if pack_id == index["default"] and status != "active":
        raise PackToolError("ARGUMENT_INVALID", "the default pack stays active; make another pack the default first.")
    entry["status"] = status
    _write_index(root, index)
    return {"pack_id": pack_id, "status": status,
            "index_sha256": PI.sha256_bytes((root / PI.INDEX_FILE).read_bytes())}


__all__ = ["ESTIMATES_SCHEMA", "REPLAY_SCHEMA", "REPLAY_DIR", "CHANGELOG_FILE", "DRIFT_LIMIT_LOGIT", "PackToolError",
           "dumps", "posterior", "build_update", "verify", "diff", "replay", "record_replay", "changelog_text",
           "ingest", "set_status"]

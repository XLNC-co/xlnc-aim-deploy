# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Throwaway local-pack fixtures built from shipped r5. Keys stay in memory."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
from pathlib import Path

from aim.deploy import local_packs as LP
from aim.deploy import pack_tools as PT
from aim.deploy.pack_signature import generate_seed, public_key_from_seed, sign

TREE = Path(__file__).resolve().parents[1]
SRC = "cal_2027_01_b9offset_only_r5"
CHANGED = "clef-api"
ADDED = "test-new-public-judge"
KEY_ID = "throwaway-test-key"


def dumps(doc):
    return json.dumps(doc, indent=1, ensure_ascii=True) + "\n"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def new_seed():
    seed = generate_seed()
    return seed, public_key_from_seed(seed).hex()


def build_tree(root: Path, pack_id: str, mode: str, *, signed: bool, seed: bytes = None,
               min_app_version: str = "2.0.0", item_bank=None, key_id: str = KEY_ID,
               issued: str = "2026-12-29T00:00:00Z", until: str = "2027-03-29T00:00:00Z"):
    root = Path(root)
    pdir = root / "packs" / pack_id
    pdir.mkdir(parents=True)
    (root / "data").mkdir(exist_ok=True)
    manifest = json.loads((TREE / "packs" / SRC / "MANIFEST.json").read_text(encoding="utf-8"))
    step_src = TREE / manifest["files"]["step_values"]["path"]
    step_name = "step_values_" + pack_id + ".json"
    steps = json.loads(step_src.read_text(encoding="utf-8"))
    table = json.loads((TREE / "packs" / SRC / "PUBLISHED_SEVERITY_TABLE.json").read_text(encoding="utf-8"))
    pack = json.loads((TREE / "packs" / SRC / "PACK.json").read_text(encoding="utf-8"))
    routes = json.loads((TREE / "packs" / SRC / "ROUTES_HOSTED.json").read_text(encoding="utf-8"))
    rel = [row for row in table["calibrations"]["releases"] if row["release_no"] == manifest["release_no"]][0]
    rows = rel["rows"]
    if mode in ("recal", "both"):
        for row in rows:
            if row["identity"] == CHANGED and row["order"] == 10:
                row["severity_logit"] = row["severity_logit"] + 0.8
    if mode in ("add", "both"):
        template = "google-gemma-4-31b-it"
        steps["identities"][ADDED] = copy.deepcopy(steps["identities"][template])
        steps["identities"] = dict(sorted(steps["identities"].items()))
        row = copy.deepcopy([r for r in rows if (r["identity"], r["order"]) == (template, 10)][0])
        low = min(r["mcpk"] for r in rows if r["seatable"] and r["order"] == 10)
        row.update(identity=ADDED, mcpk=low - 0.5, mcpk_se=0.5, family_group="unknown", not_pickable_after=None,
                   severity_logit=-0.5, cal_2027_01_estimate_logit=-0.5, severity_se_logit=0.2)
        rows.append(row)
        PT._rank_rows(rows, (8, 9, 10, 11, 12))
        pack["judges"].append({"id": ADDED, "family": "unknown",
                               "levels": {"10": {"pool_position": 0, "tie_group": 0, "mcpk": 0.0, "mcpk_se": 0.0,
                                                 "seat_scoring": "SCORED"}}})
        rules = pack["pool_seating"]["seat_rules"]
        rules["pcm_frame_judges"] = sorted(rules["pcm_frame_judges"] + [ADDED])
        routes["routes"][ADDED] = {"provider": "hosted", "model_id": ADDED}
    (root / "data" / step_name).write_text(dumps(steps), encoding="utf-8")
    step_sha = sha(root / "data" / step_name)
    (pdir / "PUBLISHED_SEVERITY_TABLE.json").write_text(dumps(table), encoding="utf-8")
    table_sha = sha(pdir / "PUBLISHED_SEVERITY_TABLE.json")
    rules = pack["pool_seating"]["seat_rules"]
    rules["pcm_frame"] = "data/%s sha256 %s" % (step_name, step_sha)
    pack["pins"] = {"published_table_sha256": table_sha, "step_values_sha256": step_sha}
    PT._pack_order(pack, rows, (8, 9, 10, 11, 12))
    (pdir / "PACK.json").write_text(dumps(pack), encoding="utf-8")
    (pdir / "ROUTES_HOSTED.json").write_text(dumps(routes), encoding="utf-8")
    shutil.copy2(TREE / "packs" / SRC / "PROVENANCE.md", pdir / "PROVENANCE.md")
    seatable = [r for r in rows if r["seatable"]]
    expected = {"n_entries": len(rows), "n_seatable": len(seatable),
                "n_scored": sum(1 for r in rows if r["seat_scoring"] == "SCORED"),
                "n_refused": sum(1 for r in rows if r["seat_scoring"] == "REFUSED"),
                "n_identities": len(steps["identities"])}
    man = copy.deepcopy(manifest)
    man["pack_id"] = pack_id
    man["parent_pack_id"] = SRC
    man["created"] = "2026-12-29"
    man["release_label"] = "TEST ONLY " + pack_id
    man["changelog"] = ["Throwaway test pack"]
    man["expected"] = expected
    files = {}
    for key, meta in manifest["files"].items():
        if key == "step_values":
            new_rel = "data/" + step_name
        else:
            new_rel = "packs/%s/%s" % (pack_id, Path(meta["path"]).name)
        files[key] = dict(meta, path=new_rel, sha256=sha(root / new_rel))
    man["files"] = files
    (pdir / "MANIFEST.json").write_text(dumps(man), encoding="utf-8")
    scale = {"schema": LP.SCALE_SCHEMA, "pack_id": pack_id, "scale_id": "mhc",
             "scale_name": "Model of Hierarchical Complexity (MHC)", "calibration_label": man["release_label"],
             "calibration_revision": str(man["release_no"]), "supersedes": [SRC], "levels": man["levels"],
             "engine": "seat_v1", "publisher": "XLNC" if signed else "Test publisher",
             "min_app_version": min_app_version}
    if item_bank is not None:
        scale["item_bank"] = item_bank
    (pdir / "SCALE.json").write_text(dumps(scale), encoding="utf-8")
    return seal(root, pack_id, seed=seed if signed else None, key_id=key_id, issued=issued, until=until)


def seal(root: Path, pack_id: str, *, seed: bytes = None, key_id: str = KEY_ID,
         issued: str = "2026-12-29T00:00:00Z", until: str = "2027-03-29T00:00:00Z"):
    """Make the hashes of the tree agree with its files, and sign it when a seed is given."""
    root = Path(root)
    pdir = root / "packs" / pack_id
    man = json.loads((pdir / "MANIFEST.json").read_text(encoding="utf-8"))
    for entry in man["files"].values():
        entry["sha256"] = sha(root / entry["path"])
    (pdir / "MANIFEST.json").write_text(dumps(man), encoding="utf-8")
    sums = LP.canonical_signed_sums(root, pack_id)
    (pdir / "SHA256SUMS").write_bytes(sums)
    if seed is not None:
        digest = hashlib.sha256(sums).hexdigest()
        (pdir / "SIGNATURE.json").write_text(dumps({
            "signature_ed25519": sign(seed, digest.encode("ascii")).hex(), "key_id": key_id,
            "issued_at_utc": issued, "valid_until_utc": until,
            "tier": "commercial", "signed_sha256": digest}), encoding="utf-8")
    return root

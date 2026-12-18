#!/usr/bin/env python3
"""Derive the frozen Oct 25 calibration pack (levels 8 to 12) from its pinned inputs. Offline; standard library only.

  python3 -B derive_rc_frozen_cut.py --source FILE --use-labels FILE --severity-export FILE --cuts-source FILE --out-dir DIR
                                     --pool FILE [--seating-data FILE]
                                     [--real-cuts FILE --cert-r1-sums FILE --cert-r2-sums FILE --params-ho1 FILE]

Writes three files into DIR: RC_FROZEN_20261025_L8L12.json, PROVENANCE.md and SHA256SUMS.

The output is a pure function of the input bytes and of this script: no clock, no random numbers, no environment, no
network. Every input is checked against its pinned sha256 first; any mismatch refuses with no output. Run it twice
and compare the three output files byte for byte (gate G2).

What the pack holds: the six cut values with their status words, the level zones, the judge POOL of each level 10 to 12
(an ordered list, best first, the engine takes the next judge when one fails), the use label and pool position of each
judge at its levels, the label text, the severity sign and an empty signature. The pool order and membership are the certified
pool file (--pool, sha-pinned); this script only checks and writes them. It does not rank or score anything.
With --seating-data (sha-pinned, the private picker's own tie groups and TOO_THIN pairs for the certified pool) the pack
also carries, as data only: a tie_group per judge level, the pairs whose dependence is unknown (labelled "dependence
unknown, not independent", kept apart from the flagged pairs) and the seat rules the picker reads. Without it the pack is
the plain pool pack. The script checks the data against the pool order and copies it; it does not rank or pick anything.
With the four cut SE inputs (all sha-pinned; all four or none) the pack also carries cut_se: each cut's combined SE,
copied from the cut file at 4 decimals, beside that cut's status word, the one label sentence Research wrote for it, and
the full sha256 of the cut file and of both certificate folders. The script checks that the cut file's values and status
words equal the pack's cuts exactly; it computes nothing. Without them the pack has no cut_se field and is the r1 pack.
What it never holds: judge severities, judge severity errors, scale step rows, person values, items.
A judge level whose use label is DNU is left out of the pack. It is never shipped with a DNU label.
"""
import argparse
import ast
import hashlib
import json
import sys
from pathlib import Path

SOURCE_SHA256 = "775ed8c5f659817e7aab3bc87f0d578ea2cc1e6f29f0cf20f965c78109a6401f"
USE_LABELS_SHA256 = "df7fd0e883cca2e3ff73d01385640d233f4c02ae2fbdc96cdc590213642659c5"
SEVERITY_EXPORT_SHA256 = "171a768faaf099821cbf0d269596702472972fcbe2bc3ea2a5d0aabc039b3f6a"
CALIBRATION = "rc-frozen-20261025-l8l12"
PACK_NAME = "RC_FROZEN_20261025_L8L12.json"
POOL_SHA256 = "c2e7e8c923ac9bd7c38fb3189103ebae536d3a72715eb80db874220a779c9fba"
POOL_RULE = ("Per level, ordered by MCpk, best first; when a judge is unavailable the next one is taken. Only judges with "
             "Oct 25 patterns. Of a flagged pair only the better-fitting judge is in the pool.")
JUDGE_LEVELS = ("10", "11", "12")
SEATING_DATA_SHA256 = "1598ae2deb415d9248aca07a9281e3a79d80368bd9d00184cb9cfb9c463ee3d9"
REAL_CUTS_SHA256 = "9688a39b33eb51f6a3d2fd2161080c4078ab85e0c231f37339d31f3b74b61b3b"
CERT_R1_SUMS_SHA256 = "98547fc9c458c51a7919a310896b1201cc3d74bda1af049715a3b0d2e58a3d85"
CERT_R2_SUMS_SHA256 = "f3bba4800582dbf0ddda14093e1b66dda2c66cb9d9b388221eb6baa60e044422"
PARAMS_HO1_SHA256 = "23a2ee14fdd93a6e1db7aea269f5c384de9ea9a8050a9ced612daae6b8adce56"
CUT_SE_LABEL = ("Cut SEs reproduced from sealed draws by Research; refits rerun on Dec 11 and byte-identical. Cut SE: combined SE of the cut (text "
                "bootstrap plus panel-composition jackknife), most likely conservative for the combined SE of (theta - cut); "
                "its size is imprecise. Mostly from one judge on the Oct 25 calibration panel. That judge is not in this "
                "release's judge pool, and its data is part of these numbers. Not a credential.")
CUT_SE_DISPLAY_ONLY = ("7|8", "8|9", "12|13")
LABELS_R2_TAIL = "Cut standard errors are in cut_se, each beside its cut's status word."
SEATING_SCHEMA = "aim.deploy.pool_seating_data.v1"
UNKNOWN_LABEL = "dependence unknown, not independent"
PCM_FRAME = ("CANONICAL_CALIBRATION_L713_2026-10-25.json sha256 " + SOURCE_SHA256)
ALIASES = {}
INPUT_SCOPE_WORDS = "Exploratory linked calibration input set, valid L10 to L12; not a credential"   # words of the pinned use-labels input; check only
SCOPE_WORDS = "Exploratory linked calibration input set; makes level claims at L10 and L11 only; L12 is not covered; not a credential"   # words written to the pack
LABELS = ("Trial calibration, frozen Oct 25, 2026. Full L8 to L12 scale; L10 to L12 are the standard-setting levels; "
          "L8 and L9 are an exploratory zone (location and range only). Unsigned. Exploratory linked calibration input; "
          "makes level claims at L10 and L11 only; L12 is not covered; not a credential. No judge severities are published: the caller supplies them. "
          "Cut standard errors are not part of this pack.")
LEVEL_ZONES = {"8": "exploratory (location and range only)", "9": "exploratory (location and range only)",
               "10": "standard-setting", "11": "standard-setting", "12": "standard-setting"}
OUTPUT_FILE_NAMES = (PACK_NAME, "PROVENANCE.md", "SHA256SUMS")
SCRIPT_NAME_IN_SUMS = "../../tools/derive_rc_frozen_cut.py"     # relative to the pack folder packs/rc-frozen-20261025-l8l12/


class Refuse(Exception):
    pass


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def read_pinned(path, pin, role):
    data = Path(path).read_bytes()
    got = sha256_bytes(data)
    if got != pin:
        raise Refuse("input %s: sha256 %s is not the pin %s" % (role, got, pin))
    return data


def status_table(cuts_source_text):
    """CUT_STATUS_BASIS from the cut loader's source, read with ast (the module is not imported)."""
    tree = ast.parse(cuts_source_text)
    consts, table = {}, None
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in ("OWN_BASIS", "FRAME_CERT_BASIS"):
                consts[name] = ast.literal_eval(node.value)
            if name == "CUT_STATUS_BASIS":
                table = node.value
    if table is None or not isinstance(table, ast.Dict) or set(consts) != {"OWN_BASIS", "FRAME_CERT_BASIS"}:
        raise Refuse("cuts source: CUT_STATUS_BASIS or its basis words not found")
    out = {}
    for k, v in zip(table.keys, table.values):
        order = ast.literal_eval(k)
        name_node, status_node, basis_node = v.elts
        basis = consts[basis_node.id] if isinstance(basis_node, ast.Name) else ast.literal_eval(basis_node)
        out[order] = (ast.literal_eval(name_node), ast.literal_eval(status_node), basis)
    if sorted(out) != [8, 9, 10, 11, 12, 13]:
        raise Refuse("cuts source: status table is not for cut orders 8 to 13")
    return out


def pool_levels(doc):
    """{level: [judge ids, best first]} from the certified pool file (levels L10 to L12, ordered_pool by pool_rank)."""
    out = {}
    lvs = doc.get("levels")
    if not isinstance(lvs, dict) or set(lvs) != set("L" + x for x in JUDGE_LEVELS):
        raise Refuse("pool: level set is not L10, L11, L12")
    for lv in JUDGE_LEVELS:
        rows = lvs["L" + lv].get("ordered_pool")
        if not isinstance(rows, list) or [r.get("pool_rank") for r in rows] != list(range(1, len(rows) + 1)):
            raise Refuse("pool level %s: pool_rank is not 1..n in order" % lv)
        out[lv] = [r["judge_id"] for r in rows]
    return out


def check_seating(seating, pools):
    """The picker data against the certified order: same judges in the same order, tie groups in sequence, every pair a
    TOO_THIN pair of two members of that level, nothing left out of the pool."""
    if not isinstance(seating, dict) or seating.get("schema") != SEATING_SCHEMA or set(seating.get("levels", {})) != set(JUDGE_LEVELS):
        raise Refuse("seating data: schema or level set is wrong")
    groups, pairs = {}, {}
    for lv in JUDGE_LEVELS:
        e = seating["levels"][lv]
        members = e["members"]
        if [m["judge_id"] for m in members] != pools[lv] or [m["rank"] for m in members] != list(range(1, len(pools[lv]) + 1)):
            raise Refuse("seating data level %s: members are not the pool order" % lv)
        last = -1
        for m in members:
            g = m["tie_group"]
            if isinstance(g, bool) or not isinstance(g, int) or g < last or g > last + 1:
                raise Refuse("seating data level %s: tie_group out of sequence" % lv)
            last = g
        if e["not_in_pool"]:
            raise Refuse("seating data level %s: a judge was left out of the pool" % lv)
        groups[lv] = {m["judge_id"]: m["tie_group"] for m in members}
        out = []
        for p in e["never_together"]:
            a, b = p["judges"]
            if a not in groups[lv] or b not in groups[lv] or a == b or not p["reason"].startswith("PAIR_TOO_THIN"):
                raise Refuse("seating data level %s: pair %r is not a TOO_THIN pair of two members" % (lv, p["judges"]))
            out.append({"judges": sorted([a, b]), "label": UNKNOWN_LABEL, "reason": p["reason"]})
        pairs[lv] = out
    return groups, pairs


def build_pack(source, use_labels, sev_export, table, pool, seating=None):
    if source.get("levels") != [7, 8, 9, 10, 11, 12, 13] or len(source.get("cuts", [])) != 6:
        raise Refuse("source: expected levels 7..13 and six cuts")
    if use_labels.get("base_sha256") != SOURCE_SHA256 or sev_export.get("source_sha256") != SOURCE_SHA256:
        raise Refuse("a companion input names a different source sha256")
    if not str(use_labels.get("scope", "")).startswith(INPUT_SCOPE_WORDS):
        raise Refuse("use labels: scope words changed")
    cuts = {}
    export_cuts = sev_export.get("record_frame_cuts_logit", {})
    for i, order in enumerate((8, 9, 10, 11, 12, 13)):
        name, status, basis = table[order]
        value = source["cuts"][i]
        if export_cuts.get(name) != value:
            raise Refuse("severity export cut %s differs from the source cut" % name)
        cuts[name] = {"logit": value, "status": status, "basis": basis}
    family = {}
    for cell in sev_export["cells"]:
        family[cell["judge_config_id"]] = cell["family"]
    levels_in = pool_levels(pool)
    flagged = {frozenset((p["left"], p["right"])) for p in use_labels["pairs"]}
    pools, by_judge = {}, {}
    pool_ids = {lv: list(levels_in[lv]) for lv in JUDGE_LEVELS}
    groups, unknown = check_seating(seating, pool_ids) if seating is not None else ({}, {})
    for lv in JUDGE_LEVELS:
        ids = levels_in[lv]
        if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
            raise Refuse("pool level %s: need a non-empty list without duplicates" % lv)
        for jid in ids:
            if jid not in use_labels["judges"] or jid not in family:
                raise Refuse("judge %s is not in the use labels and the export" % jid)
            if "grok" in jid.lower():
                raise Refuse("judge %s is Grok: out of the pool" % jid)
            cell = use_labels["judges"][jid][lv]
            if cell["use"] == "DNU":
                raise Refuse("judge %s level %s is DNU: it cannot be in the pool" % (jid, lv))
            if cell["use"] not in ("UWC", "use"):
                raise Refuse("judge %s level %s: unexpected use word %r" % (jid, lv, cell["use"]))
            tag = cell["use"]
            if cell["controls"]:
                tag += " [" + ",".join(cell["controls"]) + "]"
            by_judge.setdefault(jid, {})[lv] = {"use_label": tag, "pool_position": ids.index(jid) + 1}
            if seating is not None:
                by_judge[jid][lv]["tie_group"] = groups[lv][jid]
        for a in range(len(ids)):
            for b in range(a + 1, len(ids)):
                if frozenset((ids[a], ids[b])) in flagged:
                    raise Refuse("level %s pool holds a flagged pair: %s and %s" % (lv, ids[a], ids[b]))
        pools[lv] = list(ids)
    rows = [{"id": jid, "family": family[jid], "levels": by_judge[jid]} for jid in sorted(by_judge)]
    pairs = []
    pack = {
        "schema": "aim.deploy.rc_frozen_pack.v1",
        "calibration": CALIBRATION,
        "vintage": source["tag"],
        "source_sha256": SOURCE_SHA256,
        "levels_shown": [8, 9, 10, 11, 12],
        "level_zones": dict(LEVEL_ZONES),
        "cuts": cuts,
        "judge_pool": pools,
        "pool_rule": POOL_RULE,
        "judges": rows,
        "rater_pair_terms": pairs,
        "scope": SCOPE_WORDS,
        "labels": LABELS,
        "severity_sign": "POSITIVE_SEVERE",
        "signature": "",
    }
    if seating is not None:
        pack["pool_seating"] = {
            "aliases": dict(ALIASES),
            "dependence_unknown_label": UNKNOWN_LABEL,
            "dependence_unknown_pairs": unknown,
            "seat_rules": {"certified_levels": [10, 11, 12], "min_seated_per_order": 1, "offered_levels": [10, 11, 12],
                           "pcm_frame": PCM_FRAME,
                           "pcm_frame_judges": sorted({j for lv in JUDGE_LEVELS for j in pools[lv]})},
            "seats_per_order": 1,
            "tie_break": ("Ties are broken on uncapped MCpk. Judges in a tie group are kept together; inside a group a judge "
                         "that is also in another level's pool is taken first, then the listed order."),
        }
    return pack


def add_cut_se(pack, real_cuts):
    if real_cuts.get("frame_of_record", {}).get("sha256") != SOURCE_SHA256:
        raise Refuse("cut file: frame of record is not the Oct 25 source")
    rows = {c["boundary"]: c for c in real_cuts["cuts"]}
    if sorted(rows) != sorted(pack["cuts"]):
        raise Refuse("cut file: boundaries differ from the pack cuts")
    block = {}
    for b in sorted(pack["cuts"]):
        r, c = rows[b], pack["cuts"][b]
        if r["value_logit"] != c["logit"]:
            raise Refuse("cut file: value of %s differs from the pack cut" % b)
        if r["status"] != c["status"]:
            raise Refuse("cut file: status of %s differs from the pack cut" % b)
        se = r["se_cut"]
        if not isinstance(se, (int, float)) or isinstance(se, bool) or not se > 0:
            raise Refuse("cut file: se_cut of %s is not a positive number" % b)
        block[b] = {"display_only": b in CUT_SE_DISPLAY_ONLY, "se_cut": round(float(se), 4), "status": r["status"]}
    pack["cut_se"] = {
        "boundaries": block,
        "label": CUT_SE_LABEL,
        "sources_sha256": {"cert_r1_sha256sums": CERT_R1_SUMS_SHA256, "cert_r2_sha256sums": CERT_R2_SUMS_SHA256,
                           "cut_file": REAL_CUTS_SHA256, "record_fit": PARAMS_HO1_SHA256},
    }
    pack["labels"] = LABELS[:-len("Cut standard errors are not part of this pack.")] + LABELS_R2_TAIL
    return pack


def render_pack(pack):
    text = json.dumps(pack, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    return text.encode("ascii")


def render_provenance(pack_sha, script_sha, pool_sha, pools, seating_sha=None, cut_se=False):
    lines = [
        "# Provenance: " + CALIBRATION,
        "",
        "Calibration identity: " + CALIBRATION + "+" + pack_sha[:12],
        "",
        "This file is written by the derive script. It holds no date and no path.",
        "",
        "## Inputs (sha256, checked before anything is written)",
        "",
        "- Oct 25 calibration source (CANONICAL_CALIBRATION_L713_2026-10-25.json): " + SOURCE_SHA256,
        "- Use labels for that source (CANONICAL_CALIBRATION_L713_2026-10-25_USE_LABELS.json): " + USE_LABELS_SHA256,
        "- Per-level severity export, used to cross-check the cuts and the source sha, and for the family names "
        "(L713_SEVERITY_BY_LEVEL_v1.json): " + SEVERITY_EXPORT_SHA256,
        "- Cut status words: the CUT_STATUS_BASIS table in the cut loader source of this release.",
        "- Judge pool per level (certified pool file, POOL.json): " + pool_sha,
    ] + (["- Picker data (tie groups and pairs whose dependence is unknown, from the picker's own run on that pool): " + seating_sha]
         if seating_sha else []) + ([
        "- Cut file with the cut SEs (real_cuts.json): " + REAL_CUTS_SHA256,
        "- Research cut SE certificate r1, its SHA256SUMS: " + CERT_R1_SUMS_SHA256,
        "- Research cut SE certificate r2 addendum, its SHA256SUMS: " + CERT_R2_SUMS_SHA256,
        "- Record fit the cuts come from (params_ho1.json): " + PARAMS_HO1_SHA256,
    ] if cut_se else []) + [
        "",
        "## What was derived",
        "",
        "- The six cut values come from the source cuts, unchanged, and are matched against the export.",
        "- Each cut carries its status word and basis word.",
        "- Judge pool, best first. L10: " + ", ".join(pools["10"]) + ". L11: " + ", ".join(pools["11"]) + ". L12: "
        + ", ".join(pools["12"]) + ".",
        "- Pool rule: " + POOL_RULE,
        "- The pool order is taken from the certified pool file as given. This script checks it (ids known, no DNU level, no Grok, no flagged pair at one level) and does not rank judges.",
        "- Judge rows exist at levels 10 to 12 only.",
        ("- Each cut SE is copied from the cut file at 4 decimals beside its cut's status word; nothing is computed."
         if cut_se else "- No cut standard errors are in the pack."),
        "- No judge severities, no judge severity errors and no scale steps are in the pack.",
        "- severity_sign is POSITIVE_SEVERE and the signature is empty.",
        "",
        "## Reproduce",
        "",
        "Run the derive script twice on the same inputs and compare the three output files byte for byte.",
        "Derive script sha256: " + script_sha,
        "Pack sha256: " + pack_sha,
        "",
        "This calibration is unsigned and exploratory. It is not a credential.",
        "",
    ]
    return ("\n".join(lines)).encode("ascii")


def run(args):
    source_b = read_pinned(args.source, SOURCE_SHA256, "source")
    labels_b = read_pinned(args.use_labels, USE_LABELS_SHA256, "use labels")
    export_b = read_pinned(args.severity_export, SEVERITY_EXPORT_SHA256, "severity export")
    cuts_text = Path(args.cuts_source).read_text(encoding="utf-8")
    pool_b = read_pinned(args.pool, POOL_SHA256, "pool")
    pool = json.loads(pool_b)
    seating, seating_sha = None, None
    if args.seating_data:
        seating_b = read_pinned(args.seating_data, SEATING_DATA_SHA256, "seating data")
        seating, seating_sha = json.loads(seating_b), sha256_bytes(seating_b)
    pack = build_pack(json.loads(source_b), json.loads(labels_b), json.loads(export_b), status_table(cuts_text), pool, seating)
    se_args = [args.real_cuts, args.cert_r1_sums, args.cert_r2_sums, args.params_ho1]
    if any(se_args) and not all(se_args):
        raise Refuse("the four cut SE inputs go together: --real-cuts, --cert-r1-sums, --cert-r2-sums, --params-ho1")
    if all(se_args):
        read_pinned(args.cert_r1_sums, CERT_R1_SUMS_SHA256, "cut SE certificate r1 sums")
        read_pinned(args.cert_r2_sums, CERT_R2_SUMS_SHA256, "cut SE certificate r2 sums")
        read_pinned(args.params_ho1, PARAMS_HO1_SHA256, "record fit")
        pack = add_cut_se(pack, json.loads(read_pinned(args.real_cuts, REAL_CUTS_SHA256, "cut file")))
    pack_bytes = render_pack(pack)
    pack_sha = sha256_bytes(pack_bytes)
    script_sha = sha256_bytes(Path(__file__).read_bytes())
    prov = render_provenance(pack_sha, script_sha, sha256_bytes(pool_b), pack["judge_pool"], seating_sha, "cut_se" in pack)
    sums = ("%s  %s\n%s  %s\n%s  %s\n" % (pack_sha, PACK_NAME, sha256_bytes(prov), "PROVENANCE.md",
                                          script_sha, SCRIPT_NAME_IN_SUMS)).encode("ascii")
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, data in zip(OUTPUT_FILE_NAMES, (pack_bytes, prov, sums)):
        (out / name).write_bytes(data)
    print("derived", PACK_NAME, pack_sha)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    ap.add_argument("--source", required=True)
    ap.add_argument("--use-labels", required=True)
    ap.add_argument("--severity-export", required=True)
    ap.add_argument("--cuts-source", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--pool", required=True)
    ap.add_argument("--seating-data", default=None)
    ap.add_argument("--real-cuts", default=None)
    ap.add_argument("--cert-r1-sums", default=None)
    ap.add_argument("--cert-r2-sums", default=None)
    ap.add_argument("--params-ho1", default=None)
    args, unknown = ap.parse_known_args(argv)
    if unknown:
        print("REFUSED: unknown arguments: " + " ".join(unknown))
        return 2
    try:
        return run(args)
    except Refuse as e:
        print("REFUSED:", e)
        return 2


if __name__ == "__main__":
    sys.exit(main())

"""Compare two targets scored by the same seats at the same level. Local files only.

Usage:
  python3 -B -m aim.deploy.tools.compare_same_panel --comparison PATH [--format json|text]
PATH is a same_panel_comparison_order.v1 document holding the seat_result.v1 documents of A and of B (one result,
or {"texts": [results...]}). A run record (run_record.v1) can stand in for a result. Optional keys: "ratings_are"
({"a": ..., "b": ...}, each "repeat_calls" or "distinct_items"; without it, and without a run record, repeat calls are
assumed), "weights_policy" ("propagate_difference", the default, or "strict_weights"), "engine_se" ("pr2_corrected",
the default, or "independence") and "rho_cal" ({"by_level": {"10": number}}, instead of the table of the pack).
The calibration pack of the results must be installed here, unless "rho_cal" is given.
Exit 0 for a comparison, 3 for a refusal, 64 for refused arguments.
"""
from __future__ import annotations

import json
import sys

EXIT_SC_ARGS = 64


def find_pack(version):
    """{"pack_id", "rho_cal"} of the installed pack whose calibration_version is version, or None.

    Some packs have a calibration_version that does not hold the pack id, so the whole string is compared. Every pack
    is checked against its own hashes as it loads; one that cannot be loaded is passed over."""
    from aim.deploy import local_packs as LP
    from aim.deploy import pack_index as PI
    from aim.deploy.pack_select import load_seat_data
    from aim.deploy.seat_data import SeatDataRefused

    def pack_ids():
        try:
            yield from [e["pack_id"] for e in LP.shipped_index()["packs"] if e["kind"] == "seat"]
        except (LP.LocalPackError, PI.PackChainError):
            pass
        try:
            yield from [e["pack_id"] for e in LP.read_registry()["installed"]]
        except (LP.LocalPackError, KeyError, TypeError):
            pass

    for pack_id in pack_ids():
        try:
            data = load_seat_data(pack_id=pack_id)
        except SeatDataRefused:
            continue
        if data.calibration_version == version:
            table = data.rho_cal_by_level
            return {"pack_id": data.pack_id, "rho_cal": None if table is None else {"by_level": table}}
    return None


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    got = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a not in ("--comparison", "--format") or a in got or i + 1 >= len(argv):
            sys.stderr.write("compare_same_panel refused (SC-ARGS): bad arguments. Exit 64.\n")
            return EXIT_SC_ARGS
        got[a] = argv[i + 1]
        i += 2
    if "--comparison" not in got or got.get("--format", "json") not in ("json", "text"):
        sys.stderr.write("compare_same_panel refused (SC-ARGS): --comparison PATH is required. Exit 64.\n")
        return EXIT_SC_ARGS
    from aim.deploy import same_panel_compare as spc
    try:
        with open(got["--comparison"], "rb") as fh:
            raw = fh.read()
    except OSError:
        raw = b""
    doc = spc.compare_document(raw, resolve_pack=find_pack)
    from aim.deploy.calibration_age import attach, emit_notice
    doc = attach(doc, doc.get("pack_id"))
    emit_notice(doc["calibration_age"])
    if got.get("--format") == "text":
        sys.stdout.write("\n".join(spc.text_lines(doc)) + "\n")
        if doc["calibration_age"].get("notice"):
            sys.stdout.write(doc["calibration_age"]["notice"] + "\n")
    else:
        sys.stdout.write(json.dumps(doc, indent=1, sort_keys=True, allow_nan=False) + "\n")
    return 0 if doc["compared"] else spc.EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())

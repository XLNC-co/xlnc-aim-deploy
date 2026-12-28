"""Compare two targets scored by the same seats at the same level. Local files only.

Usage:
  python3 -B -m aim.deploy.tools.compare_same_panel --comparison PATH [--format json|text]
PATH is a same_panel_comparison_order.v1 document holding the seat_result.v1 documents of A and of B (one result,
or {"texts": [results...]}). Optional keys: "weights_policy" ("propagate_difference", the default, or
"strict_weights") and "engine_se" ("pr2_corrected", the default, or "independence").
Exit 0 for a comparison, 3 for a refusal, 64 for refused arguments.
"""
from __future__ import annotations

import json
import sys

EXIT_SC_ARGS = 64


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
    doc = spc.compare_document(raw)
    from aim.deploy.calibration_age import attach, emit_notice
    doc = attach(doc)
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

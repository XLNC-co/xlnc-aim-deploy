"""Harbor sidecar for the stale-calibration notice.

Pinned Harbor scoring files stay unchanged. This wrapper reads a seat result
document, writes calibration_age.json beside it, and prints the notice on
standard error when the pack is stale or its age is unknown. The location and
standard error in the result document are not changed.

  python3 -B -m aim_harbor.calibration_notice --result RESULT.json --out calibration_age.json [--pack PACK_ID]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from aim.deploy.calibration_age import calibration_age, emit_notice


def write_sidecar(result_path, out_path, pack_id=None):
    result = json.loads(Path(result_path).read_text(encoding="utf-8"))
    age = calibration_age(pack_id)
    sidecar = {
        "schema": "aim_harbor.calibration_age.v1",
        "calibration_age": age,
        "location": result.get("location") if isinstance(result, dict) else None,
        "se": result.get("se") if isinstance(result, dict) else None,
    }
    Path(out_path).write_text(json.dumps(sidecar, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    emit_notice(age)
    return sidecar


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Write a Harbor calibration-age sidecar. Local files only.")
    parser.add_argument("--result", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--pack", default=None)
    args = parser.parse_args(argv)
    write_sidecar(args.result, args.out, pack_id=args.pack)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""CLI for evaluator cross-check z and zeta scores.

Usage:
    python3 -B -m aim.deploy.tools.certificate_evaluator --in shifts.json --out scores.json

Input JSON: {"sources": {"<source>": [{"judge": ..., "mean": ..., "posterior_sd": ..., "n": ...}, ...]}}
or a bare list of judge mappings for one panel.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from aim.deploy import certificate_evaluator as EV


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="aim-certificate-evaluator", description="Evaluator cross-check z and zeta scores")
    p.add_argument("--in", dest="inp", required=True, help="Input JSON of judge shifts")
    p.add_argument("--out", required=True, help="Output scores JSON")
    args = p.parse_args(argv)
    payload = json.loads(Path(args.inp).read_text(encoding="utf-8"))
    if isinstance(payload, Mapping := dict) and "sources" in payload:
        doc = EV.score_sources(payload["sources"])
    elif isinstance(payload, list):
        doc = EV.score_panel(payload)
    else:
        raise SystemExit("Input must be a list of judges or an object with 'sources'")
    EV.write_crosscheck(args.out, doc)
    print(json.dumps({"ok": True, "out": str(args.out)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())

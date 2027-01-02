# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""CLI for before-and-after (as-found / as-left) AIM certificate comparisons.

Usage:
    python3 -B -m aim.deploy.tools.certificate_compare \
      --as-found before_cert.json \
      --as-left after_cert.json \
      [--paired-reads paired.json] \
      --out comparison.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from aim.deploy import certificate_compare as CMP


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aim-certificate-compare",
        description="Build an as-found / as-left comparison record between two AIM certificates",
    )
    p.add_argument("--as-found", required=True, help="Path to previous (as-found) certificate JSON")
    p.add_argument("--as-left", required=True, help="Path to new (as-left) certificate JSON")
    p.add_argument(
        "--paired-reads",
        help="Optional JSON file with {'before_reads': [...], 'after_reads': [...]} for paired bootstrap",
    )
    p.add_argument("--n-bootstrap", type=int, default=2000, help="Bootstrap resamples (default 2000)")
    p.add_argument("--seed", type=int, default=0, help="Bootstrap RNG seed (default 0)")
    p.add_argument("--change-description", help="Optional short description of the model change")
    p.add_argument("--compared-at-utc", help="Optional explicit ISO-8601 UTC timestamp")
    p.add_argument("--out", required=True, help="Output comparison JSON path")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    before_cert = json.loads(Path(args.as_found).read_text(encoding="utf-8"))
    after_cert = json.loads(Path(args.as_left).read_text(encoding="utf-8"))

    paired_res = None
    if args.paired_reads:
        payload = json.loads(Path(args.paired_reads).read_text(encoding="utf-8"))
        paired_res = CMP.compare_paired_reads(
            payload["before_reads"],
            payload["after_reads"],
            n_bootstrap=args.n_bootstrap,
            seed=args.seed,
        )

    doc = CMP.build_as_found_as_left_record(
        before_cert,
        after_cert,
        paired_bootstrap_result=paired_res,
        change_description=args.change_description,
        compared_at_utc=args.compared_at_utc,
    )
    CMP.write_comparison(args.out, doc)
    print(
        json.dumps(
            {
                "ok": True,
                "classification": doc["classification"],
                "delta_location": doc["delta_location"],
                "out": str(args.out),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

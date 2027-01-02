# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""CLI for exporting XLNC AIM certificates to flat JSON, CSV, or draft evidence packs.

Usage:
    python3 -B -m aim.deploy.tools.certificate_export --in cert.json --format json --out flat.json
    python3 -B -m aim.deploy.tools.certificate_export --in cert1.json cert2.json --format csv --out certs.csv
    python3 -B -m aim.deploy.tools.certificate_export --in cert.json --format evidence-pack --template eu_ai_act_art15 --out pack.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from aim.deploy import certificate_export as EXP


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aim-certificate-export",
        description="Export XLNC AIM certificate JSON to CSV, flat JSON summary, or draft evidence pack",
    )
    p.add_argument("--in", dest="inputs", nargs="+", required=True, help="One or more certificate JSON paths")
    p.add_argument("--format", required=True, choices=["json", "csv", "evidence-pack"])
    p.add_argument(
        "--template",
        default="general",
        choices=list(EXP.ALLOWED_TEMPLATES),
        help="Template when --format evidence-pack",
    )
    p.add_argument("--out", required=True, help="Output file path")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    certs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.inputs]
    if args.format == "csv":
        text = EXP.export_certificate_csv(certs)
    elif args.format == "json":
        if len(certs) == 1:
            text = EXP.export_certificate_json(certs[0])
        else:
            text = json.dumps([EXP.flatten_certificate(c) for c in certs], indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    else:
        if len(certs) != 1:
            raise SystemExit("evidence-pack format accepts exactly one input certificate")
        pack = EXP.export_evidence_pack(certs[0], template=args.template)
        text = json.dumps(pack, indent=2, sort_keys=True, ensure_ascii=True) + "\n"

    EXP.write_export(args.out, text)
    print(json.dumps({"ok": True, "format": args.format, "count": len(certs), "out": str(args.out)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())

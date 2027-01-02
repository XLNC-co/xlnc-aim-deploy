# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""CLI for managing and validating XLNC AIM certificate status.json entries.

Usage:
    python3 -B -m aim.deploy.tools.certificate_status init --out status.json
    python3 -B -m aim.deploy.tools.certificate_status add --file status.json --id XLNC-CERT-... --status valid --date 2027-01-02
    python3 -B -m aim.deploy.tools.certificate_status add --file status.json --id XLNC-CERT-... --status withdrawn --date 2027-01-02 --reason "Misuse"
    python3 -B -m aim.deploy.tools.certificate_status validate --file status.json
    python3 -B -m aim.deploy.tools.certificate_status list --file status.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from aim.deploy import certificate as CERT
from aim.deploy import certificate_status as STATUS


def _cmd_init(args: argparse.Namespace) -> int:
    doc = STATUS.init_status_list(updated_utc=args.updated_utc)
    STATUS.write_status_list(args.out, doc)
    print(json.dumps({"ok": True, "out": str(args.out), "count": 0}, sort_keys=True))
    return 0


def _cmd_add(args: argparse.Namespace) -> int:
    p = Path(args.file)
    if p.exists():
        doc = STATUS.load_status_list(p)
    else:
        doc = STATUS.init_status_list(updated_utc=args.updated_utc)
    updated = STATUS.upsert_status_entry(
        doc,
        certificate_id=args.id,
        status=args.status,
        date=args.date,
        reason=args.reason,
        updated_utc=args.updated_utc,
    )
    STATUS.write_status_list(p, updated)
    print(
        json.dumps(
            {
                "ok": True,
                "file": str(p),
                "id": args.id,
                "status": args.status,
                "count": len(updated["certificates"]),
            },
            sort_keys=True,
        )
    )
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    try:
        doc = STATUS.load_status_list(args.file)
    except (CERT.CertificateError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True))
        return 1
    print(
        json.dumps(
            {
                "ok": True,
                "file": str(args.file),
                "count": len(doc["certificates"]),
                "updated_utc": doc["updated_utc"],
            },
            sort_keys=True,
        )
    )
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    doc = STATUS.load_status_list(args.file)
    print(json.dumps(doc, indent=2, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aim-certificate-status",
        description="Manage and validate XLNC AIM certificate status.json entries (unsigned)",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("init", help="Initialize an empty status.json file")
    pi.add_argument("--out", required=True, help="Output status.json path")
    pi.add_argument("--updated-utc", help="Explicit ISO-8601 UTC timestamp")
    pi.set_defaults(func=_cmd_init)

    pa = sub.add_parser("add", help="Add or update a status entry in status.json")
    pa.add_argument("--file", required=True, help="Path to status.json (created if absent)")
    pa.add_argument("--id", required=True, help="Random certificate identifier")
    pa.add_argument("--status", required=True, choices=list(STATUS.ALLOWED_STATUS_VALUES))
    pa.add_argument("--date", required=True, help="Status date (YYYY-MM-DD)")
    pa.add_argument("--reason", default=None, help="Withdrawal reason (required for withdrawn; omitted for valid)")
    pa.add_argument("--updated-utc", help="Explicit ISO-8601 UTC timestamp")
    pa.set_defaults(func=_cmd_add)

    pv = sub.add_parser("validate", help="Validate a status.json file")
    pv.add_argument("--file", required=True, help="Path to status.json")
    pv.set_defaults(func=_cmd_validate)

    pl = sub.add_parser("list", help="Validate and print status.json")
    pl.add_argument("--file", required=True, help="Path to status.json")
    pl.set_defaults(func=_cmd_list)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

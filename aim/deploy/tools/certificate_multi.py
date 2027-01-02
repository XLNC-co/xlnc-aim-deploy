# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""CLI for multi-item XLNC AIM certificates (xlnc.aim.certificate_multi.v1).

Usage:
    python3 -B -m aim.deploy.tools.certificate_multi issue --records r1.json r2.json --out cert.json
    python3 -B -m aim.deploy.tools.certificate_multi verify cert.json [--records r1.json r2.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from aim.deploy import certificate as CERT
from aim.deploy import certificate_multi as MULTI


def _cmd_issue(args: argparse.Namespace) -> int:
    records = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.records]
    seed: Optional[bytes] = None
    key_id: Optional[str] = args.key_id
    if args.key_file or args.key_env:
        seed = CERT.load_signing_seed(key_file=args.key_file, key_env=args.key_env)
        if not key_id:
            key_id = CERT.XLNC_CERT_KEY_ID
    terms_acc = None
    if args.terms_acceptance:
        terms_acc = json.loads(Path(args.terms_acceptance).read_text(encoding="utf-8"))
    cert = MULTI.issue_multi_certificate(
        records,
        issuer_log_path=args.issuer_log,
        labels=args.labels,
        signing_seed=seed,
        key_id=key_id,
        certificate_id=args.certificate_id,
        issued_at_utc=args.issued_at_utc,
        sample=bool(args.sample),
        terms_acceptance=terms_acc,
    )
    MULTI.write_multi_certificate(args.out, cert)
    print(
        json.dumps(
            {
                "certificate_id": cert["certificate_id"],
                "status_label": cert["status_label"],
                "item_count": cert["sha256_record"]["item_count"],
                "item_set_sha256": cert["sha256_record"]["item_set_sha256"],
                "certificate_sha256": MULTI.multi_certificate_sha256(cert),
                "out": str(args.out),
            },
            sort_keys=True,
        )
    )
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    cert = json.loads(Path(args.certificate).read_text(encoding="utf-8"))
    records = (
        [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.records]
        if args.records
        else None
    )
    trusted = None
    if args.trusted_key:
        trusted = {}
        for item in args.trusted_key:
            kid, pub_hex = item.split("=", 1)
            trusted[kid] = pub_hex
    report = MULTI.verify_multi_certificate(cert, trusted_public_keys=trusted, run_records=records)
    print(json.dumps(report, sort_keys=True, indent=2))
    return 0 if report["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aim-certificate-multi", description="Multi-item XLNC AIM certificate CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("issue", help="Issue a multi-item certificate from one or more run_record JSON files")
    pi.add_argument("--records", nargs="+", required=True, help="Ordered run_record JSON paths")
    pi.add_argument("--labels", nargs="+", help="Optional item or occasion labels matching --records")
    pi.add_argument("--out", required=True, help="Output certificate JSON path")
    pi.add_argument("--key-file", help="Path to 32-byte Ed25519 signing seed hex file")
    pi.add_argument("--key-env", help="Env var holding 32-byte Ed25519 signing seed hex")
    pi.add_argument("--key-id", help="Signing key identifier")
    pi.add_argument("--certificate-id", help="Explicit certificate identifier")
    pi.add_argument("--issued-at-utc", help="Explicit issued_at_utc ISO-8601 timestamp")
    pi.add_argument("--sample", action="store_true", help="Mark as SAMPLE / TEST")
    pi.add_argument("--terms-acceptance", help="Path to terms_acceptance JSON object")
    pi.add_argument("--issuer-log", help="Private issuance log; required for private or customer-hosted judge endpoints")
    pi.set_defaults(func=_cmd_issue)

    pv = sub.add_parser("verify", help="Verify a multi-item certificate JSON offline")
    pv.add_argument("certificate", help="Path to multi-item certificate JSON")
    pv.add_argument("--records", nargs="+", help="Optional source run_record JSON paths to check hashes")
    pv.add_argument("--trusted-key", action="append", help="Override trusted key as key_id=pub_hex")
    pv.set_defaults(func=_cmd_verify)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""CLI for XLNC AIM certificates: issue, verify, and pdf.

Usage:
  python3 -B -m aim.deploy.tools.certificate issue --record RECORD.json --out CERT.json [--key-file SEED | --key-env ENV] [--key-id ID] [--pdf CERT.pdf]
  python3 -B -m aim.deploy.tools.certificate verify CERT.json [--record RECORD.json] [--public-key KEY_ID=HEX ...]
  python3 -B -m aim.deploy.tools.certificate pdf CERT.json --out CERT.pdf
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from aim.deploy import certificate as CERT
from aim.deploy import _cert_pdf as CERT_PDF


def _parse_key_pairs(items: Sequence[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise CERT.CertificateError(f"--public-key must be KEY_ID=HEX (got {item!r})")
        kid, hex_val = item.split("=", 1)
        kid = kid.strip()
        hex_val = hex_val.strip().lower()
        if not kid or len(hex_val) != 64:
            raise CERT.CertificateError(f"Invalid --public-key entry {item!r}")
        bytes.fromhex(hex_val)
        out[kid] = hex_val
    return out


def _cmd_issue(args: argparse.Namespace) -> int:
    record = json.loads(Path(args.record).read_text(encoding="utf-8"))
    seed: Optional[bytes] = None
    if args.key_file or args.key_env:
        seed = CERT.load_signing_seed(key_file=args.key_file, key_env=args.key_env)
    terms_acceptance = None
    if not args.sample:
        if not args.acceptance_record:
            raise CERT.CertificateError(
                "Refusing to issue a non-SAMPLE certificate without --acceptance-record"
            )
        acc_doc = json.loads(Path(args.acceptance_record).read_text(encoding="utf-8"))
        terms_acceptance = CERT.validate_acceptance_record(acc_doc)
    cert = CERT.issue_certificate(
        record,
        signing_seed=seed,
        key_id=args.key_id,
        certificate_id=args.certificate_id,
        issued_at_utc=args.issued_at_utc,
        sample=bool(args.sample),
        terms_acceptance=terms_acceptance,
        measured_model=args.measured_model,
        measured_model_version=args.measured_model_version,
        issuer_log_path=args.issuer_log,
    )
    CERT.write_certificate(args.out, cert)
    cert_sha = CERT.certificate_sha256(cert)
    print(f"Wrote certificate: {args.out}")
    print(f"certificate_id: {cert['certificate_id']}")
    print(f"status_label: {cert['status_label']}")
    print(f"certificate_sha256: {cert_sha}")
    print(f"compressed_record_sha256: {cert['run_record_ref']['compressed_record_sha256']}")
    if args.pdf:
        pdf_bytes = CERT_PDF.render_certificate_pdf(cert)
        Path(args.pdf).parent.mkdir(parents=True, exist_ok=True)
        Path(args.pdf).write_bytes(pdf_bytes)
        print(f"Wrote PDF: {args.pdf} ({len(pdf_bytes)} bytes)")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    path = Path(args.certificate)
    raw = path.read_bytes()
    page_errors: list[str] = []
    if raw.startswith(b"%PDF-"):
        cert = CERT_PDF.extract_certificate_from_pdf(raw)
        page_errors = CERT_PDF.check_pdf_page_binding(raw, cert)
        page_errors = list(page_errors) + CERT_PDF.check_pdf_matches_rerender(raw, cert)
    else:
        cert = json.loads(raw.decode("utf-8"))

    record = None
    if args.record:
        record = json.loads(Path(args.record).read_text(encoding="utf-8"))

    trusted = None
    if args.public_key:
        trusted = dict(CERT.XLNC_TRUSTED_CERT_PUBLIC_KEYS) if not args.only_given_keys else {}
        trusted.update(_parse_key_pairs(args.public_key))

    report = CERT.verify_certificate(cert, trusted_public_keys=trusted, run_record=record)
    if page_errors:
        report["errors"] = list(report["errors"]) + page_errors
        report["ok"] = False
        report["status"] = "FAILED"
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"status: {report['status']}")
        print(f"ok: {report['ok']}")
        print(f"certificate_sha256: {report['certificate_sha256']}")
        print(f"key_id: {report['key_id']}")
        for w in report["warnings"]:
            print(f"warning: {w}")
        for e in report["errors"]:
            print(f"error: {e}")
    return 0 if report["ok"] else 1


def _cmd_pdf(args: argparse.Namespace) -> int:
    cert = json.loads(Path(args.certificate).read_text(encoding="utf-8"))
    pdf_bytes = CERT_PDF.render_certificate_pdf(cert)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(pdf_bytes)
    print(f"Wrote PDF: {args.out} ({len(pdf_bytes)} bytes)")
    return 0


def _cmd_status_sign(args: argparse.Namespace) -> int:
    doc = json.loads(Path(args.status).read_text(encoding="utf-8"))
    seed = CERT.load_signing_seed(key_file=args.key_file, key_env=args.key_env)
    signed = CERT.sign_status_list(doc, signing_seed=seed, key_id=args.key_id)
    Path(args.out).write_text(json.dumps(signed, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote signed status list: {args.out}")
    print(f"key_id: {args.key_id}")
    return 0


def _cmd_status_verify(args: argparse.Namespace) -> int:
    doc = json.loads(Path(args.status).read_text(encoding="utf-8"))
    trusted = None
    if args.public_key:
        trusted = dict(CERT.XLNC_TRUSTED_CERT_PUBLIC_KEYS) if not args.only_given_keys else {}
        trusted.update(_parse_key_pairs(args.public_key))
    report = CERT.verify_status_list(doc, trusted_public_keys=trusted)
    print(f"status_trust: {report['status_trust']}")
    print(f"ok: {report['ok']}")
    for e in report["errors"]:
        print(f"error: {e}")
    return 0 if report["ok"] else 1



def _cmd_status(args: argparse.Namespace) -> int:
    from datetime import datetime, timezone

    doc = json.loads(Path(args.status).read_text(encoding="utf-8"))
    trusted = None
    if args.public_key:
        trusted = dict(CERT.XLNC_TRUSTED_CERT_PUBLIC_KEYS) if not args.only_given_keys else {}
        trusted.update(_parse_key_pairs(args.public_key))
    report = CERT.verify_status_list(doc, trusted_public_keys=trusted)
    updated = doc.get("updated_utc")
    stale = False
    if isinstance(updated, str):
        try:
            stamp = datetime.fromisoformat(updated.replace("Z", "+00:00"))
            age_days = (datetime.now(timezone.utc) - stamp).total_seconds() / 86400.0
            stale = age_days > 7
        except ValueError:
            stale = True
    else:
        stale = True
    print(f"status_trust: {report['status_trust']}")
    print(f"updated_utc: {updated}")
    print(f"stale: {str(stale).lower()}")
    if stale:
        print("warning: status list is more than 7 days old or its updated time is missing")
    if report["status_trust"] != "signed":
        print("status: unknown")
    elif args.id:
        entry = None
        for item in doc.get("certificates") or []:
            if isinstance(item, dict) and item.get("id") == args.id:
                entry = item
                break
        if entry is None:
            print(f"id: {args.id}")
            print("status: not_listed")
        else:
            print(f"id: {entry.get('id')}")
            print(f"status: {entry.get('status')}")
            print(f"date: {entry.get('date')}")
            print(f"reason: {entry.get('reason')}")
    for e in report["errors"]:
        print(f"error: {e}")
    if report["status_trust"] != "signed" or stale:
        return 1
    return 0 if report["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m aim.deploy.tools.certificate",
        description="Issue, verify, and render XLNC AIM certificates (xlnc.aim.certificate.v1).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_issue = sub.add_parser("issue", help="Issue an xlnc.aim.certificate.v1 JSON from a run_record.v1")
    p_issue.add_argument("--record", required=True, help="Path to aim.deploy.run_record.v1 JSON")
    p_issue.add_argument("--out", required=True, help="Output certificate JSON path")
    p_issue.add_argument("--pdf", help="Optional output deterministic one-page PDF path")
    p_issue.add_argument("--key-file", help="Path to 32-byte Ed25519 seed (raw or 64-char hex)")
    p_issue.add_argument("--key-env", help="Environment variable holding 64-char hex Ed25519 seed")
    p_issue.add_argument("--key-id", help="Key id for the signature (required when signing)")
    p_issue.add_argument("--certificate-id", help="Optional: supply a random certificate id that contains no personal or customer information. Leave this out to generate one automatically.")
    p_issue.add_argument("--issued-at-utc", help="Optional explicit UTC timestamp (defaults to record finished_utc)")
    p_issue.add_argument("--sample", action="store_true", help="Mark as synthetic SAMPLE — not a certificate")
    p_issue.add_argument("--measured-model", help="Name of the measured LLM, supplied by the issuer")
    p_issue.add_argument("--measured-model-version", help="Version of the measured LLM, supplied by the issuer")
    p_issue.add_argument("--issuer-log", help="Optional local append-only issuer log path")
    p_issue.add_argument(
        "--acceptance-record",
        help="Path to internal xlnc.aim.terms_acceptance_record.v1 JSON (required for non-SAMPLE certificates)",
    )
    p_issue.set_defaults(func=_cmd_issue)

    p_verify = sub.add_parser("verify", help="Verify a certificate JSON or PDF offline")
    p_verify.add_argument("certificate", help="Path to certificate JSON or PDF")
    p_verify.add_argument("--record", help="Optional run_record.v1 JSON to cross-check hashes")
    p_verify.add_argument("--public-key", action="append", default=[], help="Extra trusted key as KEY_ID=64HEX")
    p_verify.add_argument("--only-given-keys", action="store_true", help="Trust only --public-key entries")
    p_verify.add_argument("--json", action="store_true", help="Print verification report as JSON")
    p_verify.set_defaults(func=_cmd_verify)

    p_pdf = sub.add_parser("pdf", help="Render a deterministic one-page PDF from a certificate JSON")
    p_pdf.add_argument("certificate", help="Path to certificate JSON")
    p_pdf.add_argument("--out", required=True, help="Output PDF path")
    p_pdf.set_defaults(func=_cmd_pdf)

    p_ss = sub.add_parser("status-sign", help="Sign a public status list with a caller-supplied key")
    p_ss.add_argument("status", help="Path to status JSON")
    p_ss.add_argument("--out", required=True, help="Output signed status JSON")
    p_ss.add_argument("--key-file", help="Path to 32-byte Ed25519 seed (raw or 64-char hex)")
    p_ss.add_argument("--key-env", help="Environment variable holding 64-char hex Ed25519 seed")
    p_ss.add_argument("--key-id", required=True, help="Key id written into the status signature")
    p_ss.set_defaults(func=_cmd_status_sign)

    p_sv = sub.add_parser("status-verify", help="Verify a signed public status list offline")
    p_sv.add_argument("status", help="Path to status JSON")
    p_sv.add_argument("--public-key", action="append", default=[], help="Extra trusted key as KEY_ID=64HEX")
    p_sv.add_argument("--only-given-keys", action="store_true", help="Trust only --public-key entries")
    p_sv.set_defaults(func=_cmd_status_verify)

    p_status = sub.add_parser("status", help="Read a public status list and report status")
    p_status.add_argument("status", help="Path to status JSON")
    p_status.add_argument("--id", help="Certificate id to look up")
    p_status.add_argument("--public-key", action="append", default=[], help="Extra trusted key as KEY_ID=64HEX")
    p_status.add_argument("--only-given-keys", action="store_true", help="Trust only --public-key entries")
    p_status.set_defaults(func=_cmd_status)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        return args.func(args)
    except (CERT.CertificateError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

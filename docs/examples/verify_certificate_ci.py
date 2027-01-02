#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Check an AIM certificate in CI with the offline verify command.

Runs `python -m aim.deploy.tools.certificate verify` on a certificate JSON or PDF,
then compares signed fields with the values your build expects, and optionally
reads a signed status list. Standard library plus an installed xlnc-aim-deploy.
No network call is made.

Exit codes:
  0  the signature check passed and every expected value matched
  1  the signature check failed, an expected value did not match, or the status
     list says the certificate is not current
  2  the command could not run (missing file, bad arguments)
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def load_certificate(path: Path) -> dict:
    raw = path.read_bytes()
    if raw.startswith(b"%PDF-"):
        from aim.deploy import _cert_pdf as cert_pdf

        return cert_pdf.extract_certificate_from_pdf(raw)
    return json.loads(raw.decode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("certificate", help="Certificate JSON or PDF")
    parser.add_argument("--record", help="Optional run_record.v1 JSON to cross-check hashes")
    parser.add_argument("--public-key", action="append", default=[], help="Extra trusted key as KEY_ID=64HEX")
    parser.add_argument("--expect-model", help="Measured LLM name your build expects")
    parser.add_argument("--expect-model-version", help="Measured LLM version your build expects")
    parser.add_argument("--expect-pack", help="Calibration pack id your build expects")
    parser.add_argument("--expect-judge-endpoint", action="append", default=[], help="Judge endpoint your build expects (repeatable)")
    parser.add_argument("--status-list", help="Signed status list JSON to read")
    parser.add_argument("--allow-sample", action="store_true", help="Accept a SAMPLE / TEST certificate")
    args = parser.parse_args(argv)

    path = Path(args.certificate)
    if not path.is_file():
        print(f"error: file not found: {path}", file=sys.stderr)
        return 2

    cmd = [sys.executable, "-B", "-m", "aim.deploy.tools.certificate", "verify", str(path), "--json"]
    if args.record:
        cmd += ["--record", args.record]
    for key in args.public_key:
        cmd += ["--public-key", key]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode == 2:
        sys.stderr.write(proc.stderr)
        return 2
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError:
        sys.stderr.write(proc.stdout + proc.stderr)
        return 2
    print(f"signature check: status={report.get('status')} ok={report.get('ok')} exit={proc.returncode}")
    for warning in report.get("warnings") or []:
        print(f"warning: {warning}")
    for error in report.get("errors") or []:
        print(f"error: {error}")
    problems: list[str] = []
    if proc.returncode != 0 or not report.get("ok"):
        problems.append("signature check did not pass")

    try:
        cert = load_certificate(path)
    except Exception as exc:  # unreadable certificate
        print(f"error: cannot read certificate: {exc}", file=sys.stderr)
        return 2

    if cert.get("sample") and not args.allow_sample:
        problems.append("this is a SAMPLE / TEST certificate, not an AIM certificate")

    model = cert.get("measured_model") or {}
    checks = [
        ("measured LLM", args.expect_model, model.get("name")),
        ("model version", args.expect_model_version, model.get("version")),
        ("calibration pack", args.expect_pack, (cert.get("pack") or {}).get("pack_id")),
    ]
    for label, expected, actual in checks:
        if expected is None:
            continue
        if str(actual) == expected:
            print(f"match: {label} is {expected}")
        else:
            problems.append(f"{label} is {actual!r}, expected {expected!r}")
    if args.expect_judge_endpoint:
        signed = [str(x) for x in ((cert.get("scope") or {}).get("judge_endpoints") or [])]
        for endpoint in args.expect_judge_endpoint:
            if endpoint in signed:
                print(f"match: judge endpoint {endpoint} is on the certificate")
            else:
                problems.append(f"judge endpoint {endpoint!r} is not on the certificate (signed: {signed})")

    if args.status_list:
        status_cmd = [sys.executable, "-B", "-m", "aim.deploy.tools.certificate", "status", args.status_list,
                      "--id", str(cert.get("certificate_id") or "")]
        for key in args.public_key:
            status_cmd += ["--public-key", key]
        st = subprocess.run(status_cmd, capture_output=True, text=True)
        fields = dict(line.split(": ", 1) for line in st.stdout.splitlines() if ": " in line)
        print(f"status list: trust={fields.get('status_trust')} updated_utc={fields.get('updated_utc')} "
              f"stale={fields.get('stale')} status={fields.get('status')} exit={st.returncode}")
        if st.returncode != 0:
            problems.append("status list is not trusted, is stale, or could not be read")
        if fields.get("status") != "valid":
            problems.append(f"status list does not show this certificate as valid (status: {fields.get('status')})")

    for problem in problems:
        print(f"problem: {problem}")
    if cert.get("sample"):
        print("SAMPLE / TEST: not an AIM certificate.")
    if not problems:
        print("Verification check passed. This check covers only the signature and any requested matching and status checks. It makes no pass or fail decision about the LLM or its measurement.")
    else:
        print("Verification check failed. See the problems listed above about the signature or a requested matching or status check. This check makes no pass or fail decision about the LLM or its measurement.")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())

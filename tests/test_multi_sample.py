# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Synthetic multi-item SAMPLE certificate generator."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import certificate as CERT  # noqa: E402
from aim.deploy import certificate_multi as MULTI  # noqa: E402


def test_multi_sample_is_sample_and_signed_with_test_key(tmp_path):
    out = tmp_path / "sample_multi_certificate.json"
    subprocess.run([sys.executable, "-B", str(TREE / "tools" / "make_multi_sample.py"), str(out)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cert = json.loads(out.read_text(encoding="utf-8"))
    assert cert["schema"] == "xlnc.aim.certificate_multi.v1"
    assert cert["sample"] is True
    assert cert["status_label"] == "SAMPLE / TEST"
    assert cert["signature"]["key_id"] == "xlnc-cert-SAMPLE-TEST-KEY"
    seed = hashlib.sha256(b"xlnc-public-sample-throwaway-test-seed-2027-01-02").digest()
    pub = CERT._sign_ed25519(seed, b"x")[0]
    assert pub.hex() != CERT.XLNC_CERT_PUBLIC_KEY_HEX
    rep = MULTI.verify_multi_certificate(cert, trusted_public_keys={"xlnc-cert-SAMPLE-TEST-KEY": pub.hex()})
    assert rep["ok"], rep
    assert cert["sha256_record"]["item_count"] == 4
    assert len(cert["sha256_record"]["judge_identities"]) >= 1
    text = json.dumps(cert)
    assert "cal_2027" not in text
    assert "method_status" not in cert["uncertainty"]
    assert cert["scope"]["pack_id"] == "AIM public pack 2027-01 r5"


def test_multi_sample_is_deterministic(tmp_path):
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    for out in (a, b):
        subprocess.run([sys.executable, "-B", str(TREE / "tools" / "make_multi_sample.py"), str(out)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert a.read_bytes() == b.read_bytes()

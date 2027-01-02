"""Generate the synthetic multi-item SAMPLE certificate (TEST key only)."""
import hashlib, json, os, sys, tempfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tests")]
from aim.deploy import certificate as CERT
from aim.deploy import certificate_multi as MULTI
from aim.deploy import run_record as RR
from aim.deploy.tools import score_order

ORDER = REPO / "data" / "seat_orders" / "order_l10.json"
TEST_KEY_ID = "xlnc-cert-SAMPLE-TEST-KEY"
PUBLIC_PACK = "AIM public pack 2027-01 r5"
SHIFTS = [("item-1", 0.0), ("item-2", 0.25), ("item-3", -0.15), ("item-4", 0.10)]


def make(tmp, name, shift):
    p = tmp / (name + ".json")
    (tmp / "empty_store").mkdir(exist_ok=True)
    env = {"AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z", "AIM_PACKS_DIR": str(tmp / "empty_store")}
    with mock.patch.dict(os.environ, env):
        assert score_order.main(["--order", str(ORDER), "--record", str(p)]) == 0
    rec = json.loads(p.read_text(encoding="utf-8"))
    rec["run_id"] = "00000000-0000-4000-8000-00000000000" + name[-1]
    if shift:
        rec["result"]["location"] = float(rec["result"]["location"]) + shift
    rec.pop("record_sha256", None)
    rec["record_sha256"] = RR.record_digest(rec)
    return rec


def main(out_path):
    tmp = Path(tempfile.mkdtemp(prefix="multi_sample_"))
    recs = [make(tmp, name, shift) for name, shift in SHIFTS]
    cert = MULTI.issue_multi_certificate(
        recs,
        labels=[name for name, _ in SHIFTS],
        signing_seed=None,
        certificate_id="XLNC-SAMPLE-MULTI-0001",
        issued_at_utc="2027-01-02T00:00:01.000Z",
        sample=True,
    )
    # Public labels, matching the published single-item SAMPLE.
    public = json.loads((Path(__file__).resolve().parent / "multi_sample_public_wording.json").read_text(encoding="utf-8"))
    cert["sha256_record"]["pack"]["pack_id"] = PUBLIC_PACK
    cert["scope"]["pack_id"] = PUBLIC_PACK
    cert["scope"]["statements"] = list(public["scope"]["statements"])
    cert["scope"]["subject_scope"] = public["scope"]["subject_scope"]
    cert["decision_rule_statement"] = public["decision_rule_statement"]
    cert["non_claims"] = list(public["non_claims"])
    cert["validity"]["summary"] = public["validity"]["summary"]
    cert["notices"]["unsigned_warning"] = "COMMUNITY / UNSIGNED: not from a signed XLNC calibration pack. Not a credential."
    cert["uncertainty"].pop("method_status", None)
    for key in ("calibration_data_sha256",):
        if key in public["pack"]:
            cert["sha256_record"]["pack"][key] = public["pack"][key]
    cert["sha256_record"]["engine"]["build_commit"] = "0" * 40
    for block, field in (("pack", "pack_record_sha256"), ("engine", "engine_record_sha256")):
        core = {k: v for k, v in cert["sha256_record"][block].items() if k != field}
        cert["sha256_record"][block][field] = MULTI._sha256_canonical(core)
    assert cert["sample"] is True and cert["status_label"] == "SAMPLE / TEST"
    seed = hashlib.sha256(b"xlnc-public-sample-throwaway-test-seed-2027-01-02").digest()
    pub, sig = CERT._sign_ed25519(seed, MULTI.multi_signing_payload(cert))
    assert pub.hex() != CERT.XLNC_CERT_PUBLIC_KEY_HEX
    cert["signature"] = {
        "algorithm": "Ed25519",
        "key_id": TEST_KEY_ID,
        "public_key_sha256": CERT.public_key_sha256(pub),
        "signature_hex": sig.hex(),
    }
    rep = MULTI.verify_multi_certificate(cert, trusted_public_keys={TEST_KEY_ID: pub.hex()})
    assert rep["ok"], rep
    MULTI.write_multi_certificate(out_path, cert)
    print(json.dumps({"out": str(out_path), "items": cert["sha256_record"]["item_count"],
                      "item_set_sha256": cert["sha256_record"]["item_set_sha256"],
                      "judges": cert["sha256_record"]["judge_identities"]}, sort_keys=True))


if __name__ == "__main__":
    main(Path(sys.argv[1]))

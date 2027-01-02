<!-- DRAFT FOR LAW REVIEW -->
<!-- Availability date: update the line below if the public schedule changes. -->
# AIM Certificate (`xlnc.aim.certificate.v1`)

**Public availability:** likely available January 10, 2027. All availability dates are estimates, not commitments, and may change.

**Terms requirement:** Issuance begins once the buyer accepts the AIM certificate terms via an unticked acceptance box labeled `I agree to the XLNC Terms of Service, including the AIM certificates section.` (linking `Terms of Service` to `https://xlnc.co/terms#aim-certificates`). Each shareable certificate JSON holds `terms_acceptance` (`account_id`, `accepted_utc`, `terms_sha256`, `acceptance_record_id`, all nullable; the public SAMPLE uses `null` values) and never includes a person's name. The issuer keeps the internal acceptance record (`xlnc.aim.terms_acceptance_record.v1`) separately. The CLI `issue` command refuses to issue a non-SAMPLE certificate without a valid `--acceptance-record` file.

## What an AIM certificate is

An AIM certificate is a one-page PDF and matching JSON document (`xlnc.aim.certificate.v1`) wrapping one completed `aim.deploy.run_record.v1`.

An AIM certificate attests only to a measurement result of an LLM on a stated scale, at a stated time and version. It does not guarantee the quality of the LLM or its fitness for any purpose, and it does not establish that a model or a user meets any legal or regulatory requirement.

## What an AIM certificate is not

- **Not accredited:** XLNC and AIM are not accredited, and AIM certificates are not accredited certificates. XLNC issues each AIM certificate itself; an AIM certificate is not an ISO/IEC 17025 calibration certificate, an ISO/IEC 17065 or ISO/IEC 17024 certification, a government certification, or a third-party certification. References to measurement standards describe methods that informed the design and do not mean that an outside body has assessed XLNC against those standards.
- **No "certified" claims on unsigned or open-source outputs:** Outputs issued without a valid XLNC signature are labeled `COMMUNITY / UNSIGNED` and are not a credential.
- **AI outputs only:** AIM calibrations were done on AI outputs, not on people. AIM certificates have not been checked for scoring individual people. For Active CAT results: Active CAT probes candidate LLMs only. It was calibrated on AI outputs, not on people, and has not been checked for scoring individual people.
- **Decisions about people:** You may use AIM results in decisions about people, including employment decisions, but not as the sole basis for such a decision. If you use results in decisions about a person, you are responsible for the validity evidence and legal duties of that use.
- **Not a bias audit:** AIM measurements can inform your audit of an AI scoring model. AIM is not a bias audit under New York City Local Law 144 and does not calculate its impact ratios.
- **Share in full:** If you share an AIM certificate, share it in full, including its scope and limitations.

## Uncertainty, linking error, and decision rule

- **Partial range (`+/- 2 SE`):** The recorded `+/- 2 SE` range is labeled `partial range: measurement and seat calibration only; omits step, linking, drift and model uncertainty`. It is not a GUM 95% expanded uncertainty interval.
- **GUM combined uncertainty (`u_c`, `k`, `U95`):** The method is signed off internally, while step, drift, and model components are not yet measured. Until all components are measured, `u_c`, `k`, `expanded_uncertainty_95_logit`, and `interval_95` are `null` in JSON and printed as `not yet measured` on the PDF.
- **Linking error:** Every AIM certificate, in both its PDF and JSON forms, issued when linking error for its calibration has not been measured states:
  > Linking error: not yet measured for this calibration. Do not treat this linking error as zero; the actual error may be larger than the uncertainty shown.
- **Decision rule:** Every AIM certificate, in both its PDF and JSON forms, issued without a decision rule whose false-pass and false-fail rates have been measured states:
  > Decision rule: not yet measured. This certificate reports a location and uncertainty only and makes no pass or fail decision.

## Validity (no age-based expiry)

AIM certificates have **no calendar expiry** (`EVIDENCE_BASED_NO_CALENDAR_EXPIRY`). Validity is evidence-based and depends on the named calibration pack, judge endpoints, and run record. A certificate becomes invalid if a judge endpoint changes, anchor drift is detected, a SHA-256 fingerprint or Ed25519 signature check fails, or XLNC withdraws the certificate.

## Deterministic compression and signing rules

- **Canonical JSON:** `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)` encoded as ASCII.
- **Compressed record fingerprint (`compressed_record_sha256`):** SHA-256 of the deterministic RFC 1952 gzip of `canonical_json(run_record)` at compression level 9, `mtime=0`, and OS byte `0xff` (`canonical-json-ascii-gzip-level9-mtime0-osff`).
- **Certificate fingerprint (`certificate_sha256`):** SHA-256 of `canonical_json(certificate)` over the complete certificate JSON.
- **Ed25519 signature:** Computed over `b"xlnc.aim.certificate.v1\x00" + canonical_json(certificate_without_signature)`. The domain prefix separates certificate signatures from calibration pack signatures.

## Pinned XLNC production certificate public key

The verify CLI and `https://xlnc.co/verify` trust only this production public key by default (separate from the pack signing key):

- **Key ID:** `xlnc-cert-2027-01-v1`
- **Ed25519 public key (32-byte raw hex):** `9bbe70124d14fa1b4d5a205bd04b2c4b6308a4a058ec2a2c9cad42c0c54bcc73`
- **SHA-256 of raw public key:** `100314eb3f8dfacbc176835296dfe8979ccb0495122b560ae46b2fd3b8333f46`

## Verification and privacy

The verification page at `https://xlnc.co/verify` reads the selected JSON or PDF file in your browser and does not upload that file. If you open the page from a QR code, the page address sends the certificate identifier, fingerprint, and key identifier to the website.

A matching fingerprint and signature show that the certificate came from XLNC and has not changed since XLNC signed it. They do not show that the measurement result is correct or that XLNC, AIM, or the certificate is accredited. They do not by themselves show whether the certificate became invalid afterward. Until the public status and revocation list is available (likely available January 21, 2027), the verification page will not show whether XLNC has withdrawn a certificate or whether the endpoint or anchors have changed.

## CLI usage (offline)

Verification works on a `numpy`-only install. Signing uses the optional `cryptography` extra (`pip install 'xlnc-aim-deploy[certificate]'`).

```bash
# Issue an unsigned (COMMUNITY / UNSIGNED) certificate + deterministic one-page PDF
python3 -B -m aim.deploy.tools.certificate issue \
  --record run_record.json \
  --out certificate.json \
  --pdf certificate.pdf

# Issue a signed certificate using a 32-byte Ed25519 seed file or env var
python3 -B -m aim.deploy.tools.certificate issue \
  --record run_record.json \
  --out certificate.json \
  --pdf certificate.pdf \
  --key-file /path/to/seed.hex \
  --key-id xlnc-cert-2027-01-v1

# Verify a certificate JSON or PDF offline against the pinned XLNC public key
python3 -B -m aim.deploy.tools.certificate verify certificate.pdf --record run_record.json

# Render a deterministic one-page PDF from an existing certificate JSON
python3 -B -m aim.deploy.tools.certificate pdf certificate.json --out certificate.pdf
```

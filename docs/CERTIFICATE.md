<!-- Availability date: update the line below if the public schedule changes. -->
# AIM Certificate (`xlnc.aim.certificate.v1`)

**Public availability:** likely available January 10, 2027. All availability dates are estimates, not commitments, and may change.

**Terms requirement:** Issuance begins once the buyer accepts the AIM certificate terms via an unticked acceptance box labeled `I agree to the XLNC Terms of Service, including the AIM certificates section.` (linking `Terms of Service` to `https://xlnc.co/terms#aim-certificates`). Each shareable certificate JSON holds `terms_acceptance` (`accepted_utc`, `terms_sha256`, `acceptance_record_id`, all nullable; the public SAMPLE uses `null` values). It does not hold `account_id` and never includes a person's name. The issuer keeps the internal acceptance record (`xlnc.aim.terms_acceptance_record.v1`) separately. The CLI `issue` command refuses to issue a non-SAMPLE certificate without a valid `--acceptance-record` file.

## What an AIM certificate is

An AIM certificate is a one-page PDF and matching JSON document (`xlnc.aim.certificate.v1`) wrapping one completed `aim.deploy.run_record.v1`.

An AIM certificate attests only to a measurement result of an LLM on a stated scale, at a stated time and version. It does not guarantee the quality of the LLM or its fitness for any purpose, and it does not establish that a model or a user meets any legal or regulatory requirement.

Measurand: the location, on the scale stated in this certificate, of the outputs of the LLM and version named in this certificate at the stated time.

Method: AIM measurement method

Scale reference: the scale named with this measurement result is XLNC's own calibration scale. No claim of metrological traceability to the International System of Units (SI) or to a national metrology institute is made.

## What an AIM certificate is not

- **Not accredited:** XLNC and AIM are not accredited, and AIM certificates are not accredited certificates. XLNC issues each AIM certificate itself; an AIM certificate is not an ISO/IEC 17025 calibration certificate, an ISO/IEC 17065 or ISO/IEC 17024 certification, a government certification, or a third-party certification. References to measurement standards describe methods that informed the design and do not mean that an outside body has assessed XLNC against those standards.
- **Paid certificates and unsigned outputs:** XLNC issues and signs AIM certificates only under a paid purchase. Outputs from open-source AIM Deploy that XLNC has not signed remain labeled `COMMUNITY / UNSIGNED` and are not AIM certificates.
- **AI outputs only:** This certificate records a measurement of AI outputs. AIM calibrations, including Active CAT, were done on AI outputs, not on people, and neither AIM certificates nor Active CAT have been checked for scoring individual people. Active CAT probes candidate LLMs only. These limits do not prohibit employment use; the customer must provide the validity evidence and carries the legal duties.
- **Decisions about people:** Employment use of AIM results is allowed, as stated on XLNC's pricing page: "May be used in employment decisions, including hiring, promotion, pay, discipline and termination. You are solely responsible for the legal duties of that use." Neither AIM nor this certificate provides validity evidence for measuring or scoring people. Separately, the XLNC Terms of Service say: "Do not use our results as the sole basis for any decision about a person's employment, pay, promotion, education, credit, housing, insurance, or access to services." This certificate is not a conformity assessment under any law, regulation or standard.
- **Not an independent evaluation:** This certificate is not an independent evaluation of the model's fitness for any purpose.
- **Not supplier qualification:** This certificate does not establish that any supplier or component is qualified for any purpose.
- **Not a bias audit:** AIM measurements can inform your audit of an AI scoring model. AIM is not a bias audit under New York City Local Law 144 and does not calculate its impact ratios.
- **Share in full:** If you share an AIM certificate, share it in full, including its scope and limitations.

## Uncertainty, linking error, and decision rule

- **Partial range (`+/- 2 SE`):** The recorded `+/- 2 SE` range is labeled `partial range: the reported uncertainty is understated. It includes measurement and seat calibration only and omits step, linking, drift and model uncertainty; the actual error may be larger than the uncertainty shown. This partial range is not a 95% interval.`. It is not a GUM 95% expanded uncertainty interval.
- **GUM combined uncertainty (`u_c`, `k`, `U95`):** The method is signed off internally, while step, drift, and model components are not yet measured. Until all components are measured, `u_c`, `k`, `expanded_uncertainty_95_logit`, and `interval_95` are `null` in JSON and printed as `not yet measured` on the PDF.
- **Linking error:** Every AIM certificate, in both its PDF and JSON forms, issued when linking error for its calibration has not been measured states:
  > Linking error: not yet measured for this calibration. Do not treat this linking error as zero; the actual error may be larger than the uncertainty shown.
- **Decision rule:** Every AIM certificate, in both its PDF and JSON forms, issued without a decision rule whose false-pass and false-fail rates have been measured states:
  > Decision rule: not yet measured. This certificate reports a location and uncertainty only and makes no pass or fail decision.

## Validity (no age-based expiry)

AIM certificates have **no calendar expiry** (`EVIDENCE_BASED_NO_CALENDAR_EXPIRY`). Validity is evidence-based and depends on the named calibration pack, judge endpoints, and run record. A certificate becomes invalid if a judge endpoint changes, anchor drift is detected, a SHA-256 fingerprint or Ed25519 signature check fails, or XLNC withdraws the certificate.

The public status list can record `invalid` as well as `valid` and `withdrawn`. The verify page displays `valid` as Current, `invalid` as Invalid, and `withdrawn` as Withdrawn. An Invalid record is shown as: This certificate is invalid as of [date]. Reason: [category]. Do not present it as current. The only reasons for Invalid are "Endpoint changed", "Anchor drift detected" and "Fingerprint or signature check failed". A later Withdrawn record replaces Invalid. Invalid is never shown in green.

If XLNC withdraws an AIM certificate, XLNC will issue a free replacement certificate where a corrected measurement can be issued. XLNC will not issue a free replacement if it withdrew the certificate because you misused it or an AIM certificate mark.

## Recording and signing

The certificate records SHA-256 fingerprints that link it to its calibration pack and run record. XLNC signs each AIM certificate with its separate certificate key.

## Pinned XLNC production certificate public key

The verify CLI and `https://xlnc.co/verify` trust only this production public key by default (separate from the pack signing key):

- **Key ID:** `xlnc-cert-2027-01-v1`
- **Ed25519 public key (32-byte raw hex):** `9bbe70124d14fa1b4d5a205bd04b2c4b6308a4a058ec2a2c9cad42c0c54bcc73`
- **SHA-256 of raw public key:** `100314eb3f8dfacbc176835296dfe8979ccb0495122b560ae46b2fd3b8333f46`

## Verification and privacy

The verification page at `https://xlnc.co/verify` reads the selected JSON or PDF file in your browser and does not upload that file. It downloads the public status file from xlnc.co and checks the certificate's status in your browser. If you open the page from a QR code, the page address sends the certificate identifier, fingerprint, and key identifier to the website. Your browser's requests to the website are handled by Cloudflare as described in our Privacy Policy at https://xlnc.co/privacy.

A matching fingerprint and signature show that the certificate came from XLNC and has not changed since XLNC signed it. They do not show that the measurement result is correct or that XLNC, AIM, or the certificate is accredited. They do not by themselves show whether the certificate became invalid afterward. From the time the first AIM certificate is issued, the verification page shows the certificate identifier, its status, the date of that status, and, if it is withdrawn or invalid, the reason. A public status and revocation list is likely available January 21, 2027.

For a PDF, this page checks the JSON file embedded in it, including its signature, and checks that the printed certificate ID and the run record hash printed on that PDF match that JSON. It does not check all visible text on the PDF page. If the visible page and the details shown here differ, do not rely on the visible page.

## CLI usage (offline)

Verification works on a `numpy`-only install. Signing uses the optional `cryptography` extra (`pip install 'xlnc-aim-deploy[certificate]'`).

```bash
# Create an unsigned COMMUNITY / UNSIGNED output + deterministic one-page PDF (not an AIM certificate)
python3 -B -m aim.deploy.tools.certificate issue \
  --record run_record.json \
  --out certificate.json \
  --pdf certificate.pdf

# XLNC only: sign a paid AIM certificate with xlnc-cert-2027-01-v1, using the approved signing process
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

## Withdrawal when the measured model or endpoint changes


An AIM certificate does not expire with age. This certificate applies only to the LLM and version named on it. If a new named LLM or model version is released, XLNC does not withdraw the certificate for that reason, and the certificate does not apply to the new LLM or version. XLNC withdraws a certificate because of a model change only when evidence shows that the LLM version named on the certificate itself changed and a withdrawal ground in the XLNC Terms of Service applies. If the endpoint the certificate relates to changed, the reason is "Endpoint changed". If that endpoint did not change but anchor drift affecting the certificate was detected, the reason is "Anchor drift detected". If XLNC withdraws an AIM certificate, XLNC will issue a free replacement certificate where a corrected measurement can be issued. XLNC will not issue a free replacement if it withdrew the certificate because you misused it or an AIM certificate mark. Other withdrawal grounds in the XLNC Terms of Service still apply.

## Signed status list

The public status list may carry an XLNC Ed25519 signature. The verify page checks that signature against the pinned production key `xlnc-cert-2027-01-v1`. A missing or invalid status-list signature is treated as unknown status, never as valid.

The production private key stays with the issuer. Signing uses a caller-supplied key file or environment variable:

```bash
python3 -B -m aim.deploy.tools.certificate status-sign status.json --out status.signed.json --key-file SEED --key-id xlnc-cert-2027-01-v1
python3 -B -m aim.deploy.tools.certificate status-verify status.signed.json
```

## Public certificate fields and private judge endpoints (2.3.0)

Every certificate links to its run record through `record_sha256`, the SHA-256 of the canonical JSON run record. The calibration pack is shown by a public release label, such as `AIM public pack 2027-01 r5`, together with `pack_sha256`, which is the SHA-256 of the pack manifest. Ed25519 signing continues to use the same internal certificate signing prefix; the prefix itself is not stored in newly issued certificates.

Known public provider hosts and public judge model identifiers appear unchanged. Any other judge endpoint or model appears as a random opaque identifier, for example `customer-hosted endpoint (ref ep_<16 random hex>)`. New identifiers are generated for each issuance. The same identifier is used for that endpoint throughout one certificate.

Private endpoints require `--issuer-log /path/outside/repository/issuer.jsonl` on either issuance CLI. The log stores the mapping from each identifier to the real endpoint; writing a mapping sets the log's file permissions to owner-only (0600). Python callers may instead supply an empty `private_endpoint_mapping` dictionary and keep it in their private run record. Issuance is refused if neither private storage location is supplied, or if the private mapping would be written inside the package or source repository. Do not copy the private mapping into a certificate or a repository.

AIM Deploy 2.3.0 issues all new certificates with the current wording only. Both the single-run and multi-item issuers refuse to issue a certificate with 2.2.0 wording. Issuers must use 2.3.0 or later; no real certificate may be issued under 2.2.0 wording. Previously issued 2.2.0 certificates remain verifiable and are not altered. Samples from 2.2.0 remain marked SAMPLE and are not certificates.

## Printed page and embedded JSON

The PDF prints the certificate ID and `record_sha256`. For a previously issued 2.2.0 certificate, the checker uses the record hash originally printed on that certificate. When a PDF is verified, the checker reads the embedded JSON, verifies its signature, and checks that those two printed values match the embedded JSON. A mismatch is "Altered or not valid".

## Report misuse

[Report misuse](mailto:matt@xlnc.co?subject=AIM%20certificate%20report). If you think an AIM certificate has been changed or is not being presented as its terms require, email us with the certificate identifier. Please include only the information needed for your report.

## Approved-use guide core

This certificate records a measurement of AI outputs. AIM calibrations, including Active CAT, were done on AI outputs, not on people, and neither AIM certificates nor Active CAT have been checked for scoring individual people. Active CAT probes candidate LLMs only. These limits do not prohibit employment use; the customer must provide the validity evidence and carries the legal duties.

Employment use of AIM results is allowed, as stated on XLNC's pricing page: "May be used in employment decisions, including hiring, promotion, pay, discipline and termination. You are solely responsible for the legal duties of that use." Neither AIM nor this certificate provides validity evidence for measuring or scoring people. Separately, the XLNC Terms of Service say: "Do not use our results as the sole basis for any decision about a person's employment, pay, promotion, education, credit, housing, insurance, or access to services." This certificate is not a conformity assessment under any law, regulation or standard.

AIM measurements can inform your audit of an AI scoring model. AIM is not a bias audit under New York City Local Law 144 and does not calculate its impact ratios.

Share the certificate in full, including its scope and limitations. Do not present it as an accredited certificate or as a guarantee of a model's quality or fitness for any purpose. Check its status at https://xlnc.co/verify. If it is withdrawn, stop presenting it as current.

## Exports

When an export of measurement results is built, it copies verbatim from the certificate, for each result: `attestation`, all of `scope.statements` and `scope.subject_scope` (a duplicate may be shown once), the measured LLM and version, the calibration pack, `uncertainty.recorded_range_label` whenever a partial range is exported (or the stated contents of the uncertainty otherwise), `surveillance.statement`, `decision_rule_statement`, every entry in `non_claims`, and the non-accreditation notice and reproduction notice. It carries over any SAMPLE or COMMUNITY / UNSIGNED marking. It adds:

> This export reproduces the measurement result together with the attestation, scope, and limitations of the source record. The customer may use it as information for its own documentation. This export is not itself a signed AIM certificate, and it is not evidence that a model, system, or user conforms to any law, regulation, or standard. Share this export in full, including its scope and limitations.

It includes the status at the time of export in the same four fields, with a reason only from the six fixed categories, plus:

> The status shown in this export is the status at the time of export. Check xlnc.co/verify for the current status.

## Multi-item runs and SHA-256 record

`xlnc.aim.certificate_multi.v1` covers a run with one or more items or occasions under the same calibration pack, engine build, and caller-named level. Each multi-item certificate includes a `sha256_record` block linking:

- each source run record (`record_sha256`),
- the ordered item set (`item_set_sha256`),
- the calibration pack (`pack_record_sha256`, `manifest_sha256`, `table_sha256`, `calibration_data_sha256`, `pack_sha256`), and
- the scoring engine (`engine_record_sha256`, `build_commit`, `software_sha256`).

```bash
python3 -B -m aim.deploy.tools.certificate_multi issue \
  --records run1.json run2.json \
  --labels occasion-1 occasion-2 \
  --out multi_certificate.json

python3 -B -m aim.deploy.tools.certificate_multi verify multi_certificate.json \
  --records run1.json run2.json
```

## Status-entry CLI (`status.json`)

`aim.deploy.tools.certificate_status` manages unsigned `xlnc.aim.certificate_status.v1` files. Each entry contains only `id`, `status` (`valid` or `withdrawn`), `date` (`YYYY-MM-DD`), and `reason` (`null` when `valid`, or one of the fixed six withdrawal reasons: `Endpoint changed`, `Anchor drift detected`, `Fingerprint or signature check failed`, `Issued in error`, `Signing key compromised`, `Misuse`). Customer names, model names, and measurement results are rejected.

```bash
python3 -B -m aim.deploy.tools.certificate_status init --out status.json
python3 -B -m aim.deploy.tools.certificate_status add \
  --file status.json \
  --id XLNC-CERT-0123456789abcdef0123456789abcdef \
  --status withdrawn \
  --date 2027-01-02 \
  --reason "Endpoint changed"
python3 -B -m aim.deploy.tools.certificate_status validate --file status.json
```

## Exports (CSV, flat JSON summary, and draft evidence packs)

`aim.deploy.tools.certificate_export` exports single-run and multi-item certificates to a flat JSON summary (`xlnc.aim.certificate_export_flat.v1`), RFC 4180 CSV, or draft evidence-pack mappings (`general`, `eu_ai_act_art15`, `auditor_evidence`, `insurer_questionnaire`, marked `DRAFT_AWAITING_LAW_REVIEW`). Every export preserves the exact `not yet measured` wording for unmeasured components and explicitly lists missing or customer-owned fields.

```bash
python3 -B -m aim.deploy.tools.certificate_export --in certificate.json --format json --out summary.json
python3 -B -m aim.deploy.tools.certificate_export --in certificate.json --format csv --out summary.csv
python3 -B -m aim.deploy.tools.certificate_export --in certificate.json --format evidence-pack --template eu_ai_act_art15 --out evidence_pack.json
```

## Before-and-after model change comparison (as-found / as-left)

`aim.deploy.certificate_compare` links a new (`as_left`) AIM certificate to a previous (`as_found`) certificate under the same calibration pack and caller-named level (`xlnc.aim.certificate_as_found_as_left.v1`). When paired item-by-judge reads are supplied, it computes the paired text-resampled bootstrap difference (resampling items within each source so all judges of a resampled item move together) and the ICC-aware item-cluster standard error. A `NO_CHANGE_DETECTED` result carries the caveat that "No change detected" is not evidence of no change.

```bash
python3 -B -m aim.deploy.tools.certificate_compare \
  --as-found before_certificate.json \
  --as-left after_certificate.json \
  --paired-reads paired_reads.json \
  --out as_found_as_left.json
```

## Policy metadata fields (pending legal review)

`aim.deploy.certificate_policy` defines structured metadata fields (`xlnc.aim.certificate_policy_refs.v1`) for certificates XLNC issues itself: `impartiality_policy_ref`, `conflict_declaration`, `complaints_appeals_ref`, `named_signatory`, and `records_retention_ref`. Policy text awaits legal review and adoption; default records carry `status: PENDING_LAW_REVIEW_AND_ADOPTION` with null reference fields.

## Stored uncertainty components and degrees of freedom

`aim/deploy/schemas/u_c_components_v1.json` stores the interim drift component (`u_drift = 0.0178` logits pooled for all levels, Type B, `nu = 2`, label `interim: 12-day window (Dec 18 to Dec 30, 2026); long-term drift monitoring in progress`) and per-component degrees of freedom (`nu`). Because `u_step_obs` and `u_model` are not yet measured for any level and linking display is disabled across all packs (including `rc-frozen-20261025-l8l12` L10 and L11), `u_c`, `k`, and `interval_95` remain `null` and print `not yet measured`. Certificates issued by 2.3.0 do not include degrees of freedom. Missing component `nu` values are never defaulted to 30.

## Evaluator cross-checks (z and zeta scores)

`aim.deploy.certificate_evaluator` computes ISO 13528 style cross-check scores for judges (evaluators) from their paired severity shifts: z against 0 with the panel SD, z against the robust median with the robust spread (1.4826 x MAD), zeta against the assigned value 0 (no change) using each judge's posterior SD, and E_n = zeta / 2. zeta is the primary score. Action limits: |score| <= 2 satisfactory; 2 < |score| < 3 warning; |score| >= 3 action. Warning and action scores are flagged for review only. These cross-checks are informed by ISO/IEC 17043; they are not ISO/IEC 17043 proficiency tests. Scores are local surveillance results and are not printed on a customer certificate unless XLNC decides to print them.

```bash
python3 -B -m aim.deploy.tools.certificate_evaluator --in judge_shifts.json --out crosscheck_scores.json
```

## Reference data (anchor-bank manifest)

`aim/deploy/schemas/anchor_bank_manifest_v1.json` (`xlnc.aim.anchor_bank_manifest.v1`, loaded by `aim.deploy.certificate_anchor_bank`) records the anchor bank by ID, counts, hashes and summary values only; anchor text is not published. It records 152 anchors with assigned locations (128 onboarding, 24 HO1) and states "homogeneity across sources not established" and "stability monitoring in progress". Anchor bank records are modeled on reference-material practices described in ISO 17034; XLNC does not claim that the anchor bank meets ISO 17034.

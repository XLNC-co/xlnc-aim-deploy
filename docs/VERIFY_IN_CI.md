# Verify an AIM certificate in CI

A build can check an AIM certificate without a person opening the PDF. The check uses the offline `verify` command that ships with AIM Deploy. It makes no network call.

A passing signature check shows that the certificate came from XLNC and has not changed since XLNC signed it. It does not show that the measurement result is correct, and it does not by itself show whether the certificate became invalid afterward. For current status, also read a signed status list (see [Check current status](#check-current-status)).

## Install

```bash
python3 -m pip install 'xlnc-aim-deploy[certificate]'
```

Verification of a signature uses the optional `cryptography` extra. By default the command trusts only the pinned XLNC production certificate public key, `xlnc-cert-2027-01-v1` (see [CERTIFICATE.md](CERTIFICATE.md#pinned-xlnc-production-certificate-public-key)).

## Check the signature

```bash
python3 -B -m aim.deploy.tools.certificate verify certificate.pdf --json
```

The file can be the certificate PDF or the certificate JSON. For a PDF, the command reads the embedded JSON, checks its signature, and checks that the printed certificate ID and the printed record hash match that JSON and that the printed page matches a re-render of the signed JSON. PDFs printed with the AIM Deploy 2.2.0 layout are still accepted.

Add `--record run_record.json` to also cross-check the run record hashes.

| Exit code | Meaning |
|---|---|
| 0 | The signature and file verification checks passed (`"ok": true`). This is not a pass or fail decision about the LLM or its measurement. |
| 1 | The signature or file verification check failed (`"ok": false`). The `errors` list says why. This is not a pass or fail decision about the LLM or its measurement. |
| 2 | The command could not run, for example a missing file or a bad `--public-key` value. |

With `--json`, the report has `status`, `ok`, `certificate_sha256`, `key_id`, `warnings`, and `errors`. A trusted production signature reports `VERIFIED_TRUSTED`.

A SAMPLE / TEST certificate is signed with a test key, not the production key, so the default check fails with `Unknown or untrusted key_id`. That is expected: a sample is not an AIM certificate.

## Compare the certificate with your build

The signature check does not know which LLM your build uses. Compare the signed fields with your build configuration:

| What to compare | Signed field |
|---|---|
| Measured LLM name | `measured_model.name` |
| Measured LLM version | `measured_model.version` |
| Calibration pack | `pack.pack_id` |
| Judge endpoints | `scope.judge_endpoints` |

The certificate applies only to the LLM and version named on it. If your build uses a different LLM or version, the certificate does not cover that build.

## Example script

[`docs/examples/verify_certificate_ci.py`](examples/verify_certificate_ci.py) runs the `verify` command, compares the signed LLM name, version, pack, and judge endpoints with the values you pass, refuses a SAMPLE / TEST certificate unless you pass `--allow-sample`, and can read a signed status list.

```bash
python3 -B docs/examples/verify_certificate_ci.py certificate.pdf \
  --expect-model "$MODEL_NAME" \
  --expect-model-version "$MODEL_VERSION" \
  --expect-pack "$PACK_ID" \
  --expect-judge-endpoint "$JUDGE_ENDPOINT"
```

It exits 0 when the signature check passes and every expected value matches, 1 when a check fails, and 2 when it cannot run.

## GitHub Actions snippet

This is an example to copy into your own workflow. It is not a workflow in this repository.

```yaml
- name: Verify the AIM certificate
  run: |
    python3 -m pip install 'xlnc-aim-deploy[certificate]'
    python3 -B -m aim.deploy.tools.certificate verify certificate.pdf --json
```

To also compare the signed values with your build:

```yaml
- name: Verify the AIM certificate and compare it with this build
  env:
    MODEL_NAME: ${{ vars.MODEL_NAME }}
    MODEL_VERSION: ${{ vars.MODEL_VERSION }}
  run: |
    python3 -m pip install 'xlnc-aim-deploy[certificate]'
    python3 -B docs/examples/verify_certificate_ci.py certificate.pdf \
      --expect-model "$MODEL_NAME" \
      --expect-model-version "$MODEL_VERSION"
```

## Check current status

Offline signature verification does not establish current status. A signed status list records whether a certificate is valid, invalid, or withdrawn.

```bash
python3 -B -m aim.deploy.tools.certificate status status.signed.json --id XLNC-CERT-...
```

The command checks the status list signature, prints `status_trust`, `updated_utc`, and `stale`, and, with `--id`, the status of that certificate. It exits 1 when the list is not signed by a trusted key, when the list is more than 7 days old, or when its updated time is missing. A stale list is a warning about the age of the list, not an expiry of the certificate. AIM certificates have no calendar expiry.

The example script does the same with `--status-list status.signed.json`, and fails unless the list shows the certificate as `valid`.

## What this check does not do

- It does not send holder notices when a certificate changes. Check the status list again before you rely on a certificate.
- It does not check every visible line of a printed PDF against the signed JSON. Compare the printed page with the signed values shown at https://xlnc.co/verify.
- It does not make a pass or fail decision about the LLM. A certificate reports a location and uncertainty only.

GitHub Actions and Python are trademarks of their respective owners. XLNC is not affiliated with or endorsed by them.

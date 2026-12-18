# Provenance: rc-frozen-20261025-l8l12

Calibration identity: rc-frozen-20261025-l8l12+5d5934693725

This file is written by the derive script. It holds no date and no path.

## Inputs (sha256, checked before anything is written)

- Oct 25 calibration source (CANONICAL_CALIBRATION_L713_2026-10-25.json): 775ed8c5f659817e7aab3bc87f0d578ea2cc1e6f29f0cf20f965c78109a6401f
- Use labels for that source (CANONICAL_CALIBRATION_L713_2026-10-25_USE_LABELS.json): df7fd0e883cca2e3ff73d01385640d233f4c02ae2fbdc96cdc590213642659c5
- Per-level severity export, used to cross-check the cuts and the source sha, and for the family names (L713_SEVERITY_BY_LEVEL_v1.json): 171a768faaf099821cbf0d269596702472972fcbe2bc3ea2a5d0aabc039b3f6a
- Cut status words: the CUT_STATUS_BASIS table in the cut loader source of this release.
- Judge pool per level (certified pool file, POOL.json): c2e7e8c923ac9bd7c38fb3189103ebae536d3a72715eb80db874220a779c9fba
- Picker data (tie groups and pairs whose dependence is unknown, from the picker's own run on that pool): 1598ae2deb415d9248aca07a9281e3a79d80368bd9d00184cb9cfb9c463ee3d9
- Cut file with the cut SEs (real_cuts.json): 9688a39b33eb51f6a3d2fd2161080c4078ab85e0c231f37339d31f3b74b61b3b
- Research cut SE certificate r1, its SHA256SUMS: 98547fc9c458c51a7919a310896b1201cc3d74bda1af049715a3b0d2e58a3d85
- Research cut SE certificate r2 addendum, its SHA256SUMS: f3bba4800582dbf0ddda14093e1b66dda2c66cb9d9b388221eb6baa60e044422
- Record fit the cuts come from (params_ho1.json): 23a2ee14fdd93a6e1db7aea269f5c384de9ea9a8050a9ced612daae6b8adce56
- Research cut SE wording re-issue r3c, addendum sha256 7b158cc3f312ad6b039f946d9f1ccf612d0b63ac15d3490503c06864d91b78e3: wording only (the scope label and the C2-T sentence). No number changed. The shipped data/cut_se_cert_r2.json carries this re-issue, so its bytes differ from the file in the r2 certification folder named above.

## What was derived

- The six cut values come from the source cuts, unchanged, and are matched against the export.
- Each cut carries its status word and basis word.
- Judge pool, best first, as shipped (trimmed to the three open judges, see below). L10: mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash, deepseek-v4-1-flash-1017. L11: mistral-small-3-2-24b-instruct, deepseek-v4-1-flash-1017. L12: none.
- Pool rule: Per level, ordered by MCpk, best first; when a judge is unavailable the next one is taken. Only judges with Oct 25 patterns. Of a flagged pair only the better-fitting judge is in the pool.
- The pool order is taken from the certified pool file as given. This script checks it (ids known, no DNU level, no Grok, no flagged pair at one level) and does not rank judges.
- Judge rows exist at levels 10 to 12 only.
- Each cut SE is copied from the cut file at 4 decimals beside its cut's status word; nothing is computed.
- No judge severities, no judge severity errors and no scale steps are in the pack.
- severity_sign is POSITIVE_SEVERE and the signature is empty.

## Trim after derivation

The derive script's output was trimmed to the three open judges: the judge pool, the judge rows, the dependence pairs, the frame judge list and the alias table list only mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash and deepseek-v4-1-flash-1017, and the scope and label words say "makes level claims at L10 and L11 only; L12 is not covered" (Research wording, r3b). Nothing else in the pack changed. The pack in this folder is therefore not the derive script's byte output; its sha256 is in SHA256SUMS. The lines below describe the derived pack.

## Reproduce

Run the derive script twice on the same inputs and compare the three output files byte for byte.
Derive script sha256: 6d9d0ffd1d5518070436c56ee6305fa1a581515b304eaa59923257f09518ca6e
Derived pack sha256 (before the trim): 5d5934693725d1ac54a2a0293008ff9c061a33c3edf9220e38ddadcc9f669bac

This calibration is unsigned and exploratory. It is not a credential.

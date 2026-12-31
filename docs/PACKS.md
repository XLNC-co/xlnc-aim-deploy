# Calibration packs

A calibration pack is the set of files the seat scorer reads for one calibration: the step values, one release of the
published table, the judge pack in MCpk order and the routes file. Packs are versioned. A new calibration is added as
a new pack, by data alone, and every earlier pack stays in the repository and keeps scoring exactly as before.

This release ships four packs:

| pack id | kind | release | status |
|---|---|---|---|
| `rc-frozen-20261025-l8l12` | Oct 25 pack (release 1 path) | 1 | active; listed for provenance only, the seat scorer does not load it |
| `cal_2027_01_l8l12` | seats | 2, Cal-2027.01 | active; not the default |
| `cal_2027_01_b9offset_only_r4` | seats | 3, Cal-2027.01 band-9 offset only candidate r4 | active; not the default |
| `cal_2027_01_b9offset_only_r5` | seats | 3, Cal-2027.01 band-9 offset only candidate r5 | active, the default |

A pack may publish the optional manifest field `rho_cal_by_level`, an object of level keys `"8"` to `"12"` with values from 0 to 1. The seat scorer reads rho_cal from that field. An order with two or more estimated seats on a pack that does not publish the field, or that lacks the named level, is refused with `RHO_CAL_MISSING`.

## How the files are checked

`packs/INDEX.json` lists every pack with the sha256 of its `MANIFEST.json`, and names the default pack. Each
`MANIFEST.json` lists the sha256 of every file of its pack, the release of the table to read, the levels, the expected
counts of records, seats, scored seats, refused seats and identities, the allowed step provenance and the status of any
retired or deprecated seat. The loader checks each link of that chain and refuses any byte that differs, with the
refusal `SEAT_DATA_PIN_MISMATCH` or `SEAT_DATA_INVALID`.

The integrity chain is `packs/INDEX.json` -> `MANIFEST.json` -> file sha256. The release anchor sits outside that chain:
it is the sha256 of `packs/INDEX.json`, held in `aim/deploy/pack_anchor.py`. `packs verify` and `doctor` compare the
file on disk with the anchor. For this release they print:

```
packs/INDEX.json sha256 f29a3aaf37dbcf5421bcf34fd3b8dd8744e527e85ce6878b4948db2b70ca478d: matches the release anchor
```

If the file differs, the line says `DOES NOT MATCH the release anchor` and names the expected value, and `packs verify`
fails. So an edit of a shipped pack that also re-hashes its manifest and the index no longer passes `packs verify`.

After you move a copy to an offline computer, run `shasum -a 256 packs/INDEX.json` there and compare the result with the
digest above, read from this page in the public repository and not from the copy you moved. Someone who can edit the
copy can also edit the anchor and the page inside it. The shipped packs are unsigned, so the anchor shows change, not
authorship.

A manifest is never edited after its pack is added. Whether a pack is active, superseded or withdrawn is kept in the
index, so a change of status changes no byte of the pack.

Bundled packs are COMMUNITY / UNSIGNED unless a `SIGNATURE.json` is present. `packs verify` and `packs ingest` check an Ed25519 signature when one is present, against the built-in XLNC public key named by the signature's `key_id`. If you supply another key with `XLNC_PACK_PUBLIC_KEY` or `--public-key`, a signature that matches that key is labeled `SIGNED BY A NON-XLNC KEY`, never `SIGNED / CURRENT`. With an XLNC key, a valid signature inside its freshness window is `SIGNED / CURRENT`. A valid XLNC signature past `valid_until_utc` is `SIGNED / UPDATE AVAILABLE`. An unsigned pack is `COMMUNITY / UNSIGNED`. An invalid signature is refused. Signed packs ship only as `.aimpack` files, which you install as [local packs](LOCAL_PACKS.md). A pack is not a credential.

## Calibration versions

Every result names the calibration it was scored with in `calibration_version`. Release 2 keeps its form
`aim-deploy-seats-1:<step file>@<sha16>+<table file>@<sha16>`, so every Release 2 result stays valid. Packs added
later use `aim-deploy-seats-2:<pack id>@<first 16 hex digits of the manifest sha256>`.

## Free annual snapshot and paid calibration updates

- **Free open source:** Open-source AIM Deploy receives a **free baseline calibration snapshot once a year**. XLNC makes an out-of-cycle swap only if a provider shuts down an included judge endpoint, so the repository still runs out of the box.
- **Paid updates:** The separate paid subscription, **Annual Public LLM Judge Calibration Updates**, is billed annually per organization; see [current offers and pricing](../README.md#current-offers-and-pricing) for its price. It covers signed public judge calibration packs for the MHC scale. For this subscription, XLNC checks monthly for quiet provider drift and weekly for new models that are better, faster, or cheaper, and updates the calibration only when useful. The subscription renews automatically every year until canceled, and XLNC sends a renewal reminder email 30 days before renewal.

The **100-day calibration-age notice** applies to every pack, free or paid. A pack is stale when its manifest `created` date is more than 100 UTC calendar days old; exactly 100 days is not stale. Because the free baseline snapshot is released once a year, it is normal to see this notice from day 101 until you switch to the next annual free snapshot or install and select a newer signed paid update. The notice does not mean that another free snapshot is due. Scoring continues with the selected pack, and `--strict` still prints the full result and then exits 6.

## Choosing a pack

The age of a pack is counted from the `created` date in that pack's `MANIFEST.json`, in UTC calendar days. A signature `issued_at` is not used, so re-signing an old pack does not make it look fresher. A pack is stale when its age is greater than 100 days. Exactly 100 days is not stale. A missing or invalid `created` date is age unknown. Scoring still uses the pack. The location, standard error, and COMMUNITY / UNSIGNED labels stay as they are. A stale or unknown pack prints a notice on standard error. `--strict` still prints the full result, then exits 6. Existing refusal exit codes take precedence. Continuous integration can pass `--strict` to fail a job that scores with a stale pack.

The same 100-day notice applies to the free annual baseline snapshot and to signed paid packs. A free annual snapshot normally becomes stale on day 101 and remains stale until you switch to a newer pack, such as the next annual free snapshot or a newer signed paid update. See [Free annual snapshot and paid calibration updates](#free-annual-snapshot-and-paid-calibration-updates).

The scorer uses the selected pack unless you name one. With no local pack selected, that is the shipped default pack. An explicit shipped `--pack` id always reads the repository tree. An explicit installed local id loads that pack.

```
python3 -B -m aim.deploy.tools.score_order --order data/seat_orders/order_l10.json --pack cal_2027_01_b9offset_only_r5
python3 -B -m aim.deploy.tools.score_order --list-level 10 --pack cal_2027_01_l8l12
```

The judge picker takes `--pack-id` for the seats it reads. With no `--pack-id`, it uses the selected pack. Its `--pack` flag still names the pack file, which needs to come from the same pack as the seats. A pack id that is neither a shipped seat pack nor an installed local pack is refused with `PACK_UNKNOWN` (exit 4).

## Retired and deprecated seats

A pack can mark a judge's seats as **deprecated**: they still score, and each result that uses one carries the warning
`SEAT_DEPRECATED`. A pack can mark a judge's seats as **retired**: under that pack an order that names a retired seat
is refused with `SEAT_RETIRED` (exit 3), and the picker never seats it. To score ratings you already hold from a
retired seat, name an earlier pack in which it was active with `--pack`. That pack scores them as it always did.

## The packs command

```
python3 -B -m aim.deploy.tools.packs list
python3 -B -m aim.deploy.tools.packs show PACK_ID
python3 -B -m aim.deploy.tools.packs verify [PACK_ID | --all]
python3 -B -m aim.deploy.tools.packs diff PACK_A PACK_B
python3 -B -m aim.deploy.tools.packs replay [PACK_ID | --all]
python3 -B -m aim.deploy.tools.packs update --prior PACK_ID --pack-id NEW_ID --label LABEL --created YYYY-MM-DD [--new-estimates FILE] [--a0 X] [--retire IDENTITY@ISO_INSTANT] [--deprecate IDENTITY] [--reason TEXT]
python3 -B -m aim.deploy.tools.packs ingest packs/NEW_ID [--make-default]
python3 -B -m aim.deploy.tools.packs status PACK_ID active|superseded|withdrawn
```

The command reads and writes local files only. It makes no network call and reads no key.

- `verify` checks the chain, the release anchor, the expected counts, the parent pack, the changelog section, and that the pack file,
  the routes file and the table describe the same seats in MCpk order.
- `diff` lists the seats added, removed, retired or deprecated, and each seat whose severity, seat standard error,
  MCpk or rank changed.
- `replay` scores each stored order of a pack's replay file again with that pack and compares the result.
- `update` writes a candidate folder `packs/NEW_ID/`: a new release of the table, the pack file and the routes
  file to match, and a draft manifest. It changes nothing else.
- `ingest` fills in the sha256 values, writes `MANIFEST.json` and a `SHA256SUMS` that lists `MANIFEST.json` and
  every file the manifest names, adds the pack to the index and
  its section to `packs/CHANGELOG.md`, records `tests/replay/NEW_ID.json` from the parent's orders, and runs
  `verify` and `replay` on every pack. With `--make-default` the new pack becomes the default and the old
  default is marked superseded. If any check fails, every file it wrote is put back.

After an ingest, update the release anchor in `aim/deploy/pack_anchor.py`, the pin in `tests/test_pack_index.py` and the
digest in `docs/PACKS.md` to the new sha256 of `packs/INDEX.json`, which `ingest` prints as `index_sha256`.

## The severity update

`update --new-estimates` updates seat severities and seat standard errors only. Each seat (one identity at one
level) takes the prior pack's value as the prior and the new estimate as the data:

- precision = a0 / SE0² + 1 / SE1²
- severity = (a0 · b0 / SE0² + b1 / SE1²) / precision
- standard error = 1 / √precision

Example: a seat with SE0 = 0.41913 and a new estimate with SE1 = 0.30 gives a seat standard error of 0.2439, a 41.8%
cut.

Guards:

1. When the new estimate differs from the prior by 0.5 logit or more, the seat is not pooled. The new estimate replaces
   it, and the manifest records the seat as replaced.
2. a0, the weight of the prior, is above 0 and at most 1. It is recorded in the manifest. The default is 1.
3. The estimates file must name the prior pack's step file sha256 and release label: the same linked frame. Otherwise
   it is refused with `FRAME_MISMATCH`.
4. Step values are never updated by this command. A FIXED_ROW seat, whose severity is the mean of its step values, is
   refused with `FIXED_ROW_NOT_UPDATED`. A change of step values needs a full refit and a new pack.
5. When the estimates carry MCpk values, the order of each level is computed again under the tie rule, and `verify`
   checks it.

The estimates file has this form:

```json
{"schema": "aim.deploy.seat_estimates.v1",
 "frame": {"step_values_sha256": "<sha256 of the prior pack's step file>", "release_label": "Cal-2027.01"},
 "estimates": [{"identity": "<identity>", "level": 10, "severity": -1.0, "se": 0.3}]}
```

Every derived pack keeps the single-family label of its parent. The update changes no scoring rule. The Mode 1 hold,
the L11 ceiling and the default of one seat per order stay as they are. This release makes no live judge call.

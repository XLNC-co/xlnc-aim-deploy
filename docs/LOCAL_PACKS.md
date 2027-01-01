# Local calibration packs

AIM Deploy can install a calibration pack from a local file. Nothing in this path calls a network, a telemetry endpoint, or an XLNC server. Scoring still uses the pack files on disk.

## Two layers

- **Shipped packs** live in the repository `packs/` tree and `packs/INDEX.json`. Those files are read-only.
- **Local packs** live in `~/.aim-deploy/packs/` by default. Set `AIM_PACKS_DIR` to use another folder.

Installing a pack never selects it. Scoring keeps the shipped default until you select a local pack.

## Free annual snapshot and paid calibration updates

Shipped packs come from the open-source AIM Deploy repository.

- **Free open source:** Open-source AIM Deploy receives a **free baseline calibration snapshot once a year**. XLNC makes an out-of-cycle swap only if a provider shuts down an included judge endpoint, so the repository still runs out of the box.
- **Paid updates:** The separate paid subscription, **Annual Public LLM Judge Calibration Updates**, costs US$3,600 per organization per year. It covers signed public judge calibration packs for the MHC scale. For this subscription, XLNC checks monthly for quiet provider drift and weekly for new models that are better, faster, or cheaper, and updates the calibration only when useful. The subscription renews automatically every year until canceled, and XLNC sends a renewal reminder email 30 days before renewal.

The **100-day calibration-age notice** applies to every pack, free or paid. A pack is stale when its manifest `created` date is more than 100 UTC calendar days old; exactly 100 days is not stale. Because the free baseline snapshot is released once a year, it is normal to see this notice from day 101 until you switch to the next annual free snapshot or install and select a newer signed paid update. The notice does not mean that another free snapshot is due. Scoring continues with the selected pack, and `--strict` still prints the full result and then exits 6.

Install and select a newer paid pack to switch to its calibration. A signature's `valid_until_utc` status is separate from the 100-day calibration-age notice, which counts from the pack manifest's `created` date. Re-signing a pack does not reset that age.

## Verify and install

A customer pack is a `.aimpack` zip, an unpacked folder, or a folder dropped in `<store>/inbox/`.

```
python3 -B -m aim.deploy.tools.local_packs verify path/to/pack.aimpack
python3 -B -m aim.deploy.tools.local_packs install path/to/pack.aimpack
```

Verification checks the archive layout, the v1 manifest, `SCALE.json`, every file hash, and the Ed25519 signature when `SIGNATURE.json` is present. Signatures are checked against the bundled XLNC public keys. The `XLNC_PACK_PUBLIC_KEY` environment variable is ignored for local packs.

A signed pack inside its `valid_until_utc` window is `SIGNED / CURRENT`. A signed pack past that instant is `SIGNED / UPDATE AVAILABLE`. Freshness uses the local clock only. A signature shows who issued a pack and that it has not changed. It is not proof that its values are accurate.

An unsigned pack is `COMMUNITY / UNSIGNED`. Install it only with an explicit opt-in:

```
python3 -B -m aim.deploy.tools.local_packs install path/to/pack.aimpack --allow-unsigned
```

A pack id that already ships in `packs/INDEX.json` is refused.

A pack id that is already installed with different content is refused with `PACK_ID_IN_USE`. To replace that pack, add `--replace`. If the replaced pack was selected, its selection is cleared and the command says so, so the new build is not used until you select it.

An unsigned build never replaces a signed one, even with `--replace`. It is refused with `UNSIGNED_REPLACES_SIGNED`. Remove the signed pack first.

A pack is refused with `PACK_VALUES_INVALID` when a seat standard error is not finite or not above 0, or when a severity or a step value is not finite.

`SCALE.json` may set `min_app_version` as three dotted integers. This app is 2.1.1. A pack that asks for a newer app is refused with `PACK_APP_TOO_OLD`. Apps already shipped, including 2.0.0, only check that `min_app_version` is present, so they will install a pack that asks for 2.1.0. State the minimum app version outside the pack until those apps are updated.

`SCALE.json` may also declare an optional `item_bank` object with `passive_bank_id` and `sha256`. Allowed ids are `mhc_passive_narrowband_v3` and `mhc_canonical_items_v1`. The hash is the sha256 of that shipped bank file. Packs carry no item text. An unknown id or a hash mismatch is refused with `PACK_ITEM_BANK_UNKNOWN` at verify and install.

## Select a scale and roll back

```
python3 -B -m aim.deploy.tools.local_packs list
python3 -B -m aim.deploy.tools.local_packs select PACK_ID --scale mhc
python3 -B -m aim.deploy.tools.local_packs select --shipped-default --scale mhc
python3 -B -m aim.deploy.tools.local_packs remove PACK_ID
python3 -B -m aim.deploy.tools.local_packs store
```

`select` switches the active pack for one scale. `--shipped-default` returns that scale to the shipped pack. `remove` moves a local pack into `<store>/.trash/` and, if that pack was active, falls back to the shipped default. Shipped packs cannot be removed.

An installed pack is checked again each time it is listed. A pack that fails that check is listed as `FAILED VERIFICATION` with its problems, whatever label it had when it was installed.

An unsigned pack can send a judge to another model than the shipped packs do. Before a live run, `live_judge` lists each such judge with both models and calls no judge unless you add `--accept-rerouted-judges`. The local UI lists them and asks you to confirm. The MCP tool needs `accept_rerouted_judges`.

Each change of the selected pack adds one line to `selection_history.jsonl` in the store: the UTC time, the source (`cli`, `ui` or `mcp`, or `not stated` for a library call that names none), the action, the scale, and the old and the new pack id (null is the shipped default). The file stays in the local pack store.

Add `--json` to `list`, `verify`, and `install` for machine-readable output.

## Scoring and listing

Every scoring and listing command resolves the pack through the same selector:

- With no `--pack`, the selected pack for `mhc` is used, or the shipped default when none is selected.
- An explicit shipped id always reads the repository tree.
- An explicit installed local id loads that pack after re-verification.
- An unknown id is refused with `PACK_UNKNOWN` and exit 4.
- An installed pack that is not selected changes nothing.
- A corrupt `registry.json` is refused. A missing registry uses the shipped default.

The command-line scorer, the seat picker, judge access, live judge scoring, the local app, MCP, Inspect, and the Harbor seat child all follow that selection. Direct library calls that omit seat data still load the shipped default.

`--pack` and `--routes` on the seat picker and judge access commands stay caller-supplied files. When you pass them, they need to come from the same pack as the seats.

A local pack with a valid `item_bank` declaration uses that shipped bank. A local pack with no declaration keeps the legacy 8-item bank. Shipped r5 keeps the Passive v3 bank.

A verification failure of an installed pack, an invalid registry, or a pack that needs a newer app is refused on scoring paths with `SEAT_DATA_INVALID` and exit 4. MCP keeps the local refusal code string.

## What stays unchanged

Shipped `packs/` bytes stay as they are. Replay of a shipped pack id always reads the repository tree. Local packs are re-checked for signature and file hashes every time they are loaded. Direct library calls to the seat scorer that pass no seat data keep the shipped default.

# Local calibration packs

AIM Deploy can install a calibration pack from a local file. Nothing in this path calls a network, a telemetry endpoint, or an XLNC server. Scoring still uses the pack files on disk.

## Two layers

- **Shipped packs** live in the repository `packs/` tree and `packs/INDEX.json`. Those files are read-only.
- **Local packs** live in `~/.aim-deploy/packs/` by default. Set `AIM_PACKS_DIR` to use another folder.

Installing a pack never selects it. Scoring keeps the shipped default until you select a local pack.

## Verify and install

A customer pack is a `.aimpack` zip, an unpacked folder, or a folder dropped in `<store>/inbox/`.

```
python3 -B -m aim.deploy.tools.local_packs verify path/to/pack.aimpack
python3 -B -m aim.deploy.tools.local_packs install path/to/pack.aimpack
```

Verification checks the archive layout, the v1 manifest, `SCALE.json`, every file hash, and the Ed25519 signature when `SIGNATURE.json` is present. Signatures are checked against the bundled XLNC public keys. The `XLNC_PACK_PUBLIC_KEY` environment variable is ignored for local packs.

A signed pack inside its `valid_until_utc` window is `SIGNED / CURRENT`. A signed pack past that instant is `SIGNED / UPDATE AVAILABLE`. Freshness uses the local clock only.

An unsigned pack is `COMMUNITY / UNSIGNED`. Install it only with an explicit opt-in:

```
python3 -B -m aim.deploy.tools.local_packs install path/to/pack.aimpack --allow-unsigned
```

A pack id that already ships in `packs/INDEX.json` is refused.

## Select a scale and roll back

```
python3 -B -m aim.deploy.tools.local_packs list
python3 -B -m aim.deploy.tools.local_packs select PACK_ID --scale mhc
python3 -B -m aim.deploy.tools.local_packs select --shipped-default --scale mhc
python3 -B -m aim.deploy.tools.local_packs remove PACK_ID
python3 -B -m aim.deploy.tools.local_packs store
```

`select` switches the active pack for one scale. `--shipped-default` returns that scale to the shipped pack. `remove` moves a local pack into `<store>/.trash/` and, if that pack was active, falls back to the shipped default. Shipped packs cannot be removed.

Add `--json` to `list`, `verify`, and `install` for machine-readable output.

## What stays unchanged

Shipped `packs/` bytes stay as they are. Replay of a shipped pack id always reads the repository tree. Local packs are re-checked for signature and file hashes every time they are loaded.

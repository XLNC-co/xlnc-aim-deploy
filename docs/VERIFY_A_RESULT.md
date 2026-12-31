# Verify a result

A run record says what produced a result, so that you or someone else can check it later. It is a separate JSON document with the schema `aim.deploy.run_record.v1`. The scoring result itself does not change: it sits inside the record as the scorer wrote it, with no key added or removed.

Writing a record and checking one add no network call and need no key.

## What the record holds

| Part | What it says |
|---|---|
| `run_id`, `status` | A random id for this run, and whether it is `COMPLETE`, `INCOMPLETE` or `REFUSED`. |
| `started_utc`, `finished_utc`, `clock_source` | The times in UTC and the clock they come from. |
| `build` | The build id and commit of AIM Deploy, and whether tracked files were changed after that commit. An installed copy with no git data says `unknown`. |
| `environment` | The Python, numpy and operating system versions. |
| `inputs` | The `input_sha256` and the length in bytes of each input. The input text itself is not stored here. |
| `pack`, `calibration` | The calibration pack id, how the pack was chosen, its `manifest_sha256`, its signature status, and its age at run time. |
| `engine` | The hashes of the two pinned engine files. |
| `judges` | For each read of a live run: the model asked for, the model name the provider returned, the settings sent, `prompt_sha256` and `reply_sha256`. When the reply names no model, the record says `model name not returned`. |
| `ratings_source` | Where the ratings came from. See [Where the ratings came from](#where-the-ratings-came-from). |
| `order`, `ratings_are` | The seat order that was scored, and whether its ratings count as repeat calls or distinct items. |
| `result` | The scoring result, unchanged. |
| `record_sha256` | The record digest: the sha256 of the record without this field. |

An `INCOMPLETE` record has no location. A run that stopped early is never recorded as a 0.

## Write a record

Score ratings you already hold and write the record to a path you choose:

```
python3 -B -m aim.deploy.tools.score_order --order ORDER.json --record PATH
```

The printed result is the same with and without `--record`. A file already at `PATH` is replaced.

`live_judge` writes `<OUT>.record.json` beside the `--out` file, or writes to the path you give with `--record PATH`.

The MCP tools `aim_score_order` and `aim_live_judge` return the run record beside the result.

## Raw judge replies

By default a raw judge reply is stored only as its sha256, because a reply can quote the input text. To keep the full replies in the record, add `--save-raw-replies` to `live_judge`. Over MCP, full replies are kept only when the person who runs the server sets `AIM_MCP_SAVE_RAW_REPLIES=1`. An agent that calls the tool cannot turn this on.

A record with full replies can hold parts of your text. Store it with the same care as the text.

## Recompute the input hash

`input_sha256` is the sha256 of the UTF-8 bytes of the text, with no normalization. One changed space or line break gives another hash. For a text file:

```
python3 -c "import hashlib; print(hashlib.sha256(open('TEXT.txt', encoding='utf-8').read().encode('utf-8')).hexdigest())"
```

For a file with plain line feeds, `shasum -a 256 TEXT.txt` prints the same value. A Windows line ending is read as one line feed, so for such a file `shasum` prints another value.

With `--items`, each text of the file has its own hash. `score_order` sees ratings and never the text, so its record holds the hash of the seat order file instead. Check that one with `shasum -a 256 ORDER.json`.

## Check a record

```
python3 -B -m aim.deploy.tools.verify_record RECORD.json
```

The command checks the sha256 values in the record, checks that the calibration pack installed here is the pack of the record, scores the seat order in the record again, and compares the two results. Numbers must agree within 1e-9. Everything else must agree exactly.

| Answer | Exit | What it means |
|---|---|---|
| `MATCH` | 0 | The record matches its own digest, and scoring its order again gives the same result. |
| `MISMATCH` | 1 | The record was changed, or scoring its order again gives another result. The first differences are listed. |
| `CANNOT CHECK` | 2 | The check could not be made, for example because the pack is not installed here or the run did not finish. The reason is given. |

`MATCH` says that these ratings give this result with this pack. It does not say that the ratings are right, and it is not a pass. A result is a location with its standard error. See [CERTAINTY.md](CERTAINTY.md) for its limits.

## Multi-item exports

In an adaptive or portfolio run of the local app, judges rate the text on single items. The order block of such an export has the schema `aim.deploy.multi_item_order.v1`. It names the level, the pack, the item bank, and the judge and item of each rating. It is scored with the multi-item calculation, so it is checked with `verify_record`, not `score_order`. Give the whole export, because the order block alone holds no result to compare:

```
python3 -B -m aim.deploy.tools.verify_record EXPORT.json
```

The run record of such a run holds the same order, so `verify_record` checks it too. A record of a demo run, or of a run that ended early, holds no result, so the answer is `CANNOT CHECK`.

The three answers are the same as above. An export has no digest of its own, so the answer covers its order and its result, and no other part of the file. `score_order` refuses the order block with `ORDER_MALFORMED`.

Every export says how the pack was chosen: named for the run, selected, or the default. The local app refuses to switch the pack while a run is in progress (`PACK_SWITCH_BLOCKED`).

## What the digest does not show

The record digest shows accidental change only. It is not a signature: a person who edits a record on purpose can also write a new digest. For evidence against deliberate edits, an organization can sign the digest with its own key and keep the signature beside the record. Such a signature is that organization's own statement and never an XLNC mark.

## Where the ratings came from

`ratings_source` is `mock`, `live` or `supplied`:

- `mock`: made-up ratings from demo mode or a stand-in judge;
- `live`: ratings that judges returned during this run;
- `supplied`: ratings you gave to the scorer. AIM Deploy cannot check where they came from.

Every mock export and every mock result view opens with this line:

```
MADE-UP RATINGS. Demo only. Not a measurement.
```

Do not report the location of a mock run as a result.

## Distinct items

Declaring `"ratings_are": "distinct_items"` in a seat order sets the repeat-call correlation to 0. When a judge gave more than one rating, that lowers the reported standard error. The record holds the declaration, so a reader can see it. See [EXPORT_TO_SEAT_ORDER.md](EXPORT_TO_SEAT_ORDER.md).

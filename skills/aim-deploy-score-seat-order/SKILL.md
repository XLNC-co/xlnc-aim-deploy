---
name: aim-deploy-score-seat-order
description: Score LLM judge ratings of one text with AIM Deploy and get a location with a standard error, using judge severities from a calibration pack.
license: Apache-2.0
compatibility: Needs Python 3.12 or later, git, and numpy 2.x. Runs locally from a git checkout. Offline scoring makes no network calls. Live judge calls are optional and need the user's own provider key. The command line and MCP server use Venice.ai (VENICE_API_KEY). The local app can also use other providers that it lists, or a custom HTTPS endpoint you enter.
metadata:
  author: XLNC
  homepage: https://xlnc.co/aim-deploy?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027
  source: https://github.com/XLNC-co/xlnc-aim-deploy
  version: "0.1.0-draft"
---

# Score a seat order with AIM Deploy

A judge's severity can change when the provider updates the endpoint. When an
evaluation score moves after a release, a raw average of judge ratings cannot
tell you whether the model changed or the judge did. AIM Deploy scores the
ratings with a many-facet Rasch model, separates judge severity from where the
text sits on the scale, and returns a location in logits with a standard error.

## When to use this skill

- You hold LLM judge ratings of a text and want a location with a standard error.
- An evaluation score moved and you want a score that takes each judge's
  calibrated severity into account. This does not detect a new change in a judge;
  that needs a new calibration.
- You want to list which calibrated judge seats exist at one MHC level.

Do not use this skill to produce a pass or fail, a grade, or a credential. AIM
Deploy returns a location and a standard error. It does not decide pass or fail.

## Rules for reporting results

1. Report the location together with its standard error and range. Never report
   the location alone.
2. A refusal is a valid result. It is never a 0, never a pass, and never a fail.
   Report the refusal code and message as they are printed, and say the order
   was not scored.
3. The bundled calibration packs are labeled COMMUNITY / UNSIGNED. Never call
   them certified, validated, or a credential. Keep the pack notice in the output.
4. Do not turn the result into a level claim. The level is the one the caller named.
5. Do not describe a stopped result as a verified 80% or 95% result. The stop
   rule is marked UNCERTIFIED in the repository.

## Setup (once, local)

```bash
git clone https://github.com/XLNC-co/xlnc-aim-deploy.git
cd xlnc-aim-deploy
python3 -m pip install -r requirements.txt
```

There is no PyPI package yet. Run every command from the repository root.

## Step 1. List the seats for a level

```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"skill","version":"0"}}}' '{"jsonrpc":"2.0","method":"notifications/initialized"}' '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"aim_list_seats","arguments":{"level":10}}}' | bin/aim-deploy-mcp
```

Or, if the AIM Deploy MCP server is already connected in your client, call the
tool `aim_list_seats` with `{"level": 10}`. Levels run from L8 to L12.

Use the returned seat identity strings exactly as printed in the order. An
identity the pack does not know is refused (for example IDENTITY_UNKNOWN).

## Step 2. Build the seat order

A seat order is one JSON document:

```json
{
  "schema": "aim.deploy.seat_order.v1",
  "level": 10,
  "ratings": [
    {"identity": "<seat identity>", "category": 5}
  ]
}
```

- `schema` must be `aim.deploy.seat_order.v1`.
- `level` is an integer from 8 to 12.
- Each rating has `identity` (a seat identity string) and `category` (a whole
  number from 0 to 8, the MHC order the judge read in the text).
- Optional `ratings_are`: `"distinct_items"` if the ratings are of different
  items. If omitted, several ratings of one text by one judge count as repeat
  calls of one prompt, and the standard error is corrected for that.

See `examples/order_l10.json` for a complete example from the repository.

## Step 3. Score the order (offline, no key)

From the repository root, with the order on standard input:

```bash
python3 -B -m aim.deploy.tools.score_order --order - < my_order.json
```

With no `--pack`, the command uses the selected pack, or the shipped default when none is selected. `--pack` may name a shipped pack id or an installed local pack id.

The command prints one JSON document. Exit code 0 means a result was printed.
Exit codes 3, 4, 5 and 70 mean a refusal was printed. Exit code 64 means bad
arguments.

If the MCP server is connected, you can instead call `aim_score_order` with
`{"order": <seat order object>}`, or with `{"level": 10, "ratings": [...]}`.

## Step 4. Read the result

- `scored`: true if the order was scored, false if it was refused.
- `location`: the estimated location of the text, in logits, on the Oct 25,
  2026 linked calibration scale.
- `se`: the standard error of the location, corrected for local dependence.
- `range_low`, `range_high`: the location plus or minus 2 standard errors. It is
  a range, not a bound.
- `block_lines`: plain-language lines that carry the pack notice, the location,
  the standard error, the range, and what the standard error leaves out. Quote
  these lines with the result.
- `refusal`: present when `scored` is false. It has a code, a message, and a kind.

For a readable block instead of JSON, add `--format text`.

## Step 5. Report

Write a short report with:

1. The location, the standard error, and the range.
2. The level the caller named.
3. The pack notice, including COMMUNITY / UNSIGNED.
4. What the standard error leaves out, as printed.
5. If refused: the refusal code and message, and the words "not scored".

## Optional: live judge calls

Only if the user asks for live judges and has set their own Venice.ai key in
`VENICE_API_KEY`, the MCP tool `aim_live_judge` collects ratings on one text and
can score them. It makes paid calls to Venice.ai with the user's key. The tool is
off unless the user starts the MCP server with `AIM_MCP_LIVE=1`; if it is refused
with `LIVE_DISABLED`, tell the user and do not turn it on yourself. Never set,
print, or ask for the key yourself. Offline scoring of ratings the user already
holds never needs it.

## Reference

- `references/refusals-and-limits.md`: refusal handling and result limits.

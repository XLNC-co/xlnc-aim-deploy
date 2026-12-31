# Model Context Protocol server

AIM Deploy ships a thin stdio Model Context Protocol (MCP) server. It speaks JSON-RPC 2.0 and implements `initialize`, `notifications/initialized`, `tools/list`, and `tools/call`.

```
python3 -B -m aim.deploy.mcp
```

The server reads and writes MCP messages on standard input and standard output. It makes no network call of its own except when `aim_live_judge` is called with `VENICE_API_KEY` set.

## Tools

- `aim_list_seats`: list the calibrated seat identities for one MHC level (L8 to L12) from a calibration pack. Use this when you need the exact seat identity strings for a level before scoring ratings or calling live judges. Input `level` is 8 to 12 or L8 to L12; optional `pack` selects a pack id and otherwise uses the selected pack, or the shipped default when none is selected. Returns `pack_id`, `level`, the seat identity list, `pack_status`, and `pack_notice`. Bundled packs are COMMUNITY / UNSIGNED and are not a credential. A refusal is a valid result and is never a 0 or a pass/fail flag.
- `aim_score_order`: score a seat order of judge ratings (`aim.deploy.seat_order.v1`) with the calibrated seats and return the location in logits on the Oct 25, 2026 linked calibration scale, its standard error, and the pack status. The location is a measurement, not a pass or fail. Use this when you already hold ratings and want an offline score with no live calls and no key. Give either `order` (a seat order object or its JSON text) or both `level` and `ratings`; each rating names a seat identity and a whole-number `category` from 0 to 8, the MHC order the judge read in the text. Optional `pack` selects a pack id and otherwise uses the selected pack, or the shipped default when none is selected. An order document may include optional `ratings_are`: `repeat_calls` or `distinct_items`. Use `distinct_items` only when the ratings are of different items. If omitted, several ratings of one text by one judge count as repeat calls of one prompt. Returns `scored`, `location`, `se`, `pack_status`, `pack_notice`, and the full result document. Bundled packs are COMMUNITY / UNSIGNED and are not a credential. A refusal is a valid result and is never a 0 or a pass/fail flag.
- `aim_live_judge`: run opt-in BYOK live judge scoring on one text using `VENICE_API_KEY` from the environment. This tool makes live calls to Venice.ai with that key, which can cost money. Use this only when you intend to call live judges; for ratings you already hold, use `aim_score_order`. Required inputs are `text`, `level`, and `judges`. The built-in Model of Hierarchical Complexity (MHC) scale prompt is used unless a prompt override is given. Optional `reads` is the fixed read count when `mode` and `se_target` are omitted. Optional `pack` selects a pack id. Optional `score` defaults to true and, when true, also scores the collected order. Optional `mode` (`fast` or `full`) and `se_target` turn on adaptive early stopping. `fast` and `full` are the names of the two stopping settings. The stop rule is marked UNCERTIFIED, so do not read a stopped result as a verified percentage claim. Optional `se_target` (a positive float, in logits) stops once canonical `SE_test` is at or below that target. Optional `max_dollars` with `cost_table` stops before the next judge call when counted dollars plus that call's reserved local table cost would exceed the limit. The table is a local file of one fixed dollar amount per judge call for each Venice model; it is not priced from Venice `cost.usd` or from token counts. A model missing from the table stops a dollar-limited run because the cost is unknown. Optional `max_seconds` stops before the next judge call when monotonic elapsed time from the start of the run has reached that limit. A dollar or time stop stays not decided yet. Omit both to keep the fixed `reads` count. Omit the new limits to keep today's behavior. Before the first call the tool checks that the seats of the named judges can be scored, unless `score` is false and neither `mode` nor `se_target` is given. If they cannot, it returns the refusal and `No judge was called.` Returns the seat order and, when scoring is on, the location, standard error, pack status, and result document. Bundled packs are COMMUNITY / UNSIGNED and are not a credential. A refusal is a valid result and is never a 0 or a pass/fail flag.

Offline scoring with `aim_list_seats` and `aim_score_order` needs no key.

## When a live run stops early

If a judge call fails and the run cannot continue, `aim_live_judge` returns an error result with `error`, `code`, `partial`, `stop_reason`, and `order`. `partial` is true, and `order` is a seat order with the ratings collected before the stop. Keep it: those calls are already paid for, and `aim_score_order` can score it offline. A failed read is a missing read, never a 0.

The command line tool `live_judge` also writes each rating to `<OUT>.journal.jsonl` as it arrives, saves the partial seat order, and exits 7. Run it again with `--resume JOURNAL` to continue without repeating paid calls. See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Claude Code

```
claude mcp add aim-deploy -- python3 -B -m aim.deploy.mcp
```

Or in Claude Code MCP settings:

```json
{
  "mcpServers": {
    "aim-deploy": {
      "command": "python3",
      "args": ["-B", "-m", "aim.deploy.mcp"]
    }
  }
}
```

## OpenAI (Codex / ChatGPT)

Codex CLI:

```
codex mcp add aim-deploy -- python3 -B -m aim.deploy.mcp
```

ChatGPT desktop MCP config:

```json
{
  "mcpServers": {
    "aim-deploy": {
      "command": "python3",
      "args": ["-B", "-m", "aim.deploy.mcp"]
    }
  }
}
```

## Grok

```json
{
  "mcpServers": {
    "aim-deploy": {
      "command": "python3",
      "args": ["-B", "-m", "aim.deploy.mcp"]
    }
  }
}
```

## Google (Gemini CLI)

```
gemini mcp add aim-deploy python3 -B -m aim.deploy.mcp
```

Or in Gemini CLI settings:

```json
{
  "mcpServers": {
    "aim-deploy": {
      "command": "python3",
      "args": ["-B", "-m", "aim.deploy.mcp"]
    }
  }
}
```

Set `VENICE_API_KEY` in the client environment before calling `aim_live_judge`. The key is never written to disk by this server.

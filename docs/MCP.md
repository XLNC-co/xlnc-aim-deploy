# Model Context Protocol server

AIM Deploy ships a thin stdio Model Context Protocol (MCP) server. It speaks JSON-RPC 2.0 and implements `initialize`, `notifications/initialized`, `tools/list`, and `tools/call`.

```
/absolute/path/to/xlnc-aim-deploy/bin/aim-deploy-mcp
```

Replace `/absolute/path/to/xlnc-aim-deploy` with the full path of your clone, here and in every example below. Run `./start.sh` once first: it creates `.venv` and installs numpy, which `aim_score_order` needs. The launcher uses `.venv/bin/python3` when it is there.

Give the client the absolute path of the launcher. A client can start the server from any folder, and `python3 -m` looks for code in that folder first. Another project's files could then run in place of AIM Deploy, with your environment and any key in it. The launcher finds its own clone and never imports code from the current folder.

After a `pip` install there is no clone. Use the installed command `aim-deploy-mcp` in place of the launcher path. `command -v aim-deploy-mcp` prints its absolute path.

The server reads and writes MCP messages on standard input and standard output. It makes no network call of its own except when `aim_live_judge` is called, and that tool is off unless the operator starts the server with `AIM_MCP_LIVE=1` and `VENICE_API_KEY` set. See [Limits on live calls](#limits-on-live-calls).

## Set up any client

Any MCP client that can start a local server over standard input and standard output can use AIM Deploy. It needs three settings:

1. **Transport.** Choose stdio, which some clients call a local or command server. There is no server address to enter.
2. **Command.** Use the server command at the top of this page. If the client has separate fields for the command and its arguments, put the first word in the command field and the rest, if any, in the arguments. Clients often start a server from another folder, so give any program or folder by its absolute path.
3. **Environment.** Leave it empty for offline scoring. Set `AIM_MCP_LIVE=1` and `VENICE_API_KEY` only when you want live calls.

Restart the client, then ask it to list its tools. `aim_list_seats` and `aim_score_order` need no key. Many clients keep these settings in a JSON file with an `mcpServers` object. The sections at the end of this page show that entry for some named clients.

## Tools

- `aim_list_seats`: list the calibrated seat identities for one MHC level (L8 to L12) from a calibration pack. Use this when you need the exact seat identity strings for a level before scoring ratings or calling live judges. Input `level` is 8 to 12 or L8 to L12; optional `pack` selects a pack id and otherwise uses the selected pack, or the shipped default when none is selected. Returns `pack_id`, `level`, the seat identity list, `pack_status`, and `pack_notice`. Bundled packs are COMMUNITY / UNSIGNED and are not a credential. A refusal is a valid result and is never a 0 or a pass/fail flag.
- `aim_score_order`: score a seat order of judge ratings (`aim.deploy.seat_order.v1`) with the calibrated seats and return the location in logits on the Oct 25, 2026 linked calibration scale, its standard error, and the pack status. The location is a measurement, not a pass or fail. Use this when you already hold ratings and want an offline score with no live calls and no key. Give either `order` (a seat order object or its JSON text) or both `level` and `ratings`; each rating names a seat identity and a whole-number `category` from 0 to 8, the MHC order the judge read in the text. Optional `pack` selects a pack id and otherwise uses the selected pack, or the shipped default when none is selected. An order document may include optional `ratings_are`: `repeat_calls` or `distinct_items`. Use `distinct_items` only when the ratings are of different items. If omitted, several ratings of one text by one judge count as repeat calls of one prompt. Returns `scored`, `location`, `se`, `pack_status`, `pack_notice`, and the full result document. Bundled packs are COMMUNITY / UNSIGNED and are not a credential. A refusal is a valid result and is never a 0 or a pass/fail flag.
- `aim_live_judge`: run opt-in BYOK live judge scoring on one text using `VENICE_API_KEY` from the environment. This tool makes live calls to Venice.ai with that key, which can cost money. It is off unless the operator sets `AIM_MCP_LIVE=1`. Use this only when you intend to call live judges; for ratings you already hold, use `aim_score_order`. Required inputs are `text`, `level`, and `judges`. The built-in Model of Hierarchical Complexity (MHC) scale prompt is used unless `prompt` or `prompt_file` is given (see [Prompts and local files](#prompts-and-local-files)). Optional `max_calls` refuses the run before any call when the planned number of judge calls is above it. Optional `reads` is the fixed read count when `mode` and `se_target` are omitted. Optional `pack` selects a pack id. Optional `score` defaults to true and, when true, also scores the collected order. Optional `mode` (`fast` or `full`) and `se_target` turn on adaptive early stopping. `fast` and `full` are the names of the two stopping settings. The stop rule is marked UNCERTIFIED, so do not read a stopped result as a verified percentage claim. Optional `se_target` (a positive float, in logits) stops once canonical `SE_test` is at or below that target. Optional `max_dollars` with `cost_table` stops before the next judge call when counted dollars plus that call's reserved local table cost would exceed the limit. The table is a local file in the folder named by `AIM_MCP_PROMPT_DIR`, with one fixed dollar amount per judge call for each Venice model; it is not priced from Venice `cost.usd` or from token counts. A model missing from the table stops a dollar-limited run because the cost is unknown. Optional `max_seconds` stops before the next judge call when monotonic elapsed time from the start of the run has reached that limit. A dollar or time stop stays not decided yet. Omit both to keep the fixed `reads` count. Omit the new limits to keep today's behavior. Before the first call the tool checks that the seats of the named judges can be scored, unless `score` is false and neither `mode` nor `se_target` is given. If they cannot, it returns the refusal and `No judge was called.` Returns the seat order and, when scoring is on, the location, standard error, pack status, and result document. Bundled packs are COMMUNITY / UNSIGNED and are not a credential. A refusal is a valid result and is never a 0 or a pass/fail flag.

Offline scoring with `aim_list_seats` and `aim_score_order` needs no key.

## Limits on live calls

The person who runs the server sets these limits in its environment. An agent that calls the tools cannot raise them.

| Variable | Default | What it does |
|---|---|---|
| `AIM_MCP_LIVE` | not set | `aim_live_judge` works only with `AIM_MCP_LIVE=1`. Otherwise it is refused with `LIVE_DISABLED` and no judge is called. |
| `AIM_MCP_MAX_CALLS` | 40 per tool call | The most judge calls one `aim_live_judge` call may plan. |
| `AIM_MCP_MAX_TOTAL_CALLS` | 200 per server process | The most judge calls the server makes before it is restarted. |

`aim_live_judge` returns the planned number of judge calls. A plan above either limit, or above the `max_calls` the caller gave, is refused with `CALLS_OVER_LIMIT` before any call.

An argument name that a tool does not know is refused with `UNKNOWN_ARGUMENT`, so a misspelled limit is never dropped in silence. A judge named twice is refused with `DUPLICATE_JUDGE`; use `reads` for more reads by the same judge. A text over the length limit is refused with `TEXT_TOO_LONG`.

An unsigned local pack can send a judge to another model than the shipped packs do. Such a call is refused with `JUDGES_REROUTED`, and the refusal names each judge and both models. Set `accept_rerouted_judges` to true only after a person has agreed to those models.

## Prompts and local files

`prompt` is inline text or a JSON object. It is never a path and is never opened as a file, even when it looks like one.

`prompt_file` and `cost_table` are read only from the folder named by `AIM_MCP_PROMPT_DIR`, which the operator sets. Any other path is refused with `PROMPT_PATH_NOT_ALLOWED`, and a missing file is refused before any call.

The seat values assume ratings made with the built-in prompt. This repository does not publish the exact prompt the calibration used (see [OFFLINE_USE.md](OFFLINE_USE.md)). A result made with your own prompt is marked `custom prompt: not the calibrated prompt`.

## When a live run stops early

If a judge call fails and the run cannot continue, `aim_live_judge` returns an error result with `error`, `code`, `partial`, `stop_reason`, and `order`. `partial` is true, and `order` is a seat order with the ratings collected before the stop. Keep it: those calls are already paid for, and `aim_score_order` can score it offline. A failed read is a missing read, never a 0.

The command line tool `live_judge` also writes each rating to `<OUT>.journal.jsonl` as it arrives, saves the partial seat order, and exits 7. Run it again with `--resume JOURNAL` to continue without repeating paid calls. See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Claude Code

```
claude mcp add aim-deploy -- /absolute/path/to/xlnc-aim-deploy/bin/aim-deploy-mcp
```

Or in Claude Code, JSON, project file `.mcp.json` (shared by the project) or user file `~/.claude.json`:

```json
{
  "mcpServers": {
    "aim-deploy": {
      "command": "/absolute/path/to/xlnc-aim-deploy/bin/aim-deploy-mcp"
    }
  }
}
```

## OpenAI (Codex / ChatGPT)

Codex CLI:

```
codex mcp add aim-deploy -- /absolute/path/to/xlnc-aim-deploy/bin/aim-deploy-mcp
```

The ChatGPT desktop app, Codex CLI, and the Codex IDE extension share one configuration file, `~/.codex/config.toml`. Add this table there (TOML, for the ChatGPT desktop app and Codex, file `~/.codex/config.toml`):

```toml
[mcp_servers.aim-deploy]
command = "/absolute/path/to/xlnc-aim-deploy/bin/aim-deploy-mcp"
```

In the ChatGPT desktop app you can also open Settings, select MCP servers, select Add server, choose STDIO, and give the launcher path as the command. Then restart the app.

## Grok

Grok reads `~/.grok/config.toml` (or `$GROK_HOME/config.toml` when `GROK_HOME` is set). Add this table there (TOML, for Grok, file `~/.grok/config.toml`):

```toml
[mcp_servers.aim-deploy]
command = "/absolute/path/to/xlnc-aim-deploy/bin/aim-deploy-mcp"
enabled = true
```

## Google (Gemini CLI)

```
gemini mcp add aim-deploy /absolute/path/to/xlnc-aim-deploy/bin/aim-deploy-mcp
```

Or in Google Gemini CLI, settings file (JSON, `~/.gemini/settings.json`):

```json
{
  "mcpServers": {
    "aim-deploy": {
      "command": "/absolute/path/to/xlnc-aim-deploy/bin/aim-deploy-mcp"
    }
  }
}
```

To allow live calls, set `AIM_MCP_LIVE=1` and `VENICE_API_KEY` in the environment of the server before calling `aim_live_judge`. The key is never written to disk by this server.

On January 2, 2027, Claude Code 2.1.355 loaded the server and listed its three tools. No Model Context Protocol tool was called from within a client, and the Codex CLI, Gemini CLI and Grok were not run.

Claude Code, Gemini CLI, Codex CLI, Grok, Harbor, Inspect AI, DeepEval and promptfoo are trademarks of their respective owners. XLNC is not affiliated with or endorsed by them.

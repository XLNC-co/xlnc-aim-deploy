# Model Context Protocol server

AIM Deploy ships a thin stdio Model Context Protocol (MCP) server. It speaks JSON-RPC 2.0 and implements `initialize`, `notifications/initialized`, `tools/list`, and `tools/call`.

```
python3 -B -m aim.deploy.mcp
```

The server reads and writes MCP messages on standard input and standard output. It makes no network call of its own except when `aim_live_judge` is called with `VENICE_API_KEY` set.

## Tools

- `aim_list_seats`: list calibrated seats for a level (L8 to L12) from the active pack.
- `aim_score_order`: score a set of ratings (`aim.deploy.seat_order.v1`) and return the score, the standard error, and the pack status.
- `aim_live_judge`: run BYOK live judge scoring on a text using `VENICE_API_KEY` from the environment. The built-in Model of Hierarchical Complexity (MHC) scale prompt is used unless a prompt override is given. Optional `mode` (`fast` or `full`) turns on adaptive early stopping: `fast` is 80% one-sided and `full` is 95% one-sided, using the canonical sequential test and `data/stop_config`. Optional `se_target` (a positive float, in logits) stops once canonical `SE_test` is at or below that target. Omit both to keep the fixed `reads` count.

Offline scoring with `aim_list_seats` and `aim_score_order` needs no key.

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

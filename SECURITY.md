# Security policy

## Reporting a vulnerability

Please report a security problem privately by email to matt@xlnc.co with the subject "Security: AIM Deploy". Do not open a public issue for a security problem.

Please include the affected file or command, the version or commit, and the steps to reproduce it. Do not include API keys or private data.

## Scope

AIM Deploy runs locally. Scoring ratings you already hold makes no network call. Live judge calls are optional. They send the text being scored and the rating prompt to the provider you choose, with your own key. The command line and MCP server use Venice.ai (VENICE_API_KEY). The local app can also use other providers that it lists, or a custom HTTPS endpoint you enter. The project adds no telemetry, apart from one optional anonymous count that is off unless you turn it on (see [docs/PRIVACY.md](docs/PRIVACY.md)).

## Shared computers

The local app binds to `127.0.0.1` and checks the Host, Origin and Content-Type headers of a request. Every `/api` request also needs the session token. The start line prints the token in the URL fragment, and it is new at each start. Open the whole printed address, and do not share it.

On a shared or multi-account computer, other local accounts could otherwise reach a running app and use the key it holds. The token does not stop a program that runs under your own account, or an administrator. Do not run the app with a key loaded on a shared host.

The HTTP API accepts no file paths (`prompt_path` and `surfaces_path` are refused).

## Texts that hold instructions

A measured text can hold lines that look like instructions to the judge, for example a line in the format of a rating answer. A judge that follows such a line can return another rating. How often judges do that has not been measured.

Before a live run, the app flags such lines, sends the text unchanged and records the flag. The flag is a warning. It never changes the text or its location. A text with no flag can still hold instructions.

## Keys in logs

Keys are redacted from logs in their plain, percent-encoded, JSON-escaped and base64 forms.

## Supported versions

Fixes go to the current main branch.

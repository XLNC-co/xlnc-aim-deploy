# Security policy

## Reporting a vulnerability

Please report a security problem privately by email to matt@xlnc.co with the subject "Security: AIM Deploy". Do not open a public issue for a security problem.

Please include the affected file or command, the version or commit, and the steps to reproduce it. Do not include API keys or private data.

## Scope

AIM Deploy runs locally. Scoring ratings you already hold makes no network call. Live judge calls are optional and send requests to Venice.ai with the user's own key in VENICE_API_KEY. The project adds no telemetry.

## Supported versions

Fixes go to the current main branch.

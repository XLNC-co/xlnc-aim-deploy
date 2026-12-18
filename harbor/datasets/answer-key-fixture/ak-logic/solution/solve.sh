#!/bin/bash
# Oracle solution: writes the correct answers.
set -euo pipefail
mkdir -p /app
cat > /app/answers.json <<'JSON'
{"q1": "true", "q2": "false", "q3": "true"}
JSON

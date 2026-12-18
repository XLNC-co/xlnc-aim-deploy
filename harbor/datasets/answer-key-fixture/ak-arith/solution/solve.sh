#!/bin/bash
# Oracle solution: writes the correct answers.
set -euo pipefail
mkdir -p /app
cat > /app/answers.json <<'JSON'
{"q1": 42, "q2": 72, "q3": 63}
JSON

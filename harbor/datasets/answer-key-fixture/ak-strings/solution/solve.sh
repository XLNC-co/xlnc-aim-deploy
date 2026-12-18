#!/bin/bash
# Oracle solution: writes the correct answers.
set -euo pipefail
mkdir -p /app
cat > /app/answers.json <<'JSON'
{"q1": "robrah", "q2": "AIM", "q3": 11}
JSON

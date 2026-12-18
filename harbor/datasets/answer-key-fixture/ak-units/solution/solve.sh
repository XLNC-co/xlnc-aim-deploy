#!/bin/bash
# Oracle solution: writes the correct answers.
set -euo pipefail
mkdir -p /app
cat > /app/answers.json <<'JSON'
{"q1": 2000, "q2": 180, "q3": 5000}
JSON

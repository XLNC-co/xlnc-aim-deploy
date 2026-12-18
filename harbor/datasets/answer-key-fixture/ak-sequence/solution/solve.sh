#!/bin/bash
# Oracle solution: writes the correct answers.
set -euo pipefail
mkdir -p /app
cat > /app/answers.json <<'JSON'
{"q1": 10, "q2": 8, "q3": 81}
JSON

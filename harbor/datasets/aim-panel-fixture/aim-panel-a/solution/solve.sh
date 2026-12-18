#!/bin/bash
# Oracle: copies the fixed work product. No model call.
set -euo pipefail
mkdir -p /app
cp /solution/work_product.txt /app/work_product.txt

#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
# Start script (macOS and Linux only, Python 3.12 or newer).
# Usage: ./start.sh            create .venv if needed and start the app
#        ./start.sh --check    only check the operating system and Python version
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT_START="$HERE/../start.sh"
if [ -x "$ROOT_START" ]; then
  exec "$ROOT_START" "$@"
fi
if [ -f "$ROOT_START" ]; then
  exec /bin/bash "$ROOT_START" "$@"
fi
echo "Python 3.12 or newer is needed. Install it from python.org or use uv."
exit 4

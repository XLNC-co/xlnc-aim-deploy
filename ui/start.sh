#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
# Start script (macOS and Linux only, Python 3.12 or newer). Stub: no packages to install.
# Usage: ./start.sh            create .venv if needed and start the app
#        ./start.sh --check    only check the operating system and Python version
HERE="$(cd "$(dirname "$0")" && pwd)"
case "$(uname -s)" in
  Darwin|Linux) ;;
  *) echo "This app runs on macOS and Linux only."; exit 3;;
esac
PY="$(command -v python3)"
if [ -z "$PY" ]; then echo "Python 3.12 or newer is needed. python3 was not found."; exit 4; fi
if ! "$PY" -B -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
  echo "Python 3.12 or newer is needed."; exit 4
fi
if [ "$1" = "--check" ]; then echo "OK: operating system and Python version are fine."; exit 0; fi
if [ ! -d "$HERE/.venv" ]; then "$PY" -B -m venv "$HERE/.venv" || exit 5; fi
cd "$HERE" || exit 6
exec "$HERE/.venv/bin/python3" -B -m aimui "$@"

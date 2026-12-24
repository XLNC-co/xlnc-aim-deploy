#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
# Start script (macOS and Linux only, Python 3.12 or newer).
# Usage: ./start.sh            create .venv if needed, install numpy, and start the app
#        ./start.sh --check    only check the operating system and Python 3.12+ (or uv)
REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$REPO_ROOT/.venv"
UI_DIR="$REPO_ROOT/ui"
NEED_PY="Python 3.12 or newer is needed. Install it from python.org or use uv."

case "$(uname -s)" in
  Darwin|Linux) ;;
  *) echo "This app runs on macOS and Linux only."; exit 3;;
esac

python_ok() {
  [ -n "$1" ] || return 1
  if [ -x "$1" ]; then
    PY_CAND="$1"
  elif command -v "$1" >/dev/null 2>&1; then
    PY_CAND="$(command -v "$1")"
  else
    return 1
  fi
  "$PY_CAND" -B -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' >/dev/null 2>&1
}

resolve_python() {
  if [ -n "$1" ] && [ -x "$1" ]; then
    printf '%s\n' "$1"
  elif [ -n "$1" ] && command -v "$1" >/dev/null 2>&1; then
    command -v "$1"
  else
    return 1
  fi
}

PY=""
USE_UV=0
if [ -n "${AIM_PYTHON:-}" ] && python_ok "$AIM_PYTHON"; then
  PY="$(resolve_python "$AIM_PYTHON")"
fi
if [ -z "$PY" ] && [ -x "$VENV_DIR/bin/python" ] && python_ok "$VENV_DIR/bin/python"; then
  PY="$VENV_DIR/bin/python"
fi
if [ -z "$PY" ] && [ -x "$VENV_DIR/bin/python3" ] && python_ok "$VENV_DIR/bin/python3"; then
  PY="$VENV_DIR/bin/python3"
fi
if [ -z "$PY" ]; then
  for name in python3.14 python3.13 python3.12 python3; do
    if python_ok "$name"; then
      PY="$(resolve_python "$name")"
      break
    fi
  done
fi
if [ -z "$PY" ] && command -v uv >/dev/null 2>&1; then
  USE_UV=1
  found="$(uv python find '>=3.12' 2>/dev/null || true)"
  if [ -n "$found" ] && python_ok "$found"; then
    PY="$found"
  fi
fi
if [ -z "$PY" ] && [ "$USE_UV" -eq 0 ]; then
  echo "$NEED_PY"
  exit 4
fi

if [ "$1" = "--check" ]; then
  if [ -n "$PY" ]; then
    echo "OK: operating system and Python version are fine."
  else
    echo "OK: operating system is fine and uv is available for Python 3.12 or newer."
  fi
  exit 0
fi

if [ ! -d "$VENV_DIR" ]; then
  if command -v uv >/dev/null 2>&1; then
    if [ -n "$PY" ]; then
      uv venv --python "$PY" "$VENV_DIR" || exit 5
    else
      uv venv --python '>=3.12' "$VENV_DIR" || exit 5
    fi
  else
    "$PY" -B -m venv "$VENV_DIR" || exit 5
  fi
fi

if [ -x "$VENV_DIR/bin/python" ]; then
  VENV_PY="$VENV_DIR/bin/python"
elif [ -x "$VENV_DIR/bin/python3" ]; then
  VENV_PY="$VENV_DIR/bin/python3"
else
  echo "$NEED_PY"
  exit 4
fi
if ! python_ok "$VENV_PY"; then
  echo "$NEED_PY"
  exit 4
fi

numpy_ok() {
  "$1" -B -c 'import numpy, sys
parts = numpy.__version__.split(".")
major = int(parts[0])
minor = int(parts[1]) if len(parts) > 1 else 0
raise SystemExit(0 if (major, minor) >= (2, 5) else 1)' >/dev/null 2>&1
}

if ! numpy_ok "$VENV_PY"; then
  if [ "${AIM_START_NO_INSTALL:-}" != "1" ]; then
    if command -v uv >/dev/null 2>&1; then
      uv pip install --python "$VENV_PY" -r "$REPO_ROOT/requirements.txt" || exit 5
    else
      "$VENV_PY" -m pip install -r "$REPO_ROOT/requirements.txt" || exit 5
    fi
  fi
fi

export AIM_UI_SCORER_PYTHON="${AIM_UI_SCORER_PYTHON:-$VENV_PY}"
cd "$UI_DIR" || exit 6
exec "$VENV_PY" -B -m aimui "$@"

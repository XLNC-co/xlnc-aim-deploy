#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
# Start script (macOS and Linux only, Python 3.12 or newer).
# Usage: ./start.sh            create .venv if needed, install numpy, and start the app
#        ./start.sh --check    only check the operating system, Python 3.12+ (or uv), and an existing .venv
REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$REPO_ROOT/.venv"
UI_DIR="$REPO_ROOT/ui"
NEED_PY="Python 3.12 or newer is needed. Install it from python.org or use uv."
BROKEN_VENV="The .venv folder is incomplete. Delete it (rm -rf .venv) and run ./start.sh again."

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

# Prints a rejected interpreter and why, for example "/usr/bin/python3 (Python 3.9.6)".
describe_python() {
  local path version
  if ! path="$(resolve_python "$1")"; then
    if [ -e "$1" ] || [ -L "$1" ]; then
      echo "$1 (does not run)"
    else
      echo "$1 (not found)"
    fi
    return
  fi
  version="$("$path" -B -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)"
  case "$version" in
    [0-9]*.[0-9]*.[0-9]*) echo "$path (Python $version)";;
    *) echo "$path (does not run)";;
  esac
}

numpy_ok() {
  "$1" -B -c 'import numpy, sys
parts = numpy.__version__.split(".")
major = int(parts[0])
minor = int(parts[1]) if len(parts) > 1 else 0
raise SystemExit(0 if (major, minor) >= (2, 5) else 1)' >/dev/null 2>&1
}

# Sets VENV_PY to a usable interpreter of .venv, or VENV_PROBLEM to the reason there is none.
inspect_venv() {
  local name
  VENV_PY=""
  VENV_PROBLEM=""
  for name in python python3; do
    if python_ok "$VENV_DIR/bin/$name"; then
      VENV_PY="$VENV_DIR/bin/$name"
      break
    fi
    if [ -z "$VENV_PROBLEM" ] && { [ -e "$VENV_DIR/bin/$name" ] || [ -L "$VENV_DIR/bin/$name" ]; }; then
      VENV_PROBLEM="Rejected: $(describe_python "$VENV_DIR/bin/$name")"
    fi
  done
  if [ -z "$VENV_PY" ]; then
    [ -n "$VENV_PROBLEM" ] || VENV_PROBLEM="Rejected: $VENV_DIR (it has no Python)"
    return 1
  fi
  VENV_PROBLEM=""
  # A creation that stopped early can leave a Python that has no pip to install numpy with.
  if [ "${AIM_START_NO_INSTALL:-}" != "1" ] && ! command -v uv >/dev/null 2>&1 \
    && ! "$VENV_PY" -B -c 'import pip' >/dev/null 2>&1 && ! numpy_ok "$VENV_PY"; then
    VENV_PROBLEM="Rejected: $VENV_PY (it has no pip and no numpy 2.5 or newer)"
    return 1
  fi
}

PY=""
USE_UV=0
VENV_PY=""
VENV_PROBLEM=""
if [ -e "$VENV_DIR" ] || [ -L "$VENV_DIR" ]; then
  inspect_venv
fi
if [ -n "${AIM_PYTHON:-}" ]; then
  if python_ok "$AIM_PYTHON"; then
    PY="$(resolve_python "$AIM_PYTHON")"
  else
    echo "AIM_PYTHON is not used. Rejected: $(describe_python "$AIM_PYTHON"). It must be Python 3.12 or newer." >&2
  fi
fi
if [ -z "$PY" ] && [ -n "$VENV_PY" ]; then
  PY="$VENV_PY"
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
  for name in python3.14 python3.13 python3.12 python3; do
    if command -v "$name" >/dev/null 2>&1; then
      echo "Rejected: $(describe_python "$name")"
    fi
  done
  [ -n "$VENV_PROBLEM" ] || exit 4
fi
if [ -n "$VENV_PROBLEM" ]; then
  echo "$BROKEN_VENV"
  echo "$VENV_PROBLEM"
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

if [ -z "$VENV_PY" ] && ! inspect_venv; then
  echo "$BROKEN_VENV"
  echo "$VENV_PROBLEM"
  echo "It was just created. If this repeats, set AIM_PYTHON to another Python 3.12 or newer."
  exit 4
fi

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

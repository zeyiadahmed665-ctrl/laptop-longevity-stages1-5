#!/usr/bin/env bash
# Linux / macOS launcher. Use `sudo ./start.sh` for SMART disk readings (needs smartmontools).
cd "$(dirname "$0")" || exit 1
PY=$(command -v python3 || command -v python) || { echo "Python 3.10+ is required"; exit 1; }
if [ ! -x .venv/bin/python ]; then
  echo "First run: installing dependencies..."
  "$PY" -m venv .venv && .venv/bin/python -m pip install --quiet --upgrade pip \
    && .venv/bin/python -m pip install --quiet -r requirements.txt || { echo "install failed"; exit 1; }
fi
exec .venv/bin/python app.py

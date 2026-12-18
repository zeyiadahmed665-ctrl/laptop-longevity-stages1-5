#!/bin/sh
# Laptop Longevity Full Scanner launcher (macOS). You run this yourself.
# Needs: python3 (standard library only, nothing to install).
# NOTE: this launcher has not yet been verified on a real Mac.
cd "$(dirname "$0")"
if [ ! -f full_scanner.py ]; then
  echo "full_scanner.py not found next to this script. Download it from the website too,"
  echo "and put both files in the same folder."
  exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 was not found, so the Full Scanner cannot start."
  echo "Install it from https://www.python.org/downloads/ then run this again."
  echo "Nothing was scanned or uploaded."
  exit 1
fi
exec python3 full_scanner.py

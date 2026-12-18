#!/bin/sh
# Laptop Longevity Full Scanner launcher (Linux). You run this yourself.
# Needs: python3 (standard library only, nothing to install).
set -e
cd "$(dirname "$0")"
if [ ! -f full_scanner.py ]; then
  echo "full_scanner.py not found next to this script. Download it from the website too."
  exit 1
fi
exec python3 full_scanner.py

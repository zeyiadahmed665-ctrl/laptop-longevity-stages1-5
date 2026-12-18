#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt pyinstaller
.venv/bin/python -m PyInstaller --noconfirm --onefile --windowed --name LaptopLongevity --add-data "index.html:." --add-data "guide.html:." --add-data "data:data" desktop.py
echo "Done: dist/LaptopLongevity"

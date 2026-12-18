@echo off
cd /d "%~dp0"
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt pyinstaller
.venv\Scripts\python -m PyInstaller --noconfirm --onefile --windowed --name LaptopLongevity --add-data "index.html;." --add-data "guide.html;." --add-data "data;data" desktop.py
echo Done: dist\LaptopLongevity.exe
pause

@echo off
rem Builds a single LaptopLongevity.exe (no Python needed on the target PC). Run once on Windows.
cd /d "%~dp0"
where py >nul 2>&1 && set "PY=py -3" || set "PY=python"
if not exist ".venv\Scripts\python.exe" ( %PY% -m venv .venv )
".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt pyinstaller || exit /b 1
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --onefile --uac-admin --name LaptopLongevity ^
  --add-data "index.html;." --add-data "guide.html;." --add-data "data;data" ^
  --collect-submodules uvicorn --collect-submodules multipart --hidden-import analytics --hidden-import analysis ^
  --hidden-import collectors --hidden-import parsers --hidden-import inference --hidden-import history --hidden-import scanner app.py
echo.
echo Done: dist\LaptopLongevity.exe  (asks for Administrator on launch, opens the browser by itself)
pause

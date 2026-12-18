@echo off
rem Laptop Longevity Full Scanner launcher (Windows). You run this yourself.
rem Needs: Python 3 from python.org (standard library only, nothing to install).
rem NOTE: this launcher has not yet been verified on a real Windows machine.
cd /d "%~dp0"
if not exist full_scanner.py (
  echo full_scanner.py not found next to this file. Download it from the website too,
  echo and put both files in the same folder.
  pause
  exit /b 1
)
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 --version >nul 2>nul
  if %errorlevel%==0 (
    py -3 full_scanner.py
    pause
    exit /b %errorlevel%
  )
)
where python >nul 2>nul
if %errorlevel%==0 (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3,8) else 1)" >nul 2>nul
  if %errorlevel%==0 (
    python full_scanner.py
    pause
    exit /b %errorlevel%
  )
)
echo.
echo Python 3 was not found on this computer, so the Full Scanner cannot start.
echo Install Python 3 from https://www.python.org/downloads/
echo During installation, tick "Add python.exe to PATH", then run this file again.
echo Nothing was scanned or uploaded.
pause
exit /b 1

@echo off
rem Laptop Longevity Full Scanner launcher (Windows). You run this yourself.
rem Needs: Python 3 from python.org (standard library only, nothing to install).
cd /d "%~dp0"
if not exist full_scanner.py (
  echo full_scanner.py not found next to this file. Download it from the website too.
  pause
  exit /b 1
)
py -3 full_scanner.py || python full_scanner.py
pause

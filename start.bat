@echo off
setlocal
cd /d "%~dp0"
title Laptop Longevity Master
chcp 65001 >nul

rem 1) Ask for Administrator once (needed for SMART / disk wear). Continue without it if declined.
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo Requesting Administrator rights for deep disk readings...
  powershell -NoProfile -Command "try { Start-Process -FilePath '%~f0' -Verb RunAs -ErrorAction Stop; exit 0 } catch { exit 1 }"
  if %errorlevel%==0 exit /b
  echo Continuing without Administrator: some disk readings will be unavailable.
)

rem 2) Find Python
set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY ( where python >nul 2>&1 && set "PY=python" )
if not defined PY (
  echo Python 3.10+ was not found. Opening the download page...
  start https://www.python.org/downloads/
  echo Install Python (tick "Add python.exe to PATH"), then run start.bat again.
  pause & exit /b 1
)

rem 3) One-time virtual environment + dependencies
if not exist ".venv\Scripts\python.exe" (
  echo First run: installing dependencies, this takes a minute...
  %PY% -m venv .venv || ( echo Failed to create venv & pause & exit /b 1 )
  ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
  ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || ( echo pip install failed & pause & exit /b 1 )
)

rem 4) Run (opens the browser automatically)
".venv\Scripts\python.exe" app.py
pause

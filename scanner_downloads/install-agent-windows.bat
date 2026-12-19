@echo off
rem Laptop Longevity Local Agent installer (Windows). You run this yourself.
rem No administrator needed: installs only in your own user folder.
rem Needs: full_scanner.py in the same folder as this installer, Python 3.
rem NOTE: not yet verified on a real Windows machine.
setlocal
cd /d "%~dp0"
if not exist full_scanner.py (
  echo full_scanner.py not found next to this installer.
  echo Download it from the website into the same folder, then run this again.
  pause
  exit /b 1
)
set "INSTALL_DIR=%LOCALAPPDATA%\LaptopLongevityAgent"
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"
copy /Y full_scanner.py "%INSTALL_DIR%\full_scanner.py" >nul
if errorlevel 1 (
  echo Could not copy the agent into %INSTALL_DIR%
  pause
  exit /b 1
)
> "%INSTALL_DIR%\start-agent.bat" echo @echo off
>> "%INSTALL_DIR%\start-agent.bat" echo rem Start the Laptop Longevity Local Agent (127.0.0.1 only, pairing token).
>> "%INSTALL_DIR%\start-agent.bat" echo cd /d "%%~dp0"
>> "%INSTALL_DIR%\start-agent.bat" echo where py ^>nul 2^>nul
>> "%INSTALL_DIR%\start-agent.bat" echo if %%errorlevel%%==0 (
>> "%INSTALL_DIR%\start-agent.bat" echo   py -3 full_scanner.py %%*
>> "%INSTALL_DIR%\start-agent.bat" echo   pause
>> "%INSTALL_DIR%\start-agent.bat" echo   exit /b %%errorlevel%%
>> "%INSTALL_DIR%\start-agent.bat" echo ^)
>> "%INSTALL_DIR%\start-agent.bat" echo where python ^>nul 2^>nul
>> "%INSTALL_DIR%\start-agent.bat" echo if %%errorlevel%%==0 (
>> "%INSTALL_DIR%\start-agent.bat" echo   python full_scanner.py %%*
>> "%INSTALL_DIR%\start-agent.bat" echo   pause
>> "%INSTALL_DIR%\start-agent.bat" echo   exit /b %%errorlevel%%
>> "%INSTALL_DIR%\start-agent.bat" echo ^)
>> "%INSTALL_DIR%\start-agent.bat" echo echo Python 3 was not found. Install it from https://www.python.org/downloads/
>> "%INSTALL_DIR%\start-agent.bat" echo echo During installation, tick "Add python.exe to PATH", then run this again.
>> "%INSTALL_DIR%\start-agent.bat" echo pause
>> "%INSTALL_DIR%\start-agent.bat" echo exit /b 1
copy /Y "%INSTALL_DIR%\start-agent.bat" "%USERPROFILE%\Desktop\Laptop Longevity Agent.bat" >nul
echo Installed to: %INSTALL_DIR%
echo A start shortcut was placed on your Desktop: Laptop Longevity Agent.bat
echo Start it any time by double-clicking that shortcut.
echo It prints a pairing token: paste that token into the website.
set /p ANSWER=Start the agent now? [y/N]
if /i "%ANSWER%"=="y" call "%INSTALL_DIR%\start-agent.bat"
if /i "%ANSWER%"=="yes" call "%INSTALL_DIR%\start-agent.bat"
echo Done. Nothing was scanned or uploaded by the installer.
pause
endlocal
